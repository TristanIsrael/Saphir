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

