# Plan — clamav sshfs df-hang

## Goal
Diagnose, read-only over SSH to the live Saphir/Safecor appliance (Dom0), why
`saphir-av-clamav`'s `df /media/usb` hangs while `saphir-av-eset` is fine. Deliver root
cause + fix direction (no implementation).

## Constraints
- READ-ONLY / Plan-Mode: no file changes, no service restart/stop, no remount, no
  state-changing MQTT publish. Wrap blocking commands in `timeout`.
- SSH flaky → `ssh-run.sh` retry wrapper (stdin heredoc). Keep outputs short.
- No DomU/sys-usb shell → pivot to Dom0 + xenstore + `messages.log` + MQTT + source review.
- Persist evidence via `write` tool only (shell redirects blocked in Plan-Mode).

## Steps and status
1. Establish SSH + map topology/vchan. — **DONE** (E1)
2. Reconstruct boot timeline + event scan from `messages.log`. — **DONE** (E2, E3, E9, E10)
3. Attempt DomU console observation. — **DONE, blocked** (E4, E12: no getty, 0 chars)
4. Confirm `df` is not an app code path. — **DONE** (E5)
5. MQTT retained/live snapshot. — **DONE** (E6, E11)
6. Source review: `_direct_mount_manager.py` (mount opts, watchdog, restart). — **DONE** (E7)
7. Source review: `_sys_usb_controller.py` (sftp-server model, liveness checks, supervisor). — **DONE** (E8)
8. Reconcile historical f12 `ps` capture vs current state. — **DONE** (historical free-test churn)
9. Synthesize hypotheses, findings, report. — **DONE**

## Result
Root cause PROBABLE (mechanism source-confirmed; hang not directly observed). See `report.md`.
