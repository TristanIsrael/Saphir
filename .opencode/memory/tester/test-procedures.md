# Test procedures — F12 appliance validation

## Procedures index

| ID | Procedure | Status |
|---|---|---|
| TP-1 | Appliance reachability + auth check | defined, auth blocked (see connection.md) |
| TP-2 | DomU/container/mount baseline snapshot | defined, needs connection |
| TP-3 | Scenario A/B/C execution | defined in scenarios/f12-baseline.md |
| TP-4 | Evidence capture + run log | defined below |

## TP-2 — Baseline snapshot (read-only)

Run on DomU `saphir-av-eset` (via `helpers/domu-baseline.sh` once connection
works):

```sh
hostname; uname -a
lxc-info -n saphir-container-eset 2>&1 || lxc-ls -f 2>&1
findmnt -o TARGET,PROPAGATION,OPTIONS,FSTYPE /media/usb
grep -E ' /media/usb| /media ' /proc/self/mountinfo
lxc-attach -n saphir-container-eset -- grep media /proc/self/mountinfo
lxc-attach -n saphir-container-eset -- ls -la /media/usb/
dmesg | tail -50
```

All output to `results/<run-id>/baseline-*.txt`.

## TP-4 — Evidence capture conventions

- Run id: `f12-YYYYMMDD-HHMM` (UTC).
- Directory: `results/<run-id>/`.
- Files: `<seq>-<probe>-<host>.txt`, e.g. `03-p2-container-mountinfo-domu-eset.txt`.
- Each file starts with: command line, UTC timestamp, exit status.
- Long-running captures (manager log tail, dmesg follow) run in background
  during replug windows, saved to `results/<run-id>/watch/`.
- Never paste large logs into reports; reference paths.

## Helper scripts

See `helpers/` (documented in `helpers/Readme.md` once created):

- `domu-baseline.sh` — TP-2 snapshot (read-only).
- `container-probe.sh` — container view probes (P2/P3).
- `watch-loop.sh` — background observation loop during replug windows.
