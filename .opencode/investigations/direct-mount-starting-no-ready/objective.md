# Objective — direct_mount stuck in STARTING, no READY on MQTT

## Problem statement
On the Saphir/Safecor appliance, the `safecor_direct_mount` component (domain `sys-usb`, "Direct USB
mount") remains stuck in state `"starting"` on the MQTT bus. It never publishes `"ready"`, and no
USB disk is ever mounted read-only into the antivirus DomUs (`saphir-av-clamav`, `saphir-av-eset`).
The task is to determine, read-only and evidence-based, why no READY is ever published.

## Scope
- Read-only diagnosis of the running appliance (`admin@saphir`, Dom0). No restarts, no config or
  service changes, no destructive commands.
- Answer 6 numbered questions (see below) in order, in a French report, with the best-supported root
  cause and an explicit root-cause status (confirmed / probable-not-confirmed / not-identified).
- Deliver investigation artifacts only, in this workspace. Do NOT modify the Safecor repo or the
  appliance.

## The 6 questions
1. Current state of `safecor_direct_mount` (MQTT retained state, domain liveness).
2. Boot-path liveness outcome (did `__start_direct_mount_channels` reach its READY/failure verdict?).
3. Real channel state vs. what `sftp_channel_alive()` would return.
4. DomU clamav/eset Direct-Mount-Manager status — is a "crashed" status a real death or a pidfile
   artifact?
5. Supervisor liveness and `__channels_domids` state.
6. Verdict distinguishing hypotheses (a)–(f) (see hypotheses.md).

## Environment
- Appliance: Saphir on Safecor, multi-VM (Xen). Dom0 + DomUs: `sys-usb` (id 1), `saphir-gui` (id 2),
  `saphir-av-clamav` (id 3), `saphir-av-eset` (id 4). Alpine Linux, Python 3.9+, MQTT bus.
- Access: Dom0 via `sshpass` SSH (user `admin`). DomU console via `probe.py` / `console_probe.py`
  (login BLOCKED — no credentials).
- Authoritative bus log: Dom0 `/var/log/safecor/messages.log` (svc-mqtt-logger `mosquitto_sub -t # -v`);
  outer timestamps = Dom0 REAL time.
- Clock skew: DomU embedded `datetime` fields and Dom0 syslog-ng lag Dom0 real time by ~1 h.
  messages.log outer timestamps are the reliable real-time reference (verified via uptime math).

## Constraints
- Strictly read-only on the appliance.
- Keep large logs out of context; cite only relevant excerpts.
- Report in French, questions answered in order, root-cause status explicit.
- DomU runtime state (process tables, pidfiles, rc-service status) is only observable via console.
  Initial probes failed (method error: no login flow); console access was later ESTABLISHED with
  `console_probe2.py` (root, no password) => Q2/Q3/Q4/Q5 closed at LIVE level (EXP-005..010).
