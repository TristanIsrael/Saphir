# Hypotheses register — ESET LXC / USB mount readiness

| ID | Hypothesis | Status | Evidence |
|----|-----------|--------|----------|
| H1 | Runlevel ordering defect: `saphir-av-eset.post-install` runs `lxc-start` inside the `boot` runlevel (via `safecor-core-init` `apk add`), while `direct-mount` only runs in `default` → guaranteed poll timeout → `exit 1` | **CONFIRMED** | findings.md F1, F2 (inittab sequencing; core-init L34-36; domu-base post-install L25; no early start anywhere) |
| H2 | The 60 s timeout is merely too short for the mount | **REJECTED** as primary cause — the mounter is not running at all during `boot`, so no timeout length helps. Possible secondary factor on hardware (mount latency after READY) — remains an appliance open item | F2, F3, F6 |
| H3 | Package dependency ordering wrong (container package not installed before av-eset post-install runs) | **REJECTED** — APKBUILD dependency chain correct; container rootfs/overlay mounted at install time | F10 |
| H4 | The mount requires a USB disk present at boot | **REJECTED** — mount is proactive and disk-independent once READY | F3 |
| H5 | Container bind of `/media/usb` goes stale or causes EBUSY when the manager restarts sshfs on disk events | **UNTESTED** — needs appliance; applies to any start-once fix and to the original design | F12 |

## Fix-option evaluation (refined after F3/F12)

| Opt | Description | Side | NFR-3 compliant | Feasibility | Effort | Risk |
|-----|-------------|------|-----------------|-------------|--------|------|
| A | `direct-mount` manager triggers container service start after mount established | Safecor | Yes | HIGH | Med | Low-Med (touches consumed dependency; SEC-001/#283 area) |
| B | Saphir openrc `container-eset` service in `default`, `after direct-mount` + bounded local `/proc/mounts` wait in start() | Saphir | Local check out of NFR-3 scope (F6 L34-36), but bounded wait is poll-flavored and blocks the runlevel unless backgrounded; `after direct-mount` alone gives NO mount guarantee (manager is backgrounded, mount arrives async on READY) | HIGH with caveat | Low-Med | Low |
| C | Mount propagation / `rbind` into container | Safecor | n/a | LOW | High | High (shared `/media/usb`, root, SEC-001) |
| D | Controller-driven lazy start: `on_usb_mountpoint_ready()` → idempotent `lxc-start` (check `lxc-info -sH` first); existing `__ping_eea` loop then proceeds | Saphir | **Yes — fully event-driven, no polling** | HIGH | Med (new hook in EEA controller + idempotency + restart semantics; F7 open item on already-ready fire semantics) | Med |

**Recommendation: D primary** (only option that is Saphir-side-only AND fully
NFR-3 compliant without a bounded-wait hack; reuses existing readiness
plumbing F7/F8). **B as simpler fallback** if a bounded local wait is
acceptable. **A** only if Safecor maintainers endorse a cross-domain change.
**C rejected.**

Note: F12 (bind vs remount) is an open risk for A, B and D alike and must be
appliance-validated before declaring any fix complete.