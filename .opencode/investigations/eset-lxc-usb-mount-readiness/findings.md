# Findings — ESET LXC / USB mount readiness at boot

Investigation: `.opencode/investigations/eset-lxc-usb-mount-readiness/`
Method: static read-only analysis. Saphir `version-4` + Safecor `version-2`
(`/Users/tristanisrael/Documents/Sources/Safecor`). No appliance access.
Paths below are relative to the Saphir tree unless prefixed `../Safecor/`.

## F1 — Defect site (confirmed)

`setup/packages/saphir/saphir-av-eset/saphir-av-eset.post-install`:

- L3-4: `rc-update add cgroups` + start.
- L6-7: `rc-update add av-controller` + start.
- L11-12: appends `/tmp` bind entries to the LXC container config.
- L14-18 (comment, verbatim intent): the container's `/media/usb` LXC bind
  entry "is evaluated at container start and silently skipped when the source
  is not mounted yet (bind flag `optional`)"; "The direct-mount service brings
  /media/usb up at boot; wait for it (bounded) so the order is deterministic.
  Fail loudly if it never comes up."
- L19-32: bounded 60 s poll `grep -q " /media/usb " /proc/mounts`, then
  `exit 1` with error message.
- L34: `lxc-start -n saphir-container-eset` — reached only if the mount check
  passed.
- L37-39: sysctl tuning (after lxc-start).

Key semantics: the bind is `optional` → container CAN start without the
source, but the bind would be silently skipped for the container's lifetime.
The explicit failure is deliberate: the author preferred failing loudly over
starting a container blind to `/media/usb`.

## F2 — Runlevel ordering (ROOT CAUSE, confirmed)

- `../Safecor/setup/packages/safecor/safecor-core/domu_apkovl.tmpl/etc/inittab`:
  `::sysinit:/sbin/openrc sysinit` → `::wait:/sbin/openrc boot` →
  `::wait:/sbin/openrc default`. Strictly sequential: `default` starts only
  after `boot` completes.
- `../Safecor/.../safecor-core/domu_apkovl.tmpl/etc/init.d/safecor-core-init`
  (in `runlevels/boot/`): blocking `start()` runs
  `apk update && apk upgrade && apk add` (L34-36) → executes ALL package
  post-installs, including `saphir-av-eset.post-install`, synchronously inside
  the `boot` runlevel.
- `../Safecor/setup/packages/safecor/safecor-domu-base/safecor-domu-base.post-install:25`:
  `rc-update add direct-mount default` — the mounter is in `default`.
- `../Safecor/setup/packages/safecor/safecor-domu-base/init/direct-mount.initd`:
  `depend() { after network }`; `start()` = `modprobe fuse`,
  `mkdir -p /media/usb`, background launch of
  `/usr/lib/safecor/bin/start-direct-mount.py`. start() returns immediately;
  the mount is established later, asynchronously (see F3).
- Grep of both trees: NO competing early start of `direct-mount` anywhere.

Conclusion: during `boot`, the poll (F1 L19-32) races a service that cannot
exist yet → guaranteed 60 s timeout → `exit 1` → `lxc-start` never runs.

## F3 — Mount semantics (confirmed)

`../Safecor/python/lib/src/safecor/_direct_mount_manager.py`:

- Mount occurs when the component reaches READY (L400-407):
  `__mount_if_not_mounted()` → sshfs mount at `Constants.USB_MOUNT_POINT`.
  Event-driven (MQTT `safecor_direct_mount`), proactive, independent of disk
  presence.
- DISK_STATE events restart sshfs (L418-438 `__process_disk_events` →
  L494-557 `__restart_sshfs`): SIGKILL process group → best-effort
  `fusermount3 -u`, NO retry (L517-521: "If the unmount fails (EBUSY,
  timeout), log and proceed — the mount attempt will detect the conflict") →
  relaunch + remount.
- No mount-propagation options anywhere in the manager.

Consequence for any fix: `after direct-mount` in openrc orders against
service START, not against the mount (which arrives later on READY). Only
event-driven consumers (or bounded local checks) can reliably observe the
mount.

## F4 — Constants origin (resolved)

`Constants.USB_MOUNT_POINT = "/media/usb"` is defined in SAFECOR:
`../Safecor/python/lib/src/safecor/_constants.py:75`. Saphir
(`python/libsaphir/.../_abstract_antivirus_controller.py:68`,
`python/viewer/.../application_controller.py:156,550`) imports it from the
safecor API. No Saphir-side definition exists (earlier grep miss explained).

## F5 — ClamAV comparison (resolved: ESET-specific defect)

