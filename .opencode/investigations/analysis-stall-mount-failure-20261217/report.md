# Report — Analysis stall + dead AV mounts on bench appliance `saphir`

Investigation ID: `analysis-stall-mount-failure-20261217` · Date: 2026-12-17
Mode: READ-ONLY diagnosis (no reboot, no restart, no remount, no config change applied)
Final status: **COMPLETED** · Root cause: **CONFIRMED** (two independent confirmed causes,
one shared trigger)

## 1. Problem statement

A USB-disk (`EASYROMS`) analysis on the bench Saphir appliance (Xen/Safecor Dom0, host
`saphir`) progressed normally through ~500 files, then an error occurred on
`/amiga/media/images/RoboCop 3D (USA).png` and the analysis **froze completely** (GUI
silent for 2.7 h+ at observation time). Separately, the `/media/usb` mount points in
**both** AV domains (`saphir-av-clamav`, `saphir-av-eset`) were **dead**. The appliance
was still powered on; diagnosis was live and read-only. Recovery actions below are
**proposals only — none were applied**.

## 2. Environment and versions

- Appliance `saphir`: Dom0 of a Xen/Safecor multi-VM platform, Alpine Linux, 5 domains:
  Domain-0, `saphir-gui` (2), `saphir-av-clamav` (3), `saphir-av-eset` (4), `sys-usb` (14).
- ESET Endpoint Antivirus 13.2.4.0 in LXC container `saphir-container-eset` (ESET DomU);
  ClamAV 1.4.7 / DB 28208 (ClamAV DomU). Consensus: `ANTIVIRUS_NEEDED = 2`.
- Access: SSH `admin@saphir` (sshpass; rc=255 intermittent → retry), DomU via serial
  `console-interact.py` (root/empty password). Dom0 up 1 day 3:27 at report time.
- **Clock note (critical for chronology):** `messages.log` prefixes = wall time (CET);
  appliance `auth.log`/`system.log` internal clock = wall −1 h; DomU clocks = UTC =
  wall −1 h (verified twice: auth↔messages cross-check EXP-006; DomU `datetime` field
  EXP-007). All times below are WALL (CET).
- Context: same-day T6/T7 zram validation of the sys-usb #290 fix was in progress on this
  appliance (see §5 EXP-006).

## 3. Confirmed facts (evidence-indexed)

1. All 5 Xen domains UP throughout; MQTT broker + clients healthy; energy/state
   request-response cycling at report time (EXP-001/007).
2. Error on the file: fingerprint of `RoboCop 3D (USA).png` returned an **empty string**
   at wall 18:09:49; GUI warning 18:09:53. This raced a manual sys-usb restart (SIGTERM
   wall 18:09:45; direct-mount OFF internal 17:09:49.251) (EXP-002/006).
3. Analysis window was **full 8/8** at the stall; exactly **3 fingerprint requests** were
   sent to the new sys-usb instance (wall 18:22:13→18:22:34) and received **zero
   responses ever**; only 3 fingerprint events exist in messages.log after the cascade;
   GUI silent 2.7 h+ (EXP-003/006).
4. Code: no timeout exists on fingerprint/analysis requests; the empty-fingerprint
   terminal path (`analysis_controller.py` L343–358) correctly releases the slot
   (`__release_slot` L706) and refills; `SIZE_LIMIT = 8` (L39) (EXP-008).
5. ESET DomU: sshfs mount **dead** (`Socket not connected`); LXC container **RUNNING**
   (pid 5483) with **stale bind-mount id 81**; DirectMountManager remount loop fires every
   ~3–4 s and fails (`attempting to mount` → `sshfs exited with code 1`); **still raging at
   report time** (wall 21:08:36; messages.log 52642 lines, +441 since 21:01:39) (EXP-005/007).
