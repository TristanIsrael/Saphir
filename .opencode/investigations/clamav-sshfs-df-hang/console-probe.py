import os, pty, select, sys, time, signal

def drive(dom, cmds, boot_prompt=None, boot_wait=2.0):
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("xl", ["xl", "console", dom])
    out = []
    start = time.time()
    last = time.time()
    seen_boot = False
    while time.time() - start < 40:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out.append(data.decode("utf-8", "replace"))
            last = time.time()
            if not seen_boot and (">" in "".join(out[-3:]) or "$" in "".join(out[-3:])):
                seen_boot = True
        elif time.time() - last > 1.2:
            break
    text = "".join(out)
    return text

def run(dom, script_lines):
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("xl", ["xl", "console", dom])
    chunks = []
    sent = False
    start = time.time()
    last = time.time()
    while time.time() - start < 60:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data.decode("utf-8", "replace"))
            last = time.time()
        else:
            if not sent and time.time() - last > 2.5:
                for line in script_lines:
                    os.write(fd, (line + "\r").encode())
                    time.sleep(0.15)
                sent = True
            elif sent and time.time() - last > 4.0:
                break
    os.close(fd)
    try:
        os.kill(pid, signal.SIGKILL)
    except Exception:
        pass
    os.waitpid(pid, 0)
    return "".join(chunks)

if __name__ == "__main__":
    dom = sys.argv[1]
    script = sys.argv[2:] or ["echo PROBE_OK"]
    print(run(dom, script))