`setup/packages/saphir/saphir-av-clamav/saphir-av-clamav.post-install` (22
lines): usermod, log dirs, `rc-update add clamav` + start, `rc-update add
av-controller` + start, `exit 0`. NO `/media/usb` poll, NO `lxc-*`
(grep of the whole package dir: no matches for `lxc-start|lxc-attach|container`).
ClamAV talks to local `clamd`; USB readiness is handled at the Python level by
the abstract controller gate (F8). The ordering defect is unique to the ESET
container package.

## F6 — NFR-3 constraint (confirmed)

`../Safecor/docs/plans/direct-mount-event-driven.md` L25-36: cross-domain
readiness established ONLY through MQTT messages/notifications; "Polling and
retry loops are forbidden to establish the readiness of a remote component".
Scope note L34-36: local state checks (e.g. `System.is_usb_mountpoint_ready()`
reading `/proc/mounts`) are OUT OF SCOPE of NFR-3. Plan status: implemented,
hardware validation pending.

## F7 — Readiness API (confirmed)

`../Safecor/python/lib/src/safecor/_system.py`:
- L960-966: `is_usb_mountpoint_ready()` — local `/proc/mounts` check.
- L1015-1032: `on_usb_mountpoint_ready(callback)` — event-driven registration.
Open item: whether the callback fires immediately when the mountpoint is
ALREADY ready at registration time (matters for controller restarts in
option D) — not verifiable statically without reading the full implementation;
flag for implementation.

## F8 — Impact chain (confirmed)

- `_eea_antivirus_controller.py` L295-307: `__ping_eea` polls `lxc-info`
  every 0.5 s FOREVER; sets `__engine_ready` only on `RUNNING`.
- L39-43: analysis errors `"The component is not ready."` while not ready.
- `_abstract_antivirus_controller.py` L198-229: `__usb_ready` gate via
  `System().on_usb_mountpoint_ready()`; L344-365: `__check_component_ready`
  requires `__usb_ready and _engine_is_ready()`.
- `setup/packages/saphir/saphir-av-eset/scan-file.sh`: plain
  `lxc-attach ... odscan` — needs the running container.

Chain: no container → `__ping_eea` never sees RUNNING → engine never READY →
every analysis returns "The component is not ready."

## F9 — Volatility (confirmed)

DomU rootfs is volatile, re-created from OFF every boot
(`../Safecor/docs/.../system-workflow.md` L9, L88) → the defect recurs on
EVERY boot, not intermittently.

## F10 — Dependency ordering is NOT the bug (rejected hypothesis)

`saphir-av-eset/APKBUILD:10` depends on `saphir-container-eset`; the
container post-install mounts squashfs+overlay at INSTALL time
(`/mnt/rootfs`, `/mnt/merged`, L21-34). Install order is correct; the defect
is runtime START ordering (F2).

## F11 — Design record contradictions (confirmed)

- `docs/plans/migration-safecor-v2.md:146` (Phase 4.2): assumed
  `direct-mount` is up "before app-package install" — FALSE per F2.
- L187: flags the silent-skip bind as High (boot) risk.
- L210: Phase 4 marked "✅ done" with "4 open items for appliance validation".
- `docs/architecture/configuration-management.md` L181, L196-197: documents
  the 60 s wait as intended behavior (must be updated with any fix).

## F12 — NEW: container bind vs. mount restart interaction (unverified)

The container's `/media/usb` bind is established at `lxc-start` (F1 comment).
The manager restarts sshfs at `/media/usb` on EVERY disk event (F3). Two
possible interactions, neither statically resolvable:

1. A live bind may hold a reference making `fusermount3 -u` fail EBUSY
   (the manager code explicitly anticipates EBUSY at L520-521).
2. If the remount succeeds (e.g. lazy detach), a non-propagated bind in the
   container references the OLD superblock → stale/dead view inside the
   container.

This applies to ANY fix that starts the container once at boot (options A, B,
and start-once variants of D), and to the original design intent. Requires
appliance validation. If confirmed, the ESET-over-sshfs design needs either
bind propagation flags, container restart on remount, or a different mount
strategy — a larger redesign than the boot-ordering fix.

## Hypotheses status

| ID | Hypothesis | Status | Evidence |
|----|-----------|--------|----------|
| H1 | Runlevel ordering: post-install (boot) vs direct-mount (default) | CONFIRMED | F1, F2 |
| H2 | 60 s timeout merely too short | REJECTED as primary (mounter not running at all during boot; timeout length irrelevant). May be secondary on hardware where mount takes >60 s after direct-mount starts — open item | F2, F3 |
| H3 | Package dependency ordering wrong | REJECTED | F10 |
| H4 | Mount requires a disk present at boot | REJECTED (mount proactive, disk-independent) | F3 |
| H5 | Bind staleness / EBUSY on disk-event remount breaks a started container | UNTESTED (appliance needed) | F12 |