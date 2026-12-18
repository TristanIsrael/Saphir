import os, pty, select, sys, time, signal

def run(dom, cmds, timeout=120):
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("xl", ["xl", "console", dom])
    chunks = []
    start = time.time()
    last = time.time()
    phase = 0  # 0=wake, 1=sending, 2=drain
    wake_at = start + 3.0
    next_cmd_at = wake_at + 1.0
    while time.time() - start < timeout:
        r, _, _ = select.select([fd], [], [], 0.3)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data.decode("utf-8", "replace"))
            last = time.time()
        else:
            now = time.time()
            if phase == 0 and now >= wake_at:
                os.write(fd, b"\r")
                phase = 1
                next_cmd_at = now + 1.5
            elif phase == 1:
                if phase == 1 and cmds and now >= next_cmd_at:
                    c = cmds.pop(0)
                    os.write(fd, (c + "\r").encode())
                    next_cmd_at = now + 3.0
                elif not cmds and now - last > 8.0:
                    phase = 2
            elif phase == 2 and now - last > 5.0:
                break
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.kill(pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        os.waitpid(pid, 0)
    except Exception:
        pass
    return "".join(chunks)

if __name__ == "__main__":
    dom = sys.argv[1]
    print(run(dom, sys.argv[2:]))
