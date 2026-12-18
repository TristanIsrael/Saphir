# Objective — clamav sshfs df-hang

## Investigation ID
`clamav-sshfs-df-hang`

## Problem statement
On the live Saphir/Safecor sheep-dip appliance (Dom0), the tester reports that
`df /media/usb` on the `saphir-av-clamav` DomU hangs, while the same operation on
`saphir-av-eset` is fine. Determine the root cause (or ranked hypotheses) and
recommend a fix direction — **without implementing it**.

## Scope
- READ-ONLY / Plan-Mode: no file modification, no service restart/stop, no remount,
  no state-changing MQTT publish.
- All potentially-blocking remote commands wrapped in `timeout`.
- Evidence persisted via the `write` tool (shell redirects blocked in Plan-Mode).
- Large artifacts stored in this workspace (`logs/`), not in the reply.

## Environment
- Appliance: Saphir on Safecor (Xen), Alpine Dom0.
- Domains: Dom0(0), sys-usb(1), saphir-gui(2), saphir-av-clamav(3), saphir-av-eset(4) — all running.
- SSH: `admin@saphir` (password auth, passwordless sudo), flaky link → runner `ssh-run.sh`
  (6 tries, 4s sleep, heredoc stdin, exit-status branching).
- MQTT: mosquitto on Dom0 :1883, allow_anonymous, no ACL — read-only subscribe allowed.
- `df /media/usb` is a **manual tester diagnostic** (no `df`/`statfs`/`disk_usage` in Saphir
  Python code). The app path is DirectMountManager sshfs mount + DISK_STATE remount.

## Constraints / known access limits
- clamav/eset DomUs are PVH without getty → `xl console` non-interactive → no in-DomU shell.
- sys-usb console shows a login prompt; credentials unconfirmed → no sys-usb shell.
- `sftp` vchan is a **direct ring DomU↔sys-usb** (not proxied by Dom0) → invisible to Dom0.
- `xl dmesg <domid>` returns hypervisor log only; guest kernel logs not exposed.

## Deliverables
1. Confirm/deny the df hang; characterize sshfs/vchan SFTP channel state.
2. Health of sys-usb sftp-server / DiskMonitor; USB disk presence.
3. Root cause vs known issues (#280 reconnect, USB-unplug vchan-close hang,
   socat buffer, missed DISK_STATE) — related or separate defect.
4. Reproducibility assessment.
5. Recommended fix direction (not implemented).

## Status
IN PROGRESS — boot timeline established and healthy/symmetric; pivoting to mechanism
analysis (DirectMountManager source) + live MQTT state check.