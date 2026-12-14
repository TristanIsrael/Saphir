# System Under Test — F12 appliance validation (issue #172)

**Test assignment**: baseline validation of F12 failure modes BEFORE any fix
(`.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md` §6).

## Target

Saphir sheep-dip appliance on the Safecor multi-VM (Xen) platform:

- **Dom0**: Saphir Dom0 (Safecor orchestrator, Xen host).
- **DomU `saphir-av-eset`**: Alpine DomU with `direct_mount: ro` — receives
  `/media/usb` via sshfs over vchan/SFTP served by `sys-usb`
  (`DirectMountManager` in `safecor-lib`).
- **LXC container `saphir-container-eset`** (Debian, overlay rootfs `/mnt/merged`)
  inside that DomU: ESET odscan engine. Its `/media/usb` bind is declared in
  `saphir-container-eset/APKBUILD` L124:
  `bind,optional,create=dir,noexec,nodev,nosuid` — **no propagation token**
  (investigation F15). Container is started lazily by
  `EeaAntivirusController.__start_eea_container` on first
  `on_usb_mountpoint_ready` (F17, commit f037135).

## Defect under validation (F12, issue #172)

`DirectMountManager.__restart_sshfs` (Safecor `_direct_mount_manager.py`)
restarts the sshfs mount at `/media/usb` on every DISK_STATE event:
SIGKILL process group → best-effort `fusermount3 -u` (single attempt,
10 s timeout, EBUSY → log + proceed) → relaunch + remount (success judged by
process liveness only). The container's bind is created once at `lxc-start`
and never re-established. Expected failure modes (static analysis, unverified
on hardware):

- **H5.2 stale bind** (replug between scans): restart succeeds → container
  keeps referencing the old (dead) superblock → stale/dead view inside the
  container while host sees the new mount.
- **H5.1b EBUSY window** (replug during active odscan): odscan holds open FUSE
  handles through the bind → `fusermount3 -u` may fail EBUSY → manager proceeds
  anyway → possible mount stacking (F14, untested).

## Components involved

| Component | Role in test |
|---|---|
| `sys-usb` DomU | owns physical USB, serves SFTP over vchan |
| `saphir-av-eset` DomU | sshfs client at `/media/usb`; runs LXC container |
| `saphir-container-eset` | odscan via `scan-file.sh` (`lxc-attach ... odscan ...`) |
| `saphir-gui` DomU | drives analysis via MQTT (`saphir/analysis/request`) |
| DirectMountManager | restarts sshfs on disk events (the actor under observation) |

## Access model (from platform docs)

- Dom0 → DomU: `xl console` (orchestrator); debug mode provides tty tunnels.
- No business-domain NIC in production topology (`vif=[]`); test access path
  documented in `connection.md` (once established).

## Test repo state

Saphir branch `fix/sshfs-remount-lxc-bind` (HEAD d2e17a1 incl. f037135) is the
code baseline named in the investigation. **Must verify what is actually
installed on the appliance** — do not assume.
