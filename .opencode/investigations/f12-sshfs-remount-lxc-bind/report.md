# Report — F12: sshfs restart at /media/usb vs LXC bind in saphir-av-eset

**Investigation**: `f12-sshfs-remount-lxc-bind` · **Issue**: #172 · **Status**: COMPLETED
(static analysis; dynamic confirmation pending appliance) · **Root cause status**:
stale-bind failure mode **structurally confirmed (static)**; EBUSY-mode occurrence
**not determined**.

## 1. Problem

Safecor's `DirectMountManager` restarts the sshfs mount at `/media/usb` on every
DISK_STATE event (SIGKILL pg → best-effort `fusermount3 -u` → relaunch+remount).
The `saphir-container-eset` LXC container's `/media/usb` bind is created once at
`lxc-start` (lazy start, f037135) and never re-established. What happens to the
container across a restart?

## 2. Environment

Saphir `fix/sshfs-remount-lxc-bind` (d2e17a1, incl. f037135) + Safecor v2
reference tree. Target: Alpine DomU `saphir-av-eset` (`direct_mount: ro`),
Debian LXC container, overlay rootfs. Method: read-only static analysis; no
appliance/Linux target available (macOS host).

## 3. Confirmed facts (static)

- **F13** Restart flow: `_direct_mount_manager.py` L494-557; unmount L709-735
  (single `fusermount3 -u`, timeout 10 s, no retry, EBUSY → log + proceed);
  mount L671-707 (success = sshfs process alive after 2 s, no functional
  check). Mount opts L609-630: no propagation options; no propagation calls
  anywhere in the manager.
- **F15** LXC bind: `saphir-container-eset/APKBUILD` L124 —
  `bind,optional,create=dir,noexec,nodev,nosuid`, **no propagation token**.
  DomU base: no shared/propagation setup anywhere (initd, post-install,
  scripts) → sshfs mount and bind are private (confirm on appliance via
  `findmnt -o TARGET,PROPAGATION` + `/proc/self/mountinfo`).
- **F16** Scan path: `scan-file.sh` runs odscan via `lxc-attach` → open FUSE
  handles through the bind for the whole scan; controller's host-side
  `os.path.exists` check (L85-93) does not validate the container view.
- **F17** Lifecycle: container started once, idempotently
  (`_eea_antivirus_controller.py` L375-440); **no `lxc-stop`/restart hook
  exists in product code**; nothing re-creates the bind after a remount.
- **F19** `on_usb_mountpoint_ready` fires **at most once per mount cycle**
  (`_system.py` L981-1008, L1022-1032); `is_usb_mountpoint_ready()` can stay
  True across the whole restart window → controller gets no remount
  notification; any watcher-based detection races a ~2 s window with 2 s polling.
- **F20** Only ESET is affected (ClamAV/viewer read `/media/usb` directly, no
  container bind).
- **F21** §8.11 self-heal requirement violated for the ESET path: sshfs
  self-heals, the container bind does not → fresh scans fail until
  container/domain restart.

## 4. Hypotheses (see `hypotheses.md`)

| Hypothesis | Status |
|---|---|
| H5.1a bind alone ⇒ EBUSY | **REFUTED** (umount(2) semantics: EBUSY = open files/cwd-root/child mounts; a bind copy in another namespace is not among them) |
| H5.1b EBUSY when container process holds an open file mid-scan; manager proceeds anyway | **PLAUSIBLE, occurrence UNTESTED** (manager explicitly anticipates it, L517-521/L713-717) |
| H5.2 stale bind after successful restart | **STRUCTURALLY CONFIRMED**: private bind + one-shot bind creation + no restart hook + one-shot watcher ⇒ stale/dead container view is the necessary outcome of any successful restart |
| H5.3 no self-heal (§8.11 violated) | **CONFIRMED** |
| H5.4 ClamAV/viewer unaffected | **CONFIRMED** |

Key nuance: the two modes are **not alternatives** — EBUSY (mid-scan replug)
and stale bind (between-scan replug) are the same structural defect surfacing
under different container activity; both leave the container stale, and the
post-EBUSY remount may additionally stack/leak mounts (F14, untested).

## 5. Validation-means inventory

| Mean | Feasible for F12? | Why |
|---|---|---|
| Appliance / real hardware (saphir-av-eset DomU console + USB replug) | **YES — the only end-to-end means** | Needed: DomU shell (`findmnt`, `/proc/self/mountinfo`, `lxc-attach -- ls /media/usb`), manager stderr (run `start-direct-mount.py` manually per initd comment), USB replug during scan |
| Local Docker dev env (`setup/docker/local-dev`) | NO | Image has no lxc/fuse3/sshfs (grep); nested Xen/LXC-on-Docker-on-macOS invalid |
| Safecor emulator | NO | Single-host emulation; no Xen DomU, no real sshfs mount, no LXC (grep of emulator tree) |
| DEVMODE / unit tests | NO | DEVMODE skips watcher + container start (`_constants.py:3`, controller L57-67); tests mock subprocess |
| Minimal FUSE repro on any Linux box (mount FUSE fs → bind into new mount ns → kill daemon → `fusermount3 -u` → remount → observe ns view/errno/stacking) | YES (cheap, non-appliance) | Settles kernel-semantics questions (F14) empirically; needs a Linux host with fuse3 (optionally lxc) |

