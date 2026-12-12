# Current Memory — Active Work & Recent Fixes

> **Last updated**: 2026-12-12
> **Scope**: Recent verified changes, active issues, and immediate follow-ups.
> **Rule**: Facts here are verified (code inspection, tests, investigation). Open items live in `unresolved.md`.

## Issue #171 — ESET Container Lazy Start (RESOLVED)

**Status**: Delivered (commit f037135 on branch `fix/eset-container-startup`)

**Problem**: `saphir-av-eset.post-install` ran a bounded 60 s poll for `/media/usb` inside the **boot** runlevel, but the mounter (`direct-mount`) only runs in the **default** runlevel, which starts strictly after `boot` completes. The wait always expired → `exit 1` → `lxc-start` never ran → the ESET engine never became READY. Because DomU rootfs is volatile (rebuilt every boot), this recurred on **every** boot.

**Solution (Option D — controller-driven lazy start)**: The bounded wait and one-shot `lxc-start` were removed from the post-install. `EeaAntivirusController` (libsaphir) now registers `System().on_usb_mountpoint_ready(callback)` and starts the container via an idempotent, lock-guarded `lxc-start` when the mount point becomes available; a state-driven bounded readiness ping loop then drives the component to READY. Verified in source: `_eea_antivirus_controller.py` (`__on_usb_mountpoint_ready` → `__start_container_guarded` → `__start_eea_container`), and the post-install now only does `rc-update`/sysctl.

**Investigation**: `.opencode/investigations/eset-lxc-usb-mount-readiness/` (facts F1–F12 in `findings.md`; option matrix in `hypotheses.md`; report in `report.md`).

**Validation**: pytest 561 passed + 19 new lazy-start tests (`python/gui/tests/test_eea_container_lazy_start.py`), ruff clean, Security verdict APPROVED (SEC-001..004 resolved).

**Package impact (verified against APKBUILDs)**: `saphir-lib` 2.0-r1 (pkgrel=1), `saphir-av-eset` 1.1-r1 (pkgrel=1). Consumers (`saphir-gui`, `saphir-av-clamav`) pick up libsaphir via the non-versioned dependency.

**CI reserve**: The `detect-changes` job in `.github/workflows/build-all.yml` maps only `[saphir]="setup/packages/saphir/saphir"` — sub-package changes do not trigger auto-rebuilds. Use `workflow_dispatch` with `force-saphir-lib` / `force-saphir-av-eset`.

**Backlog (security)**: SEC-006/SEC-007 (informational) referenced in the issue #171 comment; tracked for future hardening — see `unresolved.md`.

---

## Unresolved — F12 (Container Bind vs. Mount Restart Interaction)

**Status**: OPEN — requires appliance validation. Full detail in `unresolved.md`.

**Summary**: The container's `/media/usb` bind is established at `lxc-start`, but `DirectMountManager` restarts sshfs at `/media/usb` on every disk event. Either EBUSY on unmount or a stale (non-propagated) bind referencing the old superblock is possible — neither statically resolvable. Affects any start-once approach including the current fix. Follow-up: issue #171.

---

## Related Official Documentation (authoritative — do not duplicate here)

- [`../architecture/configuration-management.md`](../architecture/configuration-management.md) §4 — post-install actions table + "ESET container lazy start" key point (already updated).
- [`../architecture/components/antivirus-controllers.md`](../architecture/components/antivirus-controllers.md) — `EeaAntivirusController` reference.
- [`../plans/migration-safecor-v2.md`](../plans/migration-safecor-v2.md) Phase 4.2 + §7 risk row — superseded note for the bounded-wait strategy.
- [`../development/building.md`](../development/building.md) §4 — CI pipeline (detect-changes, force flags).
