#!/bin/sh
# container-probe.sh — probe the LXC container view of /media/usb (F12 P2/P3).
# Purpose : record what the container sees: mountinfo, directory listing,
#           optional single-file odscan with errno capture.
# Usage   :(container-probe.sh ls <DISK>)        -> ls /media/usb/<DISK>
#           container-probe.sh stat <DISK>/<FILE> -> stat a known file
#           container-probe.sh odscan <DISK>/<FILE> -> run odscan on one file
#           Run ON the DomU saphir-av-eset as root.
# Deps    : lxc-attach; odscan path for odscan mode.
# Privs   : root.
# Output  : stdout text; timeouts wrapped (10 s default) so a dead FUSE mount
#           cannot hang the test.
# Side fx : odscan mode starts an ESET scan of ONE file (read-only w.r.t. disk).
# Failure : exit != 0 with the errno/message captured.
set -u
CONTAINER=saphir-container-eset
TIMEOUT=${TIMEOUT:-10}
mode=${1:-ls}
arg=${2:-}
[ -z "$arg" ] && { echo "usage: $0 ls|stat|odscan <arg>"; exit 2; }
case "$mode" in
  ls)
    timeout "$TIMEOUT" lxc-attach -n "$CONTAINER" -- ls -la "/media/usb/$arg/" 2>&1
    ;;
  stat)
    timeout "$TIMEOUT" lxc-attach -n "$CONTAINER" -- stat "/media/usb/$arg" 2>&1
    ;;
  odscan)
    timeout $((TIMEOUT * 6)) lxc-attach -n "$CONTAINER" -- \
      /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" \
      --show-scan-info "/media/usb/$arg" 2>&1
    ;;
  mountinfo)
    timeout "$TIMEOUT" lxc-attach -n "$CONTAINER" -- grep media /proc/self/mountinfo 2>&1
    ;;
  *)
    echo "unknown mode: $mode"; exit 2
    ;;
esac
rc=$?
echo "[probe] mode=$mode arg=$arg rc=$rc $(date -u +%FT%TZ)"
exit $rc
