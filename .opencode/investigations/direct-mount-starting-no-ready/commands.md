# Commands — direct-mount-starting-no-ready

All commands read-only against the running appliance. Dom0 access pattern:
`SSHPASS=admin sshpass -e ssh -o ConnectTimeout=15 -o StrictHostKeyChecking=no
-o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o PubkeyAuthentication=no admin@saphir '<cmd>'`
(`sudo` prefix for xl/xenstore/mosquitto_sub). Working dir: Dom0 `/`.

## EXP-001 — Boot timeline from authoritative bus log
- Cmd: `sudo grep -nE 'direct_mount|direct-mount|sys-usb|Channel for|restarted|READY|DMM|Direct_mount|starting' /var/log/safecor/messages.log | head -55`
- Exit: 0. Output: `logs/EXP-001-messages-log-boot-window.log`.
- Interpretation: direct_mount registered "starting"; clamav/eset SFTP channels started; clamav
  "dead, restarting" then "restarted successfully" = LAST controller line (17:42:01.763); DomU DMMs
  logged "direct_mount enabled"; NO READY / NO liveness outcome anywhere.

## EXP-002 — Live domain state + xenstore domids
- Cmd: `sudo xl list` ; `sudo xenstore-read <domid> domid` per domain.
- Exit: 0. Output: `logs/EXP-002-domains-domids.log`.
- Interpretation: all 4 DomUs running, domids correct; sys-usb CPU only 187 s over 4h21.

## EXP-003 — Live final state + timing reference
- Cmd: `date; uptime` ; `sudo mosquitto_sub -t 'system/components/safecor_direct_mount/state' -C 1 -W 5` ;
  `sudo tail -3 /var/log/safecor/messages.log`.
- Exit: 0. Output: `logs/EXP-003-live-final-state.log`.
- Interpretation: retained state "starting" 4h20m after boot; bus alive (energy messages); uptime
  math confirms messages.log outer timestamps = Dom0 real time; controller silent since ~17:42:01.

## EXP-004 — DomU DMM state from the bus
- Cmd: `sudo mosquitto_sub -t 'system/direct-mount/state' -C 1 -W 5` ;
  `sudo grep -oE 'system/direct-mount/[a-z/]+' ... | sort | uniq -c` ;
  `sudo grep -icE 'remount|mounted|mount point|mounting' ...` ;
  `sudo grep -cE 'All SFTP channels|component READY|channels are alive' ...` ;
  `sudo grep -cE 'safecor_direct_mount/state' ...` ; last state line.
- Exit: 0. Output: `logs/EXP-004-dmm-state-check.log`.
- Interpretation: zero DMM traffic, no retained DMM state, 0 supervisor READY lines, direct_mount
  state published exactly twice (both "starting"). DMM never triggered/mounted; controller is the
  silent publisher.

## EXP-005 — Console access establishment & validation (domid 1)
- Method: `console_probe2.py` (pty driver) piped to Dom0 via SSH stdin:
  `cat console_probe2.py | sshpass -e ssh admin@saphir 'sudo python3 - 1 --cmd-timeout 12 --total-timeout 200 "uptime" ...'`
  (nothing written to the appliance; read-only).
- Flow: wake (CR) -> wait `login:` -> send `root` -> NO password prompt -> shell `sys-usb:~#`;
  commands sentinel-synced (`__CP2S...__$?__CP2S...`).
- Exit: 0. Output: `logs/EXP-005-console-access-validation.log`.
- Interpretation: root console access works WITHOUT password on DomUs. sys-usb uptime 4:30, load 0.01.
  Earlier "login blocked" = METHOD ERROR (probe.py: fixed timers, no login flow).

## EXP-006 — sys-usb controller process state, pidfile vs /proc, channels
- Cmd (single console session): `ps aux | grep -iE "safecor|socat|vchan|mosquitto"`;
  `ls -la /var/run/ /var/run/safecor/direct-mount/`; `cat` controller pidfile + `[ -d /proc/$P ]`;
  `rc-service safecor-sys-usb-controller status`; `dmesg | grep -iE "oom|killed process|segfault"`;
  `free -m`; `ls -la /var/log/safecor/`.
- Exit: 0. Output: `logs/EXP-006-sysusb-controller-process-state.log`.
- Interpretation: controller pidfile=2631, /proc/2631 ABSENT => DEAD; openrc status `crashed`;
  4 channel procs ALIVE (3614/3620 clamav, 3828/3830 eset); sys-usb own DMM (3081) dead (+1 s
  normal exit); no OOM/segfault; NO controller log file (only direct-mount.log + udev.log).

## EXP-007 — sys-usb death-window forensics
- Cmd: `cat /var/log/safecor/direct-mount.log`; `grep "^Dec 16 16:4[12]" /var/log/messages`
  (non-auth windows); `grep "3343|3347|3352|3360" /var/log/messages`; `cat` vchan clamav/eset logs;
  `ls /usr/lib/safecor/tmp/`; `dmesg` OOM grep.
