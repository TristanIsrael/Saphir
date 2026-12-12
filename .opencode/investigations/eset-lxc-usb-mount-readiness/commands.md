# Commands log

No appliance access; all evidence is static analysis via read-only
`grep`/`glob`/`read` over the two local checkouts. Outputs were analyzed
inline (no raw log capture); every claim is anchored to file:line citations
recorded in `findings.md` (F1–F12), which is the traceable evidence index.

Principal searches/reads (reconstructable from findings.md citations):

- Read `setup/packages/saphir/saphir-av-eset/saphir-av-eset.post-install`
  (full, 41 lines) → F1.
- Read `../Safecor/.../domu_apkovl.tmpl/etc/inittab`,
  `safecor-core-init`, `safecor-domu-base.post-install`,
  `direct-mount.initd` → F2.
- Read `../Safecor/python/lib/src/safecor/_direct_mount_manager.py`
  L395-469, L494-563; grep `def __restart_sshfs|fusermount|umount` → F3, F12.
- Grep `USB_MOUNT_POINT` in both trees → F4.
- Read `saphir-av-clamav.post-install`; grep `lxc-start|lxc-attach|container`
  in `saphir-av-clamav/` → F5.
- Read `../Safecor/docs/plans/direct-mount-event-driven.md` L20-44 → F6.
- Read `docs/plans/migration-safecor-v2.md`,
  `docs/architecture/configuration-management.md` (relevant lines) → F11.

Exit statuses: all tool calls succeeded (no failures to record).