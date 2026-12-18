#!/bin/sh
# EXP-001: Dom0 read-only baseline snapshot. No state change.
echo "=== [1] identity/time ==="
date -u; date; hostname; uptime
echo
echo "=== [2] xen domains ==="
xl list 2>&1
echo
echo "=== [3] Dom0 mounts (usb/media related) ==="
mount | grep -iE 'usb|media|fuse|sshfs' 2>&1
echo "--- findmnt /media/usb (timeout 5) ---"
timeout 5 findmnt /media/usb 2>&1; echo "rc=$?"
echo "--- ls /media/usb (timeout 5) ---"
timeout 5 ls -la /media/usb/ 2>&1 | head -30; echo "rc=$?"
echo "--- ls /media (timeout 5) ---"
timeout 5 ls -la /media/ 2>&1; echo "rc=$?"
echo
echo "=== [4] process census ==="
ps aux 2>/dev/null | grep -iE 'sshfs|sftp|vchan|socat|mosquitto|av-controller|direct-mount|lxc|clam|eset|odscan|sys-usb|safecor' | grep -v grep
echo
echo "=== [5] memory ==="
free -k 2>&1; cat /proc/meminfo 2>/dev/null | grep -E 'MemTotal|MemFree|MemAvailable|Shmem|Committed_AS|CommitLimit'
echo
echo "=== [6] dmesg tail + OOM scan ==="
dmesg 2>/dev/null | tail -30
echo "--- OOM grep (whole dmesg) ---"
dmesg 2>/dev/null | grep -iE 'oom|out of memory|killed process' | tail -20
echo
echo "=== [7] safecor logs inventory ==="
ls -la /var/log/safecor/ 2>&1
echo "--- messages.log size/lines ---"
wc -lc /var/log/safecor/messages.log 2>&1
echo "--- first line (boot ref) ---"
head -1 /var/log/safecor/messages.log 2>&1
echo "--- last line ---"
tail -1 /var/log/safecor/messages.log 2>&1
echo
echo "=== [8] system logs ==="
ls -la /var/log/ 2>/dev/null | head -20
echo "--- messages tail ---"
tail -20 /var/log/messages 2>&1
echo
echo "=== [9] usb devices Dom0 view ==="
lsusb 2>&1 | head -10
lsblk 2>&1 | head -20
