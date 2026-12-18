# Findings — analysis-stall-mount-failure-20261217

Investigation: 2026-12-17, read-only, bench appliance `saphir` (Xen/Safecor Dom0).
All times WALL (CET) unless marked. Appliance internal clock (auth.log, system.log) = wall −1 h;
DomU clocks = UTC = wall −1 h. Evidence refs: EXP-NNN in `commands.md`, logs in `logs/`.

## F1 — System state at observation (Q1)

- All 5 Xen domains UP at every observation (EXP-001, EXP-007): Domain-0, saphir-gui (2),
  saphir-av-clamav (3), saphir-av-eset (4), sys-usb (14).
- MQTT infra alive throughout: broker healthy, 4 clients connected, energy/state
  request-response cycling in messages.log tail at report time (EXP-007).
- Dom0 memory pressure: 384 MB total, ~6 MB free, 188 MB swap used, kswapd0 active —
  CHRONIC (predates incident). Zero OOM-killer events in dmesg (EXP-001/003).
- syslog-ng healthy. Load average 0.68–0.81 at report time (EXP-007). No CPU storm.
- Dom0 dmesg stale (last entries Dec 16) — no kernel-level events during the incident (EXP-005/007).

## F2 — Exact error on `RoboCop 3D (USA).png` (Q2)

- messages.log: fingerprint of `/amiga/media/images/RoboCop 3D (USA).png` returned an
  EMPTY STRING at wall 18:09:49; GUI warning emitted 18:09:53 (EXP-002).
- Race confirmed: direct-mount went OFF at internal 17:09:49.251 (= wall 18:09:49.251) —
  exactly while sys-usb was being restarted (SIGTERM wall 18:09:45, auth 17:09:44).
  The fingerprint request raced the sys-usb restart and got no valid answer (EXP-002/006).
- NOT a filename/quoting bug (H3 REJECTED): the empty-fingerprint terminal path in
  `analysis_controller.py` L343–358 releases the slot and refills from the queue
  correctly; `__release_slot` L706; `SIZE_LIMIT = 8` L39. The file was never scanned,
  copied, or reported on — the stall is upstream of any per-file handling (EXP-003/008).

## F3 — Stall mechanism (Q3) — CONFIRMED

- At the stall the analysis window was FULL: 8/8 in-flight slots (EXP-003).
- During sys-usb shutdown, 3 terminal (empty-fingerprint) operations released 3 slots;
  the controller immediately sent 3 new fingerprint requests to the NEW sys-usb instance
  (domid 14, up since wall 18:21:31, last domid-14 write 18:22:13): requests at
  18:22:13→18:22:34. ZERO responses ever received (messages.log grep: only 3 fingerprint
  events after the cascade, all requests, no responses) (EXP-003/006).
- There is NO timeout on fingerprint/analysis requests anywhere in the request/response
  path → the window stays permanently full → no new requests → GUI silent 2.7 h+ at
  observation time (EXP-003/008). This is a design gap, not a transient fault.
- Orchestrator NOT wedged (H11 REJECTED): PID 4705, 5 threads all state S, ~zero CPU
  (0.43 s over 130 h) — idle, waiting (EXP-004).
- Not MQTT loss (H6 REJECTED): requests were delivered to the broker; the responder was dead.

## F4 — ESET domain failure mode (Q4a) — CONFIRMED, matches #172/f12

