# Investigation Report — ESET LXC never starts: USB mount readiness at boot

**Status: COMPLETED · Root cause: CONFIRMED · Method:** static read-only
analysis (no appliance). Saphir `version-4` + Safecor `version-2`.
Full evidence with file:line citations: `findings.md` (F1–F12); hypothesis
register and option matrix: `hypotheses.md`.

---

## 1. Problem

`saphir-av-eset.post-install` polls `/proc/mounts` for ` /media/usb ` for at
most 60 s, then `exit 1` — so `lxc-start -n saphir-container-eset` (L34) never
runs and the ESET engine never becomes READY. Because DomU rootfs is volatile
(rebuilt from OFF every boot), this recurs on **every** boot.

## 2. Root cause (CONFIRMED) — runlevel ordering defect

`lxc-start` is triggered from a package **post-install**, executed inside the
**`boot`** runlevel, but the mounter (`direct-mount`) only runs in the
**`default`** runlevel, which starts strictly after `boot` completes:

1. inittab (`domu_apkovl.tmpl/etc/inittab`): `::wait:/sbin/openrc boot` then
   `::wait:/sbin/openrc default` — strictly sequential.
2. `safecor-core-init` (boot runlevel) blocks on
   `apk update && apk upgrade && apk add` (`safecor-core-init:34-36`), which
   runs `saphir-av-eset.post-install` synchronously.
3. `direct-mount` is added to `default`
   (`safecor-domu-base.post-install:25`) and started `after network`.
4. Grep of both trees: no competing early start of `direct-mount` exists.

Therefore the 60 s poll races a service that cannot exist yet → guaranteed
timeout → `exit 1`. The timeout length is irrelevant (H2 rejected); package
dependency ordering is correct (H3 rejected); the mount is proactive and
disk-independent, so disk absence is not the cause (H4 rejected).

Aggravating design detail (F1): the container's `/media/usb` LXC bind entry is
`optional` — silently skipped if the source is not mounted at `lxc-start`. The
post-install comment shows the author knew this and chose to "fail loudly"
rather than start a blind container; the false premise is the comment's
"The direct-mount service brings /media/usb up at boot".

## 3. Consequence chain (F8)

No container → `__ping_eea` (`_eea_antivirus_controller.py:295-307`) never
sees `RUNNING` → `__engine_ready` stays False → ESET component never READY →
every analysis returns `"The component is not ready."` (L39-43). ClamAV is
unaffected: `saphir-av-clamav` has no container and no `/media/usb` poll in
its post-install (F5) — the defect is ESET-specific.

## 4. Readiness signals available

- `System().on_usb_mountpoint_ready(callback)` — `_system.py:1015-1032`
  (event-driven; the NFR-3-preferred signal).
- `System().is_usb_mountpoint_ready()` — `_system.py:960-966` (local
  `/proc/mounts` check; explicitly out of NFR-3 scope, F6).
- `Constants.USB_MOUNT_POINT = "/media/usb"` defined in Safecor
  `_constants.py:75` (F4 — resolves the earlier unknown).

## 5. Fix options (refined matrix in `hypotheses.md`)

Critical new evidence (F3): `direct-mount.start()` only backgrounds the
manager; the actual mount is established **asynchronously** when the component
reaches READY. So openrc `after direct-mount` orders against service start,
NOT against the mount — any boot-time fix must still observe the mount
event somehow.

| Opt | Side | Verdict |
|-----|------|---------|
| **D — controller-driven lazy start** | Saphir | **RECOMMENDED.** `on_usb_mountpoint_ready()` → idempotent `lxc-start` (check `lxc-info -sH` first); existing `__ping_eea` loop then proceeds. Only option that is Saphir-side-only AND fully NFR-3 compliant (event-driven, no polling) without a bounded-wait hack. Reuses existing plumbing (abstract controller already wires this signal, F7/F8). Effort: Med. Risks: already-ready-at-registration fire semantics (F7 open item), controller restart idempotency. |
| **B — openrc `container-eset` service in `default`** | Saphir | Simpler fallback. Needs a bounded local `/proc/mounts` wait in start() (allowed by NFR-3 scope note but poll-flavored; blocks the runlevel unless backgrounded) because `after direct-mount` gives no mount guarantee. Effort: Low-Med. Risk: Low. |
| **A — direct-mount triggers container start post-mount** | Safecor | Technically clean (event-driven) but touches the consumed dependency and the SEC-001/#283 `direct-mount`-as-root area. Only with Safecor maintainer endorsement. |
| **C — mount propagation / rbind** | Safecor | REJECTED: High effort/risk (shared `/media/usb`, root, SEC-001). |

## 6. Open items requiring appliance validation

1. **F12 (new, significant):** the container's `/media/usb` bind is
   established at `lxc-start`, but the manager restarts sshfs at
   `/media/usb` on EVERY disk event (`_direct_mount_manager.py:418-438`,
   `494-557`). A live bind may cause `fusermount3 -u` to fail EBUSY (the code
   anticipates this, L520-521), or go stale after remount (non-propagated
   bind → old superblock). This affects ANY start-once fix and the original
   design intent. If confirmed, a larger redesign (propagation flags,
   container restart on remount, or different mount strategy) is needed.
2. Actual wall-clock time from boot to `/media/usb` mounted (does any bounded
   wait ever suffice?).
3. Exact `lxc-start` failure log when the bind source is absent.
4. MQTT error surfaced to the GUI when the ESET container is absent.
5. Whether `on_usb_mountpoint_ready()` fires immediately when already ready
   (matters for option D restart semantics) — also checkable by reading
   `_system.py` fully before implementation.

## 7. Suggested next actions

1. Implement **option D** in `python/libsaphir` (EEA controller: mount-ready
   callback → idempotent `lxc-start`); remove the one-shot `lxc-start` and
   60 s poll from `saphir-av-eset.post-install` (keep the `av-controller`
   service start).
2. Appliance validation of items 1–4 above BEFORE declaring the fix complete
   (item 1 could invalidate start-once approaches entirely).
3. Doc updates with the fix: `docs/architecture/configuration-management.md`
   L181/L196-197 (60 s wait documented as intended) and
   `docs/plans/migration-safecor-v2.md` L146 (false assumption), L187 (risk
   row), L210 (status).
4. If a cross-domain generalization is wanted, propose option A to Safecor
   maintainers (note SEC-001/#283 context).

## 8. Knowledge proposals for Memory Manager

- **Procedure:** "DomU package post-install that depends on a
  `default`-runlevel service will always fail at boot — check inittab
  runlevel ordering (`boot` vs `default`) before adding runtime dependencies
  in post-install; `safecor-core-init`'s `apk add` runs all post-installs
  inside `boot`."
- **Reusable fact:** `direct-mount` start() only backgrounds the manager;
  the mount appears asynchronously on component READY and is restarted on
  every disk event — never assume `after direct-mount` implies the mount
  exists.
- **Reusable fact:** ClamAV domain has no container/boot-ordering exposure;
  this class of defect is ESET-container-specific.
- **Unresolved:** the 5 appliance-validation items in §6, especially F12.