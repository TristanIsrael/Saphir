# Findings — F12: sshfs restart vs LXC bind in saphir-av-eset

Investigation: `.opencode/investigations/f12-sshfs-remount-lxc-bind/`
Method: static read-only analysis (no appliance access; macOS host).
Paths relative to Saphir tree unless prefixed `../Safecor/`.
Builds on prior investigation `eset-lxc-usb-mount-readiness` (F1–F12).

## F13 — Restart flow in DirectMountManager (confirmed, static)

`../Safecor/python/lib/src/safecor/_direct_mount_manager.py`:

- Triggers: DISK_STATE `connected`/`disconnected` (debounced 1 s per type,
  L60-63, L228-262) → worker `__process_disk_events` L418-438 (only when
  `__mounted`) → `__restart_sshfs` L494-557. Also sshfs-process death via
  watchdog L473-492. Both funnel through the same restart (module docstring
  L20-24).
- `__restart_sshfs` sequence (L529-557): under `__mount_lock` → guards →
  `__unmount_mount_locked()` (L546) → relaunch vchan script +
  `__mount_locked()` (L550) → on success `__mounted=True` + watchdog (L551-557).
  On mount failure: log + return; worker re-attempts on next wake (docstring
  L523-524; worker loop wakes ≥ every 1 s, L362-369, and `__do_work` calls
  `__mount_if_not_mounted` whenever READY and not mounted, L400-407).
- `__unmount_mount_locked` L572-607: clears `__sshfs_process` handle BEFORE
  kill, then `os.killpg(..., SIGKILL)` on the session group (L598-604), then
  `__unmount()` (L606), `__mounted=False` (L607).
