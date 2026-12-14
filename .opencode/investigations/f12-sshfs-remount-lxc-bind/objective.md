# Objective — F12: sshfs restart at /media/usb vs LXC bind mount in saphir-av-eset

**Investigation ID**: f12-sshfs-remount-lxc-bind
**Issue**: TristanIsrael/Saphir#172 (bug, In Progress); builds on #171 and
prior investigation `.opencode/investigations/eset-lxc-usb-mount-readiness/` (F12, H5).

## Problem statement

When Safecor's `DirectMountManager` restarts the sshfs mount at `/media/usb`
on every DISK_STATE event (SIGKILL process group → best-effort
`fusermount3 -u` → relaunch + remount), what happens to the
`saphir-container-eset` LXC container, whose `/media/usb` bind was established
once at `lxc-start` (bind flag `optional`, lazy start from commit f037135)?

Two hypothesized failure modes (neither was statically resolvable in the prior
investigation):

1. **EBUSY scenario**: the live bind holds a reference → `fusermount3 -u`
   fails EBUSY → subsequent mount conflicts with the stale mount.
2. **Stale bind scenario**: unmount/remount succeeds → the container's
   non-propagated bind keeps referencing the OLD superblock → stale/dead view
   inside the container while the host sees the new mount.

## Scope

- Static, read-only analysis of: Safecor `_direct_mount_manager.py`,
  `safecor-domu-base` (initd/post-install/scripts), Saphir
  `saphir-container-eset` + `saphir-av-eset` packaging,
  `_eea_antivirus_controller.py`, Safecor `System.on_usb_mountpoint_ready`.
- Inventory of dynamic-validation means (report only; no destructive ops).
- Fix-direction recommendations with trade-offs + appliance test plan.

## Out of scope

- Any code/packaging/memory modification (read-only investigation).
- Running dynamic experiments (no appliance access from this host; macOS).

## Environment

- Saphir: `/Users/tristanisrael/Documents/Sources/Saphir`, branch
  `fix/sshfs-remount-lxc-bind` (HEAD d2e17a1, contains f037135 lazy start).
- Safecor: `/Users/tristanisrael/Documents/Sources/Safecor` (read-only ref).
- Target: Alpine DomU `saphir-av-eset` (`direct_mount: ro`, topology.json L45),
  LXC container `saphir-container-eset` (Debian, overlay rootfs `/mnt/merged`).

## Constraints

- Read-only on product code and `docs/memory/*`.
- Observations / interpretations / hypotheses kept strictly separated.
