# Test environment — F12 baseline validation

## Purpose

Baseline (pre-fix) execution of the appliance validation plan in
`.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md` §6, for issue
TristanIsrael/Saphir#172. Establishes which failure mode occurs in practice
(stale bind vs EBUSY window) and the exact container-side symptoms, so a future
fix can be validated against observed baseline.

## Preconditions (verify before each run)

1. Appliance reachable (see `connection.md`).
2. DomU `saphir-av-eset` running; container `saphir-container-eset` RUNNING
   (`lxc-info -n saphir-container-eset`).
3. USB disk inserted and mounted: host `/media/usb` shows the disk label dir;
   `findmnt -o TARGET,PROPAGATION,OPTIONS /media/usb` shows a `fuse.sshfs`
   mount.
4. Known test file available on the disk (for container-side `ls`/odscan probes).
5. Observation commands available (see `helpers/`).

## Evidence conventions

- Raw outputs: `results/<run-id>/` — one file per observation point, named
  `<timestamp>-<host>-<probe>.txt`.
- Every command recorded verbatim in the run log with exit status.
- No secrets in any file.

## Run log

| Run | Date | Branch/state | Outcome |
|---|---|---|---|
| f12-20261212-1550 | 2026-12-12 | pre-fix baseline (issue #172) | BLOCKED — host `saphir` reachable (tailnet) but SSH auth for `admin` fails; no credentials available. See `results/f12-20261212-1550-blocked.md` |
