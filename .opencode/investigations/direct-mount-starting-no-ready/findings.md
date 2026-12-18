# Findings — direct-mount-starting-no-ready

Concise observations and interpretations. [OBS] = observed fact; [INT] = evidence-based
interpretation; [ASM] = unverified assumption.

## Q1 — Current state
- [OBS] All four DomUs running (xl list, EXP-002): sys-usb id1, saphir-gui id2, saphir-av-clamav id3,
  saphir-av-eset id4; xenstore domids correct. No domain crashed/paused.
- [OBS] Retained MQTT `system/components/safecor_direct_mount/state` = `"starting"` at 22:02:57,
  4h20m after boot (EXP-003).
- [OBS] MQTT bus alive and healthy (energy/state messages flowing at capture time, EXP-003).
- [OBS] sys-usb CPU time only 187 s over 4h21 uptime (EXP-002).
- [INT] The direct_mount component is the only silent publisher; the domain itself is up but its
  controller is not doing work.

## Q2 — Boot-path liveness outcome
- [OBS] Boot path `__start_direct_mount_channels` started clamav channel 17:41:57.056 and eset
  channel 17:42:01.732; clamav was declared "dead, restarting" 17:41:57.099 and "restarted
  successfully" 17:42:01.763 (EXP-001 L12/L15/L29/L30).
- [OBS] The LAST sys-usb controller log line is "Channel for saphir-av-clamav restarted successfully"
  at 17:42:01.763. Nothing after it from the controller.
- [OBS] No boot-thread liveness-outcome line and no READY line ever (EXP-001, EXP-004).
- [INT] The boot thread never reached (or never logged) its READY/failure verdict. With
  CHANNEL_SUPERVISOR_INTERVAL=5 s and the channels started by 17:42:01, a live controller would have
  logged a liveness outcome / READY within seconds. Nothing for 4h20m => the controller stopped
  emitting ~17:42:02–06.

## Q3 — Real channel state vs sftp_channel_alive()
> **SUPERSEDED at the end by the LIVE follow-up section below (EXP-008): channels confirmed ALIVE.**
- [ASM/PRIOR] Previous-session sys-usb probe observed socat/vchan channel processes (clamav 3614/3620,
  eset 3828/3830) and `.sock` present => `sftp_channel_alive()` would return True. Not re-verifiable
  now (DomU console login blocked).
- [OBS] No "dead channel" / reconcile-restart logging after 17:42:01 (EXP-001/004).
- [INT] Channels were most likely alive at the moment the controller went silent; the permanent stall
  is not explained by dead channels. Hypothesis (b) rejected as the stall explanation.

## Q4 — DomU clamav/eset DMM status
> **SUPERSEDED at the end by the LIVE follow-up section below (EXP-009/010): both DMMs confirmed ALIVE.**
- [OBS] DomU DMMs started and logged "direct_mount enabled (mode=ro)": clamav 17:42:03.420,
  eset 17:42:13.715 (EXP-001 L39/L52).
- [OBS] Zero traffic on any `system/direct-mount/*` topic; no retained `system/direct-mount/state`;
  no mount/remount DMM events (the 3 keyword hits are boot noise) (EXP-004).
- [OBS] `safecor_direct_mount/state` published exactly twice, both "starting" (EXP-004).
- [INT] The DMM mounts only when triggered by the controller's READY. The controller died first => no
  trigger => DMM idle, never mounted. The DMM is a downstream victim, not the cause.
- [INT] An earlier openrc "crashed" status for the DMM is a pidfile artifact (blocking run() process
  that started fine), NOT a real death. Current DMM liveness not directly observable (console
  blocked); boot-time liveness is proven and no crash/exit signal exists.

## Q5 — Supervisor liveness / __channels_domids
- [OBS] Supervisor READY/liveness lines appear ZERO times (EXP-004). No supervisor activity after
  17:42:01.
- [OBS] Code: supervisor `__channel_supervisor` (L1461-1529) ticks every 5 s with per-tick
  try/except; `__reconcile_channels` (L1555-1673) tracks `__channels_domids`. The supervisor runs
  inside the controller process.
- [OBS] Controller launched ONCE via openrc (`rc-update add` + `rc-service start` in
  `safecor-sys-usb.post-install`); NO respawn mechanism. `safecor-sys-usb-controller.initd` uses
  `start-stop-daemon --background --make-pidfile --user svc-sys-usb-controller` and discards stderr.
  `_restart_monitor.py` only handles `restart_domain` requests, never restarts the controller.
- [INT] The supervisor is not "alive but idle" — it died with the controller process. There is no
  mechanism to bring it back, so `__channels_domids` state is frozen and no reconciliation ever runs
  again. This is why the stall is permanent.

