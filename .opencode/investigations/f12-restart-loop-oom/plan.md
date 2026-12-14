# Plan — F12 restart-loop OOM

1. [DONE] Phase 1: parse `ps ax` capture (`docs/testing/free-test-sshfs-remount-lxc-bind.md`); census processes; per-cycle phase analysis. (EXP-001 parser buggy → EXP-002 `verify_counts.py` ground truth: 30 av-controller PIDs, 33 stacks.)
2. [DONE] Phase 1: pin controller code facts in `_eea_antivirus_controller.py` (flap guard, tolerant stop, bounded start, ping loop, insurance restart).
3. [DONE] Phase 2: incorporate field data (manual-start trigger, lxc-stop failure, mount-independence); refute H-C as trigger.
4. [DONE] Phase 2: container packaging/layout analysis (APKBUILD, post-install, topology, protocol.md, security audits SPH-202/213).
5. [DONE] Phase 2: capture structure re-read (lxc-stop timeline: 3 early → flood of 28 → zero; snapshot-vs-trace caveat).
6. [DONE] Phase 2: verify container-config lifecycle → APKBUILD L136 mislabeled sed deletes `lxc.rootfs.path` added at L129; CI fix disabled (`if: false`); post-install never edits config ⇒ shipped config has no rootfs (H-H primary).
7. [DONE] Revise report.md / hypotheses.md / findings.md; write objective/plan/commands.
8. [BLOCKED on appliance] Confirm H-H: config content, LXC rootfs resolution, lxc-stop exit code, PPID/STAT dump, dmesg OOM, restart-monitor source.
