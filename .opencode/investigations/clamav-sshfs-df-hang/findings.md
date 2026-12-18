# Findings — clamav sshfs df-hang

Observed facts vs interpretations are labelled. Evidence refs: [E#] → commands.md.

## Confirmed facts (observed)

### F1 — Domain topology [E1]
- `xl list`: Dom0(0), sys-usb(1), saphir-gui(2), saphir-av-clamav(3), saphir-av-eset(4), all running.
- Vchan map (`/local/system/vchan/`): clamav `msg`(ring-ref 12, evtchn 82) + `sftp`(ring-ref 251, evtchn 26);
  eset `msg`(13, 96) + `sftp`(252, 27); sys-usb `msg`/`tty`/`input`; gui `msg`.
- Dom0 `create-vchan-tunnels.py` proxies only `msg`/`input`/`tty`. **`sftp` is NOT proxied**
  → direct DomU↔sys-usb ring, invisible to Dom0 process listings.

### F2 — Boot timeline is healthy and symmetric [E2]
From `/var/log/safecor/messages.log` (host-local timestamps):
- 18:34:21.95 — ClamAV + ESET SFTP channels connected and verified ("SFTP channel ready", 4/4).
- 18:34:25.62 — ClamAV DiskMonitor DISK_STATE: disk_present=false, mounted=false.
- 18:34:25.96 — ClamAV remount: "successfully mounted sshfs to /media/usb: generation=1, ready=true".
- 18:34:26.21 — ClamAV analysis status: disk_count=0, mounted=false, available_space=100.
- 18:34:28.87 — gui DISK_STATE: usb_disk_detected=false.
- 18:34:33.53 — ESET DiskMonitor DISK_STATE: disk_present=false, mounted=false.
- 18:34:33.80 — ESET remount: "successfully mounted sshfs to /media/usb: generation=1, ready=true".
- 18:34:33.89 — ESET ready: usb_connected=true, disk_present=false, volume_mounted=false.
- 18:34:50 — `list_disks` → `{"disks": []}` — **no USB disk present**.
- After 18:34:50: only `system/energy/state` heartbeats (~10s cadence).
  **No DISK_STATE change, no remount, no mount/sshfs/vchan/FUSE errors — ever.**

### F3 — No disk events since boot [E3]
- Last `direct-mount/state` entries are the boot-time gen-1 remounts. System idle since.
- `fusermount3 -u ... rc=1` warnings occur ONLY on sys-usb and saphir-gui
  (domains with `direct_mount:false`), never on clamav/eset.

### F4 — No in-DomU shell access [E4]
- clamav/eset: PVH, `serial="pty"`, no getty (provision-domain.sh enables getty for HVM only)
  → `xl console 3/4` non-interactive.
- sys-usb: console shows login prompt; credentials unconfirmed (memory: do not guess).
- `xl dmesg <domid>` = hypervisor log only.

### F5 — `df` is not an app code path [E5]
- No `df`/`statfs`/`shutil.disk_usage` anywhere in Saphir Python code.
  `df /media/usb` is a manual tester diagnostic.

### F6 — mosquitto on Dom0 [E6]
- Listening 0.0.0.0:1883 (pid 3646); `mosquitto_sub` available. Read-only subscribe allowed.

## Interpretations (evidence-based, not yet confirmed root cause)

- I1 — A `df` hang on an sshfs mount is the classic signature of a dead/hung FUSE daemon
  or an unresponsive sftp-server `statvfs`: statfs blocks in the kernel FUSE layer.
- I2 — Boot mounts succeeded for BOTH DomUs with no disk present; therefore the symptom,
  if present, arose from post-boot runtime state (channel stall / daemon death), not from
  mount failure. No logged event marks such a transition (sshfs/vchan failures may not log).
- I3 — Asymmetry clamav-vs-eset cannot come from configuration (identical direct_mount ro,
  identical mechanism); it must come from per-session runtime state on sys-usb or per-DomU
  sshfs process state.
- I4 — Known issues #280 (sshfs not reconnected after vchan disconnect; remount only on
  DISK_STATE), USB-unplug vchan-close, socat buffer, missed DISK_STATE: the last three are
  inconsistent with the idle no-disk state (H4/H5/H6 rejected). #280's mechanism is the
  leading candidate IF clamav's sftp channel stalled post-boot without a DISK_STATE.

