#!/usr/bin/env python3
"""Helper: run console_probe.py inside a DomU from Dom0 over ssh (read-only).

Usage: probe.py <domid> "<cmd1>" "<cmd2>" ...
Uploads console_probe.py (same dir) to Dom0 /tmp and runs it with sudo.
"""
import base64
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOM = sys.argv[1]
CMDS = sys.argv[2:]

probe = open(os.path.join(HERE, "console_probe.py")).read()
b64 = base64.b64encode(probe.encode()).decode()
remote = (
    f"echo {b64} | base64 -d > /tmp/console_probe.py && "
    f"sudo python3 /tmp/console_probe.py {DOM} "
    + " ".join(shlex.quote(c) for c in CMDS)
)
env = dict(os.environ, SSHPASS="admin")
out = subprocess.run(
    [
        "sshpass", "-e", "ssh",
        "-o", "ConnectTimeout=10",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR",
        "-o", "PubkeyAuthentication=no",
        "admin@saphir", remote,
    ],
    capture_output=True, text=True, env=env, timeout=300,
)
sys.stdout.write(out.stdout)
if out.stderr.strip():
    sys.stderr.write(out.stderr)
sys.exit(out.returncode)
