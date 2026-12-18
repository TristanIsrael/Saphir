import os, pty, select, time, signal

DOM = os.environ.get("DOM", "3")
SCRIPT = os.environ.get("SCRIPT", "echo PROBE_OK").split(";")

pid, fd = pty.fork()
if pid == 0:
    os.execvp("xl", ["xl", "console", DOM])

chunks = []
sent = False
start = time.time()
last = time.time()
while time.time() - start < 60:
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
        if not sent and time.time() - last > 1.0:
            os.write(fd, bytes([13]))  # carriage return to wake the console
            sent = True
        elif sent and time.time() - last > 5.0:
            break

os.close(fd)
try:
    os.kill(pid, signal.SIGKILL)
except Exception:
    pass
try:
    os.waitpid(pid, 0)
except Exception:
    pass

print("==== CONSOLE OUTPUT (dom %s) ====" % DOM)
print("".join(chunks)[-4000:])