import os, pty, select, time

DOM = os.environ.get("DOM", "3")
pid, fd = pty.fork()
if pid == 0:
    os.execvp("xl", ["xl", "console", DOM])

chunks = []
sent = 0
start = time.time()
last = time.time()
while time.time() - start < 45:
    r, _, _ = select.select([fd], [], [], 0.3)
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
        if sent < 3 and time.time() - last > 2.0:
            os.write(fd, bytes([13]))  # CR to wake console
            sent += 1
        elif sent and time.time() - last > 6.0:
            break

os.close(fd)  # closing the pty master ends xl console
try:
    os.waitpid(pid, os.WNOHANG)
except Exception:
    pass
out = "".join(chunks)
print("==== DOM%s CONSOLE (%d chars, %d CRs) ====" % (DOM, len(out), sent))
print(out[-1500:])