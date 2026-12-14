# Design: container-restart synchronization after `/media/usb` remount (Saphir #172)

> **Status: design validated by user (2026-12-12, Q1–Q5 below). Scope adjusted accordingly.**

**Context facts grounding the design** (from investigation F13–F22 + source): `DirectMountManager` (own openrc process in DomU `saphir-av-eset`, MQTT client on the DomU vchan broker) restarts sshfs on every DISK_STATE event and on sshfs death; success = process liveness, no consumer notification; `/media/usb` stays mounted even with no disk (remount cycles happen on disconnect *and* connect). The EEA controller (`av-controller.py`, same DomU/broker) owns the container lifecycle (#171: lazy idempotent `lxc-start`, start lock, bounded retries, ping loop). GUI D3 (#167): DISCONNECTED during analysis → hold; same-disk CONNECTED → auto-resume (in-flight files re-enqueued); different disk → `SystemMustBeReset`. **Critical constraint (verified by coordinator)**: GUI `__check_components_availability` (`application_controller.py:677-687`) treats any AV drop from READY during `SystemAnalysisRunning` as engine failure (`handle_av_failure`, `analysis_controller.py:153-186` → files errored; <2 engines → abort). So a transient container restart that publishes non-READY would break D3 auto-resume.

## Mechanism options

| # | Mechanism | Trigger observed by | Pros | Cons |
|---|---|---|---|---|
| **M1** | **MQTT remount event from `DirectMountManager`** (new `system/direct-mount/state` topic; payload carries `generation`), wrapped by `System.on_usb_remount()` | EEA controller in DomU | Exact "validated remount" semantics (chosen direction B); event-driven (NFR-3); standard bus, cross-process; trivially unit-testable; generation enables dedupe/coalescing; reusable by future containerized domains | New Safecor protocol surface (separate repo issue); missed-event risk (no MQTT retain support in `MqttClient`) → needs re-arm reconciliation |
| **M2** | **Mount-generation from `/proc/self/mountinfo` in `System` watcher** (mount-ID field changes on every remount; new `on_usb_remount`/`get_usb_mount_generation`) | EEA controller via System API | No manager/protocol change; kernel-authoritative; queryable ⇒ on-demand reconciliation fixes F19 class and missed-event gaps; single Safecor-lib change | Detects "mount replaced", not "manager validated success" (can fire mid-restart; needs presence+stability handling); 2 s poll granularity; still Safecor-side |
| **M3** | openrc agent in DomU polling mount state, doing `lxc-stop/start` itself | agent | No Safecor change | Second owner of container lifecycle (conflicts #171 logic); bypasses component state machine (GUI blind to restart window); duplicate detection logic; poor testability. **Rejected** |
| **M4** | GUI domain orchestrates restart on DISK_STATE | GUI | none | GUI cannot act inside another DomU (no API; `restart_domain` refused for business domains); CONNECTED timing ≠ validated remount; cross-domain coupling. **Rejected** |

**Decision: M1** (user validated, aligned with the chosen "restart after DirectMountManager validates"), with two robustness measures: (a) Saphir subscribes via a thin `System.on_usb_remount()` wrapper (**Q2 decided: wrapper**) so the blessed API surface stays `System`-consistent (wire remains the MQTT topic); (b) **insurance restart**: on API (re)ready, if the container is RUNNING and no remount event has been seen since the last known start, schedule one idempotent restart — covers missed events without M2. **M2 kept as optional hardening follow-up**; not required for #172.

## Where the decision lives

**Saphir `EeaAntivirusController` (DomU-local)** — it owns the container, the component state machine, and the scan queue. Trigger = remount event with `generation ≠ bound_generation` (generation recorded when container reaches RUNNING). Restart = `lxc-stop` (tolerate STOPPED/STOPPING) → existing bounded `lxc-start` + ping loop → rebind generation. All work on guarded Timer threads (mirror `__start_container_guarded`: lock-guarded, never raises, thread-safe). Coalescing: events during restart update `pending_generation`; after start, if `pending ≠ bound` → one more restart; flap guard: ≥3 restarts in 60 s → give up → publish non-READY (honest NFR-3 failure; §8.11 unattainable ⇒ manual intervention justified).

## Integration with in-flight scans / EBUSY / hold-resume

- **Component stays READY across the transient restart window** (**Q1 decided — user validated**): avoids the GUI NFR-3 abort path firing on every replug (resume races the restart; watchdog remounts have no DISK_STATE at all). New analysis requests during the window are **deferred** via a minimal base-class hook (`_analysis_gate_open() -> bool`, default `True`, checked in `__analyse_next_file`) — ClamAV controller unaffected. No GUI change.
- **In-flight scan at restart** (**Q4 decided — user validated**): force-stop via existing `stop-all-scans.sh`, publish **no result** for the aborted file (partial verdicts must never surface). Recovery relies on GUI hold/resume (D3 re-enqueues in-flight files on same-disk reconnect); outside a hold the file ends in error. **No bounded local retry list** (dropped from design).
- **EBUSY window (H5.1b)** — **Q3 decided: no mitigation for now** (user validated). EBUSY remains a known risk: a replug during a scan may make `fusermount3 -u` fail (manager logs and proceeds); the container restart on the remount event still resolves to the top mount. DISK_STATE pre-stop and Safecor umount-retry are **dropped from current scope**; revisit only if appliance validation demonstrates the failure. Post-EBUSY mount stacking/leak (F14) is tracked as a known risk, not fixed here (new container bind resolves to the top mount).
- **Different disk during hold**: untouched — GUI `SystemMustBeReset` path unchanged; `TOPIC_ANALYSIS/reset` clears the EEA queue as today.

## Interfaces (sketches)

```python
# Safecor _topics.py
DIRECT_MOUNT = f"{SYSTEM}/direct-mount"
DIRECT_MOUNT_STATE = f"{DIRECT_MOUNT}/state"      # published by DirectMountManager

# manager publishes after EVERY successful mount (initial + __restart_sshfs success):
{"event": "remounted", "mount_point": "/media/usb", "mode": "ro", "generation": 7}
# generation: in-process counter, ++ under __mount_lock; consumers compare inequality

# Safecor _system.py (wrapper, same release — Q2 decided)
def on_usb_remount(self, callback: Callable[[int], None]) -> None: ...
def get_usb_mount_generation(self) -> int: ...   # 0 if never mounted / unknown

# Saphir _eea_antivirus_controller.py (new privates)
def __on_usb_remount(self, generation: int) -> None      # never raises; schedules restart
def __restart_container_guarded(self) -> None            # stop→start→rebind; coalesces
# base class hook (libsaphir, default True):
def _analysis_gate_open(self) -> bool
```

## Cross-repo work split

- **Safecor** (issue + branch handling: pending user decision): `Topics` addition + manager publish points (`__mount_if_not_mounted`, `__restart_sshfs` success) + generation counter + `System` wrapper + unit tests. **No version bumps** (Q5 decided: user owns versioning); note the new API surface in the issue/PR. Optional follow-up issue later: F19 watcher re-arm / M2 generation.
- **Saphir #172** (branch `fix/sshfs-remount-lxc-bind`): EEA controller restart state machine + deferral gate + insurance restart + tests. **No package version bumps** (Q5 decided). `safecor-lib` dependency picked up when the user ships the Safecor release. **Ordering**: freeze the topic/payload contract first; Saphir develops against mocks in parallel.

## Test strategy

- **Safecor unit**: event published on initial mount + each successful restart with incremented generation; no event on mount failure/OFF; wrapper callback threading.
- **Saphir unit** (pytest, mocked `System`/`Api`/`subprocess`, mirroring `test_eea_container_lazy_start.py`): restart on generation mismatch; no-op on match; busy-worker force-stop without result; coalescing of repeated generations; flap cap → non-READY; gate defers then releases queued requests; concurrent event+start ⇒ single lifecycle op; insurance restart on API re-ready. Coverage ≥ 85 % on new code; ruff clean.
- **Appliance (only end-to-end means, per report §5–6)**: extend §6 plan — A′ replug between scans ⇒ container restarted, fresh bind (`lxc-attach ls /media/usb`), new scan succeeds (§8.11); B′ replug mid-scan ⇒ observe EBUSY aftermath (known risk, no mitigation): mount table state, odscan errno; C′ reconnect ⇒ auto-resume completes unaided; D′ 3 replugs/10 s ⇒ bounded restarts, convergence; E′ kill-container injection ⇒ NFR-3 path/reset. Verify component stays READY across the window (GUI does not abort). Baseline run `f12-20261212-1550` (Tester): BLOCKED on SSH access.

## Key risks

1. Missed event (no retain) → insurance restart on API re-ready; M2 follow-up if appliance shows losses.
2. READY-during-window is briefly "engine claimed ready while restarting" — accepted (Q1) to preserve D3; only persistent failure flips state.
3. Persistent restart failure during hold leaves files errored (resume only resets `FileAnalysing`) — edge; acceptable (self-heal failed ⇒ reset semantics).
4. lxc-stop kills odscan mid-file ⇒ no partial verdicts published; in-flight file fails and relies on resume (Q4); EMA stretches during restart (seconds).
5. EBUSY aftermath (F14 mount stacking/leak) unmitigated by decision (Q3) — monitor via appliance run B′.
6. Security audit: no new privileged surface (DomU-local broker topic, unchanged bind flags, no propagation change); note in audit anyway (container churn + new bus topic).

## Decisions (validated by user, 2026-12-12)

1. **Q1 → component stays READY** across the transient restart window; new requests deferred via `_analysis_gate_open()`; only persistent failure (after flap guard) publishes non-READY. No GUI change.
2. **Q2 → `System.on_usb_remount()` wrapper** as the consumption surface (wire remains the MQTT topic).
3. **Q3 → no EBUSY mitigation for now**; known risk, revisit if appliance shows failure. Pre-stop and Safecor umount-retry dropped from scope.
4. **Q4 → in-flight file fails and relies on GUI resume** (D3); no bounded local retry; no partial verdicts.
5. **Q5 → no version changes in this workstream**; stay on the current refactoring branch; the user (product maintainer) performs any version bumps.
6. **Q6 → appliance validation runs in parallel with implementation** (run `f12-20261212-1550`; currently BLOCKED on SSH access — user asked to unblock).

## Review follow-up: sticky flap give-up (P1, post-validation)

Independent review finding P1: the flap give-up published `ComponentState.ERROR`
but never updated the internal state (base `__state` stayed READY), so a later
`component_state_changed()` (DISCOVER_COMPONENTS) or `__check_component_ready()`
(next mount cycle) republished READY, masking the failure; the `_analyse_file`
READY check also still passed. Fix (EEA-local, no base-class change): a
`__degraded` flag set at give-up makes `_get_component_state()` report ERROR
(sticky against every republish), `_engine_is_ready()` return False (blocks
`__check_component_ready`), `_analysis_gate_open()` return False (gate stays
closed while degraded), and `__on_usb_remount` / `__maybe_insurance_restart` /
`__restart_eea_container` refuse to re-arm any restart. **Recovery choice**:
degradation is lifted only by a full API (re)initialization (`_on_api_ready`:
domain restart / broker reconnect) — the manual-intervention recovery cycle the
design above prescribes ("manual intervention is required"); consistent with
acceptance criterion "bounded give-up → visible NFR-3 failure" and with the
insurance-restart-on-API-re-ready model (a re-ready session re-initializes the
bound generation from the API, so no stale bind remains).

## Acceptance criteria

- After any validated remount (replug, watchdog remount, domain restart), the ESET container's `/media/usb` view matches the host mount within one restart cycle, **without manual intervention** (§8.11 for the ESET path; fresh full scan succeeds).
- Same-disk disconnect during scan: hold → auto-resume completes; no spurious abort from component-state churn. Different disk → `SystemMustBeReset` (unchanged).
- No unbounded restart loops under flapping; bounded give-up → visible NFR-3 failure.
- Coverage ≥ 85 %, ruff clean; pyproject↔APKBUILD versions left untouched in this workstream (Q5 — user owns versioning); GitHub issues/kanban updated per rules; Security-audit note filed.