- `__unmount` L709-735: single `fusermount3 -u /media/usb`, `timeout=10`,
  **no retry**; non-zero rc or timeout → warning logged and **proceeded past**
  ("the mount attempt will detect the conflict", L517-521; "it can fail with
  EBUSY (a process still holds the mount) or time out. In that case the mount
  remains and the next mount attempt will detect the conflict", L713-717).
- `__mount_locked` L671-707: `sshfs -f -o <opts> none:/media/usb /media/usb`,
  `start_new_session=True`, `sleep(2)`, success = process still alive.
  Success is judged ONLY by process liveness — no post-mount verification that
  the mount is functional.
- **No propagation setup anywhere**: `__sshfs_opts` L609-630 =
  `ssh_command=/usr/local/bin/vchan-sftp,noexec,nosuid,nodev,default_permissions,max_read=131072`
  (+`,ro` in RO mode). No `mount --make-shared`/propagation calls in the whole
  file (verified by full read).
- No consumer notification on remount: the manager publishes nothing about
  unmount/remount cycles on the bus (only component state transitions and the
  mount-point itself).

## F14 — Mount/umount semantics bearing on EBUSY (interpretation, kernel semantics)

Evidence-based interpretation (umount(2), mount_namespaces(7), fusermount(1)
semantics — NOT validated on the target system):

- umount(2) EBUSY conditions: the mount is a process's root/cwd, a file on it
  is open, or it has child mounts stacked on it (non-lazy). A bind copy of the
  mount in another mount namespace is **not** in this list → the container's
  bind ALONE should not make `fusermount3 -u` fail. (This refutes the
  "live bind holds a reference → EBUSY" reading of H5.1.)
- The bind copy DOES keep the old superblock alive after the host unmounts
  (classic bind-survives-source-unmount behavior) — relevant to F17.
- FUSE-specific: after sshfs is SIGKILLed, the FUSE connection is aborted;
  in-flight requests fail and the mount is dead but still mounted.
  `fusermount3 -u` on it usually succeeds (kernel aborts requests, per the
  code's own comment L713-714) **unless a process still holds an open file**
  → EBUSY. Container processes hold files via the bind (odscan mid-scan, F16).
- mount(2) on an already-mounted point stacks (no busy check for mount) →
  after a failed unmount, the manager's remount would most likely stack a new
  FUSE mount over the dead one; `fusermount3 -u` later removes only the top
  mount → potential mount-table leak per replug-under-load. UNTESTED whether
  this stacking happens on the target or the mount fails instead (the code
  comment says "the mount attempt will detect the conflict" — author expectation).

## F15 — LXC bind declaration: no propagation (confirmed, static)

- `setup/packages/saphir/saphir-container-eset/APKBUILD` L124:
  `lxc.mount.entry = /media/usb media/usb none bind,optional,create=dir,noexec,nodev,nosuid`
  — plain `bind`: **no** `shared`/`rshared`/`slave`/`rslave`/`private`/
  `unbindable` token. L125: identical pattern for `/tmp`. L128: rootfs
  `dir:/mnt/merged` (overlay built at post-install, L21-34 of the container
  post-install).
- LXC semantics (stable across versions): propagation flags are set only when
  the corresponding option token is present; otherwise the bind inherits the
  source mount's propagation at bind time. Propagation of unmount/remount
  events requires BOTH source and target in shared peer groups.
- DomU side: nothing makes `/`, `/media` or the sshfs mount shared —
  `direct-mount.initd` L14-30 only does `modprobe fuse` + `mkdir -p /media/usb`
  + background launch of the manager; `safecor-domu-base.post-install` only
  `rc-update add direct-mount default`; grep of the whole domU-base package
  for propagation tokens: no matches (only xenstore "shared namespace"
  comments in scripts). Alpine/openrc DomU has no systemd-style shared-root
  setup. → The sshfs mount and the container bind are **private** (high
  confidence; confirm on appliance via `findmnt -o TARGET,PROPAGATION` and
  `/proc/self/mountinfo`, host + container).
- Consequence: host-side unmount/remount at `/media/usb` does NOT propagate
  into the container's mount namespace. The bind is re-established ONLY at
  `lxc-start`.

## F16 — Scan path holds open files through the bind (confirmed, static)

- `setup/packages/saphir/saphir-av-eset/scan-file.sh`:
  `lxc-attach -n saphir-container-eset -- /opt/eset/eea/bin/odscan -s
  --profile="@In-depth scan" --show-scan-info "$1"` — odscan opens and reads
  the target file for the whole scan → open FUSE handle (via the bind) during
  the scan → the EBUSY window of F14 exists whenever a restart lands mid-scan.
- `_eea_antivirus_controller.py` `_analyse_file` L85-93: host-side check
  `os.path.exists(f"{usb_mount_point}/{disk}{filepath}")` — evaluated against
  the HOST's (possibly new) mount; then L105-109 runs `scan-file.sh`. The
  container-side read uses the container's OWN (possibly stale) bind. The host
  check passing does not imply the container view is valid.

## F17 — Container lifecycle: bind created once, never re-established (confirmed, static)

- Container start: `_eea_antivirus_controller.py` L67 registers
  `on_usb_mountpoint_ready(__on_usb_mountpoint_ready)` once (non-DEVMODE);
  `__start_eea_container` L375-440 is idempotent — RUNNING/STARTING →
  no-op (L390-397); `lxc-start` L401-407 with bounded retries (L442-463).
- `setup/packages/saphir/saphir-av-eset/saphir-av-eset.post-install` L14-17:
  container no longer started at boot (lazy start, f037135); only /tmp binds
  appended (L11-12).
- Grep of `setup/` + `python/` for `lxc-stop|lxc-destroy`: **no product code
  path stops or restarts the container**; the only `lxc-start` calls are the
  controller's lazy start (L402) and build-time scripts in the container
  package's tools/.
- → Once the container is running, NOTHING re-creates its `/media/usb` bind.
  After any successful restart of sshfs, the bind necessarily keeps pointing
  at the old superblock (F15: private bind; F13: new mount = new superblock).
  Once sshfs was SIGKILLed, the old FUSE connection is dead → the container's
  view is stale/dead. **This is the structural core of H5.2: the stale view
  is the necessary outcome of a successful restart, not a may-be.**

## F18 — EBUSY handling is explicit in the manager (confirmed, static)

- The manager anticipates EBUSY and chooses "log and proceed":
  `_direct_mount_manager.py` L517-521 (docstring) and L713-717 (`__unmount`
  docstring). There is no retry, no lazy umount (`-z`), no escalation, and no
  container-aware coordination. After proceeding, `__mount_locked` judges
  success purely by sshfs process liveness (L697-700).
- Whether the post-EBUSY remount stacks (F14) or fails is NOT determinable
  statically; both outcomes leave the container stale (F17).

## F19 — Mount watcher fires at most once per mount cycle (confirmed, static)

- `../Safecor/python/lib/src/safecor/_system.py`:
  - `is_usb_mountpoint_ready` L960-979: `/proc/mounts` path check. During a
    restart the old mount (or its stacked replacement) keeps the path present →
    the check can stay True across the whole restart window.
  - `on_usb_mountpoint_ready` L981-1008 + `__mount_watcher_worker`
    L1022-1032: watcher polls every 2 s until ready, fires all registered
    callbacks ONCE, clears the list, thread exits. Docstring L995-998:
    "invoked at most once per mount cycle (i.e., if the mount is unmounted and
    remounted, a new registration is needed for the next notification)".
- → The ESET controller gets NO notification of unmount/remount cycles after
  the first one. Even a re-registered watcher would race the restart window
  (unmount→remount gap ≈ 2 s + unmount time vs 2 s poll granularity) — a
  detection-based fix must account for this.

## F20 — Scope limitation: only the ESET container is affected (confirmed, static)

- ClamAV domain: no LXC (prior investigation F5; `saphir-av-clamav`
  post-install has no `lxc-*`); clamd reads `/media/usb` directly in its DomU.
- Viewer domain: receives `/media/usb` via direct_mount (ADR 0019 I-A3) but
  runs directly in its DomU (no container bind).
- Only `saphir-av-eset` runs the ESET engine inside the LXC container
  (`topology.json` L39-46: `saphir-av-eset`, `direct_mount: ro`; container
  package binds `/media/usb`). The bind-staleness defect is ESET-specific.

## F21 — §8.11 self-heal requirement vs current state (confirmed, static)

- `docs/plans/migration-safecor-v2.md` L176 (scenario 8.11): after a
  (re)start event the direct-mount data path "must self-heal without manual
  intervention ... a fresh full scan on the same media succeeds and
  `safecor_direct_mount` is back to READY".
- F13/F17/F19: the sshfs side self-heals (remount), but the ESET container's
  bind does NOT — a fresh scan after a disk event fails inside the container
  until the container (or domain) is restarted. The §8.11 requirement is
  therefore violated for the ESET data path. (The ClamAV/viewer paths are not
  affected — F20.)

## F22 — Field observation context (unverified relevance)

- `docs/testing/free-test-2026-12-11.md` (real hardware, branch `version-4`):
  "The analysis by antiviruses never occured" (L22) plus batch-fingerprint and
  dirty-state anomalies. NOT F12 evidence: no disk replug recorded, branch
  differs from the fix branch, and the symptoms are consistent with the
  already-confirmed boot-ordering defect (prior F1/F2) on `version-4`.
  Recorded only to note that real-hardware access exists and that
  "AV never ready"-class failures are observable in the field.

## Hypotheses status

See `hypotheses.md`. Summary: H5.1a refuted (bind alone ≠ EBUSY); H5.1b
plausible/mechanism-sound, occurrence untested; H5.2 structurally confirmed
(stale bind is the necessary outcome of a successful restart); H5.3/H5.4
confirmed.