## Source-analysis findings (mechanism, from appliance source)

### F7 — sshfs is mounted WITHOUT `-o reconnect` (deliberate) [E7]
`_direct_mount_manager.py::__sshfs_opts` (L652): options are
`ssh_command=/usr/local/bin/vchan-sftp,noexec,nosuid,nodev,default_permissions,max_read=131072[,ro]`.
Docstring: *"No `reconnect` (issue #280): the SFTP session's lifetime is tied to the
sshfs process's lifetime. A session loss ... breaks the transport, sshfs exits, and the
watchdog remounts against a fresh session."* The in-process `reconnect` was tried and
made things WORSE (run 23 F23-2: 3/3 replugs, both DomUs, recovered only by restart).

### F8 — Recovery is only via sshfs process DEATH or DISK_STATE [E7]
Module docstring (L11-17, L86-91): the watchdog thread blocks on the sshfs process and
catches only its **death**. It documents the gap: *"the vchan close of the killed sftp
sessions is not propagated to the DomU, so sshfs hangs on a USB unplug instead of
exiting, and the watchdog (which only reacts to the sshfs process death) would never
restart it."* Therefore DISK_STATE events trigger an explicit `__restart_sshfs`
(kill+remount). **A hung-but-alive sshfs with no DISK_STATE = permanent hang.**

