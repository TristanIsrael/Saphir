# Hypotheses — direct-mount-starting-no-ready

Hypotheses considered for "why no READY is published for safecor_direct_mount". Status per
investigation methodology. (a)-(f) labels follow the Coordinator's framing.

## (a) Boot race: channel restart during the boot thread's settle window corrupts/aborts the READY path
Status: **PARTIALLY CONFIRMED (documented) — causal link to the outage NOT proven.**
- Evidence: at boot the clamav SFTP channel was declared "dead (domid 3), restarting" only 43 ms
  after its start (17:41:57.056 start -> 17:41:57.099 dead/restart, EXP-001 L12/L15), then
  "restarted successfully" at 17:42:01.763 (L30). This is a genuine boot-time race/restart.
- BUT: the restart COMPLETED successfully, and the controller then went silent. The race is real and
  documented, but there is no evidence it *caused* the controller's inaction. The controller stopped
  emitting for a different (unidentified) reason immediately after the restart finished.
- Verdict: documented as a contributing anomaly, not established as the root cause.

## (b) Channels are NOT actually alive; sftp_channel_alive() correctly reports dead, so READY is withheld
Status: **REJECTED (as the explanation for the permanent stall) — now with LIVE proof.**
- LIVE (EXP-008, console domid 1): all 4 channel processes ALIVE via /proc (clamav socat 3614 + vchan
  3620; eset socat 3828 + vchan 3830), pidfiles match, sockets present, xenstore vchan nodes
  established => manual evaluation of `sftp_channel_alive()` = **True for BOTH channels**.
- A live supervisor ticks every 5 s (CHANNEL_SUPERVISOR_INTERVAL=5). If channels were genuinely dead,
  the supervisor would log reconcile/restart activity. None appears after 17:42:01 — because the
  supervisor itself died with the controller (process DEAD, see below).
- The channels are alive but ORPHANED: no supervisor exists anymore to use them.
- The permanent stall is explained by the publisher being dead, not by channels being dead.

## (c) Boot thread published READY but the message was lost / not retained
Status: **REJECTED.**
- `safecor_direct_mount/state` was published exactly TWICE on the whole bus, both at boot, both
  "starting" (EXP-004). No "ready" publish ever occurred, so there was no READY message to lose.

## (d) Supervisor detected READY but failed to publish
Status: **REJECTED.**
- The supervisor's READY log line ("All SFTP channels are alive" / "component READY") appears ZERO
  times on the bus (EXP-004). The supervisor never reached a READY verdict — because the controller
  process that runs it stopped emitting at ~17:42:01.

## (e) DomU Direct-Mount-Manager crashed, so the mount side never runs
Status: **REJECTED as stated (no real crash) — now confirmed LIVE on both DomUs.**
- LIVE (EXP-009/010, console domids 3/4): clamav DMM pidfile 2696 = real process (`start-direct-mount.py`)
  in /proc, `/etc/init.d/direct-mount status` = `started`; eset DMM pidfile 2725 = real process,
  `started`. Both connected to MQTT at the exact boot "enabled" times (17:42:03.420 / 17:42:13.715
  Dom0). No OOM/segfault in dmesg on either.
- `/media/usb` present and EMPTY on both = NORMAL (no USB disk inserted; mounting occurs only on disk
  events). No usb/media/fuse mount.
- DomU DMMs started successfully and logged "direct_mount enabled (mode=ro)" (clamav 17:42:03,
  eset 17:42:13 — EXP-001 L39/L52). They never published on `system/direct-mount/state` and never
  triggered a mount (EXP-004: zero DMM traffic).
- The DMM mounts only when triggered by the controller's READY. The controller died first => no
  trigger => DMM idle. An earlier openrc "crashed" status is a pidfile artifact (blocking run()
  process), not a real death — here status is honestly `started` with a live process.
- Verdict: DMM is a downstream victim (never triggered), not the cause.