6. ClamAV DomU: sshfs PID 26248 **alive but hung** since 18:22:38, blocked in
   `unix_stream_read_generic` (FUSE over dead vchan ring); orphaned vchan proxy PID 26257
   (PPid=1); `ls /media/usb` hangs in D-state, unkillable; **remount watchdog never fires
   because the process never exits** → no ClamAV remount loop in the journal; DomU kernel
   alive (CPU ticks +7.7/6 s) (EXP-005; #280 motif live re-verified ~20:55).
7. sys-usb healthy at FS level: disk mounted, sftp proxies 3433/4302 running,
   `direct-mount.log` ends "READY", no core dumps; all 3 vchan tunnel channels for domid 14
   exist in xenstore (Dom0 proxies PIDs 11033/11034/11035) (EXP-004/005).
8. Restart trigger: **manual** Tailscale session admin@100.66.169.3 from wall 17:30:29 —
   `deploy290r6.sh`, `deploy290r7.sh`, `packages.squashfs` swap, then **8 sys-usb reboots**
   (wall 17:35, 17:42, 17:45, 17:50, 17:52, 18:09:45, 18:15:35, 18:21:31); last 3 = explicit
   `sudo reboot-domain.sh sys-usb` (auth.log lines 3261/3307/3343). Zero `restart_domain`
   MQTT messages; `_restart_monitor.py` absent; `_monitor.log` clean (EXP-006, complete log).
9. Dom0: chronic memory pressure (384 MB total, ~6 MB free, 188 MB swap, kswapd0 active),
   **zero OOM events**; dmesg stale (Dec 16); load 0.68–0.81 at report time (EXP-001/003/007).
10. Orchestrator PID 4705: 5 threads all idle-sleeping (state S), ~zero CPU (0.43 s over
    130 h) — idle, not deadlocked (EXP-004).
11. system.log: chronic xenstore `Token:inputs-focus ... Error(17, 'File exists')` loop,
    1868 lines since Dec 16 08:19 internal — pre-existing, separate bug; log ends
    17:22:37 internal (EXP-004).

## 4. Hypotheses tested and final statuses

Full register in `hypotheses.md`. Summary:

| ID | Hypothesis | Status |
|----|------------|--------|
| H1 | F12/#172 motif (dead sshfs + stale LXC bind) | **CONFIRMED** (ESET side) |
| H2/H2a | ClamAV hung-but-alive sshfs; #280 motif | **CONFIRMED** (live re-verified) |
| H3 | Filename quoting bug (`RoboCop 3D (USA).png`) | **REJECTED** (red herring) |
| H4 | ESET container restart-loop → OOM | **REJECTED** (container healthy) |
| H5 | P6 duplicate remount callbacks / stuck insurance flag | **INCONCLUSIVE** (not the observed failure mode) |
| H6 | MQTT communication loss GUI ↔ AV domains | **REJECTED** (bus healthy; responder was dead) |
| H7 | Shared sys-usb-side upstream failure | **CONFIRMED** (restart burst killed both mounts) |
| H8 | Disk disconnect / IO error on the file | **REJECTED** (disk mounted, ~500 files OK) |
| H9 | No-timeout + full window = permanent silent stall | **CONFIRMED** |
| H10 | Restart burst was automatic (watchdog) | **REJECTED** (manual deploy session) |
| H11 | Orchestrator deadlock | **REJECTED** (threads idle) |
| H12 | Missing vchan/tunnel channels after restarts | **REJECTED** (all 3 channels exist) |
| H13 | Dom0 OOM/memory pressure causal | **REJECTED** (no OOM; chronic pressure) |
| H14 | `inputs-focus` EEXIST loop caused outage | **REJECTED** (chronic separate bug) |
| — | PID 2696 tracing | **INCONCLUSIVE** (abandoned; not needed) |

## 5. Significant experiments

See `commands.md` (EXP-001…EXP-008) and `findings.md`. Highlights:

- **EXP-002** isolated the exact error: empty fingerprint at 18:09:49 racing the sys-usb
  restart — not a filename/quoting/IO bug.
- **EXP-003/008** proved the stall mechanism: window 8/8 full, 3 post-restart fingerprint
  requests with zero responses, no timeout anywhere in the path → permanent silence.
- **EXP-005** separated the two AV failure modes: ESET = dead mount + stale LXC bind +
  failing remount loop (#172); ClamAV = hung-alive sshfs on a dead vchan ring, watchdog
  never fires (#280 variant). sys-usb itself healthy; channels present.
- **EXP-006** (complete raw log) attributed the entire restart burst to one manual
  Tailscale deploy session (T6/T7 zram validation of #290), last 3 reboots explicit
  `reboot-domain.sh sys-usb`; ruled out any automatic monitor.
- **EXP-007** (report-time snapshot): everything still in the failed state at 21:08 —
  ESET loop raging, ClamAV watchdog silent, all domains up, no ClamAV console probing
  (shell blocked behind hung `ls`/`df`).

## 6. Root cause — CONFIRMED

**Shared trigger (CONFIRMED):** a manual Tailscale deploy session (T6/T7 zram validation of
the sys-usb #290 fix) restarted `sys-usb` 8 times between wall 17:35 and 18:21:31, including
the 18:09:45 restart that killed the in-flight analysis and the fingerprint request for
`RoboCop 3D (USA).png` (which therefore returned empty — the filename itself is innocent).

**Cause A — analysis freeze (CONFIRMED):** Saphir has **no timeout** on fingerprint/analysis
requests. After the last restart, the controller sent 3 fingerprint requests to the new
sys-usb (18:22:13→18:22:34) that were never answered; the `SIZE_LIMIT=8` window stayed
permanently full, so no further requests were issued and the GUI went silent indefinitely.
This is a design gap: a dead/unresponsive responder is indistinguishable from a slow one.

**Cause B — dead AV mounts (CONFIRMED, two distinct failure modes):** the restart burst
killed the sshfs/vchan mount paths in both AV DomUs (shared sys-usb upstream, H7):
- **ESET (#172/f12):** mount dead (`Socket not connected`) + LXC bind-mount id 81 stale;
  the remount loop fires but `sshfs` exits code 1 every ~3 s and never recovers (stale bind
  prevents re-establishment).
- **ClamAV (#280 variant):** sshfs process hung alive on a dead vchan ring; because it
  never exits, the remount watchdog never fires — a silent hang with no loop at all.

**Contributing context (not causal):** chronic Dom0 memory pressure (no OOM); chronic
`inputs-focus` EEXIST log loop (separate bug).

## 7. Remaining uncertainties and limitations

- H5 (duplicate remount callbacks / stuck insurance flag) not directly instrumented —
  INCONCLUSIVE; not required to explain observations.
- PID 2696 (ClamAV DomU) identity INCONCLUSIVE; abandoned (console blocked, no conclusion
  depends on it).
- Raw outputs of EXP-002…EXP-005 were reviewed in-session and transcribed to `findings.md`
  (permission layer rejected large local dumps); complete raw captures exist for EXP-001
  (script), EXP-006, EXP-007.
- The ClamAV DomU console shell remains **blocked** behind a hung `ls`/`df`; no further
  ClamAV console commands should be sent until the domain is restarted.
- Why the 3 post-restart fingerprint requests got no answer from the healthy-looking
  sys-usb (proxies up, channels present) was not traced below the MQTT layer — the
  no-timeout design gap makes the outcome identical regardless; noted as a follow-up.
- ESET sshfs `exit code 1` root stderr was not captured (journal only); consistent with
  #172 stale-bind, but not byte-level verified this session.

## 8. Recommended next actions (PROPOSALS — none applied; require user validation)

Recovery (bench appliance, current state):
1. **Fastest full recovery:** reboot the appliance (or at minimum `sys-usb` + both AV
   domains + GUI) after the EASYROMS disk is re-inserted/re-mounted. This clears the full
   analysis window, the hung ClamAV sshfs (D-state, unkillable), and the ESET stale bind in
   one shot. Do NOT attempt per-domain restarts first — the ClamAV hung process and the
   ESET stale bind both need a clean domain/container restart.
2. If a full reboot is undesirable: restart `saphir-av-clamav` and `saphir-av-eset`
   domains (kills hung sshfs / clears stale bind), then re-trigger direct-mount; the GUI
   analysis window will still need a GUI restart or disk re-insert event to reset.
3. ESET stale-bind specifics (if keeping the container): options A–D from
   `.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md` (#172) apply — e.g.
   refresh the container bind after remount.
4. Do not run `ls`/`df` against the dead mounts; do not probe the ClamAV console.

Prevention (product-side, for backlog — not implemented here):
5. Add a **timeout + retry/error path** for fingerprint and analysis MQTT requests
   (`analysis_controller.py`): on timeout, release the slot, mark the file/error state, and
   surface a GUI warning instead of silent stall (H9). Candidate issue: `gui`/`libsaphir`,
   type `bug`.
6. Track the **no-watchdog-for-hung-sshfs** gap (#280 family): the remount watchdog must
   detect a *hung* (not just exited) sshfs, e.g. via mount-point liveness probe with
   timeout, or vchan-close propagation (H2).
7. #172 stale LXC bind on remount remains open — this incident is a live reproduction on
   the bench; options A–D already documented.
8. Operational rule: avoid running domain-restart bursts while an analysis is in progress;
   the deploy session (EXP-006) shows validation activity and production scans overlapping.

## 9. Artifacts and references

Workspace: `.opencode/investigations/analysis-stall-mount-failure-20261217/`
- `objective.md` — problem statement, environment, constraints.
- `plan.md` — phases, all marked DONE.
- `hypotheses.md` — final register H1–H14 + H2a + abandoned threads.
- `commands.md` — EXP-001…EXP-008 with commands, exit statuses, refs.
- `findings.md` — F1–F8 verified observations.
- `logs/EXP-006-authlog-deploy-window.log` — complete auth.log deploy-window enumeration.
- `logs/EXP-007-state-snapshot.log` — report-time snapshot (wall 21:08:33).
- `logs/exp001-dom0-baseline.sh` — baseline probe script.

Code refs: `python/gui/src/Saphir/Saphir/analysis_controller.py` — `SIZE_LIMIT = 8` (L39),
`__on_fingerprint` (L312–394), empty-fingerprint terminal path (L343–358),
`__release_slot` (L706).

Prior investigations referenced: `f12-sshfs-remount-lxc-bind` (#172, options A–D),
`clamav-sshfs-df-hang` (#280 family), `f12-restart-loop-oom`.

### Knowledge proposals for Memory Manager (Section 6 of agent policy)

1. **New procedure candidate:** "Diagnosing a frozen Saphir analysis" — check window fullness
   (8/8), count unanswered fingerprint requests in `messages.log`, grep for timeout logic;
   validated EXP-003/008.
2. **Update #280 procedure:** hung-alive sshfs variant confirmed live (PID 26248 blocked in
   `unix_stream_read_generic`, watchdog silent); add "check whether sshfs is alive-but-hung
   vs exited" decision step; console-blocked warning (D-state `ls`/`df` queues the shell).
3. **Update #172 procedure:** live reproduction confirmed (stale bind id 81, container
   RUNNING, remount loop `exit code 1` every ~3 s); options A–D still the reference.
4. **Operational knowledge:** manual `reboot-domain.sh sys-usb` bursts during an analysis
   deterministically produce this failure triple (frozen analysis + 2 dead AV mounts);
   deploy/validation activity must be sequenced away from scans.
5. **Unresolved items to keep documented:** H5 (duplicate remount callbacks/insurance flag),
   PID 2696, and the unanswered-post-restart-fingerprint MQTT-layer question (§7).
