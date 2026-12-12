# Lessons Learned — Verified Patterns & Procedures

> **Scope**: Reusable knowledge extracted from development sessions, investigations, and verified fixes.
> **Validation rule**: Only facts verified by testing, code review, or empirical observation are recorded here. Unverified hypotheses go to `unresolved.md`.

## Boot Runlevel Ordering (Safecor DomU)

**Verified**: 2026-12-12 (issue #171 investigation, static analysis of both trees; hypotheses F1–F2 in `.opencode/investigations/eset-lxc-usb-mount-readiness/findings.md`)

**Procedure**: A DomU package post-install that depends on a `default`-runlevel service **will always fail at boot** — check the inittab runlevel ordering before adding runtime dependencies in post-install.

**Details**:
- Safecor DomU `inittab` (`safecor-core/domu_apkovl.tmpl/etc/inittab`) is strictly sequential: `::wait:/sbin/openrc boot` then `::wait:/sbin/openrc default`.
- `safecor-core-init` (boot runlevel) runs `apk update && apk upgrade && apk add` synchronously (L34-36) → executes **all package post-installs** (including `saphir-av-eset.post-install`) inside the `boot` runlevel.
- Services added with `rc-update add <service> default` (like `direct-mount`, added by `safecor-domu-base.post-install:25`) do not start until **after** `boot` completes.
- Grep of both trees confirmed: no competing early start of `direct-mount` exists.

**Consequence**: A post-install that waits for a `default`-runlevel service always times out, because the service cannot exist yet during `boot`. The 60 s timeout length was irrelevant (hypothesis H2 rejected).

**Correct pattern**: Use event-driven readiness signals (`System.on_usb_mountpoint_ready`) instead of boot-time polling. This is also NFR-3 compliant: cross-domain readiness is established through MQTT events, and "polling and retry loops are forbidden to establish the readiness of a remote component" (Safecor plan note; local `/proc/mounts` checks are explicitly out of NFR-3 scope).

---

## Direct Mount Semantics (Safecor v2)

**Verified**: 2026-12-12 (static analysis, F3 in `.opencode/investigations/eset-lxc-usb-mount-readiness/findings.md`)

**Reusable fact**: The `direct-mount` OpenRC service `start()` only backgrounds the manager (`start-direct-mount.py`); the actual `/media/usb` sshfs mount appears **asynchronously** when the component reaches READY (`__mount_if_not_mounted`, `_direct_mount_manager.py` L400-407). The mount is proactive and disk-independent (no disk needed at boot — H4 rejected).

**Consequence**: Never assume an OpenRC `after direct-mount` dependency implies the mount exists — `after` orders against service **start**, not against the **mount** (which arrives later on READY).

**Correct pattern**: Only event-driven consumers (`System.on_usb_mountpoint_ready`) or bounded local checks (`System.is_usb_mountpoint_ready()`, out of NFR-3 scope) can reliably observe the mount.

**Restart behavior**: `DirectMountManager` restarts sshfs at `/media/usb` on **every disk event** (DISK_STATE → `__restart_sshfs`, L494-557): SIGKILL process group → best-effort `fusermount3 -u` (no retry; EBUSY logged and proceeded past) → relaunch + remount. No mount-propagation options anywhere in the manager. See `unresolved.md` (F12) for the open container-bind interaction risk.

---

## Shell Pipeline Return Codes

**Verified**: 2026-12-12 (issue #171 implementation, commit f037135)

**Lesson**: In a shell pipeline, the return code is that of the **last** command.

**Observed defect**: The old ESET readiness ping loop contained a pipeline whose `awk '{print $2}'` stage had a syntax error (rc=2). The pipeline therefore returned rc=2 on every iteration regardless of the mount state, and the ping loop spun forever.

**Correct pattern**: Always verify the return code of pipelines; if an intermediate command's status matters, check each stage's rc explicitly (or use `set -o pipefail` in bash — not portable to `/bin/sh`).

---

## ClamAV Domain Isolation

**Verified**: 2026-12-12 (investigation F5 in `.opencode/investigations/eset-lxc-usb-mount-readiness/findings.md`)

**Reusable fact**: The ClamAV domain (`saphir-av-clamav`) has **no LXC container** and **no `/media/usb` poll** in its post-install — it runs `clamd` locally and USB readiness is handled at the Python level by the abstract controller gate.

**Consequence**: Boot-ordering defects of the class "container start vs. mount readiness" are **ESET-container-specific**; the ClamAV package is not exposed.

---

## Package Dependency Propagation (APK) & CI Reserve

**Verified**: 2026-12-12 (issue #171 package rebuild; APKBUILD and `build-all.yml` inspection)

**Pattern**: When a shared library (`saphir-lib`) is rebuilt, consumers (`saphir-gui`, `saphir-av-clamav`, `saphir-av-eset`) pick up the new version via the **non-versioned dependency** in their APKBUILD `depends` — no version pin update needed in consumers.

**CI implication (verified)**: The `detect-changes` job in `.github/workflows/build-all.yml` maps only `[saphir]="setup/packages/saphir/saphir"` in its path array — changes under other package directories (`saphir-lib`, `saphir-av-eset`, …) do **not** flag any package as changed.

**Workaround (used for #171)**: `workflow_dispatch` with force flags (`force-saphir-lib`, `force-saphir-av-eset`). Tracked as a deferred item in `unresolved.md`.