- Exit: 0. Output: `logs/EXP-007-sysusb-death-window.log`.
- Interpretation: channel-lifecycle log (423 B, complete) ends 16:42:01 DomU with clamav success —
  eset success line NEVER written => death during eset channel start, before 16:42:03 (MQTT
  disconnect). PID 3343/3347 = first-tentative clamav procs killed by restart logic (vchan log:
  "socat[3343] W exiting on signal 15"). No SIGTERM on 2631, no OOM/segfault. stderr discarded =>
  traceback lost; unhandled exception in eset channel-start flow = PROBABLE (not confirmed).

## EXP-008 — Manual evaluation of sftp_channel_alive() + final controller proof
- Cmd: `rc-service safecor-sys-usb-controller status`; for each pidfile in
  `/var/run/safecor/direct-mount/*.pid`: value + `[ -d /proc/$v ]`; `ls -la *.sock`;
  controller pidfile vs /proc. (xenstore nodes checked from Dom0 in prior session.)
- Exit: 0. Output: `logs/EXP-008-sysusb-channel-alive-eval.log`.
- Interpretation: pidfiles 3614/3620/3828/3830 ALL ALIVE; sockets present =>
  `sftp_channel_alive()` = True for both channels (orphans, no supervisor). Controller DEAD
  (definitive). Q3 closed at LIVE level; hypothesis (b) rejected with live proof.

## EXP-009 — clamav (domid 3) DMM live state
- Cmd (console): `uptime`; `/etc/init.d/direct-mount status`; pidfile vs /proc; `ps aux | grep
  direct.mount|sshfs`; `dmesg` OOM grep; `ls /media/usb`; `mount`; DMM-related /var/log/messages grep.
- Exit: 0. Output: `logs/EXP-009-clamav-dmm-live.log`.
- Interpretation: DMM ALIVE (pidfile 2696 = real process), status `started`, MQTT connect at boot
  "enabled" time (17:42:03.420 Dom0); no OOM/segfault; /media/usb EMPTY = normal (no disk inserted).
  Q3/Q4 clamav side closed at LIVE level.

## EXP-010 — eset (domid 4) DMM live state
- Cmd (console): same battery as EXP-009 (+ vchan in ps grep, + direct-mount/eset messages grep).
- Exit: 0. Output: `logs/EXP-010-eset-dmm-live.log`.
- Interpretation: DMM ALIVE (pidfile 2725 = real process), status `started`, MQTT connect at boot
  "enabled" time (17:42:13.715 Dom0); no OOM/segfault; /media/usb EMPTY = normal. Bonus: eset syslog
  shows "root login on 'hvc0'" at 21:10/21:13 => old probes reached the login prompt (method error
  confirmed). Stale `xenconsole 4` (PID 17319) did not block the new probe.

## Code-path reads (local repo, read-only)
- `python/lib/src/safecor/_sys_usb_controller.py`: boot path `__start_direct_mount_channels`
  (L1316-1422), supervisor `__channel_supervisor` (L1461-1529), `__reconcile_channels` (L1555-1673),
  `__check_direct_mount_ready` (L1675-1704), `sftp_channel_alive` (L384-410); constants
  MY_CONFIG_QUERY_TIMEOUT=10, CHANNEL_SUPERVISOR_INTERVAL=5.
- `python/lib/src/safecor/_direct_mount_manager.py`: DMM mounts only on READY; publishes on
  Topics.DIRECT_MOUNT_STATE; blocking run().
- `python/lib/src/safecor/_restart_monitor.py`: handles only `restart_domain` requests; never
  restarts the controller.
- `setup/packages/safecor/safecor-sys-usb/safecor-sys-usb-controller.py`: entry;
  create_mqtt_client_domu("sys-usb"); blocks on lock until SIGTERM.
- `setup/packages/safecor/safecor-sys-usb/safecor-sys-usb-controller.initd`: start-stop-daemon
  --background --make-pidfile --user svc-sys-usb-controller; stderr discarded.
- `setup/packages/safecor/safecor-sys-usb/safecor-sys-usb.post-install`: rc-update add +
  rc-service start ONCE; no respawn.
- `setup/packages/safecor/safecor-domu-base/init/direct-mount.initd`: DMM pidfile -> openrc
  "crashed" artifact; stderr to /dev/null.
- `setup/packages/safecor/safecor-domu-base/scripts/start-direct-mount.py`: runs
  DirectMountManager().run() directly (blocking; pidfile tracks real PID).
- `setup/packages/safecor/safecor-domu-base/scripts/setup-vchan.sh`: per-DomU mosquitto + bridge
  `safecor-<name>-bridge` over socat TCP + vchan-socket-proxy client to Dom0.

## Code-path reads (additional, LIVE follow-up)
- `setup/packages/safecor/safecor-sys-usb/safecor-sys-usb-controller.initd` L40-58: `/var/log/safecor/`
  is created for the CHANNEL-LIFECYCLE log (`direct-mount.log`), not a controller log; controller
  stdout/stderr discarded by `start-stop-daemon --background` (no `--errfile`).
