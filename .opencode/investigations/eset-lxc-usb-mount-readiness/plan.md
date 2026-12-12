# Plan — status

1. [done] Map `saphir-av-eset.post-install` flow → findings F1.
2. [done] Prove runlevel ordering (inittab, core-init, domu-base, grep for
   early starts) → F2. Root cause CONFIRMED.
3. [done] Rule out dependency-ordering and disk-absence hypotheses → F10, F3
   (H3, H4 rejected).
4. [done] Map mount semantics and readiness signals → F3, F6, F7.
5. [done] Map impact chain and ClamAV comparison → F8, F5.
6. [done] Resolve `Constants.USB_MOUNT_POINT` origin → F4.
7. [done] Evaluate fix options A–D against NFR-3 and new F3 evidence →
   recommendation D primary, B fallback (hypotheses.md matrix).
8. [done] Discover bind-vs-remount interaction risk → F12 (appliance item).
9. [done] Write findings.md, hypotheses.md, report.md.

Investigation COMPLETE. Remaining items are appliance validations (§6 of
report.md), not statically resolvable.