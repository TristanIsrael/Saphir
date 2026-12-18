# Plan — direct-mount-starting-no-ready

## Steps and status
1. [DONE] Establish live baseline: `xl list`, xenstore domids, retained MQTT state, Dom0 date/uptime.
   -> All 4 DomUs running; retained state "starting"; bus alive; boot at ~17:41:57 real (EXP-002/003).
2. [DONE] Reconstruct boot timeline from authoritative bus log `/var/log/safecor/messages.log`
   (svc-mqtt-logger). -> EXP-001: direct_mount registered "starting"; clamav/eset SFTP channels
   started; clamav channel "dead, restarting" then "restarted successfully" = LAST controller line
   (17:42:01.763); DomU DMMs logged "direct_mount enabled"; NO READY / NO liveness outcome ever.
3. [DONE] Verify timing reference: Dom0 uptime math vs messages.log timestamps. -> messages.log outer
   timestamps = Dom0 REAL time; controller silent 4h20m (EXP-003).
4. [DONE] Check DomU DMM state from the bus: `system/direct-mount/*` traffic, mount/remount events,
   supervisor READY lines, `safecor_direct_mount/state` publish count. -> EXP-004: zero DMM traffic,
   zero READY lines, state published exactly twice (both "starting").
5. [DONE] Re-read relevant code paths to ground the analysis: `_sys_usb_controller.py` (boot path
   `__start_direct_mount_channels` L1316-1422, supervisor `__channel_supervisor` L1461-1529,
   `__reconcile_channels` L1555-1673, `__check_direct_mount_ready` L1675-1704, `sftp_channel_alive`
   L384-410), `_direct_mount_manager.py`, `_restart_monitor.py`, `safecor-sys-usb-controller.py`,
   `safecor-sys-usb-controller.initd`, `safecor-sys-usb.post-install`, `direct-mount.initd`,
   `start-direct-mount.py`, `setup-vchan.sh`.
6. [DONE] Establish controller launch/supervision model. -> Controller started ONCE via openrc
   (`rc-update add` + `rc-service start` in post-install), NO respawn mechanism; initd discards
   stderr; restart-monitor only handles `restart_domain` requests, never restarts the controller.
7. [DONE] Map MQTT topology (per-DomU mosquitto + bridges to Dom0) to explain why Dom0 sees only
   bridge clients and per-domain app clients log only to the DomU's own syslog.
8. [DONE — LIVE follow-up] DomU console inspection (pidfile, rc-service status, channel PIDs, DMM
   state). -> Console access established with `console_probe2.py` (pty; login flow `root` without
   password; sentinel-synced commands; piped via stdin, nothing left on appliance). Old "login
   blocked" was a METHOD ERROR. Q2/Q3/Q4/Q5 now closed at LIVE level (EXP-005..010).
9. [DONE] Save evidence to logs/ (EXP-001..010) and write findings/hypotheses/commands/report.

## Current status
Investigation COMPLETE (boot level + LIVE level). Root cause: the sys-usb direct_mount controller
process (PID 2631) is **DEAD — not hung** (pidfile vs /proc absent, `rc-service` = `crashed`, MQTT
disconnect 17:42:03), died silently between 17:42:01.763 and 17:42:03 **during the eset channel
start** (lifecycle log has no eset success line). Both READY paths (boot thread + supervisor) died
with it; retained "starting" is a stale message from a dead publisher; SFTP channels survive
ORPHANED (`sftp_channel_alive()` = True, no supervisor); no respawn => permanent stall. Exact cause
of death NOT IDENTIFIED (stderr discarded, no core dumps, no OOM/segfault/SIGTERM); unhandled
exception in the eset channel-start flow = PROBABLE, not confirmed. DomU DMMs clamav/eset confirmed
ALIVE and idle (never triggered; /media/usb empty = normal, no disk inserted).
