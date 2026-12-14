# Plan — F12 investigation

1. [done] Read prior investigation (`eset-lxc-usb-mount-readiness` F1–F12) and
   memory entries (`unresolved.md` F12, `lessons-learned.md`).
2. [done] Static analysis: Safecor `DirectMountManager` (full restart flow,
   mount options, propagation, EBUSY handling) → F13, F14, F18.
3. [done] Static analysis: domU-base setup (`direct-mount.initd`,
   `setup-direct-mount.sh`, post-install) → F13, F15.
4. [done] Static analysis: Saphir container packaging (APKBUILD bind entry,
   post-install, lifecycle) + `saphir-av-eset` (post-install, scan-file.sh) +
   `_eea_antivirus_controller.py` (lazy start, idempotency) → F15, F16, F17.
5. [done] Static analysis: `System.on_usb_mountpoint_ready` semantics → F19.
6. [done] Hypothesis assessment (EBUSY / stale bind): what is statically
   determinable vs dynamic → `hypotheses.md`.
7. [done] Validation-means inventory (appliance, Docker dev env, Safecor
   emulator, DEVMODE, minimal FUSE repro) → report §5.
8. [done] Report with fix directions, trade-offs, recommendation, appliance
   test plan → `report.md`.

Remaining (requires appliance access, out of scope here): the dynamic test
plan in `report.md` §6 to confirm occurrence/aftermath of each mode.
