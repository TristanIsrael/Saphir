#!/usr/bin/env python3
"""console_probe2.py — robust DomU console probe via `xl console` (read-only).

Usage: console_probe2.py <domid> [--cmd-timeout N] [--total-timeout N]
                         [--user root] cmd1 cmd2 ...

Flow:
  1. Wake the console (send CR).
  2. If a `login:` prompt appears, log in as <user> with an EMPTY password.
     If a shell prompt is already there, skip login.
  3. For each command: send `cmd; echo SENTINEL_$?_SENTINEL`, wait for the
     sentinel (per-command timeout) or send Ctrl-C on timeout and move on.
  4. Print captured output per command with markers; exit non-zero if the
     console could not be reached at all.

Designed to run ON DOM0 under sudo (needs xl + xenconsoled access).
"""
import os
import pty
import re
import select
import signal
import sys
import time

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[>=]")


def clean(s: str) -> str:
    s = ANSI_RE.sub("", s)
    return s.replace("\r\n", "\n").replace("\r", "")


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    dom = args[0]
    args = args[1:]
    cmd_timeout = 15.0
    total_timeout = 240.0
    user = "root"
    cmds = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--cmd-timeout" and i + 1 < len(args):
            cmd_timeout = float(args[i + 1]); i += 2
        elif a == "--total-timeout" and i + 1 < len(args):
            total_timeout = float(args[i + 1]); i += 2
        elif a == "--user" and i + 1 < len(args):
            user = args[i + 1]; i += 2
        else:
            cmds.append(a); i += 1
    if not cmds:
        print("no commands given")
        return 2

    pid, fd = pty.fork()
    if pid == 0:  # child: become `xl console`
        os.execvp("xl", ["xl", "console", dom])

    def read_chunk(timeout=0.25):
        """Returns True if data was read into `buf`."""
        r, _, _ = select.select([fd], [], [], timeout)
        if not r:
            return False
        try:
            data = os.read(fd, 65536)
        except OSError:
            return False
        if not data:
            return False
        state["buf"] += data.decode("utf-8", "replace")
        state["last_data"] = time.time()
        return True

    state = {"buf": "", "last_data": time.time(), "t0": time.time()}

    def drain(seconds=1.0):
        end = time.time() + seconds
        while time.time() < end:
            read_chunk(0.2)

    def wait_for(pattern, timeout, period=0.25):
        """Wait until regex pattern matches current buffer. Returns match or None."""
        end = time.time() + timeout
        while time.time() < end:
            m = re.search(pattern, state["buf"])
            if m:
                return m
            read_chunk(period)
        return re.search(pattern, state["buf"])

    def send(text):
        os.write(fd, text.encode())

    try:
        # --- Phase 1: wake -------------------------------------------------
        drain(2.0)
        send("\r")
        m = wait_for(r"login:\s*$|login:", 12.0)
        banner = clean(state["buf"]).strip()
        if banner:
            print("### CONSOLE BANNER (tail):")
            print("\n".join(banner.splitlines()[-8:]))
            print()

        if m and "login" in m.group(0):
            # --- Phase 2: login -------------------------------------------
            print(f"### LOGIN: sending user '{user}'")
            state["buf"] = ""
            send(user + "\r")
            mp = wait_for(r"[Pp]assword:", 8.0)
            if mp:
                print("### LOGIN: Password prompt seen, sending empty password")
                send("\r")
            else:
                print("### LOGIN: no password prompt (maybe empty autologin or user ok)")
            # wait for a shell prompt: something ending with '# ' or '$ '
            msh = wait_for(r"[#\$] $", 10.0)
            drain(1.0)
            if not msh:
                print("### WARN: no shell prompt detected after login; proceeding anyway")
            post = clean(state["buf"]).strip()
            if post:
                print("### POST-LOGIN OUTPUT (tail):")
                print("\n".join(post.splitlines()[-6:]))
            print()
        else:
            print("### No login prompt seen; assuming already at shell")
            print()

        # --- Phase 3: run commands with sentinel sync ----------------------
        any_ok = False
        for idx, cmd in enumerate(cmds):
            sentinel = f"__CP2S{idx}X"
            state["buf"] = ""
            line = f"{cmd}; echo {sentinel}_$?_{sentinel}\r"
            send(line)
            pat = re.escape(sentinel) + r"_(\d+)_" + re.escape(sentinel)
            m = wait_for(pat, cmd_timeout)
            out = clean(state["buf"])
            if m:
                rc = m.group(1)
                print(f"### CMD[{idx}] {cmd!r} -> rc={rc}")
                any_ok = True
            else:
                print(f"### CMD[{idx}] {cmd!r} -> TIMEOUT after {cmd_timeout}s, sending Ctrl-C")
                send("\x03")
                drain(0.5)
                out = clean(state["buf"])
            # strip the echoed command line and sentinel tail from output
            out = out.replace(line.rstrip("\r"), "")
            out = re.sub(r"echo __CP2S\d+X_\$\?___CP2S\d+X", "", out)
            out = re.sub(pat, "", out)
            out = "\n".join(l for l in out.splitlines() if l.strip())
            print(out)
            print()
            if time.time() - (state.get("t0") or 0) > total_timeout:
                print("### TOTAL TIMEOUT reached, stopping")
                break

        if not any_ok:
            print("### RESULT: NO command produced a sentinel — console/login likely FAILED")
            return 1
        print("### RESULT: OK")
        return 0
    finally:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass


if __name__ == "__main__":
    sys.exit(main())
