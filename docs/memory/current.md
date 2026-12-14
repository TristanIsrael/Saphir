# Current Memory — Active Work & Recent Fixes

> **Last updated**: 2026-12-14 (chroot approach abandoned + lesson synthesized; Phase 2 gating recorded for #174; F12 fix #172 still in review)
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

## F12 — Container Bind vs. Mount Restart (FIX PUSHED — IN REVIEW)

**Status**: Issue #172 **In review** (Saphir Kanban). Fix pushed; **not resolved** — appliance end-to-end validation outstanding, and a restart-loop → OOM failure was observed on the appliance after deployment (see below). Full detail, deferred findings and open items in `unresolved.md`.

**Confirmed**: sshfs restart at `/media/usb` by Safecor `DirectMountManager` stale-binds the LXC mount in `saphir-container-eset` — no self-heal.

**Fix (mechanism M1**, design `.opencode/plans/f12-container-restart-sync.md`): Safecor publishes MQTT `system/direct-mount/state` with a mount generation after every remount; Saphir EEA controller restarts the container on generation mismatch (force-stop → bounded `lxc-stop` → #171 lazy-start path), with coalescing, flap guard ≥3/60 s → sticky ERROR + gate closed (P1), Q1 gate deferral, Q4 epoch, insurance restart on API re-ready.

**Pushed**: Saphir `fix/sshfs-remount-lxc-bind` — `b33e484` (fix + 29 tests), `1dc8356` (container-eset APKBUILD build hygiene). Safecor `version-2` — `9ede31f` (publish + remount API + 17 tests).

**Verification**: Saphir GUI suite 590 passed/1 xfailed/2 subtests, viewer 90 passed, EEA files 48 passed, ruff clean (pre-existing FA102 only); Safecor 17/17 new tests, zero regressions; new-code coverage 100% (169/169). Security audit APPROVED with 4 INFO notes (SEC-172-001…004, tracked open). Review: REQUEST_CHANGES, only P1 fixed; M1/L1/P2–P7 deferred (tracked in `unresolved.md`).

**⚠ Restart-loop → OOM observed on the appliance**: after deploying the fix, domain `saphir-av-eset` entered a non-converging container restart loop exhausting memory (field capture: 33 parallel domain stacks, 30 controllers, ~31 `lxc-stop` + ~32 `lxc-start`, zero ESET engine processes; manual `lxc-start` triggers it; independent of mount status). Probable primary cause: the packaged container config **ships without `lxc.rootfs.path`** (mislabeled sed at the old APKBUILD L135–136; the CI step that would set it is disabled) — **probable, not confirmed**; trigger: out-of-band manual `lxc-start`; several confirmed controller amplifiers (per-process flap guard lost on respawn, tolerated stop failures, no stop escalation). The harmful sed was removed in the working tree (uncommitted APKBUILD change); the controller-side fixes are **not** implemented. Investigation: `.opencode/investigations/f12-restart-loop-oom/`; evidence capture: `docs/testing/free-test-sshfs-remount-lxc-bind.md`. Open items in `unresolved.md`.

---

## Issue #174 — ESET Security Debt Reduction (Phase 1 done; Phase 2 GATED)

**Status**: Phase 1 (decision + phased plan) committed 2026-12-14 as `9d709e6` — audit grouped under `docs/security/audits/security-2026-12-09/` + `security-debt-reduction-plan.md`. Issue #174 open, status Ready (Saphir Kanban). Plan: SPH-201 (non-root `svc-eset` controller + doas allowlist of 9 wrappers, Phase 2), SPH-202 (container hard constraints, Phase 3), conditional non-root `odscan` (Phase 4, gated on A1 experiment).

**Gating decision (user, 2026-12-14)**: Phase 2 will be started **only after** (a) the user has validated the in-progress LXC container changes (the #172 workstream, incl. the restart-loop-oom fixes above) and (b) the user has access to the system under test (Safecor appliance). Until both conditions hold, **no Phase 2 work** is to be started.

---

## Issue #173 — LXC-Dependent Package Build Blocked in Docker Desktop on macOS (CONFIRMED)

**Status**: Validated 2026-12-13. No code fix; build-environment constraint.

**Finding**: The Docker Desktop LinuxKit kernel (`7.0.14-linuxkit`) lacks the `clone3` syscall (ENOSYS on x86_64 and aarch64). LXC 7.0 requires `clone3` to spawn containers → **no LXC container can start** in the `saphir-dev` Docker container on macOS. This blocks `abuild -r` of any package whose `build()` invokes `lxc-start` (currently `saphir-container-eset`).

**Resolution**: Build LXC-dependent packages on a real Linux host/VM with a standard kernel (the `saphir-container-eset` APKBUILD header already recommends this). Production Safecor appliance is unaffected.

**Evidence**: Investigation `lxc-start-docker` (EXP-001..014, 14 experiment logs) — workspace since deleted from `.opencode/investigations/`; the durable findings are preserved in `lessons-learned.md` §"LXC Cannot Start in Docker Desktop on macOS" and `docs/development/building.md` §2.3. Unverified workaround (older LXC with `clone()` fallback) tracked in `unresolved.md`.

**Contradiction (RESOLVED 2026-12-14, coordinator)**: §2.3 never existed in HEAD — it is part of the uncommitted working-tree diff of the in-progress #173 workstream (same workstream as the APKBUILD and `setup/docker` changes). The working-tree §2.3 already carries the validated constraint warning block (clone3 ENOSYS on Docker Desktop macOS LinuxKit; no LXC container can start there; build on a regular Linux VM; cross-references this memory). Coordinator also fixed within that uncommitted text: the evidence line no longer cites the deleted `lxc-start-docker/` workspace, and the §4.4 cross-reference anchor was corrected. The §2.3 commit is pending with #173.

---

## Related Official Documentation (authoritative — do not duplicate here)

- [`../architecture/configuration-management.md`](../architecture/configuration-management.md) §4 — post-install actions table + "ESET container lazy start" key point (already updated).
- [`../architecture/components/antivirus-controllers.md`](../architecture/components/antivirus-controllers.md) — `EeaAntivirusController` reference.
- [`../plans/migration-safecor-v2.md`](../plans/migration-safecor-v2.md) Phase 4.2 + §7 risk row — superseded note for the bounded-wait strategy.
- [`../development/building.md`](../development/building.md) §4 — CI pipeline (detect-changes, force flags).
