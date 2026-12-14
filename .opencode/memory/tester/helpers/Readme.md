# Tester helpers — F12 appliance validation

All scripts are **read-only** w.r.t. the system under test (no state change),
run ON the DomU `saphir-av-eset` as root (via whatever console/ssh path is
established in `../connection.md`).

| Script | Purpose | Usage | Side effects |
|---|---|---|---|
| `domu-baseline.sh` | TP-2 baseline snapshot: mount, propagation, container state, dmesg | run with no args; stdout → evidence file | none |
| `container-probe.sh` | container view probes (P2/P3): `ls`, `stat`, `odscan`, `mountinfo` | `container-probe.sh ls\|stat\|odscan\|mountinfo <arg>`; env `TIMEOUT` (default 10 s) | `odscan` starts one ESET scan of a single file (read-only on disk) |
| `watch-loop.sh` | background sampling loop during replug windows (P1/P4/P6) | `watch-loop.sh <outdir> [interval=1] [duration=120]` | writes append-only log under outdir |

Conventions:

- No secrets in any script or output.
- Every probe is timeout-wrapped so a dead FUSE mount cannot hang the test.
- Exit code != 0 means at least one probe failed; errors are printed inline.
- These are test-side helpers only; they never modify product code/config.