## Q6 — Verdict on hypotheses (a)-(f)
- (a) Boot race: PARTIALLY CONFIRMED (real, documented restart of clamav channel at boot) but causal
  link to the outage NOT proven.
- (b) Channels dead => READY withheld: REJECTED (no dead-channel logging; prior probe suggests alive).
- (c) READY published but lost: REJECTED (no READY ever published; state published twice, both
  "starting").
- (d) Supervisor detected READY but failed to publish: REJECTED (supervisor never logged READY).
- (e) DomU DMM crashed: REJECTED as stated (DMM idle, not crashed; downstream victim).
- (f) MQTT bridge/bus failure: REJECTED (bridges connected, bus healthy).
- Overarching: CONFIRMED that the controller stopped emitting after 17:42:01 and that this is why no
  READY appears. Exact cause of inaction NOT IDENTIFIED (forensic gaps).

## Cross-cutting observations
- [OBS] Clock skew: DomU embedded `datetime` and Dom0 syslog-ng lag Dom0 real time ~1 h. messages.log
  outer timestamps = Dom0 real time (verified via uptime math, EXP-003). Any timeline must use
  messages.log outer timestamps.
- [OBS] Orthogonal issue (not part of this stall): at 17:43:14 ESET logged "engine not ready:
  container STOPPED after 121 checks; giving up". Separate from direct_mount.
- [OBS] Forensic gaps blocking exact cause-of-death identification: no DomU console capture, rotated
  kernel buffer, DomU syslog not forwarded to Dom0, initd discards stderr, `ulimit -c 0` / empty
  /var/crash (no core dumps).

## LIVE follow-up (console DomU, EXP-005..010) — 2026-12-16 ~21:12-21:25 Dom0
Console access established with `console_probe2.py` (pty driver: wake -> `login:` -> `root` -> NO
password prompt -> shell; sentinel-synced commands; script piped via stdin, nothing left on appliance).
Supersedes `console_probe.py` / `probe-sysusb.sh` (method error: fixed timers, no login flow).

### Console access (Q: sys-usb/clamav/eset)
- [OBS] domid 1 (sys-usb), 3 (clamav), 4 (eset): all reachable as **root without password** (no
  password prompt; direct shell). Validated with `uptime` (sys-usb: 4:30 up, load 0.01) (EXP-005).
- [OBS] Old probes DID reach the login prompt: eset /var/log/messages records "root login on 'hvc0'"
  at 21:10:27 / 21:13:27 Dom0 (EXP-010). The earlier "login blocked" conclusion was a METHOD ERROR.
- [OBS] Stale `xenconsole 4` (PID 17319) lingered on Dom0 from a prior attempt; new probe still
  connected fine (xenconsoled PID 4117 healthy).

### sys-usb controller: DEAD, not hung (closes Q2/Q5 at LIVE level)
- [OBS] pidfile `/var/run/safecor-sys-usb-controller.pid` = 2631; `/proc/2631` ABSENT; not in `ps`
  (EXP-006).
- [OBS] `rc-service safecor-sys-usb-controller status` -> `crashed` (EXP-006/008).
- [OBS] DomU syslog: MQTT client `sys-usb` disconnected at 16:42:03 DomU (= 17:42:03 Dom0),
  "connection closed by client" (EXP-007).
- [OBS] NO external SIGTERM on 2631 in syslog; NO OOM/segfault in dmesg; no core dumps (EXP-007).
- [OBS] Input Daemon is a THREAD of PID 2631 (same PID in syslog) => died with the controller
  (EXP-006/007).
- [OBS] Controller channel-lifecycle log `/var/log/safecor/direct-mount.log` (423 B, complete) ends at
  "Channel for saphir-av-clamav restarted successfully" 16:42:01 DomU; the eset success line was NEVER
  written (EXP-007). There is NO controller log file at all (initd discards stdout/stderr).
- [OBS] PID 3343/3347 (killed by SIGTERM at 16:42:00) = first-tentative clamav channel procs
  (vchan log: "socat[3343] W exiting on signal 15"); current clamav procs = 3614/3620 (EXP-007).
- [INT] Controller died SILENTLY between 17:42:01.763 and 17:42:03, DURING the eset channel start
  (spawn happened, success line never written). Most probable: unhandled exception in the
  `start_sftp_channel("saphir-av-eset", ...)` flow, traceback lost to /dev/null. PROBABLE, not
  confirmed. Verdict DEAD vs HUNG: **DEAD** (pidfile-vs-/proc + openrc crashed + MQTT disconnect).

### sys-usb channels: ALIVE but orphaned (closes Q3 at LIVE level)
- [OBS] Channel procs ALIVE via /proc: clamav socat 3614 + vchan 3620; eset socat 3828 + vchan 3830;
  pidfiles match; sockets `vchan-saphir-av-{clamav,eset}.sock` present; xenstore vchan nodes
  established (ring-ref + event-channel) (EXP-006/008).
