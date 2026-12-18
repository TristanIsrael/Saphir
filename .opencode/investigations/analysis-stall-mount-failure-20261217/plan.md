# Plan — analysis-stall-mount-failure-20261217

Status: COMPLETE (2026-12-17 wall ~21:10). All questions answered; see `report.md`.

## Phase 0 — Workspace + knowledge review (DONE)
- [x] Read tester memory (connection, procedures, helpers).
- [x] Read prior investigations (f12-*, clamav-sshfs-df-hang, direct-mount-*).
- [x] Read docs/memory/unresolved.md §F12.

## Phase 1 — Live state snapshot (read-only) — DONE (EXP-001…EXP-005, EXP-007)
- [x] EXP-001: Dom0 connectivity + baseline (date/uptime, `xl list`, Dom0
  mounts/`/media/usb`, process census: sshfs/sftp/vchan/socat/mosquitto/
  av-controller/lxc, Dom0 dmesg tail for OOM).
- [x] EXP-002: `/var/log/safecor/messages.log` analysis: size, boot time,
  grep `RoboCop`, ERROR/WARN, DISK_STATE, remount, sshfs, analysis topics.
- [x] EXP-003: MQTT/journal state: GUI state, DirectMountManager state,
  fingerprint request/response census post-cascade.
- [x] EXP-004: Orchestrator + xenstore channels + system.log (console probes
  folded into EXP-005).
- [x] EXP-005: DomU consoles (ESET/ClamAV/sys-usb): mounts, sshfs processes,
  lxc-info, ps/wchan, dmesg/clock cross-check. Container-level: ESET LXC
  RUNNING w/ stale bind; ClamAV console blocked (probe stopped).

## Phase 2 — Targeted questions — DONE
- [x] Q2: exact `RoboCop 3D (USA).png` error (EXP-002: empty fingerprint, race
  with sys-usb restart; filename bug rejected).
- [x] Q3: analysis stall mechanism (EXP-003/004/008: window 8/8 full, 3
  post-restart fingerprint requests unanswered, no timeout → permanent stall).
- [x] Q4: why mounts dead in both AV domains (EXP-005: ESET dead mount +
  stale LXC bind #172; ClamAV hung-alive sshfs on dead vchan, #280 variant).
- [x] H4 check: ESET container restart-loop/OOM state (REJECTED — container
  healthy, no OOM).
- [x] Q5/restart trigger (EXP-006: manual Tailscale deploy session, T6/T7
  zram validation of #290; 8 explicit sys-usb reboots).

## Phase 3 — Report — DONE
- [x] findings.md, commands.md, hypotheses.md updated (final statuses).
- [x] report.md with wall-time chronology (clock-normalised), confirmed root
  causes, recovery options (for user validation — NOT applied), prevention.
