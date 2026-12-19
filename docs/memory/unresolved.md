# Unresolved Items — Open Questions Requiring Validation

> **Scope**: Hypotheses, risks, and open questions that require appliance testing, further investigation, or architectural decisions.
> **Rule**: Items here are **not** verified facts. They must not be treated as confirmed solutions until validated.

## F12 — Container Bind vs. Mount Restart Interaction (FIX PUSHED — APPLIANCE VALIDATION OUTSTANDING)

**Source**: Investigation `.opencode/investigations/eset-lxc-usb-mount-readiness/findings.md` F12 (hypothesis H5); dedicated investigation `.opencode/investigations/f12-sshfs-remount-lxc-bind/` (findings, hypotheses, report)
**Tracking**: Issue #172 — status **In review** (Saphir Kanban); predecessor #171
**Design**: `.opencode/plans/f12-container-restart-sync.md` (mechanism M1, decisions Q1–Q6)

**Question**: What happens when a container with a live `/media/usb` bind encounters an sshfs restart?

**Confirmed behavior** (verified, not agent claims): sshfs restart at `/media/usb` by Safecor `DirectMountManager` **stale-binds** the LXC mount in the `saphir-container-eset` container — there is **no self-heal** (the stale-bind scenario is confirmed; EBUSY risk remains accepted/untested, see open items).

**Context**: The container's `/media/usb` LXC bind is established at `lxc-start` (bind flag `optional`). The `DirectMountManager` restarts sshfs at `/media/usb` on **every disk event** (DISK_STATE → `__restart_sshfs`, `_direct_mount_manager.py` L494-557): SIGKILL process group → best-effort `fusermount3 -u` → relaunch + remount. No mount-propagation options anywhere in the manager.

**Fix delivered — mechanism M1** (design doc above; pushed, not yet appliance-validated):
- **Safecor side**: `DirectMountManager` publishes MQTT `system/direct-mount/state` payload `{"event":"remounted","mount_point","mode","generation":N}` after every successful mount, with the generation assigned under the mount lock; adds `System.on_usb_remount` / `System.get_usb_mount_generation` API.
- **Saphir side**: `EeaAntivirusController` restarts the container on generation mismatch: force-stop scans → `lxc-stop` bounded wait → reuse of the #171 lazy-start path; coalesces generations that change mid-restart; flap guard ≥3 restarts/60 s → sticky ERROR + analysis gate closed (P1 review fix); analysis-gate deferral (Q1); no partial verdicts on forced stop (Q4 epoch); insurance restart when the API becomes re-ready.

