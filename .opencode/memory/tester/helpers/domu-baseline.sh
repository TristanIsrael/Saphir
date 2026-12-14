#!/bin/sh
# domu-baseline.sh — read-only baseline snapshot for F12 validation.
# Purpose : capture mount/propagation/container state on DomU saphir-av-eset.
# Usage   : run ON the DomU (e.g. via ssh/xl console); no arguments.
#           Output goes to stdout; caller redirects to evidence file.
# Deps    : findmnt, grep, dmesg, lxc-info, lxc-attach (lxc on PATH).
# Privs   : root (lxc-attach, dmesg).
# Output  : plain text snapshot.
# Side fx : NONE (read-only).
# Failure : prints per-probe errors and continues; exit != 0 if any probe failed.
set -u
rc=0
probe() {
    printf '\n=== %s ===\n' "$1"
    shift
    "$@" 2>&1 || rc=1
}
probe "identity" sh -c 'date -u +%FT%TZ; hostname; uname -a'
probe "container-state" sh -c 'lxc-info -n saphir-container-eset 2>&1 || lxc-ls -f 2>&1'
probe "p1-host-findmnt" findmnt -o TARGET,PROPAGATION,OPTIONS,FSTYPE /media/usb
probe "p1-host-mountinfo" grep -E ' /media( |$)| /media/usb' /proc/self/mountinfo
probe "p2-container-mountinfo" lxc-attach -n saphir-container-eset -- grep media /proc/self/mountinfo
probe "p2-container-ls-root" lxc-attach -n saphir-container-eset -- ls -la /media/usb/
probe "sshfs-process" sh -c 'pgrep -a sshfs || echo "no sshfs process"'
probe "p5-dmesg-fuse" sh -c 'dmesg 2>/dev/null | grep -iE "fuse|usb" | tail -30'
probe "disk-label-dir" sh -c 'ls /media/usb/ 2>/dev/null || echo "mount absent"'
exit $rc
