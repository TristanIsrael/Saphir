# Findings

## T1 — ESET odscan DIRECTORY target (DomU saphir-av-eset, LXC saphir-container-eset)

### CONFIRMED
- **Directory target WORKS.** `odscan -s --profile="@In-depth scan" --show-scan-info /media/usb/EASYROMS/amiga`
  returns a JSON session (`type:0`, `session_id`, `log_name`) exactly like file-arg mode.
- **"Scanned targets" shows the directory itself** (not the individual files):
  `Scanned targets: /media/usb/EASYROMS/amiga`.
- **Per-file verdicts ARE attributable** via lslog on the returned log_name:
  - `--ods-details` summary: Scanned / Not scanned / Detections / Cleaned counts.
  - `-c --ods-events` CSV: `Time detected,Object URI,Detection,Detection Type,Action` —
    full URIs incl. `eset.archive:file://.../<zip>/<inner>` for objects inside archives.
  - `-c --ods-notscanned` CSV: `Object URI,Reason` (e.g. "Archive damaged - the file could not be extracted.").
- **Counts on the 192-zip corpus (dir target):** Scanned=1306 (objects, incl. inside archives),
  Not scanned=3, Detections=0. (The 3 not-scanned = the 3 known damaged zips DragonStrike/Deja Vu/
  Hare Raising Havoc, each contributing the zip + an inner .ipf object.)
- **rc semantics for dir target match file mode:** 0=all clean, 1=any detection, 10=any not scanned,
  100=error.
- **Timing (dir target, 192 zips / ~459 MB / 1306 objects):**
  - Run 1: T0=60377.32 T1=60410.10 → **32.78 s**, rc=10, lslog Duration 00:00:32.
  - Run 2: T0=60596.21 T1=60628.05 → **31.84 s**, rc=10, lslog Duration 00:00:31.
  - **vs multi-file batch of 192 files = 8.45 s** (established baseline). Directory scan is
    ~3.8x SLOWER than passing the same files as explicit arguments.
- **EICAR in a directory:** dir scan containing eicar_scan.com → **rc=1**, Detections=1,
  Cleaned=1, events CSV row `file:///tmp/dirtest/eicar_scan.com,Eicar,Test file,Cleaned by deleting`.
  (Profile auto-deletes detected files — destructive action, note for design.)
- **Negative test (nonexistent path):** rc=**100**, stderr
  `ESET Endpoint Antivirus Error: Cannot process data into canonical form /media/usb/EASYROMS/no_such_dir_xyz: No such file or directory`.
  stdout empty, no log_name. (rc=100 is the same code seen for >5 concurrent scan processes.)
- **Profiles available:** `@In-depth scan`, `@Smart scan` (odscan --list-profiles).

### Environment notes
- DomU /tmp and container /tmp are the SAME filesystem (`/dev/xvdg` ext4) — files written in DomU
  /tmp are visible to `lxc-attach ... cat /tmp/...`. /media/usb is a fuse.sshfs ro bind into container.
- ESET license still "Not activated" but verdicts returned (unchanged from baseline).

### Not-scanned detail (192-zip dir scan)
- "Not scanned: 3" = the 3 damaged zips (DragonStrike, Deja Vu, Hare Raising Havoc).
  CSVs list 6 rows each: the zip itself + its inner .ipf object, reason
  "Archive damaged - the file could not be extracted."
