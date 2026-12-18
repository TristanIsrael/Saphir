# Objective — Analysis stall + dead AV mounts on bench appliance

Investigation ID: `analysis-stall-mount-failure-20261217`
Date: 2026-12-17 · Mode: **READ-ONLY DIAGNOSIS** (no repair, no restart, no remount, no config change)

## Problem statement

On the bench Saphir appliance (hostname `saphir`, Dom0 of a Xen/Safecor
multi-VM platform), a USB disk analysis was in progress (~500 files scanned
successfully), then an error occurred on the file `RoboCop 3D (USA).png`, and
the analysis then **froze completely**. Additionally, the `/media/usb` mount
points in **both** AV domains (`saphir-av-clamav`, `saphir-av-eset`) are
currently **dead**. The appliance is still powered on; diagnosis must happen
live, without any repair action.

## Questions (in order)

1. Current system state: state machine (GUI/saphir-gui), analysis controller
   (queue size, workers, in-flight scans, consensus), per-domain state (VM up/
   down, LXC container up/down), mounts at Dom0 AND inside AV domains/container
   (`mount | grep -i usb`, sshfs processes, `lxc-info`, DirectMountManager via
   MQTT).
2. Exact error on `RoboCop 3D (USA).png`: scan error, mount error, timeout,
   parsing? Sources: Dom0 `/var/log/safecor/messages.log`, GUI logs, AV
   controller logs, DomU dmesg.
3. Why the analysis stopped completely: queue deadlock, dead worker, MQTT
   loss, consensus block, cascade of dead mounts, or other.
4. Why mounts are dead in BOTH AV domains: sshfs killed/dead? stale bind
   (F12 motif)? DirectMountManager error state? df hang (clamav-sshfs-df-hang
   motif)? DomU rebooted?
5. Origin of the failure: confirmed facts vs ranked hypotheses, with recovery
   recommendations (to SUBMIT to user, not apply) and prevention.

## Environment

- Appliance: `saphir` (tailnet, `admin` user, sudo; SSH rc=255 intermittent —
  retry 3–5×; scp needs `-O`). See `.opencode/memory/tester/connection.md`.
- Xen domains: `sys-usb`(1), `saphir-gui`(2), `saphir-av-clamav`(3),
  `saphir-av-eset`(4) (IDs may differ; verify with `xl list`).
- DomU console access: copy `console-interact.py` to Dom0, run
  `sudo python3 console-interact.py <domain> @steps <wait>`; root + empty
  password (debug mode — verify it is currently on).
- Reference log: Dom0 `/var/log/safecor/messages.log` (MQTT journal; not
  rotated per prior investigation).
- Known pitfalls: syslog-ng clock skew DomU vs host (cross-check timestamps
  before any chronology); `df` on a hung sshfs mount can hang (always wrap in
  `timeout`).

## Constraints

- Read-only only. Documented recovery procedures, never applied.
- Never modify Mosquitto bridge config; never `sshfs -o reconnect`.
- All artifacts in this workspace only.
- Every fact = command + output (or artifact reference). Distinguish
  CONFIRMED / HYPOTHESIS / NOT INVESTIGATED.
- No repeated experiments without justification; raw logs stay in workspace.

## Prior knowledge consulted

- `.opencode/memory/tester/connection.md`, `test-procedures.md`,
  `system-under-test.md`, `environment.md`, helpers (`console-interact.py`).
- Investigations: `clamav-sshfs-df-hang` (report.md, Dec 15),
  `f12-sshfs-remount-lxc-bind` (report.md), `f12-restart-loop-oom` (report.md),
  `direct-mount-starting-no-ready`, `eset-lxc-usb-mount-readiness`.
- `docs/memory/unresolved.md` §F12 (open items incl. P6 duplicate remount
  callbacks + stuck insurance flag).
- Recent appliance activity: T6/T7 zram validation of sys-usb #290 fix
  (Dec 17, `.opencode/memory/tester/results/t6-zram|t7-zram/`).
