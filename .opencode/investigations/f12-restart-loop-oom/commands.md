# Commands — F12 restart-loop OOM

All commands read-only, run from repo root. Outputs under `logs/`.

| ID | Command | Result | Output | Interpretation |
|----|---------|--------|--------|----------------|
| EXP-001 | `logs/parse_capture.py` on capture | SUPERSEDED | `logs/EXP-001-analysis.txt` | Parser arithmetic error (claimed 59 PIDs); discarded |
| EXP-002 | `logs/verify_counts.py` | OK | (in logs/) | Ground truth: 30 av-controller PIDs (one/cycle), 33 stacks, 31 lxc-stop, 32 lxc-start, 1 sshfs, 0 engine procs |
| EXP-003 | `logs/census_v2.py` | OK | (in logs/) | Process census: python3=94, socat=62, init=33, mosquitto=33, restart-monitor=33 |
| EXP-004 | `logs/details_v4.py` | OK | (in logs/) | Per-cycle phases: cycles 0–7 clean; 8–11 lxc-stop flood (PIDs 8467–11588); 12–29 zero-stop respawns |
| EXP-005 | `logs/blocks_v3.py` | OK | (in logs/) | 32 stack blocks each with `[lxc-start]`→`/sbin/init` pair; vchan paths all `saphir-av-eset` |
| EXP-006 | inline python re-parse (phase 2) | OK | conversation | Confirmed counts + PID timelines; no STAT/PPID/WCHAN columns, zero `defunct` ⇒ parentage/D-state unresolvable |
| EXP-007 | `grep rootfs.path` repo-wide (excl. venv/caches) | OK | conversation | Only APKBUILD L47/L129 + disabled CI action L252 touch rootfs.path; post-install never edits config |
| EXP-008 | read APKBUILD L100–162, post-install, action.yml L225–269 | OK | conversation | L136 mislabeled sed deletes rootfs.path; CI finalize step `if: false`; post-install mounts only |
| EXP-009 | `grep -niE 'restart.monitor|lifecycle|lxc|stop' docs/safecor-divergences.md` | OK (no matches) | conversation | Monitor semantics undocumented in repo ⇒ appliance-side gap (H-F unverifiable) |

Static reads (no execution): `_eea_antivirus_controller.py` (L84–113, L540–601, L680–739, L773–817), `docs/safecor-refs.md`, `av-controller.initd`, `topology.json`, `protocol.md`, security audits.