## 6. Appliance test plan (to confirm root cause)

1. Boot, insert disk, wait mount + container RUNNING. Baseline:
   `findmnt -o TARGET,PROPAGATION,OPTIONS /media/usb` (DomU);
   `lxc-attach -n saphir-container-eset -- cat /proc/self/mountinfo | grep media`;
   confirm bind present, propagation flags (expect private).
2. **Scenario A — replug between scans** (container idle): unplug → watch
   manager log (`fusermount3 -u` rc, remount result) → inside container
   `ls /media/usb/<disk>` + odscan a file → record errno/behavior. Expect:
   stale/dead view (confirms H5.2).
3. **Scenario B — replug during active scan**: unplug mid-scan → expect EBUSY
   in manager log; check `findmnt /media/usb` for stacked mounts; repeat
   replugs to check mount-table leak; record odscan result for in-flight files.
4. **Scenario C — reconnect after disconnect**: verify host mount healthy but
   container still stale (self-heal violation, F21).
5. Collect: manager stderr, `dmesg` fuse lines, container-side errno, MQTT
   analysis request/response journal.

## 7. Fix directions and trade-offs

| Direction | Description | Pros | Cons / risks |
|---|---|---|---|
| **A. Bind propagation** (`rbind,rshared`/`rslave` on the LXC entry + shared DomU mount) | Textbook fix; unmount/remount propagate into container | No container restart; automatic | Requires Safecor change (manager must make the mount shared on EVERY remount — Saphir-side `--make-shared` hack breaks after first restart); shared-root blast radius on the DomU; security review needed (peer-group effects in a security product); LXC `optional` + propagation interaction untested |
| **B. Restart container on remount** (detect remount cycle → `lxc-stop`+`lxc-start`, or domain restart) | Fresh bind each cycle | Semantically robust; Saphir-only if detection works | Detection is fragile: watcher is one-shot (F19) and the unready window ~2 s vs 2 s polling; needs re-registration logic; in-flight scans killed (must integrate with ADR 0019 scenario 8.6/8.8 hold/resume); container start latency per replug; `restart_domain` for business domains currently refused non-forced (Safecor divergence) |
| **C. Mount inside the container namespace** (manager or agent inside container owns the FUSE mount) | No host bind at all | Eliminates the staleness class entirely | Big architectural change; `/dev/fuse` + vchan into container = privilege expansion (security review); host loses the mount (only ESET uses it in this DomU, so feasible in principle); highest effort |
| **D. Stable-parent / staging-path mount** (mount FUSE at a never-remounted path, bind or `--move` into place) | Avoids replacing the mounted path | — | Does NOT fix it: a private bind resolves at bind time and does not follow `--move` or a new mount (same staleness); would still need Safecor mount-point redesign |

**Recommendation**:
1. **First**: run the §6 appliance plan (and optionally the cheap Linux FUSE
   repro) to confirm which mode occurs in practice and the exact container-side
   symptoms — the fix should target the confirmed mode.
2. **Short term (Saphir-only)**: Direction B with re-registered mount watcher
   (re-register `on_usb_mountpoint_ready` after each fire; on re-fire with the
   container RUNNING → restart the container), gated on "no scan in flight"
   (defer/retry, integrate with 8.6/8.8 semantics). Validate the detection
   window on the appliance before committing.
3. **Cleaner medium term**: small Safecor-side addition — an explicit
   remount-cycle notification (or mount-generation counter) on the bus — so
   Saphir restarts the container on a reliable signal instead of racing the
   watcher. Cross-repo but small and clean.
4. Keep Direction A as a candidate only after a security review; reject D.
5. Whatever the fix: it must satisfy §8.11 (fresh full scan succeeds after a
   disk event without manual intervention) for the ESET path.

## 8. Remaining uncertainties

- Whether EBUSY actually occurs on replug-during-scan, and whether the
  post-EBUSY remount stacks or fails (mount-table leak unquantified).
- Exact container-side symptom of the stale view (errno/timeout seen by odscan).
- Appliance propagation flags (expected private; unverified).
- LXC version on target (unpinned `lxc` dep) — mount-entry semantics assumed
  stable across versions.
- Watcher re-registration viability as a detection mechanism (2 s window race).

## 9. Artifacts

`objective.md`, `plan.md`, `hypotheses.md`, `commands.md`, `findings.md`
(F13–F22 with file:line), this report. No logs dir content (no commands
produced large outputs; all evidence is file:line citations).
