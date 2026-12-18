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