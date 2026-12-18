# Commands log — analysis-stall-mount-failure-20261217

Convention: EXP-NNN · command · cwd · exit status · output file · interpretation.
All remote commands run on Dom0 via:
`SSHPASS='admin' sshpass -e ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 -o NumberOfPasswordPrompts=1 -o PreferredAuthentications=password -o PubkeyAuthentication=no admin@saphir '<cmd>'`
- rc=255 is intermittent → retry (up to 3–5×). Heredoc/stdin payloads and local-output
  redirects (`tee`) are REJECTED by the local permission layer → short single-quoted inline
  commands only; privileged parts via `sudo sh -c '...'` (double quotes outside).
- DomU console access: `sudo python3 /tmp/console-interact.py <domain> '<steps> <total_wait>'`
  (root, empty password; steps `delay:text` split on `;`, no `;` inside step text; every step
  REQUIRES trailing `\r`; detach Ctrl-]; serial attaches only — one console at a time).
- WARNING: ClamAV DomU console shell is currently BLOCKED behind a hung `ls`/`df` (D-state);
  do not send further commands there (they queue). No ClamAV console probes after wall ~20:55.
- Raw outputs of EXP-002…EXP-005 were reviewed in-session; the permission layer rejected
  large local dumps, so key lines are transcribed into `findings.md` with EXP refs.
  Complete raw captures exist for EXP-001 (script), EXP-006, EXP-007.

---

## EXP-001 — Dom0 read-only baseline (Q1)
- Command: local script `logs/exp001-dom0-baseline.sh` (identity/time, `xl list`, Dom0 mounts,
  process census sshfs/sftp/vchan/socat/mosquitto/av/lxc, `free`/meminfo, dmesg tail + OOM grep,
  `/var/log/safecor/` inventory) executed on Dom0 as root.
- Cwd: Dom0 `/`. Exit: 0. Output: script preserved at `logs/exp001-dom0-baseline.sh`;
  output reviewed in-session.
- Interpretation → F1: all 5 domains up; MQTT infra alive; Dom0 memory pressure chronic
  (384 MB total / ~6 MB free / 188 MB swap, kswapd0 active); NO OOM events in dmesg;
  syslog-ng healthy; Dom0 dmesg stale (Dec 16).

## EXP-002 — Exact error on `RoboCop 3D (USA).png` (Q2)
- Command: `sudo grep -n` on `/var/log/safecor/messages.log` for `RoboCop`, `fingerprint`,
  `direct-mount`, ERROR/WARN around the incident window; targeted `sed -n` line-range reads.
- Cwd: Dom0 `/var/log/safecor`. Exit: 0. Output: in-session; key lines → findings F2.
- Interpretation: fingerprint of `/amiga/media/images/RoboCop 3D (USA).png` returned EMPTY
  STRING at wall 18:09:49; GUI warning 18:09:53; direct-mount OFF at internal 17:09:49.251
  raced the sys-usb restart (SIGTERM wall 18:09:45). Filename quoting ruled out at log level.

## EXP-003 — Stall mechanism: window state + post-cascade traffic (Q3)
- Command: `sudo grep -c`/`sed -n` on messages.log for fingerprint request/response events
  after the cascade; count of events in window; Dom0 memory re-check.
- Cwd: Dom0. Exit: 0. Output: in-session; key numbers → findings F3.
- Interpretation: window FULL 8/8 at stall; exactly 3 fingerprint requests sent to the new
  sys-usb (18:22:13→18:22:34), ZERO responses ever; only 3 fingerprint events after the
  cascade; GUI silent 2.7 h+. No timeout exists in the request path → permanent stall.

## EXP-004 — Orchestrator dissection + xenstore channels + system.log (Q3/H11/H12/H14)
- Command: `sudo ps -T -p 4705`, `sudo cat /proc/4705/task/*/stat|status`, `sudo ls
  /local/domain/14/device/` + xenstore channel listing for domid 14, `sudo tail -n 50
  /var/log/safecor/system.log`, `sudo grep -c 'Token:inputs-focus' system.log`.
- Cwd: Dom0. Exit: 0. Output: in-session; key facts → findings F3/F5/F7.
- Interpretation: orchestrator PID 4705 — 5 threads ALL state S, ~zero CPU (0.43 s/130 h)
  → idle, NOT deadlocked (H11 REJECTED). All 3 vchan tunnel channels for domid 14 exist
  (Dom0 proxies PIDs 11033/11034/11035) (H12 REJECTED). system.log ends 17:22:37 internal
  with the chronic `Token:inputs-focus ... Error(17, 'File exists')` loop — 1868 lines since
  Dec 16 08:19 internal (H14: separate chronic bug).

