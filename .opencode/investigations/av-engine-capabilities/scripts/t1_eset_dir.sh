#!/bin/sh
# T1: ESET odscan with DIRECTORY target + negative test + profiles
D=/media/usb/EASYROMS/amiga
L=/tmp/t1dir
mkdir -p $L
NOW() { awk '{print $1}' /proc/uptime; }

echo "=== T1.1 DIRECTORY SCAN ==="
S=$(NOW)
lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" --show-scan-info "$D" > $L/scan.out 2> $L/scan.err
RC=$?
M=$(NOW)
echo "DIR_RC=$RC T0=$S T1=$M"
echo "--- STDOUT ---"
cat $L/scan.out
echo "--- STDERR ---"
cat $L/scan.err
LOG=$(sed -n 's/.*"log_name":"\([^"]*\)".*/\1/p' $L/scan.out | head -1)
echo "LOG=$LOG"

echo "=== T1.2 SESSION QUERIES ==="
if [ -n "$LOG" ]; then
  sleep 2
  echo "--- ods-details ---"
  lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog --ods-details=$LOG 2>&1
  echo "--- ods-events CSV head ---"
  lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-events=$LOG 2>&1 | head -8
  echo "--- ods-events line count ---"
  lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-events=$LOG 2>&1 | wc -l
  echo "--- ods-notscanned CSV head ---"
  lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-notscanned=$LOG 2>&1 | head -8
  echo "--- ods-notscanned line count ---"
  lxc-attach -n saphir-container-eset -- /opt/eset/eea/sbin/lslog -c --ods-notscanned=$LOG 2>&1 | wc -l
else
  echo "NO LOG NAME - skipping session queries"
fi

echo "=== T1.4 NEGATIVE: NONEXISTENT PATH ==="
S=$(NOW)
lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" --show-scan-info /media/usb/EASYROMS/no_such_dir_xyz > $L/neg.out 2> $L/neg.err
RC=$?
M=$(NOW)
echo "NEG_RC=$RC T0=$S T1=$M"
echo "--- NEG STDOUT ---"
cat $L/neg.out
echo "--- NEG STDERR ---"
cat $L/neg.err

echo "=== T1.5 PROFILES ==="
lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan --list-profiles 2>&1

echo "T1-DONE"