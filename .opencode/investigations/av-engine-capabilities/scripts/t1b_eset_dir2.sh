#!/bin/sh
# T1b: second directory-scan run (timing stability) + container /tmp visibility probe
D=/media/usb/EASYROMS/amiga
L=/tmp/t1dir
NOW() { awk '{print $1}' /proc/uptime; }

echo "=== T1b.1 SECOND DIRECTORY SCAN ==="
S=$(NOW)
lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" --show-scan-info "$D" > $L/scan2.out 2> $L/scan2.err
RC=$?
M=$(NOW)
echo "DIR2_RC=$RC T0=$S T1=$M"
cat $L/scan2.out
LOG=$(sed -n 's/.*"log_name":"\([^"]*\)".*/\1/p' $L/scan2.out | head -1)
echo "LOG=$LOG"
sleep 2
lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog --ods-details=$LOG 2>&1 | grep -E 'Duration|Scanned targets|Detections|Not scanned|Scanned'

echo "=== T1b.2 CONTAINER /tmp VISIBILITY ==="
echo "domu-marker-12345" > /tmp/vis_probe.txt
echo "--- DomU sees:"
cat /tmp/vis_probe.txt
echo "--- Container sees /tmp listing:"
lxc-attach -n saphir-container-eset -- ls /tmp 2>&1
echo "--- Container reads marker:"
lxc-attach -n saphir-container-eset -- cat /tmp/vis_probe.txt 2>&1
echo "--- Container mounts (grep):"
lxc-attach -n saphir-container-eset -- cat /proc/mounts 2>&1 | grep -E 'media|tmp' | head -10

echo "T1B-DONE"