- DomU `/media/usb` sshfs mount DEAD: `Socket not connected` (EXP-005).
- LXC `saphir-container-eset` RUNNING (pid 5483) with STALE bind-mount id 81 — the
  container still references the pre-restart mount (EXP-005). Matches
  `.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md` (#172, options A–D).
- DirectMountManager remount loop IS firing but fails: "attempting to mount /media/usb
  via sshfs" → "sshfs exited with code 1" every ~3–4 s. STILL RAGING at report time
  (wall 21:08:36; messages.log 52642 lines, +441 since 21:01:39) (EXP-005/007).
- Container itself healthy — no restart loop, no OOM (H4 REJECTED for this incident).

## F5 — ClamAV domain failure mode (Q4b) — CONFIRMED, #280 family (hung variant)

- DIFFERENT failure mode from ESET: sshfs PID 26248 ALIVE since 18:22:38 but BLOCKED in
  `unix_stream_read_generic` — FUSE process hung on a dead vchan ring after the sys-usb
  restart (EXP-005).
- Orphaned vchan proxy PID 26257 (PPid=1) (EXP-005).
- `ls /media/usb` hangs in D-state; SIGTERM cannot kill it (#280 motif). Because the
  sshfs process never exits, the remount watchdog NEVER FIRES — unlike ESET, there is
  no remount loop at all (EXP-005/007: no ClamAV mount events in messages.log tail).
- #280 live re-verification (EXP-005, wall ~20:55): `df` SIGTERM-able but `ls` unkillable;
  DomU kernel ALIVE (CPU ticks +7.7 over 6 s); no stale console lock.
- CONSOLE WARNING: the ClamAV console shell is currently BLOCKED behind the hung `ls`/`df`.
  Any further console command there queues behind it. Probing stopped deliberately.
- sys-usb side healthy: disk mounted, sftp proxies 3433/4302 running, `direct-mount.log`
  ends "READY", no core dumps (EXP-005). H12 REJECTED: all 3 tunnel channels for domid 14
  exist in xenstore (Dom0 proxies PIDs 11033/11034/11035) (EXP-004).

## F6 — Restart trigger (Q5) — CONFIRMED MANUAL, resolved fully (EXP-006)

- Single manual session: admin@100.66.169.3 (Tailscale), starting wall 17:30:29.
  This is the T6/T7 zram validation of the sys-usb #290 fix (see objective.md).
- Sequence (auth.log internal times → wall): deploy290r6.sh (16:33:24→17:33:24),
  deploy290r7.sh (17:08:39→18:08:39), packages.squashfs swap (17:09:19→18:09:19),
  then 8 sys-usb reboots: 5 via `sudo /bin/bash -s` heredocs (internals not logged,
  bracketed by getty tty-admin errors) and the last 3 = explicit
  `sudo reboot-domain.sh sys-usb` at auth 17:09:44/17:15:34/17:21:31
  = WALL 18:09:44/18:15:34/18:21:31 (auth.log lines 3261/3307/3343).
- Wall-time reboot burst: 17:35, 17:42, 17:45, 17:50, 17:52, 18:09:45, 18:15:35, 18:21:31.
  18 h quiet period preceded the burst.
- The 18:09:45 SIGTERM is what broke the in-flight analysis (F2/F3).
- NOT automatic: zero `restart_domain` MQTT messages; `_restart_monitor.py` absent;
  `_monitor.log` has no restart lines (H10 REJECTED). Evidence:
  `logs/EXP-006-authlog-deploy-window.log` (complete enumeration of auth.log 3796 lines).

## F7 — Chronic separate bug (not the outage cause)

- system.log (Dom0): xenstore watch error loop `Token:inputs-focus ... Error(17, 'File exists')`,
  1868 lines, chronic since Dec 16 08:19 internal (wall Dec 16 09:19); system.log ends
  17:22:37 internal (wall 18:22:37). Pre-existing, separate from the Dec 17 cascade (H14 REJECTED).
- DomU clock skew (UTC = wall −1 h) confirmed twice: auth↔messages.log cross-check (EXP-006)
  and DomU `datetime` field 1 h behind messages.log prefix (EXP-007). Any chronology must
  normalise to wall time (done in report.md).

## F8 — PID 2696

- INCONCLUSIVE, abandoned: not present on Dom0; DomU-side process seen in a process table;
  no conclusion depends on it; ClamAV console blocked made deeper tracing unsafe/low-value.