## (f) MQTT bridge / bus failure prevented READY from reaching subscribers
Status: **REJECTED.**
- All four MQTT bridges connected at boot and none disconnected since (Dom0 /var/log/messages boot
  window). The bus is alive and healthy at capture time (energy/state messages flowing, EXP-003).
- my_config was answered at boot (L10/L13). The bus is not the problem; the direct_mount publisher
  is simply silent.

## Overarching root-cause hypothesis (CONFIRMED at process level, LIVE)
**The sys-usb direct_mount controller process (PID 2631) is DEAD — not hung — and died silently
between 17:42:01.763 and 17:42:03 (Dom0 real time), DURING the eset channel start.**
- LIVE proof (EXP-006/007/008): pidfile `/var/run/safecor-sys-usb-controller.pid` = 2631 with
  `/proc/2631` ABSENT; `rc-service safecor-sys-usb-controller status` = `crashed`; MQTT client
  `sys-usb` disconnected 17:42:03; not in `ps`.
- Death window: channel-lifecycle log (`/var/log/safecor/direct-mount.log`, complete, 423 B) ends with
  the clamav restart success; the eset success line was NEVER written although eset procs (3828/3830)
  were spawned => death in the spawn->success window of `start_sftp_channel("saphir-av-eset", ...)`.
- No external SIGTERM on 2631, no OOM/segfault (dmesg), no core dumps; stderr/stdout discarded by the
  initd => any traceback lost to /dev/null.
- Both READY paths (boot-thread final liveness check + 5 s supervisor) run inside that process and died
  with it. The retained "starting" is a stale message from a dead publisher. There is no respawn
  mechanism (controller started once via openrc; restart-monitor only handles `restart_domain`), so the
  component stays "starting" indefinitely; the SFTP channels survive ORPHANED (`sftp_channel_alive()` =
  True, no supervisor).
- Status: **CONFIRMED** that the controller process is dead and that this is why no READY appears.
- Status: **PROBABLE (not confirmed)** that the exact cause is an unhandled exception in the eset
  channel-start flow — the only scenario consistent with a silent death in that window given no signal,
  no OOM, no segfault; but the traceback was discarded, so it cannot be proven on this appliance.
- Status: **NOT IDENTIFIED** for the definitive cause-of-death (requires reproducing with stderr
  captured — a controlled restart, outside the read-only mandate).

---

# T5 hypotheses (issue #290 — memory-demand delta + min_free_kbytes + cleanup)

- **(H1) #288/#289 merges increased memory demand** — Status: **REJECTED**. They are lib/docs-level;
  the only commit after them is observation-only instrumentation (`69c562c8`). No memory delta.
- **(H2) hardening.sh re-enable (791bc91b) increased memory** — Status: **REJECTED**. hardening.sh has
  no memory/sysctl content (module unloads, securetty, random root password only).
- **(H3) min_free_kbytes=102400 is the regression trigger** — Status: **REJECTED as trigger**
  (constant since #174, Mar 11, pre-dates #288/#289) but **CONFIRMED as a major aggravator**
  (MemFree=105MB yet MemAvailable=0; 100MB floor). EXP-012/013.
- **(H4) mosquitto+socat (#258) + restart-monitor (#278) raised the memory floor** — Status:
  **PROBABLE (not confirmed)**. Present now, add resident processes; no working-era measurement to
  confirm they tipped it over.
- **(H5) Alpine 3.21→3.24 / Python 3.14 raised per-image/per-proc memory** — Status: **PROBABLE /
  UNRESOLVED**. Base bumped Nov 12; repo serves python3 3.14.11-r0; /usr ~110MB. No before/after RSS.
- **(H6) Pure-tmpfs root + no swap makes the 121MB OS image unreclaimable** — Status: **CONFIRMED**.
  Shmem 121604kB, SwapTotal 0, all_unreclaimable. EXP-013/014.
- **(H7) File cleanup frees meaningful memory** — Status: **CONFIRMED quantification** (~16.8MB safe /
  ~32MB ceiling) but **insufficient alone** given the 100MB watermark. EXP-013.
