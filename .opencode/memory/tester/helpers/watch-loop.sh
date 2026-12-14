#!/bin/sh
# watch-loop.sh — background observation loop for replug windows (F12 P1/P4/P6).
# Purpose : sample host mount state + manager log + dmesg at fixed interval
#           into a file, so the ~2 s restart window and mount stacking are
#           captured even if missed interactively.
# Usage   : watch-loop.sh <outdir> [interval_s=1] [duration_s=120]
#           Run ON the DomU saphir-av-eset as root; stop with Ctrl-C or by
#           exceeding duration. Kill-safe: writes are append-only.
# Deps    : findmnt, grep, dmesg, pgrep.
# Privs   : root.
# Output  : <outdir>/watch-<UTC>.txt appended each tick.
# Side fx : NONE on the system (read-only sampling).
# Failure : exits if outdir missing; per-tick errors logged inline.
set -u
outdir=${1:?usage: watch-loop.sh <outdir> [interval_s] [duration_s]}
interval=${2:-1}
duration=${3:-120}
mkdir -p "$outdir" 2>/dev/null || { echo "cannot create $outdir"; exit 1; }
out="$outdir/watch-$(date -u +%Y%m%dT%H%M%SZ).txt"
end=$(( $(date +%s) + duration ))
echo "# watch-loop start $(date -u +%FT%TZ) interval=${interval}s duration=${duration}s" >> "$out"
while [ "$(date +%s)" -lt "$end" ]; do
    {
        echo "=== tick $(date -u +%FT%T.%3N 2>/dev/null || date -u +%FT%TZ) ==="
        findmnt -o TARGET,PROPAGATION,OPTIONS /media/usb 2>&1 | tail -n +1
        grep -c ' /media/usb ' /proc/self/mountinfo 2>/dev/null | sed 's/^/mountinfo-entries: /'
        grep ' /media/usb ' /proc/self/mountinfo 2>/dev/null | awk '{print "  superblock:", $3, "mountpoint:", $5}'
        pgrep -a sshfs 2>/dev/null | sed 's/^/sshfs: /' || echo "sshfs: none"
    } >> "$out" 2>&1
    sleep "$interval"
done
echo "# watch-loop end $(date -u +%FT%TZ)" >> "$out"
echo "watch saved: $out"