- [INT] Manual evaluation of `sftp_channel_alive()` (L384-410) on live state = **True for BOTH
  channels**. Infrastructure alive, orphaned: the only supervisor died with the controller. No
  reconcile, no respawn => permanent stall. Hypothesis (b) REJECTED with live proof.

### DomU DMMs clamav/eset: ALIVE (closes Q4 at LIVE level)
- [OBS] clamav (domid 3): `/etc/init.d/direct-mount status` = `started`; pidfile 2696 = real process
  (`start-direct-mount.py`) in /proc; MQTT connect 16:42:03 DomU = 17:42:03.420 Dom0 (exact boot
  "enabled"); no OOM/segfault (EXP-009).
- [OBS] eset (domid 4): status `started`; pidfile 2725 = real process; MQTT connect 16:42:13 DomU =
  17:42:13.715 Dom0; no OOM/segfault (EXP-010).
- [OBS] `/media/usb` present and EMPTY on both; no usb/media/fuse mount.
- [INT] Empty /media/usb is NORMAL: no USB disk inserted; mounting happens only on disk events.
  DMM alive + enabled + idle = consistent downstream-victim picture. Earlier openrc "crashed" for DMM
  remains a pidfile artifact; here status is honestly `started` with a live process.

### sys-usb own DMM
- [OBS] sys-usb DMM (pidfile 3081) DEAD: MQTT connect 16:41:59 then disconnect +1 s (EXP-006/007).
- [INT] Normal: DMM's `__log` mirrors to stderr and the "not enabled for this domain, exiting" path
  exits immediately; sys-usb does not mount USB. (Note: grep for "not enabled"/"exiting" in DomU
  /var/log/messages found nothing — the DMM's own exit message goes to Logger()/stderr, and its
  MQTT disconnect is the only syslog trace.)

---

# T5 — memory-demand delta + min_free_kbytes + freeable cleanup (issue #290)

Full detail: `t5-memory-delta-and-minfree.md`. Evidence: `logs/EXP-011..014`.

## Q1 — memory demand vs #288/#289 era
- [OBS] #288/#289 merges + the only commit after (`69c562c8` instrumentation) add NO memory. Code
  delta is nil. (EXP git traces)
- [OBS] Environmental additions present now: mosquitto+2×socat (#258, Nov 19), restart-monitor (#278,
  Dec 3), Alpine 3.21→3.24 / Python 3.14.11 (`feb1fea7` Nov 12 + repo rebuild Dec 16 23:02).
- [INT] Demand increase is environmental, not a post-merge code change. Probable contributors: the
  added resident services + larger Python/base image. NOT confirmed (no working-era baseline).

## Q2 — min_free_kbytes
- [OBS] DomU `min_free_kbytes=102400` (100MB ≈ 25% of the 402MB guest, ≈42× Dom0 default 2425).
  Sole source: `safecor-sys-usb.post-install:70` (`sysctl -w`), applied each boot. No cmdline/persist
  config. Origin #174 (Mar 11) — pre-dates #288/#289. (EXP-012/013 + grep)
- [OBS] MemFree=105MB but MemAvailable=0kB; watermark_scale=10, boost=15000. (EXP-012)
- [INT] The 100MB floor reserves nearly all free RAM → MemAvailable≈0 → earlier global OOM. Aggravator,
  NOT the trigger. Lowering (e.g. →16-32MB) is the highest-leverage remediation (needs authorization).

## OOM mechanism (ties to T4)
- [OBS] Global OOM (not cgroup) at t=13.609s kills python3 UID 1001 (svc-sys-usb-controller), anon-rss
  20.5MB + shmem 8.9MB. Concurrent: 4 python3 (~77MB anon), mosquitto, socat×2, vchan-proxy×3, udevd×11,
  mdev×6. Deterministic 3/3 boots. (EXP-014)
- [OBS] Root is pure tmpfs (391MB, no overlay); top-level usage ≈121.6MB == Shmem; SwapTotal=0;
  all_unreclaimable. OS image is unreclaimable RAM. (EXP-013)

## Freeable memory (file cleanup) — identify only, NOTHING DELETED
- [OBS] Safe-to-remove (never used at runtime): /usr/lib/debug 13.4MB, /usr/lib/xen/tests 1.5MB,
  ensurepip bundled pip 1.9MB → ~16.8MB. Fragile: .pyc aggregate 15.1MB (70 __pycache__; regenerates on
  import). No .apk leftovers; caches clean. (EXP-013)
- [INT] Cleanup ceiling ~32MB, realistic safe ~17MB. BUT MemAvailable stays pinned by the 100MB
  watermark → cleanup alone cannot relieve the OOM; must combine with lowering min_free_kbytes.