## EXP-005 — DomU console probes: ESET / ClamAV / sys-usb (Q4)
- Command: `sudo python3 /tmp/console-interact.py <domain> '<steps> <wait>'` per domain:
  ESET — `mount | grep usb`, `lxc-info -n saphir-container-eset`, `lxc-stop`-free ps census,
  messages tail; ClamAV — `ps` sshfs/vchan, `cat /proc/<pid>/wchan|status`, `timeout 5 ls
  /media/usb`, `timeout 5 df /media/usb`, console lock check, CPU-tick delta over 6 s;
  sys-usb — `mount`, sftp proxy check, `tail direct-mount.log`, core-dump check.
- Cwd: Dom0 `/tmp`. Exit: 0 (probes). Output: in-session; key facts → findings F4/F5.
- Interpretation:
  - ESET: mount DEAD (`Socket not connected`); LXC RUNNING (pid 5483) with stale bind id 81
    (#172/f12 match); remount loop "attempting to mount"→"sshfs exited with code 1" ~every 3 s,
    STILL raging at wall 21:01:39 (messages.log 52201 lines). Container healthy (H4 REJECTED).
  - ClamAV: sshfs PID 26248 ALIVE since 18:22:38, blocked `unix_stream_read_generic`;
    orphan vchan proxy PID 26257 (PPid=1); `ls /media/usb` D-state unkillable, `df`
    SIGTERM-able; kernel alive (CPU +7.7 ticks/6 s); no stale console lock; remount watchdog
    never fires (process never dies) → no loop in messages.log. #280 motif LIVE re-verified
    (~20:55). Console shell left BLOCKED behind hung ls/df — probing stopped.
  - sys-usb: healthy at FS level (disk mounted, sftp proxies 3433/4302 running,
    direct-mount.log ends READY, no core dumps).
  - PID 2696 (ClamAV DomU): not on Dom0, DomU-side; INCONCLUSIVE, abandoned (console blocked).

## EXP-006 — auth.log deploy-window enumeration (Q5/H10)
- Command: `sudo wc -l /var/log/auth.log` (3796 lines); `sudo sed -n '3037,3796p'`
  (deploy session onward); targeted greps for `reboot-domain`, `sudo`, `session opened`,
  `100.66.169.3`, `getty`, `deploy290`, `packages.squashfs`.
- Cwd: Dom0 `/var/log`. Exit: 0. Output: COMPLETE → `logs/EXP-006-authlog-deploy-window.log`.
- Interpretation → F6: single manual Tailscale session (admin@100.66.169.3) from wall
  17:30:29; deploy290r6/r7 scripts; packages.squashfs swap; 8 sys-usb reboots wall
  17:35→18:21:31; last 3 explicit `sudo reboot-domain.sh sys-usb` (auth 17:09:44/17:15:34/
  17:21:31 = wall 18:09:44/18:15:34/18:21:31; auth.log lines 3261/3307/3343). The 18:09:45
  SIGTERM = manual reboot. Zero `restart_domain` MQTT messages; `_restart_monitor.py` absent;
  `_monitor.log` clean → automatic-restart hypothesis REJECTED. T6/T7 zram validation of #290.

## EXP-007 — Report-time state snapshot refresh
- Command: `admin@saphir "sudo sh -c 'date; date -u; uptime; xl list; wc -l
  /var/log/safecor/messages.log; tail -n 8 /var/log/safecor/messages.log'"` (wall 21:08:33;
  first attempt 21:08:29 hit rc=255 auth flake + non-root permission errors → retry with sudo).
- Cwd: Dom0. Exit: SSH_RC=0. Output: COMPLETE → `logs/EXP-007-state-snapshot.log`.
- Interpretation: all 5 domains up; messages.log 52642 lines (+441 since 21:01:39) — ESET
  remount loop STILL raging at wall 21:08:36; no ClamAV mount events in tail (watchdog
  silent — hung-alive sshfs); DomU `datetime` 1 h behind prefix (clock skew re-confirmed);
  load 0.68–0.81. ClamAV console NOT re-probed (blocked shell).

## EXP-008 — Code-path verification + historical report review (Q3/H1/H3)
- Command (LOCAL, read-only): `rg -n` / targeted reads of
  `python/gui/src/Saphir/Saphir/analysis_controller.py` (`SIZE_LIMIT` L39,
  `__on_fingerprint` L312–394, empty-fingerprint terminal path L343–358, `__release_slot` L706);
  `rg -n` over `.opencode/investigations/f12-restart-loop-oom/report.md`,
  `clamav-sshfs-df-hang/report.md`, `f12-sshfs-remount-lxc-bind/report.md` (#172 options A–D),
  `docs/memory/unresolved.md` §F12.
- Cwd: repo root. Exit: 0. Output: in-session; refs → findings F2/F3/F4/F5.
- Interpretation: empty-fingerprint path releases slot + refills correctly → filename is a
  red herring (H3 REJECTED); no timeout anywhere in the request/response path (H9 CONFIRMED);
  ESET failure matches #172 stale-bind pattern (H1 CONFIRMED); ClamAV matches #280 hung-sshfs
  family (H2/H2a CONFIRMED).
