#!/bin/sh
# T4a: clamdscan functional tests (read-only except /tmp/t4 EICAR, removed after)
D=/media/usb/EASYROMS/amiga
L=/tmp/t4
mkdir -p $L
NOW() { awk '{print $1}' /proc/uptime; }

echo "=== DEPLOYED CONTROLLER CHECK ==="
md5sum /usr/lib/python3.14/site-packages/libsaphir/_clam_antivirus_controller.py 2>&1
grep -n 'clamdscan' /usr/lib/python3.14/site-packages/libsaphir/_clam_antivirus_controller.py 2>&1

echo "=== T4.1 BATCH 8 FILES ==="
find $D -maxdepth 1 -name '*.zip' | head -8 | sort > $L/f8.txt
cat $L/f8.txt
echo "--- A: --file-list single invocation ---"
S=$(NOW)
clamdscan --file-list=$L/f8.txt > $L/a.out 2> $L/a.err
RC=$?
M=$(NOW)
echo "A_RC=$RC T0=$S T1=$M"
echo "--- A stderr ---"
cat $L/a.err
echo "--- A stdout ---"
cat $L/a.out
echo "--- B: multi-arg via xargs -0 ---"
S=$(NOW)
find $D -maxdepth 1 -name '*.zip' | head -8 | tr '\n' '\0' | xargs -0 clamdscan > $L/b.out 2> $L/b.err
RC=$?
M=$(NOW)
echo "B_RC=$RC T0=$S T1=$M"
echo "--- B stderr ---"
cat $L/b.err
echo "--- C: 8 separate invocations ---"
S=$(NOW)
while read -r f; do clamdscan "$f" > /dev/null 2>&1; done < $L/f8.txt
M=$(NOW)
echo "C_T0=$S T1=$M"
echo "--- D: --file-list --stdout --no-summary ---"
clamdscan --file-list=$L/f8.txt --stdout --no-summary > $L/d.out 2> $L/d.err
echo "D_RC=$?"
echo "--- D stdout ---"
cat $L/d.out
echo "--- D stderr ---"
cat $L/d.err
echo "--- E: stdin dash ---"
head -1 $L/f8.txt | clamdscan - > $L/s.out 2> $L/s.err
echo "DASH_RC=$?"
echo "--- E stderr ---"
cat $L/s.err
echo "--- E stdout ---"
cat $L/s.out

echo "=== T4.3 EXIT CODES ==="
printf '%s' 'X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > /tmp/t4/eicar.com
ls -la /tmp/t4/eicar.com
echo "--- EICAR scan ---"
clamdscan /tmp/t4/eicar.com > $L/e.out 2> $L/e.err
echo "EICAR_RC=$?"
echo "--- EICAR stderr ---"
cat $L/e.err
echo "--- EICAR stdout ---"
cat $L/e.out
rm /tmp/t4/eicar.com
echo "eicar-gone-check: $(ls /tmp/t4/eicar.com 2>&1)"
echo "--- CLEAN zip scan ---"
F1=$(head -1 $L/f8.txt)
echo "FILE=$F1"
clamdscan "$F1" > $L/c.out 2> $L/c.err
echo "CLEAN_RC=$?"
cat $L/c.err
echo "--- NONEXISTENT ---"
clamdscan /tmp/t4/no_such_file > $L/n.out 2> $L/n.err
echo "NEG_RC=$?"
cat $L/n.err
cat $L/n.out
echo "--- DAMAGED DRAGONSTRIKE zip ---"
clamdscan "$D/Advanced Dungeons & Dragons - DragonStrike - DragonLance Dragon Combat Simulator (USA) (v1.0).zip" > $L/ds.out 2> $L/ds.err
echo "DS_RC=$?"
cat $L/ds.err
cat $L/ds.out

echo "=== T4.2 SMALL DIRECTORY SCAN (/tmp/t4/dirtest) ==="
T=/tmp/t4/dirtest
mkdir -p $T/sub
head -2 $L/f8.txt | while read -r f; do cp "$f" "$T/"; done
cp "$T"/*.zip "$T/sub/" 2>/dev/null
ls -R $T
S=$(NOW)
clamdscan "$T" > $L/dir.out 2> $L/dir.err
RC=$?
M=$(NOW)
echo "DIR_RC=$RC T0=$S T1=$M"
cat $L/dir.err
cat $L/dir.out
rm -rf $T

echo "T4A-DONE"