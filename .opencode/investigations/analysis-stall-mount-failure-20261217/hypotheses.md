# Hypotheses register — analysis-stall-mount-failure-20261217

Statuses: UNTESTED / CONFIRMED / REJECTED / INCONCLUSIVE / PARTIAL.
Final register as of 2026-12-17 wall ~21:10. Evidence refs: `commands.md`, `findings.md`, `logs/`.
Clock note: all wall times are CET; appliance auth.log/system.log internal clock = wall −1 h;
DomU clocks = UTC = wall −1 h (verified EXP-006/EXP-007).

## Original register (set at investigation start)

| ID | Hypothesis | Final status | Verdict summary |
|----|------------|--------------|-----------------|
| H1 | F12/#172 motif: DirectMountManager sshfs restart at `/media/usb` on disk event → stale LXC bind in AV container(s), no self-heal | **CONFIRMED** (ESET side) | ESET DomU mount dead (`Socket not connected`), LXC `saphir-container-eset` RUNNING (pid 5483) with stale bind-mount id 81; remount loop fails every ~3 s (`sshfs exited with code 1`), still raging at report time. Matches `.opencode/investigations/f12-sshfs-remount-lxc-bind/` (#172). |
| H2 | clamav df/sshfs hang motif: hung-but-alive sshfs (no `-o reconnect`, vchan-close not propagated) → permanent silent hang; recovery only via process death or DISK_STATE | **CONFIRMED** | ClamAV sshfs PID 26248 alive since 18:22:38, stuck in `unix_stream_read_generic` (FUSE over dead vchan ring); orphaned vchan proxy PID 26257 (PPid=1); `ls /media/usb` hangs in D-state, unkillable by SIGTERM; remount watchdog never fires because the process never exits. #280 motif re-verified live (see H2a). |
| H2a | (EXP-005/007 add-on) #280 live re-verification on ClamAV console | **CONFIRMED** | `df` SIGTERM-able, `ls` unkillable (D-state); DomU kernel alive (CPU ticks +7.7 over 6 s); no stale console lock; console shell currently BLOCKED behind the hung `ls`/`df` — further console probes queued, so probing stopped. |
| H3 | Filename quoting bug: `RoboCop 3D (USA).png` (spaces + parentheses) breaks scan pipeline (clamdscan call, file copy, PDF report) | **REJECTED** | Red herring. The file's fingerprint returned empty during the sys-usb restart window; the empty-fingerprint terminal path (`analysis_controller.py` L343–358) releases the slot and refills correctly. Scan/copy/report never reached this file. Stall cause = H9, not the filename. |
| H4 | ESET container restart-loop → OOM (f12-restart-loop-oom family) | **REJECTED** (for this incident) | Container is RUNNING (pid 5483), no restart loop, no OOM in dmesg. The ESET failure is mount/bind-level (H1), not container-level. |
| H5 | P6 (unresolved.md §F12): duplicate remount callbacks on MQTT reconnect + stuck insurance flag | **INCONCLUSIVE** | Not the observed failure mode: the remount loop is actively firing (not stuck) and failing at the sshfs level. Duplicate-callback/insurance-flag behaviour not directly instrumented in this session. |
| H6 | MQTT communication loss GUI ↔ AV domains: analysis frozen GUI-side while workers run, or inverse | **REJECTED** | MQTT infra alive throughout (broker healthy, 4 clients connected; energy/state request-response cycling in messages.log tail at report time). The 3 unanswered fingerprint requests were SENT successfully — the responder (sys-usb) was the dead end, not the bus. |
| H7 | sys-usb-side failure: shared upstream (sys-usb DomU/sftp/vchan) kills both AV mounts simultaneously | **CONFIRMED** | The sys-usb restart burst (8 reboots, wall 17:35→18:21) is the shared trigger: both AV DomUs' sshfs mounts died with the old sys-usb instance. Downstream failure modes then diverged (H1 ESET: dead mount + remount loop failing; H2 ClamAV: hung-alive sshfs + no loop). |
| H8 | USB disk physically disconnected/flaky → DISK_STATE churn; or disk IO error on the RoboCop file | **REJECTED** | Disk stayed mounted (label `EASYROMS`), ~500 files scanned before the incident, sys-usb healthy at FS level (disk mounted, sftp proxies 3433/4302 running, `direct-mount.log` ends READY). The RoboCop error was an empty fingerprint during the restart window, not an IO error. |

## Hypotheses added during investigation

| ID | Hypothesis | Final status | Verdict summary |
|----|------------|--------------|-----------------|
| H9 | Analysis stall mechanism: no timeout on fingerprint/analysis requests + `SIZE_LIMIT=8` window permanently full after 3 post-restart fingerprint requests went unanswered → GUI silent forever | **CONFIRMED** | Window was 8/8 full at stall. Exactly 3 fingerprint requests sent to the new sys-usb (domid 14) between 18:22:13→18:22:34, ZERO responses ever (messages.log grep: only 3 fingerprint events after the cascade). GUI silent 2.7 h+ at observation time. Code: no timeout anywhere in the request/response path; empty-fingerprint release path itself works (L343–358, `__release_slot` L706). |
| H10 | Restart burst was automatic (Safecor daemon watchdog / `_restart_monitor.py`) | **REJECTED** | Single manual Tailscale session admin@100.66.169.3 starting wall 17:30:29: `deploy290r6.sh` (auth 16:33:24), `deploy290r7.sh` (auth 17:08:39), `packages.squashfs` swap (auth 17:09:19), 8 sys-usb reboots; last 3 = explicit `sudo reboot-domain.sh sys-usb` (auth 17:09:44/17:15:34/17:21:31 = wall 18:09:44/18:15:34/18:21:31). Zero `restart_domain` MQTT messages; `_restart_monitor.py` absent; `_monitor.log` has no restart lines. This was T6/T7 zram validation of the #290 fix. Evidence: `logs/EXP-006-authlog-deploy-window.log`. |
| H11 | Orchestrator process on Dom0 wedged (deadlock, possibly via the xenstore `Token:inputs-focus` error loop) | **REJECTED** | PID 4705: all 5 threads state S (idle-sleeping), CPU ~zero (0.43 s over 130 h lifetime) — idle, not deadlocked. MQTT broker + clients healthy. |
| H12 | DomU→sys-usb tunnel/vchan channels missing after restarts | **REJECTED** | All 3 tunnel channels for domid 14 exist in xenstore (vchan-0/1/2; Dom0-side proxy PIDs 11033/11034/11035). sys-usb-side sshfs proxies 3433/4302 running. The breakage is the DomU mount/vchan ring dying with the old sys-usb instance (H1/H2), not missing channel definitions. |
| H13 | Dom0 memory pressure / OOM contributed to the cascade | **REJECTED** (as cause) | No OOM-killer events in dmesg. Dom0: 384 MB total, 6 MB free, 188 MB swap, kswapd0 active — chronic pressure predating the incident; contextual only. Load 0.68–0.81 at report time. |
| H14 | The xenstore `Token:inputs-focus ... Error(17, 'File exists')` loop caused the outage | **REJECTED** | Chronic since Dec 16 08:19 internal (1868 lines in system.log), pre-existing separate bug; system.log ends 17:22:37 internal; unrelated to the Dec 17 17:30+ cascade. |

## Abandoned threads

| Item | Status | Note |
|------|--------|------|
| PID 2696 (seen in ClamAV DomU process table) | **INCONCLUSIVE** | Not on Dom0; DomU-side; not needed for any conclusion. Investigation abandoned (console blocked, low value). |
