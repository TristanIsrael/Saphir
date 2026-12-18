# Hypotheses — clamav sshfs df-hang

Statuses: UNTESTED / CONFIRMED / REJECTED / INCONCLUSIVE

## H1 — Dead/hung sshfs (FUSE) daemon on clamav leaves /media/usb in limbo
`df` → `statfs()` → FUSE forward to sftp-server; if the sshfs daemon's transport
stalled (not died), statfs blocks indefinitely and `df` hangs.
- **CONFIRMED as the mechanism** (from source, `_direct_mount_manager.py`):
  sshfs is mounted **without `-o reconnect`** (deliberate, issue #280/#275 —
  `__sshfs_opts` docstring). The design assumes "transport loss ⇒ sshfs exits ⇒
  watchdog remounts". The module docstring documents the gap: *"the vchan close
  of the killed sftp sessions is not propagated to the DomU, so sshfs hangs ...
  instead of exiting, and the watchdog (which only reacts to the sshfs process
  death) would never restart it."* A hung-but-alive sshfs = permanent hang.
- NOT confirmed as the cause of THIS incident (cannot observe the clamav DomU).

## H2 — sys-usb sftp-server blocked/dead while socat+vchan stay alive (detection gap)
Each DomU session is served by its own sandboxed sftp-server (bwrap→setpriv→
sftp-server). Health checks (`sftp_channel_alive`, used by boot verification AND
the 5 s supervisor) inspect **only** the socat pidfile, vchan pidfile and the
vchan socket — the sftp-server backend is never monitored and there is no
end-to-end sftp round-trip check. A blocked/dead sftp-server (per-domain ⇒
asymmetric) leaves the channel "alive" while the DomU's `df` hangs forever.
- **CONFIRMED as a real detection gap** (source: `_sys_usb_controller.py`
  `sftp_channel_alive`, `__start_direct_mount_channels`, `__channel_supervisor`).
- **LIKELY contributing mechanism** for the clamav-vs-eset asymmetry (per-session
  server). The specific trigger for clamav's stall is NOT identified (no sys-usb
  shell; prior-session logs gone).

## H3 — Mount at empty SFTP root with no disk; statvfs on missing remote path hangs
No USB disk present (`list_disks` → `[]`); hypothesis that statvfs on a
nonexistent remote path hangs.
- **REJECTED**: both DomUs mounted identically at boot with no disk (ready=true);
  sys-usb DiskMonitor serves `/media/usb` as a local dir; an empty-dir statvfs
  returns immediately. No-disk is the steady state, not the hang cause. Does not
  explain clamav-vs-eset asymmetry.

## H4 — USB-unplug vchan-close hang (known issue)
A disk unplug closed the vchan and sshfs hung.
- **REJECTED for the current state**: no disk was ever inserted this boot and no
  DISK_STATE/remount event has occurred since boot. (The mechanism is nonetheless
  the same family as H1/H2 — see report.)

## H5 — socat 512-byte buffer overflow (known issue)
- **REJECTED for the current state**: socat is in the data path, but there is no
  data transfer in progress (idle, no disk). Not a trigger for an idle hang.

## H6 — Missed DISK_STATE notification (known issue)
A disk event was missed so no remount happened.
- **REJECTED for the current state**: no disk event occurred to be missed (no disk
  inserted; the boot gen-1 mount is the only mount and it succeeded). Relevant only
  as the reason recovery never engages (see H1/H2).

## H7 — Symptom is stale / not currently reproducible
The df hang was observed in an earlier session/state; the current appliance state
may not reproduce it.
- **PLAUSIBLE / INCONCLUSIVE**: the current boot is healthy from every Dom0
  observable (both channels started+verified, idle since, zero error events).
  safecor `messages.log` is NOT rotated, so prior-session evidence is gone. The
  hang cannot be confirmed or reproduced from Dom0 (no DomU shell, no MQTT
  publish, read-only constraint).

## H8 — Memory pressure on sys-usb is THE trigger of the sftp-server stall
(Public mission: each sftp session consumes Shmem — sandbox tmpfs + vchan ring;
repeated sessions drive MemAvailable→0; a session opened under pressure stalls.)
- **REJECTED** by instrumented active reproduction (E13–E16, sys-usb shell +
  synthetic sftp sessions on `vchan-saphir-av-clamav.sock`):
  - (a) *Sessions consume Shmem* → **FALSE**. Shmem is pinned at **121540 kB**
    across baseline, +1 session, and 5 churn iterations. The 121 MB Shmem is the
    **static OS root filesystem in tmpfs** (`df /`: tmpfs `/` 121224 kB used),
    not per-session sandboxes (bwrap `--tmpfs /` is namespaced + empty ⇒ ~0 Shmem).
  - (b) *Repeated sessions drive MemAvailable→0* → **FALSE/misleading**.
    MemAvailable=0 is a **static baseline** (page cache is almost entirely
    unreclaimable tmpfs), present in the healthy state with **MemFree ~133 MB**.
    Sessions do not move it; `overcommit_memory=0` (heuristic) ⇒ the
    Committed_AS≈CommitLimit ceiling is **not a hard gate**.
  - (c) *Session opened under pressure stalls* → **FALSE**. A session opened at
    the MemAvailable=0 / commit-99.9% baseline **spawns healthy** (state `S`,
    RSS ~592 kB, E15a) and **does not stall**; 5 churn open/close cycles all
    rc=0 with **zero session accumulation** (count stays 2) and **zero Shmem
    growth** (E15b). Per-session cost ≈ 112 kB MemFree + ~5.7 MB commit
    accounting, fully reclaimed on close. No leak over 2h39 uptime either (E13).
- **Conclusion**: memory/resource exhaustion is NOT the stall trigger. The Defect-B
  trigger remains the transport-level mechanism (H1/H2): a stalled-but-alive
  sftp/vchan transport with sshfs `-o reconnect` absent and a watchdog that only
  sees sshfs process death. Limitation: synthetic "connect-and-wait" sessions do
  not exercise real FUSE I/O or a USB-unplug/vchan-close event, so the exact
  transport trigger is still not directly observed (see report).

## Key discriminator
The clamav-vs-eset asymmetry cannot come from configuration (identical
`direct_mount: ro`, identical mechanism, identical sys-usb sftp-server code). It
must come from **per-session runtime state** — each DomU has its own sftp-server
session and its own sshfs process/vchan ring — combined with the detection gap
(H2) and the no-reconnect/no-DISK_STATE-recovery design (H1).