**Pushed commits** (verified):
- Saphir branch `fix/sshfs-remount-lxc-bind`: `b33e484` (fix + 29 tests), `1dc8356` (container-eset APKBUILD build hygiene, user's change).
- Safecor branch `version-2`: `9ede31f` (publish + `System.on_usb_remount`/`get_usb_mount_generation` + 17 tests).

**Verification** (coordinator-run):
- Saphir: full GUI suite **590 passed / 1 xfailed / 2 subtests** (post-P1), viewer 90 passed, EEA files 48 passed, ruff clean (only pre-existing FA102).
- Safecor: 17/17 new tests; zero regressions vs clean HEAD baseline (8 pre-existing env-dependent macOS failures).
- New-code coverage: **100%** (169/169 lines).

**Security audit verdict**: APPROVED — no Critical/High/Medium. 4 INFO notes **tracked as open, not resolved**: SEC-172-001 (new DomU-local MQTT topic — service-accounts only), SEC-172-002 (generation accepts any int — optional reject `<=0`), SEC-172-003 (insurance restart causes a redundant cold-boot cycle), SEC-172-004 (listener liveness depends on broker at start — pre-existing).

**Independent review verdict**: REQUEST_CHANGES; per user decision **only P1** (HIGH — sticky ERROR on flap give-up) was fixed. Remaining findings **deferred, tracked below**.

**Still unresolved / open** (F12 is NOT resolved until these close):
1. **Restart-loop → OOM observed on the appliance** (2026-12-14): after deploying the fix, domain `saphir-av-eset` enters a non-converging container restart loop exhausting memory (manual `lxc-start` triggers it; independent of mount status). Probable primary cause (NOT confirmed): packaged container config ships without `lxc.rootfs.path` (mislabeled sed, old APKBUILD L135–136; CI fix step disabled) — the harmful sed is removed in the working tree (uncommitted). Confirmed controller amplifiers: per-process flap guard lost on respawn, tolerated stop failures, no stop escalation. Investigation: `.opencode/investigations/f12-restart-loop-oom/` (fix options ordered in its report §6); capture: `docs/testing/free-test-sshfs-remount-lxc-bind.md`. Appliance evidence still needed (list in investigation report §7).
2. **Appliance end-to-end validation** — §6 A′–E′ test plan in `.opencode/investigations/f12-sshfs-remount-lxc-bind/report.md`; pending SSH access + physical USB replug by the user.
3. **EBUSY risk** (design Q3) — accepted, untested on real hardware.
4. **CI fetch of the new ESET download URL** (df346bf, sha512 pin intact) — needs verification on the first build.
5. **`saphir-lib` pkgver still 2.0** despite a libsaphir code change — user owns versioning for the rebuild.
6. **Deferred review findings** (tracked, not fixed):
   - **M1**: silent permanent listener death if broker down at registration (Safecor `_system.py`).
   - **L1**: non-dict payload not handled.
   - **P2**: settle wipes `pending_generation` → possible lost generation.
   - **P3**: silent fake success when `lxc-stop` fails.
   - **P4**: gate stuck closed on `lxc-start` retry exhaustion.
   - **P5**: `_stop_immediately` under lock.
   - **P6**: duplicate remount callbacks on MQTT reconnect + stuck insurance flag.
   - **P7**: epoch race note — acceptable.

**Validation required**: Appliance testing with real disk insert/removal during a running ESET scan (§6 A′–E′ plan).

---

## SEC-006 / SEC-007 — Security Hardening (BACKLOG)

**Source**: Issue #171 security review comment
**Status**: Informational, tracked for future work — must not be weakened or omitted

**Reference**: See the issue #171 comment for the full details of the SEC-006 and SEC-007 findings. The security verdict for the lazy-start delivery was APPROVED with these two items flagged INFORMATIONNELS and followed in the issue #171 backlog.

**Note**: These items do not block the current fix but should be addressed in a future security hardening pass.

---

## Issue #174 — ESET Security Debt Reduction: Phase 2 GATING (DECISION RECORDED)

**Source**: User decision 2026-12-14; plan `docs/security/audits/security-2026-12-09/security-debt-reduction-plan.md` (Phase 1 committed `9d709e6`)
**Status**: Phase 2 (`av-controller` as `svc-eset` + doas allowlist) is **not to be started** until BOTH gates are met:
1. The user has **validated the in-progress LXC container changes** (#172 workstream — restart-on-remount fix + restart-loop-oom fixes).
2. The user **has access to the system under test** (Safecor appliance) — required anyway, since Phases 2–4 validation is appliance-mandatory per the plan.

**Note**: Phase 1 (decision + plan document) is done; no code change is pending on this issue. The gate is a sequencing decision, not a dependency of the plan document itself.

---

## Boot-to-Mount Wall-Clock Time (OPEN)

**Source**: Investigation `report.md` §6, item 2
**Status**: Requires appliance measurement

**Question**: What is the actual wall-clock time from DomU boot to `/media/usb` mounted on the appliance?

**Why it matters**: Determines whether any bounded-wait strategy (even with the correct runlevel ordering) could ever suffice, and helps size timeout thresholds in readiness loops.

**Validation**: Boot the appliance with instrumentation, measure time from init start to `/media/usb` appearing in `/proc/mounts`.

---

## LXC-Start Failure Log (OPEN)

**Source**: Investigation `report.md` §6, item 3
**Status**: Requires appliance access

**Question**: What is the exact `lxc-start` failure log when the bind source (`/media/usb`) is absent?

**Why it matters**: Confirms the failure mode and helps write better error messages and diagnostics.

**Validation**: Start the container manually without `/media/usb` mounted, capture `lxc-start` output.

---

## MQTT Error Surfacing (OPEN)

**Source**: Investigation `report.md` §6, item 4
**Status**: Requires appliance testing

**Question**: What MQTT error (if any) is surfaced to the GUI when the ESET container is absent?

**Why it matters**: Determines whether the user sees a meaningful error message or a silent failure.

**Validation**: Boot without starting the ESET container, attempt a scan, observe GUI behavior and MQTT logs.

---

## on_usb_mountpoint_ready Fire Semantics (OPEN — mitigated in implementation)

**Source**: Investigation `findings.md` F7 (open item)
**Status**: Mitigated by the implementation (checks `is_usb_mountpoint_ready()` at start in addition to the callback); full validation pending appliance

**Question**: Does `on_usb_mountpoint_ready(callback)` fire immediately when the mountpoint is **already ready** at registration time?

**Why it matters**: Matters for controller restarts under Option D — if the callback does not fire on re-registration when already ready, the controller needs an initial `is_usb_mountpoint_ready()` check.

**Current implementation**: `EeaAntivirusController` registers the callback and additionally checks the mount state at start, handling both cases. Whether the callback itself fires immediately remains unverified statically.

**Validation**: Appliance testing with controller restart after mount is already available; or full read of Safecor `_system.py` `on_usb_mountpoint_ready` implementation.

---

## Workflow Detect-Changes CI Coverage (DEFERRED)

**Source**: Issue #171 package impact analysis; verified in `.github/workflows/build-all.yml` (detect-changes job)
**Status**: Known limitation, workaround documented

**Issue**: The `detect-changes` job's path-mapping array contains only `[saphir]="setup/packages/saphir/saphir"` — changes to sub-packages (`saphir-lib`, `saphir-av-eset`, `saphir-av-clamav`, `saphir-gui`, `saphir-viewer`, `saphir-splash`) do **not** trigger automatic CI rebuilds of the affected packages.

**Workaround (used for #171)**: `workflow_dispatch` with force flags (`force-all`, `force-saphir-lib`, `force-saphir-av-eset`, etc.).

**Future work**: Extend `detect-changes` to map every package sub-directory to its own change detection, or adopt a monorepo-aware CI strategy.

**Tracking**: Not currently assigned to an issue; create one if this becomes a blocker.

---

## LXC Build Workaround on macOS — Older LXC Version (UNVERIFIED HYPOTHESIS)

**Source**: Investigation `lxc-start-docker` report §7–8 — workspace since deleted from `.opencode/investigations/`; the investigation's durable findings are in `lessons-learned.md` §"LXC Cannot Start in Docker Desktop on macOS"
**Status**: Not tested; recorded as an open hypothesis, not a confirmed workaround
**Related issue**: #173 (`saphir-container-eset` cannot build in Docker Desktop on macOS)

**Question**: Would an older LXC version that spawns containers via legacy `clone()` (instead of `clone3`) work inside the Docker Desktop `saphir-dev` container on macOS?

**Context**: The Docker Desktop LinuxKit kernel (`7.0.14-linuxkit`) lacks `clone3` (ENOSYS), which LXC 7.0 requires for namespace-based container spawn. `runc` works because it falls back to legacy `clone()`; LXC 7.0 does not. A hypothetical LXC version with `clone()`-based spawn could bypass the missing syscall.

**Why it matters**: Could restore LXC-dependent package builds (`saphir-container-eset`) in the local Docker dev environment, avoiding the need for a separate Linux VM.

**Validation required**: Identify an LXC version that uses `clone()` instead of `clone3` for container spawn; test in the `saphir-dev` container (both amd64 emulation and native arm64); verify that a minimal container starts and that the `saphir-container-eset` `build()` completes.

**Alternative workaround** (also unverified): Use a Docker setup with a standard Linux kernel (e.g. a Linux CI runner or a VM with a stock kernel) — this is the recommended path per the investigation and matches the `saphir-container-eset` APKBUILD warning, but a Docker-based alternative has not been explored.

**Note on `building.md` §2.3 (RESOLVED 2026-12-14, coordinator — item closed, kept for traceability)**: The flagged discrepancy (authoritative build docs claiming `saphir-container-eset` builds in the privileged local-dev Docker container vs. the investigation finding) does not exist in any committed document: §2.3 is not in HEAD; it is part of the uncommitted working-tree diff of the in-progress #173 workstream. The working-tree §2.3 already carries the validated constraint warning (clone3 ENOSYS on Docker Desktop macOS; build on a regular Linux VM) and cross-references `lessons-learned.md`. Coordinator also corrected the evidence line (deleted `lxc-start-docker/` workspace no longer cited) and the §4.4 cross-reference anchor in that uncommitted text. Commit pending with #173. No open documentation action remains.

---

## SPH-101 — ESET rc=10 Semantics (OPEN — CONTRADICTION)

**Source**: Security audit 2026-12-17 (finding SPH-101); appliance probe 2026-12-18 (`.opencode/investigations/av-engine-capabilities/report.md` T5)
**Status**: Unresolved — code maps rc=10 → `FileClean`, but probes show rc=10 can mean *not fully scanned*
**Code location**: `python/libsaphir/src/libsaphir/_eea_antivirus_controller.py` L243-262 (rc handling)

**Audit finding (SPH-101)**: The security audit of 2026-12-17 flags that the EEA controller maps ESET `odscan` rc=10 to `FileClean` verdict. The audit's Q-A1 open item asks to "confirm rc=10 = incomplete and rc=1 = malware" — this remains open.

**Probe observation (2026-12-18)**: rc=10 was observed on:
1. **Directory targets with damaged archives**: `odscan --dir <path>` returns rc=10 when a file is damaged/corrupted (`error: archive is damaged or password protected`, `objects: 0`, `cleaned: no`, threat still present on disk).
2. **Damaged archive file targets**: `odscan <corrupted-file>` returns rc=10 with the same log pattern.

**Tension**: The audit implies rc=10 = "scan incomplete" (a file that could not be fully scanned). The code maps rc=10 → `FileClean` (a positive verdict that the file is clean). If rc=10 actually means "not scanned" (damaged archive, threat might be present), mapping it to `FileClean` is a **false negative** — a security risk.

**Observed rc=1 behavior**: rc=1 was observed on EICAR detection with auto-clean (`threat:...is removed`, `cleaned: yes`). This aligns with the audit's expectation (rc=1 = malware).

**Unresolved questions**:
1. Does rc=10 **always** mean "scan incomplete" (cannot trust the file), or does it sometimes mean "threat detected but archive too damaged to clean"?
2. What is the correct verdict for rc=10: `FileClean`, `FileInfected`, or a new `FileIncomplete` / `FileError` verdict?
3. If rc=10 means "not scanned," what should the GUI display to the user? What happens to the file in the copy stage?

**Validation required**:
- Controlled appliance testing: scan a known-EICAR file that is intentionally corrupted (truncated, password-protected) → observe rc + log + disk state after scan.
- Review ESET documentation (or query ESET support) for the official semantics of `odscan` exit codes.
- Decide on the correct verdict mapping (code change required if rc=10 ≠ `FileClean`).

**Additional observation (av-engine-capabilities T1, 2026-12-18)**: on a 192-zip corpus, a directory-target scan returned rc=10 with `Scanned=1306, NotScanned=3` — the 3 not-scanned objects are deterministically damaged zips (reason "Archive damaged - the file could not be extracted", visible via `lslog -c --ods-notscanned`). This reinforces that rc=10 fires on "some objects not scanned", not only on per-file damaged archives. Still UNRESOLVED pending the controlled test above.

**Blocking**: This contradiction must be resolved **before** any SPH-101 remediation or ADR-0020 implementation that relies on ESET verdicts. Do NOT proceed with code changes until the semantics are confirmed.

**Related**: ADR-0020 (lot-based batch analysis) assumes reliable per-file verdicts from `odscan`. If rc=10 is ambiguous, the verdict-aggregation logic must handle it conservatively.

---

## Appliance Reliability — Open Remediation Items (from 2026-12-16/17 investigations)

**Sources**: `.opencode/investigations/direct-mount-starting-no-ready/`, `.opencode/investigations/analysis-stall-mount-failure-20261217/`, `.opencode/investigations/clamav-sshfs-df-hang/` (all completed; see `current.md` "Appliance Reliability Investigations"). **None of the items below has a fix yet; all are open.**

1. **No respawn for the `sys-usb` `direct_mount` controller** (CONFIRMED root cause, direct-mount investigation): when the controller process dies, the component stays `"starting"` forever (no respawn mechanism; restart-monitor only handles `restart_domain`). Exact cause of the controller's inaction is **NOT identified** (forensic gaps, report §7) — the death itself is confirmed. Open: root-cause the process death + design a respawn/watchdog.
2. **No timeout on fingerprint/analysis requests** (CONFIRMED, analysis-stall F3): with the analysis window full (SIZE_LIMIT=8), requests to a restarted sys-usb that never answers freeze the GUI permanently. Open: add request timeout + slot release.
3. **ClamAV sshfs D-state hang is not recoverable by watchdog** (CONFIRMED, analysis-stall F5, #280 hung variant): hung sshfs never exits → the remount watchdog never fires. Open: liveness-based detection/kill (not exit-based).
4. **ESET stale LXC bind-mount after sshfs restart** (CONFIRMED again in analysis-stall F4): matches the #172/F12 family; the F12 fix (mechanism M1) is in review but this stall shows the failure mode persisting on the appliance. Open: validate #172 fix end-to-end on the appliance.
5. **`df /media/usb` hang in clamav DomU** (PROBABLE, clamav-sshfs-df-hang): transport mechanism source-confirmed; memory-pressure trigger refuted (Phase 2 §13); hang not directly observed. Open: confirm the transport mechanism against a live reproduction.

---

## ADR-0020 Open Probes — ANSWERED (AMENDMENT APPLIED in ADR lines 34–37)

**Source**: `.opencode/investigations/av-engine-capabilities/report.md` (T1–T7) + `.opencode/investigations/batch-probe-q12-t7/report.md` (Q12)
**Status**: All open probes referenced in ADR-0020 line 33 are now answered; the amendment has been applied to the ADR itself (lines 34-37, commit 630379a)
**Date answered**: 2026-12-18

**Probes answered**:
1. **ClamAV attribution (T2/Probe A)**: `clamdscan --fdpass --multiscan --stdout` prints one `file: FOUND/OK` line per file → full per-file attribution confirmed (mixed lot 64 clean + 1 EICAR → rc=1, exactly one FOUND line). ADR-0020's per-file verdict design is viable.
2. **T7 ARG_MAX envelope**: `lxc-attach` argv tested up to 64 paths × 150 chars (9.7 KB) and 128 paths × 300 chars (38.4 KB) → both succeed with ~13× margin. Multi-arg bisection (av-engine-capabilities T7): 10000 paths OK, 13000 fail (container ARG_MAX 2097152 ≈ 2 MB); single arg capped at 128 KiB (MAX_ARG_STRLEN). **Safe lot cap: ≤64 paths × ≤150 chars.**
3. **ESET batch speedup (Q12)**: 200-file batch ≈380 ms vs. ≈2.6 s sequential (~7× gain) → confirms the primary justification for ADR-0020.
4. **ClamAV batch speedup (T7/Q12)**: 200-file batch 14.42 s vs. sequential 17.31 s (~1.2× gain) → **NOT ~7×**; ClamAV's batch benefit is modest. ADR-0020's value for ClamAV is attribution + abort safety, not wall-clock speed.

**ADR-0020 amendment applied** (verified in `docs/architecture/decisions/0020-lot-based-batch-analysis.md`, commit 630379a, header "Amended: 2026-12-18"): acceptance-time probes closed with appliance evidence, no decision change. Measured numbers and safe lot cap recorded in ADR Consequences (lines 34–37). No further ADR change is pending from this item.

**Related investigation reports**:
- `.opencode/investigations/av-engine-capabilities/report.md` (T1–T7)
- `.opencode/investigations/batch-probe-q12-t7/report.md` (Q12)
- Consolidated facts in `lessons-learned.md` §"Antivirus Engine Capabilities"

---

## Batch Analysis (feat/batch-analysis) — P3 Open Items (2026-12-19)

**Source**: Branch `feat/batch-analysis`, commits ab7ed04..830419f (`0ef7769` libsaphir enums/hook, `a7ec2e9` GUI pipeline, `830419f` docs/governance). P2 delivery verified (798 passed / 1 xfailed / 6 subtests / 0 errors; final P2 APPROVE; N6-R1-B delta APPROVED with independent negative verification) — see `current.md`.

**Still open (P3)**:
1. **Appliance end-to-end validation + end-to-end speedup measurement** — the lot pipeline has not yet been run on the appliance; the end-to-end gain remains unmeasured (probes indicate it is bounded by the slowest engine — ClamAV ~1.2×, ESET >=5×; see `lessons-learned.md` §"Batch Output Parsing Contracts"). Requires appliance access.
2. **SPH-101 controlled test** — the ESET rc=10 semantics contradiction (rc=10 → `FileClean` in code vs. observed "not scanned" behavior) remains unresolved; the controlled appliance test listed in the SPH-101 entry above has not been performed.
3. **Manual docs/memory reconciliation** — commit `a7ef66b` ("docs(memory): consolidate Safecor #290 fix knowledge and CI behavior decision") exists **only on branch `version-4`** (verified via `git branch --contains`); it is not on `feat/batch-analysis` or the current line. A manual reconciliation pass is required before any merge of these lines.

**Deferred/accepted follow-ups (tracked on issue #179, comment issuecomment-7870059398 — not fixed)**: review findings N-3, MEDIUM-2, N-4, N-1a, N6-F2, N6-R1-C, LOW-2/3/4; test gaps TG-1/TG-2/TG-3; N6-R1-B-1/N6-R1-B-2. Additionally: **libsaphir coverage 81%** (below the 85% quality gate, pre-existing gap) — accepted with tracking. These are recorded here only as pointers; the authoritative list is the issue #179 comment.