- `python/lib/src/safecor/_direct_mount_manager.py` L141-151: `__log` mirrors to stderr (openrc
  redirects to /dev/null by default); L303-319: `__on_my_config_response` -> `__disabled` on mode False.
- `python/lib/src/safecor/_sys_usb_controller.py` L490-704: channel lock helpers, `_do_stop_sftp_channel`,
  `start_sftp_channel` (stop -> re-check alive -> write wrapper -> start-stop-daemon socat/vchan ->
  append success line). The success line is appended AFTER both processes are started => death between
  spawn and success line leaves no trace.

## Blocked / not executed
- ~~DomU console login blocked~~ — RESOLVED: `console_probe2.py` (login flow + sentinel sync) works on
  domids 1/3/4; root without password. Old `probe.py`/`console_probe.py` failed for METHOD reasons
  (fixed timers, no login flow). `probe-sysusb.sh`: SUPERSEDED (caused xenconsole lock) — do not reuse.
- Exact cause of the controller's death remains NOT IDENTIFIABLE on this appliance (stderr discarded,
  no core dumps, DomU syslog not centralized). Reproducing with stderr captured would require a
  controlled restart — NOT performed (read-only mandate).

---

# T5 — memory-demand delta + min_free_kbytes + freeable-file cleanup (issue #290)

Local (read-only git/source traces, Safecor repo @ branch fix-290):
- `git log d4903de5..HEAD` → only `69c562c8` (instrumentation) since #288/#289 merges. Exit 0.
- `git show --stat feb1fea7` → Alpine base 3.21→3.24 bump (Nov 12 19:30). Exit 0.
- `git show --stat 725b1ebc` (#258 mosquitto+socat), `e10d6a61` (#278 restart-monitor),
  `d536e1c6` (#174 min_free_kbytes origin), `791bc91b` (hardening re-enable). Exit 0.
- `grep -rn min_free_kbytes setup/` → sole hit `safecor-sys-usb.post-install:70`. Exit 0.

## EXP-011 — Dom0 baseline (meminfo, domains, min_free)
- Cmd (Dom0 SSH): `cat /proc/meminfo`, `xl list`, sysctl min_free, packages.squashfs/APKINDEX dates.
- Exit: 0. Output: `logs/EXP-011-dom0-baseline.log`.
- Interpretation: Dom0 min_free=2425 (default); sys-usb domid 6, Mem=511MB; repo rebuilt Dec 16 23:02.

## EXP-012 — sys-usb DomU (domid 6) live meminfo + per-proc RSS + vm watermark sysctls
- Cmd (console_probe2.py): `grep -E "MemTotal|...|Committed_AS" /proc/meminfo`; awk VmRSS over
  /proc/[0-9]*/status | sort -rn | head; `cat /proc/sys/vm/{min_free_kbytes,watermark_scale_factor,
  watermark_boost_factor,vfs_cache_pressure,compaction_proactiveness}`.
- Exit: 0. Output: `logs/EXP-012-domu-meminfo-rss-watermark.log`.
- Interpretation: MemFree=105MB but MemAvailable=0 (100MB min_free watermark); min_free=102400,
  scale=10, boost=15000, vfs_cache=200, compaction=100. Shmem=121604kB, SwapTotal=0.

## EXP-013 — sys-usb DomU tmpfs structure + freeable-file quantification (read-only)
- Cmd (console_probe2.py): `cat /proc/mounts`; `du -xsk /* | sort -rn | head`; `du -sk /usr/lib/debug
  /usr/lib/python3.14/ensurepip /usr/lib/xen/tests`; `find /usr -xdev -name '*.pyc' -exec du -ck {} +
  | tail -1`; `find ... -name __pycache__ | wc -l`; `find /var /etc /tmp /root /home -name '*.apk'`.
- Exit: 0. Output: `logs/EXP-013-domu-tmpfs-cleanup-quantification.log`.
- Interpretation: root is pure tmpfs (391MB, no overlay); top-level sum ≈121.6MB == Shmem. Freeable:
  debug 13.4MB + xen/tests 1.5MB + ensurepip 1.9MB (safe ~16.8MB); .pyc 15.1MB (fragile). No .apk
  leftovers. NOTHING DELETED.

## EXP-014 — sys-usb DomU boot-time OOM event + process table (dmesg)
- Cmd (console_probe2.py): `dmesg | grep -nE "oom-killer|Out of memory|Killed process|invoked oom"`;
  `dmesg | sed -n "/pid.*uid.*tgid/,/Killed process/p" | head -45`.
- Exit: 0. Output: `logs/EXP-014-domu-oom-process-table.log`.
- Interpretation: global OOM at t=13.609s; victim python3 UID 1001 (svc-sys-usb-controller), anon-rss
  20536kB + shmem-rss 8856kB. Concurrent: 4 python3 (~77MB anon), mosquitto, socat×2, vchan-proxy×3,
  udevd×11, mdev×6. Deterministic 3/3 boots.
