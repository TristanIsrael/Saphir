#!/usr/bin/env python3
"""mksteps.py <payload-file> <dest-in-domu> <steps-out> [run-cmd]

Builds a console-interact.py steps file (single line, ';' separated) that:
  1. logs into the DomU console (root, empty password)
  2. base64-deploys <payload-file> to <dest-in-domu> in ~300-byte chunks
  3. decodes, chmod +x, syntax-checks (sh -n), echoes DEPLOY-OK
  4. if run-cmd given: runs it (foreground) piped through tee to /tmp run log

All special chars live inside files; no local shell quoting issues.
"""
import sys, base64

payload, dest, out = sys.argv[1], sys.argv[2], sys.argv[3]
run_cmd = sys.argv[4] if len(sys.argv) > 4 else None

data = base64.b64encode(open(payload, 'rb').read()).decode()
CH = 300
chunks = [data[i:i+CH] for i in range(0, len(data), CH)]
b64p = dest + '.b64'

steps = ["6:root\\r", "4:\\r"]
t = 6.0
for idx, c in enumerate(chunks):
    op = '>' if idx == 0 else '>>'
    t += 0.2
    steps.append("%.1f:echo -n '%s' %s %s\\r" % (t, c, op, b64p))
t += 1.0
steps.append("%.1f:base64 -d %s > %s && chmod +x %s && sh -n %s && echo DEPLOY-OK\\r" % (t, b64p, dest, dest, dest))
if run_cmd:
    t += 1.0
    log = dest + '.log'
    steps.append("%.1f:%s 2>&1 | tee %s\\r" % (t, run_cmd, log))

with open(out, 'w') as f:
    f.write(';'.join(steps))
print("MKSTEPS-OK chunks=%d bytes=%d" % (len(chunks), len(data)))