- `-c --ods-events` ALSO logs not-scanned events ("Unable to scan - damaged or
  encrypted content") in addition to detections — events CSV = detections + errors.
- Scanned=1306 counts objects incl. files inside archives (eset.archive: URIs).

### Evidence
- logs/EXP-T1-eset-dir-scan-console.log (T1.1/T1.2/T1.4/T1.5)
- logs/EXP-T1b-eset-dir-scan2-console.log (timing run 2 + /tmp visibility)
- logs/EXP-T1c-eset-eicar-dir-console.log (EICAR dir rc=1)

## T2/T3/T4 — ClamAV (saphir-av-clamav DomU)

- ClamAV 1.4.7 / DB 28208; `clamd` runs DIRECTLY in the DomU (no LXC). Socket
  `/run/clamav/clamd.sock`, config `/etc/clamav/clamd.conf` (ScanArchive true,
  MaxDirectoryRecursion 15, MaxConnectionQueueLength 15, ReadTimeout 180,
  `User clamav`). USB corpus visible at `/media/usb`. `av-controller.py` PID 2519.
- Product invocation (`_clam_antivirus_controller.py`): single-file
  `clamdscan <path>` (line 42), abort = `killall -9 clamdscan` (line 66),
  readiness = `clamdscan --ping 1` (line 101).
- CLI (T3, CONFIRMED): `--file-list`, `--multiscan`, `--stdout`, `--no-summary`,
  stdin `-` all supported. rc: 0=clean, 1=detection, 2=error.
- T4a (CONFIRMED): 8-file `--file-list` single invocation rc=0 in ~3.15 s with
  per-file `: OK` lines; EICAR rc=1 `Eicar-Test-Signature FOUND`; nonexistent
  rc=2; damaged DragonStrike zip rc=0 OK (unlike ESET rc=10).
- T4b (CONFIRMED): full-corpus dir scan 23.2 s rc=0, stdout = ONE line
  `/media/usb/EASYROMS/amiga: OK` + summary (no per-file lines when clean).
  `--multiscan` on 8 files rc=0 in 0.41 s with per-file `: OK` lines.
  Abort: SIGTERM → rc=143 (SIGINT rc=0 is a shell artifact: bg procs ignore SIGINT).
  3 parallel clamdscan: rc=0,0,0 in 0.31 s.
- T4d (CONFIRMED): 8 concurrent `--file-list` scans (1 file each) all rc=0,
  total wall 0.35 s (62179.10→62179.45) → no practical concurrency wall
  (clamd MaxConnectionQueueLength=15).
  `id clamav`: uid=102 gid=103, groups `clamav`, `safecor` (gid 2000) → reads USB files
  `0770 1002:safecor` in place. `killall -9 clamdscan` (product abort) kills the
  client but clamd survives: `--ping` OK and next scan OK right after.
- T4c (CONFIRMED): perms matter — root `cp` copies are `0750 root:root` → clamd
  "Access denied" rc=2; after `chmod 644` OK. Multi-arg xargs batch works.

## T6 — ESET lslog mid-scan (CONFIRMED, 2 identical runs v4)

- `--show-scan-info` prints the JSON header `{"type":0,"session_id":N,"log_name":"X"}`
  to stdout ~1-2 s after scan START (not buffered) → log_name known early.
- odscan stdout stays 59 bytes (header only) even after scan end → per-file
  results exist ONLY in the ods logs, not stdout.
- DURING an active scan, with log_name known:
  - `lslog --ods-details=<log>` returns zeroed counters (Scanned: 0, Duration 00:00:00).
  - `lslog -c --ods-events=<log>` and `--ods-notscanned=<log>` fail with
    `ESET Endpoint Antivirus Error: Invalid response: Unspecified error`.
  - → NO partial per-file results are available mid-scan. CONFIRMED twice
    (@5 s/@15 s/@25 s run 1; @6 s run 2, identical pattern).
- ods log files at `/var/log/eset/eea/logd/ods/<log>.{dat,meta,stat}`: `.dat`
  grows 2511→6921 B within 5 s then stays flat (not incremental per-file progress).
- AFTER completion: full results (Scanned: 1306, events CSV 7 rows).
- `lslog` path inside container: `/opt/eset/eea/sbin/lslog` (NOT `bin/`; bare
  name via lxc-attach fails "Failed to exec").
- Backgrounding that works: host-side `nohup lxc-attach ... > out &`
  (nohup inside `lxc-attach sh -c '... &'` does NOT survive).

## T7 — lxc-attach argument limits (CONFIRMED)

- `getconf ARG_MAX`: DomU = 131072 (musl hardcoded; empirical limits are
  higher), container = 2097152. `ulimit -s` = 8192 both sides.
- N path args (150 chars each) through `lxc-attach -- /bin/echo`: OK up to
  10000 paths (~1.55 MB argv total); FAILS at 13000 paths (~2.0 MB, rc=126
  "Argument list too long"). Consistent with container ARG_MAX 2097152 →
  practical max ≈ 13k paths of 150 chars (~13,900 paths at exactly 2 MB budget).
- Single long arg: 100 KB OK; 200 KB → rc=126 "Argument list too long"
  (kernel MAX_ARG_STRLEN = 128 KB single-argument cap).
- ⇒ Batch-by-argv is viable for ≤ ~10k files/batch; a single giant arg is not.