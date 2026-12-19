# Current Memory — Active Work & Recent Fixes

> **Last updated**: 2026-12-19 (feat/batch-analysis lot-based pipeline — commits 0ef7769..830419f pushed; review verdicts APPROVE; deferred follow-ups tracked in issue #179; P3 open)
> **Scope**: Recent verified changes, active issues, and immediate follow-ups.
> **Rule**: Facts here are verified (code inspection, tests, investigation). Open items live in `unresolved.md`.

## Batch Analysis P2 — Lot-Based Pipeline Wired into the GUI (pushed, reviewed)

**Status**: Branch `feat/batch-analysis`, commits pushed: `0ef7769` → `a7ec2e9` → `830419f` (range ab7ed04..830419f). Consolidated 2026-12-19.

**Delivered**:
- `0ef7769` — libsaphir batch lifecycle enums (`FileFingerprinting`, `FileFingerprintError`, `FileAnalysisRequested`; **append-only** `_enums.py` additions) + `_on_analysis_requested` hook in `_abstract_antivirus_controller.py` (2 files, +13 lines).
- `a7ec2e9` — GUI pipeline wiring: new `lot_planner.py`, `batch_orchestrator.py`, `batch_analysis_bridge.py`; reworked `application_controller.py`, `analysis_controller.py`, `file_queue.py`, `queue_list_model.py`, `AnalysisPanel.qml`; dead QML singleton `Enums.qml` deleted (also removed from `qmldir`); `fr.ts` updated. 19 files, +5582/-90.
- `830419f` — docs/governance: ADR-0020 formatting sync, `building.md`, versioning governance rule (see `decisions.md`), memory index.

**Verification** (observed): full suite **798 passed / 1 xfailed / 6 subtests / 0 errors**. Reviewer verdicts: final **P2 APPROVE**; N6-R1-B delta **APPROVED** with independent negative verification.

**Package/version impact**: `saphir-gui` bumped 4.1 → **4.2** (`APKBUILD` pkgver=4.2, pkgrel=0), `__init__.py` `__version__ = "4.2.0"` — coherent per the branch-start timing rule in `decisions.md` (no duplication of the rule there).

**Tracking**: Issue **#179** — tracking comment posted (issuecomment-7870059398) listing deferred/accepted follow-ups: N-3, MEDIUM-2, N-4, N-1a, N6-F2, N6-R1-C, LOW-2/3/4, test gaps TG-1/2/3, N6-R1-B-1/2. **libsaphir coverage 81%** (<85% threshold, pre-existing gap) — accepted with tracking. Open P3 items in `unresolved.md`.

## AV Engine Capabilities (appliance probes, 2026-12-18) — Consolidated

**Status**: Two non-destructive appliance investigations completed and consolidated on 2026-12-18. Facts recorded in `lessons-learned.md` (ESET odscan/lslog; ClamAV clamdscan; lxc-attach argv envelope) and `unresolved.md` (ESET license stability; ESET rc-semantics reconciliation pending SPH-101; timing limitations). No source/config/ADR change was made. The two investigation workspaces are retained as the re-runnable probe artifacts for post-P1 appliance validation (see `index.md`).

**Sources**:
- `.opencode/investigations/av-engine-capabilities/report.md` — T1–T7 capability probes (saphir-av-eset + saphir-av-clamav DomUs). Workspace retained (re-runnable scripts + logs) for post-P1 appliance validation.
- `.opencode/investigations/batch-probe-q12-t7/report.md` — Q12 ClamAV batch attribution/throughput + T7 lxc-attach argv envelope. Workspace retained (probe_a.py, probe_b.sh + logs) for post-P1 appliance validation.

**Key facts (verified on appliance)**:
- ESET odscan accepts N file paths OR a directory; directory target works (rc=10) but is ~3.8× slower than the 8.45 s / 192-file batch baseline.
- ESET odscan stdout = JSON header only (~59 bytes); per-file results exist ONLY in ods logs via lslog AFTER scan completion. No mid-scan progress available.
- ClamAV clamdscan supports `--file-list`, `--multiscan`, `--stdout`, `--no-summary`; rc=0/1/2 (clean/detection/error); per-path attribution confirmed.
- ClamAV batch is I/O-bound: 64-file batch ~1.2× faster than sequential (no startup amortization like ESET's ~7×). Do NOT claim ClamAV wall-clock speedup.
- lxc-attach argv envelope: DomU ARG_MAX=131072, container=2097152; safe lot ≤64 paths × ≤150 chars (~9.7 KB, ~13× margin). ADR-0020 lot≤64 assumption validated.
- ClamAV tolerates damaged archives (rc=0); ESET signals them (rc=10) → consensus (infected if ANY engine flags) preserved.
- Permissions: root-copied files (0750 root:root) → ClamAV "Access denied" rc=2; chmod 644 fixes. USB product files (0770 1002:safecor) are readable. Test corpora must be chmod 644.
- Reliable backgrounding: host-side `nohup lxc-attach ... &` (inner nohup does NOT survive).

**ADR-0020 line-33 open probes** (ClamAV attribution, T7 ARG_MAX envelope): ANSWERED; amendment already applied to the ADR (lines 34–37, commit 630379a) — see `unresolved.md` "ADR-0020 Open Probes". No further ADR change pending.

**Contradiction flagged (not resolved)**: The existing security audit (SPH-101) and `_eea_antivirus_controller.py` map odscan **rc=10 → FileClean** ("incomplete scan"). The new probes observed rc=10 on directory targets with NotScanned objects and on damaged archives, and observed **rc=1** for EICAR detection with auto-clean ("Cleaned by deleting"). The audit's Q-A1 open item ("confirm rc=10 = incomplete and rc=1 = malware") is partially addressed: rc=1 IS observed as a detection signal; rc=10 is still ambiguous (could be incomplete OR not-scanned-damaged). This tension is recorded in `unresolved.md` and must be reconciled before any SPH-101 remediation; it is NOT silently overwritten.

---

## Issue #171 — ESET Container Lazy Start (RESOLVED)

**Status**: Delivered (commit f037135 on branch `fix/eset-container-startup`) — consolidated 2026-12-18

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

## Appliance Reliability Investigations (2026-12-16/17) — Completed, not yet remediated

Three read-only appliance investigations completed 2026-12-16/17. All three are tracked in git (staged for commit) and are the evidence base for open remediation items; none has produced a code fix yet.

**1. `direct-mount-starting-no-ready`** (2026-12-16, COMPLETED) — `safecor_direct_mount` stuck in `"starting"`, no USB disk ever mounted. **Root cause CONFIRMED**: the `sys-usb` `direct_mount` controller process (PID 2631) **died during the eset channel startup** (last log 17:42:01.763, MQTT disconnect 17:42:03, `rc-service` = crashed); both READY paths (boot-thread + 5 s supervisor) run inside that process and died with it; the retained `"starting"` is a stale message from a dead publisher. No respawn mechanism exists (openrc one-shot; restart-monitor only handles `restart_domain`). **Exact cause of the controller inaction NOT identified** (forensic gaps — report §7). Evidence: `.opencode/investigations/direct-mount-starting-no-ready/` (findings, report in French, EXP-001..014 logs). Open items in `unresolved.md`.

**2. `analysis-stall-mount-failure-20261217`** (2026-12-17, COMPLETED, two independent CONFIRMED causes + one shared trigger) — USB analysis froze after ~500 files while both AV domains had dead `/media/usb` mounts. **Confirmed**: analysis window full 8/8 with 3 fingerprint requests to the new sys-usb instance receiving zero responses (no timeout exists on fingerprint/analysis requests — `analysis_controller.py`); ESET mount dead (`Socket not connected`) + LXC RUNNING with **stale bind-mount** (matches #172/F4, DMM remount loop failing every ~3–4 s); ClamAV sshfs **hung in D-state** blocked in `unix_stream_read_generic` over a dead vchan ring — watchdog never fires because the process never exits (#280 motif, hung variant). Trigger: manual sys-usb reboots during a #290 zram validation session (Tailscale, 8 reboots). Evidence: `.opencode/investigations/analysis-stall-mount-failure-20261217/`.

**3. `clamav-sshfs-df-hang`** (2026-12-18, COMPLETED) — `df /media/usb` hangs inside `saphir-av-clamav` only. Root-cause status: **PROBABLE** — transport mechanism source-confirmed; memory-pressure trigger **REFUTED** (Phase 2 §13); the hang itself was not directly observed. Phase 2 was an authorized, bounded, self-cleaning instrumented reproduction on the TEST appliance (E13–E16); appliance verified clean afterwards. Evidence: `.opencode/investigations/clamav-sshfs-df-hang/`. Open items in `unresolved.md`.

**Cross-cutting**: all three involve the sshfs/vchan transport between `sys-usb` and the AV DomUs dying in different ways (dead mount, hung FUSE process, dead vchan ring), plus a missing fingerprint/analysis request timeout. The batch-probe and av-engine workspaces below are the re-runnable probe artifacts for post-P1 validation; these three are the evidence base for the reliability remediations.

---

## Related Official Documentation (authoritative — do not duplicate here)

- [`../architecture/configuration-management.md`](../architecture/configuration-management.md) §4 — post-install actions table + "ESET container lazy start" key point (already updated).
- [`../architecture/components/antivirus-controllers.md`](../architecture/components/antivirus-controllers.md) — `EeaAntivirusController` reference.
- [`../plans/migration-safecor-v2.md`](../plans/migration-safecor-v2.md) Phase 4.2 + §7 risk row — superseded note for the bounded-wait strategy.
- [`../development/building.md`](../development/building.md) §4 — CI pipeline (detect-changes, force flags).
