# Commands executed — F12 investigation

All operations were read-only (file reads, greps, git log, directory listings).
No dynamic experiments were run (no appliance/Linux target available; macOS
host). Full outputs were inspected in-session; key excerpts are cited in
`findings.md` with file:line references.

| # | Command (abridged) | Purpose | Result |
|---|--------------------|---------|--------|
| 1 | `ls .opencode/investigations/eset-lxc-usb-mount-readiness/`; `git branch --show-current; git log --oneline -3` | Prior workspace state; current branch | Branch `fix/sshfs-remount-lxc-bind`, HEAD d2e17a1 (contains f037135) |
| 2 | grep `F12` in prior investigation; read `findings.md` (prior) | Reuse F1–F12 evidence base | F12 + H5 located; prior method = static, no appliance |
| 3 | read `docs/memory/unresolved.md`; grep `docs/memory/lessons-learned.md` | Memory entries F12 / restart behavior | F12 OPEN entry; restart-behavior lesson confirmed |
| 4 | read `../Safecor/python/lib/src/safecor/_direct_mount_manager.py` (full, 735 lines) | Restart flow, mount opts, propagation, EBUSY | F13, F14, F18 |
| 5 | read `python/libsaphir/src/libsaphir/_eea_antivirus_controller.py` (full) | Lazy start, idempotency, scan path | F16, F17 |
| 6 | `find setup/packages/saphir/saphir-container-eset saphir-av-eset -type f`; read container APKBUILD + post-install; read av-eset post-install | Bind declaration, lifecycle | F15, F16, F17 |
| 7 | read `../Safecor/.../safecor-domu-base/scripts/setup-direct-mount.sh`, `init/direct-mount.initd`, `safecor-domu-base.post-install`, `scripts/start-direct-mount.py`; grep propagation tokens in domU-base | DomU mount setup, propagation absence | F13, F15 |
| 8 | read `../Safecor/python/lib/src/safecor/_system.py` L940-1032 | Mount watcher semantics | F19 |
| 9 | grep `8.11` in `docs/plans/migration-safecor-v2.md`; read `scan-file.sh`; `git diff --stat HEAD~1` | Self-heal requirement; scan path; branch state | F21, F16 |
| 10 | grep `lxc.mount.entry\|propagation\|rshared\|rslave` in Saphir `setup/ python/ docs/` and `lxc.mount.entry` in Safecor | Propagation config anywhere | None found (only the two known bind entries + venv noise) → F15 |
| 11 | grep `lxc-stop\|lxc-start\|lxc-destroy` in `setup/ python/` | Container restart hooks | None in product code except controller lazy start → F17 |
| 12 | read ADR 0019; grep emulator-plan for lxc/container/domu; grep Dockerfile/create-dev-image for lxc/fuse/sshfs; read `docker-shell-privileged.sh` head | Validation-means inventory | Emulator: no LXC/sshfs surface; Docker dev image: no lxc/fuse/sshfs |
| 13 | grep DEVMODE def (`libsaphir/_constants.py:3`); read `docs/testing/free-test-2026-12-11.md` | DEVMODE scope; field observation | DEVMODE skips watcher+container; free-test noted as context only (F22) |
| 14 | read `av-controller.initd`, av-eset APKBUILD deps, safecor-container-debian APKBUILD | Service/runtime deps | av-controller runs in DomU; lxc dep unpinned |

Exit statuses: all commands completed successfully (exit 0). No failed
experiments to report.
