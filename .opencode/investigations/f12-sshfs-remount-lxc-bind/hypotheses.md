# Hypotheses register — F12

| ID | Hypothesis | Status (static) | Evidence |
|----|-----------|-----------------|----------|
| H5.1 | **EBUSY scenario**: the container's live bind makes `fusermount3 -u` fail EBUSY on every restart, and the subsequent mount conflicts with the stale mount. | **PARTIALLY DETERMINED — occurrence undetermined; "bind alone causes EBUSY" sub-claim refuted by mount semantics** | F13, F14, F18 |
| H5.1a | Sub-claim: a bind mount held by the container alone (no open files) makes the host mount busy → EBUSY. | **REFUTED (kernel semantics, high confidence; needs appliance confirmation)**: umount(2) EBUSY conditions are open files / cwd-root / child mounts (umount(2)); a bind copy in another mount namespace is not among them. The bind keeps the SUPERBLOCK alive, not the mount busy. | F14 |
| H5.1b | Sub-claim: EBUSY occurs when a container process holds an open file on the bind at restart time (e.g. odscan mid-scan), and the manager proceeds to remount anyway, leaving the old mount in place (stacked or conflicting). | **PLAUSIBLE, mechanism sound; occurrence + aftermath (stacking vs failure, mount-table leak) UNTESTED** — needs appliance. The manager code explicitly anticipates EBUSY and proceeds (`_direct_mount_manager.py` L517-521, L713-717). | F13, F14, F16 |
| H5.2 | **Stale bind scenario**: when unmount+remount succeeds (no open files), the container's bind keeps referencing the OLD (dead) superblock → stale/dead view inside the container while the host sees the new mount. | **STRUCTURALLY CONFIRMED (static)**: no propagation anywhere in the chain + bind created once at container start + container never restarted on remount + mount watcher fires at most once per cycle → the stale view is the necessary outcome whenever the restart succeeds. Runtime symptom (errno/behavior seen by odscan) UNTESTED. | F13, F15, F16, F17 |
| H5.3 | (derived) Neither mode self-heals: §8.11 self-heal requirement is violated for the ESET path; scans keep failing until container/domain restart. | **CONFIRMED (static)**: no restart hook exists (no `lxc-stop` in product code; controller start is idempotent; watcher one-shot). | F16, F17, F19 |
| H5.4 | (derived) ClamAV domain and viewer are unaffected (no container; they read `/media/usb` directly in their own DomU). | **CONFIRMED (static)**: no `lxc-*` in saphir-av-clamav (prior F5); viewer domain has no container bind. | F20 |

## Legend

- CONFIRMED: supported by sufficient static evidence (kernel/mount semantics
  + code paths), no dynamic validation performed.
- REFUTED: contradicted by evidence (semantics).
- PARTIALLY DETERMINED / UNTESTED: mechanism identified, occurrence or exact
  runtime behavior requires appliance/dynamic testing.
