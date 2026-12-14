# Scenario F12-A/B/C — disk replug vs LXC bind (baseline, pre-fix)

Source plan: `.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md` §6.
Expected signs from `findings.md` F13–F22 (static predictions, to be confirmed
or refuted on hardware).

## Observation points (all read-only)

On DomU `saphir-av-eset` unless stated otherwise:

- **P1 host mount + propagation**:
  `findmnt -o TARGET,PROPAGATION,OPTIONS /media/usb`
  `grep media /proc/self/mountinfo`
  → expect `fuse.sshfs`, propagation `private` (F15 prediction), new
  superblock after each successful restart (new mountinfo field 3 `major:minor`).
- **P2 container view**:
  `lxc-attach -n saphir-container-eset -- grep media /proc/self/mountinfo`
  `lxc-attach -n saphir-container-eset -- ls /media/usb/`
  `lxc-attach -n saphir-container-eset -- ls /media/usb/<DISK>/`
  → stale bind predicted to keep the OLD superblock id / dead FUSE view (H5.2).
- **P3 container functional probe**: read a known file or run odscan on one file:
  `lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s --profile="@In-depth scan" --show-scan-info /media/usb/<DISK>/<FILE>`
  → record errno/exit code/timeout (exact symptom of stale view unknown — F14).
- **P4 manager log**: direct-mount manager stderr/journal on the DomU
  (fusermount3 rc, EBUSY warnings, remount result) — F13/F18.
- **P5 dmesg**: `dmesg | grep -iE 'fuse|usb|sdb'` for FUSE abort/USB disconnect lines.
- **P6 mount-table stacking**: repeated P1 across replugs — count mount entries
  for `/media/usb` (leak check, F14).
- **P7 scan outcome**: full-analysis result via MQTT journal / GUI state
  (does a fresh scan succeed after the event? — §8.11 self-heal check, F21).
- **P8 (sys-usb side, if reachable)**: disk present/absent, sftp sessions.

## Scenario A — replug BETWEEN scans (container idle)

1. Baseline: P1–P3 + P7 (run one full scan first, confirm clean baseline).
2. Operator unplugs disk. Wait ~10 s (restart cycle: SIGKILL → umount → remount,
   debounce 1 s, mount check sleep 2 s — F13).
3. Replug disk. Wait for mount to return (`findmnt` shows fuse.sshfs again).
4. Observe P1 (new superblock?), P2 (container superblock same or new?
   can it list the disk?), P3 (odscan/ls errno), P4 (manager log: umount rc,
   remount result), P6.
5. Run a fresh full analysis from the GUI → P7.
**Prediction (H5.2)**: host mount healthy/new, container view stale/dead
(old superblock, ls hangs or ENOTCONN/EIO), fresh ESET scan fails until
container/domain restart.

## Scenario B — replug DURING an active scan

1. Baseline as in A. Start a full analysis; confirm odscan is running with open
   handles (`lxc-attach -- ps` / `lsof` inside container; host-side
   `fuser -vm /media/usb` optional).
2. Operator unplugs disk mid-scan (while files are being scanned).
3. Observe P4 immediately: expect possible `fusermount3 -u` EBUSY warning
   (F18) — capture exact log line + rc.
4. Wait for restart cycle; observe P1/P6: stacked mounts? single mount?
   superblock id?
5. Record odscan result for the in-flight file and the overall analysis outcome
   (P7); check whether manager proceeds after EBUSY and what the remount does.
6. Repeat replug 2–3 times (after each settles) to check mount-table leak (P6).
**Prediction**: EBUSY possible only if umount lands while odscan holds a file;
manager logs and proceeds; remount may stack (untested F14); container stale
either way.

## Scenario C — reconnect after disconnect (host healthy, container stale)

1. After scenario A or B settles: confirm host `/media/usb` functional
   (`ls /media/usb/<DISK>` on DomU, read a file).
2. Confirm container still cannot see/read the disk (P2/P3).
3. Attempt a fresh scan → record outcome (§8.11 violation check, F21).
4. Record what WOULD heal it (container restart) — do NOT perform unless
   coordinator authorizes a state-changing step; if performed, record before/after.
**Prediction**: host healthy, container stale, no self-heal.

## Timing notes

- Restart window ≈ 2 s + unmount time vs 2 s watcher poll (F19) — capture
  manager log timestamps, not just end states.
- Replug must be done by the physical operator; tester prepares observation
  capture (background log loops) before requesting the replug.
