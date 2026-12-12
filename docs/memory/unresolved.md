# Unresolved Items — Open Questions Requiring Validation

> **Scope**: Hypotheses, risks, and open questions that require appliance testing, further investigation, or architectural decisions.
> **Rule**: Items here are **not** verified facts. They must not be treated as confirmed solutions until validated.

## F12 — Container Bind vs. Mount Restart Interaction (OPEN)

**Source**: Investigation `.opencode/investigations/eset-lxc-usb-mount-readiness/findings.md` F12 (hypothesis H5 — UNTESTED)
**Tracking**: Issue #171 (backlog)

**Question**: What happens when a container with a live `/media/usb` bind encounters an sshfs restart?

**Context**: The container's `/media/usb` LXC bind is established at `lxc-start` (bind flag `optional`). The `DirectMountManager` restarts sshfs at `/media/usb` on **every disk event** (DISK_STATE → `__restart_sshfs`, `_direct_mount_manager.py` L494-557): SIGKILL process group → best-effort `fusermount3 -u` → relaunch + remount. No mount-propagation options anywhere in the manager.

**Hypotheses** (neither statically resolvable):

1. **EBUSY scenario**: A live bind may hold a reference making `fusermount3 -u` fail with `EBUSY` (the manager code anticipates this at L520-521: "If the unmount fails (EBUSY, timeout), log and proceed — the mount attempt will detect the conflict").

2. **Stale bind scenario**: If the remount succeeds (e.g., lazy detach), a non-propagated bind in the container references the **old** superblock → stale/dead view inside the container (the bind was established at `lxc-start`, the remount replaces the mount point).

**Impact**: This affects **any** fix that starts the container once at boot, including:
- Option A (direct-mount triggers container start post-mount)
- Option B (openrc `container-eset` service in `default`)
- Start-once variants of Option D (controller-driven lazy start)
- The current lazy-start solution (commit f037135)

**If confirmed**: Requires a larger redesign — bind propagation flags (`rbind`, `rshared`), container restart on remount, or a different mount strategy.

**Validation required**: Appliance testing with real disk insert/removal during a running ESET scan.

---

## SEC-006 / SEC-007 — Security Hardening (BACKLOG)

**Source**: Issue #171 security review comment
**Status**: Informational, tracked for future work — must not be weakened or omitted

**Reference**: See the issue #171 comment for the full details of the SEC-006 and SEC-007 findings. The security verdict for the lazy-start delivery was APPROVED with these two items flagged INFORMATIONNELS and followed in the issue #171 backlog.

**Note**: These items do not block the current fix but should be addressed in a future security hardening pass.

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
