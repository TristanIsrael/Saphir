#!/bin/sh
# runconsole.sh <domain> <steps-file> <wait-seconds> <outlog-on-host>
# Runs console-interact.py with @steps file, tees full output to outlog.
sudo python3 /home/admin/console-interact.py "$1" @"$2" "$3" 2>/dev/null | tee "$4"