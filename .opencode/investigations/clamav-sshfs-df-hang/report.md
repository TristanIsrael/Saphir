# Report — `saphir-av-clamav` `df /media/usb` hang

Investigation ID: `clamav-sshfs-df-hang`
Workspace: `.opencode/investigations/clamav-sshfs-df-hang/`
Final status: **COMPLETED** (Phase 1 diagnosis + Phase 2 instrumented reproduction; symptom itself not directly reproducible from Dom0)
Root-cause status: **PROBABLE — transport mechanism source-confirmed; memory-pressure trigger REFUTED (Phase 2 §13); hang itself not directly observed**
Mode: Phase 1 read-only. **Phase 2 (E13–E16): active reproduction on the TEST appliance, debug mode, user-authorized** — synthetic sftp sessions on `vchan-saphir-av-clamav.sock`, bounded/self-cleaning, non-persistent (reboot clears), appliance verified clean afterwards (E16). No code/config/docs change; no commit/push.

---

## 1. Problem statement

On a live Saphir/Safecor sheep-dip appliance (Dom0, Alpine/Xen), a manual tester
observed that `df /media/usb` **hangs inside the `saphir-av-clamav` DomU** while the
same command is fine in `saphir-av-eset`. `/media/usb` is an sshfs FUSE mount backed by
a vchan+SFTP channel to `sys-usb`. The task: determine the root cause and recommend a
fix direction (do **not** implement), distinguishing confirmed facts from assumptions
and relating the defect to known issues (#280 reconnect, USB-unplug vchan-close hang,
socat buffer, missed DISK_STATE).

## 2. Environment and versions

- Dom0: Alpine, Python **3.14**, safecor at `/usr/lib/python3.14/site-packages/safecor`.
- Xen domains: `sys-usb`(1), `saphir-gui`(2), `saphir-av-clamav`(3), `saphir-av-eset`(4) — all running.
- Topology: both AV DomUs `direct_mount: {"mode": "ro"}`; sys-usb and gui `direct_mount: false`.
- AV mount mechanism (identical for both): DirectMountManager sshfs mount over a
  `vchan-sftp` `ssh_command`, served on sys-usb by a per-session sandboxed
  `sftp-server` (bwrap→setpriv→`/usr/lib/ssh/sftp-server`, RO=`-R`).
- Current boot: ~18:33 local (btime 1797356007), observed 20:45; system idle.

## 3. Confirmed facts (observed)

- **F1** Topology + vchan map: `sftp` is a **direct DomU↔sys-usb ring, NOT proxied by
  Dom0** → invisible to Dom0 process listings. [E1]
- **F2** Boot timeline healthy and symmetric: both AV DomUs mounted `/media/usb`
  (generation=1, ready=true) at 18:34:25 (clamav) / 18:34:33 (eset); SFTP channels
  "verified alive — READY" 18:34:21. [E2]
- **F3** `fusermount3 -u ... rc=1` warnings are **boot-time only**, on sys-usb/gui
  (the `direct_mount:false` domains) — never on clamav/eset. [E3]
- **F4** No in-DomU shell: clamav/eset are PVH with no getty on the `xl console` path
  (console returns 0 chars); sys-usb console shows login but credentials unconfirmed. [E4, E12]
- **F5** `df`/`statfs`/`disk_usage` appear **nowhere** in Saphir Python code → `df /media/usb`
  is a manual tester diagnostic, not an app code path. [E5]
- **F10** Current boot is **idle and healthy from every Dom0 observable**: no USB disk ever
  inserted (`list_disks` → `{"disks": []}`), no DISK_STATE, no remount, no channel
  restart/death/re-pin, no sshfs/vchan/FUSE/sftp error or warning since boot. The only
  non-energy MQTT event since boot is one unrelated gui i18n message at 20:08:47. [E9, E10, E11]

## 4. Mechanism (source-confirmed)

