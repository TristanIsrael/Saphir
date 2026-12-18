#!/bin/sh
# T1c: directory scan containing EICAR -> rc semantics + detection attribution
# Test dir in DomU /tmp (shared with container /tmp per T1b)
T=/tmp/dirtest
NOW() { awk '{print $1}' /proc/uptime; }
mkdir -p $T
echo "=== SETUP ==="
find /media/usb/EASYROMS/amiga -maxdepth 1 -name '*.zip' | head -3 | while read -r f; do cp "$f" "$T/"; done
printf '%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > "$T/eicar_scan.com"
ls -la $T
echo "=== DIRECTORY SCAN WITH EICAR ==="
S=$(NOW)
lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" --show-scan-info "$T" > /tmp/t1c.out 2> /tmp/t1c.err
RC=$?
M=$(NOW)
echo "EICAR_DIR_RC=$RC T0=$S T1=$M"
cat /tmp/t1c.out
echo "--- ERR ---"
cat /tmp/t1c.err
LOG=$(sed -n 's/.*"log_name":"\([^"]*\)".*/\1/p' /tmp/t1c.out | head -1)
echo "LOG=$LOG"
sleep 2
echo "--- DETAILS ---"
lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog --ods-details=$LOG 2>&1 | grep -E 'Duration|Scanned targets|Detections|Not scanned|Scanned|Cleaned'
echo "--- EVENTS CSV ---"
lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-events=$LOG 2>&1
echo "--- NOTSCANNED CSV ---"
lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-notscanned=$LOG 2>&1
echo "=== CLEANUP ==="
rm -rf $T /tmp/vis_probe.txt
ls /tmp/dirtest 2>&1
echo "T1C-DONE"