### F9 — sys-usb health checks monitor socat+vchan ONLY, never sftp-server [E8]
Per DomU channel on sys-usb: a vchan-socket-proxy server (`sftp` PV channel), a socat
bridge, and a per-session sandboxed sftp-server (bwrap→setpriv→sftp-server, RO=`-R`).
`sftp_channel_alive(name)` (L384) checks ONLY: socat pidfile→/proc/pid, vchan
pidfile→/proc/pid, and `vchan-<name>.sock` exists. Used by BOTH boot liveness
verification (`__start_direct_mount_channels`, L1375-1390) AND the 5 s
`__channel_supervisor`/`__reconcile_channels` (self-heal for #275). **The sftp-server
backend is never checked, and there is no end-to-end sftp round-trip health check.**
A blocked/dead sftp-server (per-domain ⇒ asymmetric) is invisible ⇒ channel reported
alive while the DomU's df hangs. No sftp-server restart-monitor exists (grep empty).

### F10 — Current boot: idle and healthy from every Dom0 observable [E9-E11]
- Single boot ~18:33 (uptime 2:12; btime 1797356007). safecor `messages.log` NOT rotated
  ⇒ prior-session evidence gone.
- sys-usb channel lifecycle: clamav SFTP channel started 18:34:14 (domid 3, ro), eset
  18:34:20 (domid 4, ro), "All SFTP channels started and verified alive — READY"
  18:34:21. DiskMonitor monitoring /media/usb since 18:34:12.
- **Since boot, the ONLY non-energy MQTT event is one gui i18n message at 20:08:47.**
  No DISK_STATE, no remount, no channel restart/death/re-pin, no sshfs/vchan/FUSE/sftp
  error, no warning from any domain.
- No USB disk present (list_disks → `{"disks": []}` at 18:34:50; empty since).

### F11 — No DomU/sys-usb interactive access (constraint) [E4]
clamav/eset: PVH; `xl console` returns 0 chars after 3 CRs over 45 s (getty is on tty1/VT,
not on the hvc0 console xl attaches to). sys-usb console shows a login prompt but
credentials are unconfirmed (memory: do not guess). ⇒ cannot run `df`/inspect processes
inside any DomU; the sftp data path is a direct DomU↔sys-usb ring invisible to Dom0.
> **UPDATE (superseded):** the public mission confirmed sys-usb AND the DomU consoles are
> now reachable (debug mode, `root` with no password; DomU consoles drop straight to a root
> shell). F11's access constraint no longer holds — see F12. The historical E4 probe
> (0 chars) reflected an earlier state / probe method, not a permanent barrier.

### F12 — Instrumented reproduction: memory pressure is NOT the stall trigger [E13-E16]
Active reproduction on the test appliance (authorized), sys-usb shell + synthetic sftp
sessions on `/var/run/safecor/direct-mount/vchan-saphir-av-clamav.sock`:
- **Baseline is already at the "pressure" point and healthy** (E13): MemTotal 411684,
  MemFree ~134 MB, **MemAvailable 0 kB**, **Shmem 121540 kB**, Committed_AS 205720 /
  CommitLimit 205840 (99.9%), with **2 functioning sftp-server sessions** (one per AV
  DomU) and **no drift / no leak over 2h39 uptime**.
- **The 121 MB Shmem is the static OS root in tmpfs** (E14): `df /` → tmpfs `/` 121224 kB
  used; `/run` 316 kB; `/dev/shm` 0. bwrap sandbox `--tmpfs /` is namespaced + empty ⇒ ~0
  Shmem. Slab only 23 MB (SReclaimable 4.9 MB). **`overcommit_memory=0`** (heuristic) ⇒
  the Committed_AS≈CommitLimit ceiling is not a hard allocation gate.
- **A session opened at this baseline spawns healthy and does not stall** (E15a): +1
  synthetic session → new sftp-server PID 5166, state `S`, RSS 592 kB; **Shmem unchanged
  (121540)**; MemFree −112 kB; Committed_AS +5760 kB; clean teardown (count/Committed_AS
  return to baseline).
- **5 churn open/close cycles: flat, no accumulation, no stall** (E15b): all rc=0; Shmem
  pinned 121540; sftp count pinned 2; MemFree 133844→132784 (~1 MB total, noise);
  Committed_AS oscillates 206008–208624 and returns to ~208032.
- **Appliance clean after experiments** (E16): clamav `fuse.sshfs` mount healthy;
  `df -k /media/usb` → **rc=0** (instant, no hang); `stat -f` → rc=0; sftp count back to 2.

## Interpretations (updated)

- I5 — The df-hang mechanism is established from source: no-reconnect sshfs + recovery
  only on process-death/DISK_STATE + sftp-server-unmonitored ⇒ any stalled clamav sftp
  session with no DISK_STATE produces a permanent, silent `df /media/usb` hang. This is
  the documented #280 / "vchan-close hang" failure family.
- I6 — The clamav-vs-eset asymmetry is consistent with per-session sftp-server/sshfs
  state + the detection gap, but the specific trigger is NOT identifiable from Dom0.
- I7 — Current boot is healthy/idle from all Dom0 observables; the hang is not currently
  observable. It is either present-but-invisible or a stale prior-session symptom.
- I8 — **Memory pressure is ruled out as the Defect-B stall trigger** (F12/E13-E16).
  MemAvailable=0 is a static baseline artifact of running the OS root in tmpfs (unreclaimable
  Shmem), not a resource-exhaustion condition: MemFree stays ~133 MB, overcommit is heuristic,
  sftp sessions are light (~112 kB MemFree, 0 Shmem) and clean up fully, and sessions opened
  at the baseline neither accumulate nor stall. ⇒ The stall is a **transport-level** event
  (H1/H2: stalled-but-alive sftp/vchan transport + no `-o reconnect` + process-death-only
  watchdog), NOT memory/resource exhaustion. The hypothesis "repeated sessions drive
  MemAvailable→0 and stall the backend" is **refuted**; the model must be revised.

## Open questions
- Q1 — Is the df hang currently reproducible? NOT from Dom0 observables (idle/healthy).
- Q2 — What is clamav's sshfs process / sftp channel state? No direct access; unverified.
- Q3 — How does sys-usb sftp-server root resolve with no disk inserted? Resolved:
  DiskMonitor serves `/media/usb` as a local dir; empty-dir statvfs returns immediately.
- Q4 — Was the tester's observed hang from a prior session? Plausible; logs not rotated.