- **F7** sshfs is mounted **without `-o reconnect`** — deliberate (issue #280).
  `__sshfs_opts` docstring: session lifetime is tied to the sshfs process; "a session
  loss ... breaks the transport, sshfs exits, and the watchdog remounts." In-process
  `reconnect` was tried and was **worse** (run 23 F23-2: deadlock, recovered only by restart).
- **F8** Recovery is **only** via sshfs **process death** (watchdog `proc.wait()`) or a
  **DISK_STATE** event (`__restart_sshfs`). The module docstring admits the gap: *"the vchan
  close of the killed sftp sessions is not propagated to the DomU, so sshfs hangs ... instead
  of exiting, and the watchdog (which only reacts to the sshfs process death) would never
  restart it."* ⇒ **a hung-but-alive sshfs with no DISK_STATE is a permanent, silent hang.**
- **F9** sys-usb health checks (`sftp_channel_alive`, used by boot verification **and** the
  5 s `__channel_supervisor`) inspect **only** the socat pidfile, vchan pidfile and vchan
  socket. The **sftp-server backend is never monitored**, and there is **no end-to-end sftp
  round-trip health check** (no restart-monitor; grep empty). A blocked/dead sftp-server
  leaves the channel reported "alive" while the DomU's `df` hangs forever.

## 5. Hypotheses tested and final statuses

| ID | Hypothesis | Status |
|----|------------|--------|
| H1 | Hung-but-alive sshfs (no `-o reconnect`, no DISK_STATE) → permanent `df` hang | **CONFIRMED as mechanism** (source); not observed live |
| H2 | sys-usb sftp-server blocked/dead while socat+vchan stay alive (detection gap) | **CONFIRMED as real gap**; likely contributor to clamav-vs-eset asymmetry; specific trigger unidentified |
| H3 | Mount at empty SFTP root, statvfs on missing remote path hangs | **REJECTED** (empty-dir statvfs returns immediately; both DomUs mounted fine with no disk) |
| H4 | USB-unplug vchan-close hang (known issue) | **REJECTED for current state** (no disk ever inserted; same family as H1/H2) |
| H5 | socat 512-byte buffer overflow (known issue) | **REJECTED for current state** (no data transfer in progress; idle) |
| H6 | Missed DISK_STATE notification (known issue) | **REJECTED for current state** (no disk event to miss); relevant only as why recovery never engages |
| H7 | Symptom stale / not currently reproducible | **PLAUSIBLE / INCONCLUSIVE** (current boot healthy from all Dom0 observables; logs not rotated) |

## 6. Significant experiments and results

- **E7** Source review of `_direct_mount_manager.py` → F7, F8 (no-reconnect; process-death-only
  watchdog; DISK_STATE-only recovery).
- **E8** Source review of `_sys_usb_controller.py` → F9 (socat+vchan-only liveness; no
  sftp-server monitor; no e2e round-trip check).
- **E9–E11** Live boot timeline, full event scan, MQTT retained+live snapshot → F10
  (idle/healthy, no disk, no errors since boot).
- **E12** pty console probe DOM=3 → 0 chars (no getty; console path unusable for clamav).

## 7. Root cause

**Probable, not directly observed.** The `df /media/usb` hang is the classic signature of a
**hung-but-alive sshfs FUSE daemon** whose `statfs()` is blocked awaiting an SFTP reply that
will never come. The appliance source establishes a mechanism that makes this hang **permanent
and silent**:

1. sshfs is mounted **without `-o reconnect`**, so the design assumes transport loss ⇒ sshfs
   **exits** ⇒ watchdog remounts. (F7)
2. But when the sys-usb side kills/blocks the sftp session, the vchan close **is not
   propagated to the DomU**, so sshfs **hangs instead of exiting**; the watchdog only reacts to
   process **death** and never fires. (F8)
3. Recovery then depends **entirely on a DISK_STATE event** — and none has occurred (no disk,
   idle). (F8, F10)
4. On sys-usb, the **sftp-server backend is never health-checked** (only socat+vchan), and
   there is no end-to-end round-trip probe, so a stalled/blocked sftp-server keeps the channel
   reported "alive" and the 5 s supervisor never intervenes. (F9)

Because each DomU has its **own** sftp-server session, its **own** vchan ring and its **own**
sshfs process, a stall in clamav's session is independent of eset's — which is the only
plausible source of the **clamav-vs-eset asymmetry** (configuration is identical). This is the
documented **#280 / "vchan-close hang" failure family**; it is **not** the socat-buffer or
missed-DISK_STATE issues (those require active transfer / a disk event, neither present).

The specific trigger that stalled clamav's sftp session in the tester's incident **cannot be
identified** from Dom0 (no DomU/sys-usb shell; safecor `messages.log` is not rotated, so
prior-session evidence is gone).

## 8. Answers to the six deliverable questions

1. **Confirm the `df` hang?** Cannot be confirmed live: the current boot is idle/healthy from
   every Dom0 observable and there is no DomU shell to run `df`. The hang is consistent with a
   hung sshfs but was not reproduced.
2. **sshfs/vchan SFTP channel state?** Indirect only: both SFTP channels started and were
   "verified alive — READY" at boot and have had no logged restart/death since. The
   DomU↔sys-usb `sftp` ring is not proxied by Dom0, so its live state is not observable from
   Dom0. clamav's sshfs process state is **unverified**.
3. **sys-usb / sftp-server / DiskMonitor health?** DiskMonitor has monitored `/media/usb` since
   18:34:12; both channels verified alive at boot; no errors since. **However, the sftp-server
   backend health is structurally unmonitored** (F9) — "alive" here means only socat+vchan up.
4. **USB disk presence?** **None.** `list_disks` → `{"disks": []}`; no disk inserted since boot.
   This is the expected steady state, not the cause.
5. **Root cause vs known issues?** Root cause is the **#280-family hung-sshfs/vchan-close
   mechanism** amplified by the sftp-server-unmonitored detection gap (H1+H2). The
   socat-buffer (H5) and missed-DISK_STATE (H6) known issues are **ruled out for the current
   idle no-disk state**. The defect is **related to the `direct_mount` restart/remount design**
   (recovery only on process-death/DISK_STATE), not a separate unrelated defect.
6. **Reproducibility?** **Not reproducible from Dom0 observables** in the current state. It is
   either present-but-invisible (hung sshfs with no logged event) or a stale prior-session
   symptom. Reproduction would require a DomU/sys-usb shell or a controlled disk/replug
   experiment (state-changing — out of scope here).

## 9. Remaining uncertainties and limitations

- No interactive shell inside clamav/eset DomUs or sys-usb → sshfs process state, a live `df`
  hang, and the sys-usb per-session sftp-server state are **not directly observed**.
- sys-usb's dedicated log `/var/log/safecor/direct-mount.log` lives on sys-usb (unreachable);
  Dom0's `messages.log` is **not rotated**, so the incident session's evidence is gone.
- The **specific trigger** of clamav's session stall is unidentified.
- Historical note: `docs/testing/free-test-sshfs-remount-lxc-bind.md` (Dec 12 free-test) shows a
  `ps` capture with heavy `start-direct-mount.py`/socat/vchan-socket-proxy accumulation for
  `saphir-av-eset/msg` — **restart churn from active insert/remount testing in a different
  boot**. It corroborates the #280/#275 restart family but does **not** reflect the current
  clean idle state, and its `getty`/console discrepancy vs. today's silent console is a
  test-session artifact, not a current-state signal.

## 10. Recommended next actions (fix direction only — DO NOT implement)

1. **Add an end-to-end sftp liveness probe** (e.g. a periodic `statvfs`/round-trip through the
   channel from sys-usb, or a DomU-side heartbeat) so a stalled sftp-server/sshfs is detected
   even while socat+vchan stay "alive". This closes the F9 detection gap and is the highest-
   value fix.
2. **Add a DISK_STATE-independent recovery path**: a watchdog that detects a *hung* (not dead)
   sshfs — e.g. a bounded `statfs`/heartbeat timer in DirectMountManager that triggers
   `__restart_sshfs` on timeout — rather than relying solely on `proc.wait()` + DISK_STATE.
3. **Monitor the per-session sftp-server** (extend `sftp_channel_alive` or add a
   restart-monitor for the bwrap/setpriv/sftp-server child), since it is currently invisible to
   both boot verification and the supervisor.
4. **Do NOT reintroduce sshfs `-o reconnect`** — source evidence (run 23 F23-2) shows it caused
   a worse deadlock. Keep the break-and-remount design but make the *break* detectable.
5. **Enable access for verification**: provide a supported DomU/sys-usb diagnostic path (or
   forward `direct-mount.log` to Dom0) and consider log rotation so future incidents retain
   evidence.
6. **Reproduce under control** (state-changing; needs authorization): insert/replug a USB disk
   and observe clamav vs eset `df`/sshfs/sftp-server state to confirm the trigger and validate
   any fix.

## 11. Artifact paths and references

- `objective.md`, `plan.md`, `hypotheses.md` (H1–H7), `findings.md` (F1–F11, I1–I7),
  `commands.md` (E1–E12), this `report.md` — under
  `.opencode/investigations/clamav-sshfs-df-hang/`.
- `ssh-run.sh` (SSH runner, stdin-heredoc), `console_probe_nokill.py` (pty `xl console` probe).
- Appliance source: `/usr/lib/python3.14/site-packages/safecor/_direct_mount_manager.py`
  (`__sshfs_opts` L652, module docstring L11-17/L86-91, `__watchdog`/`__restart_sshfs`),
  `/usr/lib/python3.14/site-packages/safecor/_sys_usb_controller.py`
  (`sftp_channel_alive` L384, `__start_direct_mount_channels` L1305, `__channel_supervisor`
  L1450, `__reconcile_channels`/`__is_channel_alive` L1560-1760).
- Appliance log: `/var/log/safecor/messages.log` (Dom0; not rotated). sys-usb
  `/var/log/safecor/direct-mount.log` (unreachable).
- Repo refs: `docs/testing/free-test-sshfs-remount-lxc-bind.md` (sshfs command line; f12 ps
  capture), `docs/memory/unresolved.md` (DirectMountManager restart-on-DISK_STATE),
  `.opencode/memory/tester/connection.md` (access notes),
  `.opencode/memory/tester/helpers/domu-baseline.sh` (read-only DomU probe template).

## 12. Proposed knowledge for Memory Manager (not written by this agent)

- **Verified diagnostic procedure**: on a Saphir/Safecor appliance, the AV `/media/usb` mount
  health can be assessed from Dom0 via (a) `messages.log` boot timeline + event scan, (b) MQTT
  retained/live snapshot, (c) xenstore vchan keys, (d) source review of `_direct_mount_manager.py`
  / `_sys_usb_controller.py`. DomU-internal state is NOT observable from Dom0 (sftp ring not
  proxied; no DomU getty).
- **Reusable fact**: `sftp_channel_alive` checks only socat+vchan pidfiles + vchan socket; the
  sftp-server backend and end-to-end sftp round-trip are unmonitored (detection gap).
- **Reusable fact**: sshfs direct mount uses no `-o reconnect` by design (#280); recovery is
  process-death or DISK_STATE only; a hung-but-alive sshfs is a permanent silent hang.
- **Unresolved (keep documented)**: specific trigger of a per-DomU sftp-session stall; no
  supported DomU/sys-usb diagnostic path; safecor `messages.log` not rotated.

---

## 13. Trigger confirmation — reproduction instrumentée (Phase 2, E13–E16)

Objective of the mission: **prove or disprove** that *memory pressure on sys-usb*
(Shmem drift / commit ceiling) is **THE trigger** of the sftp-server stall (ClamAV
`df /media/usb` hang). Test appliance, debug mode, active reproduction authorized by
the user; alteration bounded, non-persistent (reboot clears), verified clean afterwards.

### 13.1 Method

- **sys-usb** and DomU consoles now reachable as `root` with no password (debug) —
  supersedes the F11 access constraint (E4/E12). Memory measured **from inside**
  sys-usb (`/proc/meminfo`), since `xl meminfo`/`dommemstat` are unavailable.
- Session model confirmed in source (`_sys_usb_controller.py`): each vchan connection
  on `UNIX-LISTEN:/var/run/safecor/direct-mount/vchan-<dom>.sock,fork`
  **forks a new bwrap→setpriv→sftp-server**. ⇒ Injecting a session = opening a
  connection on that socket.
- E13–E14: read-only observation (baseline, Shmem composition, overcommit).
- E15a/E15b: **active load** — bounded synthetic sftp sessions on
  `vchan-saphir-av-clamav.sock` (`EXEC:"sleep N"` + `kill`), meminfo sampled between
  iterations, stall detection = missing spawn or block.

### 13.2 Key figures (sys-usb memory)

| Measure | Value | Source |
|---|---|---|
| MemTotal | 411684 kB | E13 |
| MemFree (baseline) | ~133–135 MB (stable) | E13/E15 |
| **MemAvailable** | **0 kB — already 0 in the healthy state** | E13/E14 |
| **Shmem** | **121540 kB — constant** (baseline, +1 session, 5 iterations) | E13/E15a/E15b |
| Committed_AS / CommitLimit | 205720 / 205840 (99.9%), then oscillates → returns to baseline | E13/E15b |
| `overcommit_memory` | **0 (heuristic)** ⇒ commit ceiling = **not a hard gate** | E14 |
| `/` tmpfs used | 121224 kB ≈ Shmem (static OS root) | E14 |
| Slab | 23756 kB (SReclaim 4908) — not the consumer | E14 |
| sftp-server count | **2** (1/DomU), pinned at 2 across all load | E13/E15 |

E15a (1 synthetic session): PID 5166, state `S` (normal wait), RSS 592 kB → **spawns
healthy, no stall**; Shmem unchanged (121540); MemFree −112 kB; Committed_AS +5760 kB;
clean teardown. E15b (5 open/close cycles): all **rc=0**; Shmem pinned 121540; count
pinned 2; MemFree 133844→132784 (~1 MB, noise); Committed_AS oscillates 206008–208624
then returns to ~208032. **No accumulation, no leak, no stall** (and no drift over
2h39 uptime either, E13).

### 13.3 Verdict

**"Memory pressure = trigger" hypothesis → REFUTED (REJECTED).**

- (a) *sessions consume Shmem* → **FALSE**: Shmem pinned at 121540 kB; the 121 MB is the
  **static OS root in tmpfs** (`df /` = 121224 kB), not bwrap sandboxes (namespaced +
  empty tmpfs ⇒ ~0 Shmem).
- (b) *repeated sessions drive MemAvailable→0* → **FALSE/misleading**: MemAvailable=0 is a
  **static baseline** (page cache almost entirely unreclaimable tmpfs) with
  **MemFree ~133 MB**; sessions do not move it; heuristic overcommit ⇒ the commit
  ceiling is not a gate.
- (c) *session opened under pressure stalls* → **FALSE**: a session opened at this
  baseline **spawns healthy** and does not stall; 5 churn cycles, zero accumulation,
  zero stall. Per-session cost ≈ 112 kB MemFree + ~5.7 MB commit accounting, fully
  reclaimed.

⇒ **Resource exhaustion is NOT the trigger.** The stall remains a **transport** event
(H1/H2: stalled-but-alive sftp/vchan transport + no `-o reconnect` + a watchdog that only
sees sshfs process death), **not** memory/resources.

### 13.4 Residual limits and uncertainties

- Synthetic "connect-and-wait" sessions do **not** exercise real FUSE I/O or a
  USB-unplug / vchan-close event. The **exact transport trigger** is therefore **still
  not directly observed** (historical symptom not reproducible from Dom0; cf. §1–§11).
  This reproduction refutes the *memory mechanism*; it does not claim to reproduce the
  hang itself.
- No live hang captured (E16: `df` rc=0 instant after the trials — appliance clean,
  consistent with post-20:54-remount recovery).
- To confirm the transport trigger: a real scenario (USB unplug or vchan close while an
  sftp session is open) with parallel sampling on both sys-usb **and** the DomU — a
  separate experiment, out of scope for this mission.

### 13.5 Appliance state after reproduction

E16: healthy `fuse.sshfs(ro,...)` on `/media/usb`; `df -k /media/usb` **rc=0** (instant,
no hang); `stat -f` rc=0; sftp count back to 2; synthetic sessions killed.
**Appliance clean, non-persistent, no code/config/docs change.**
