#!/bin/bash
# EXP-002: Dom0 live-state snapshot (read-only)
echo "=== DATE ==="; date -u
echo "=== XL LIST ==="; xl list 2>&1
echo "=== LXC-LIST ==="; lxc-ls -f 2>&1 || true
echo "=== SSHFS PROCS ==="; ps aux | grep -E "sshfs|sftp" | grep -v grep
echo "=== MOUNT USB ==="; mount | grep -iE "usb|sshfs|fuse" || echo "no usb/sshfs mounts"
echo "=== SAFECOR-CLI ==="; safecor-cli status 2>&1 | head -40 || echo "safecor-cli not available"
echo "=== MEM ==="; free -m
echo "=== TOP CPU ==="; ps aux --sort=-%cpu | head -12
