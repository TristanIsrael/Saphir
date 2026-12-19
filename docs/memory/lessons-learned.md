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

**Restart behavior**: `DirectMountManager` restarts sshfs at `/media/usb` on **every disk event** (DISK_STATE → `__restart_sshfs`, L494-557): SIGKILL process group → best-effort `fusermount3 -u` (no retry; EBUSY logged and proceeded past) → relaunch + remount. No mount-propagation options anywhere in the manager. **Confirmed** by the #172 investigation (`.opencode/investigations/f12-sshfs-remount-lxc-bind/`): the restart stale-binds the LXC mount in the ESET container with no self-heal. Fix (issue #172, in review): remount-generation publication + controller-driven container restart — see `unresolved.md` (F12).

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

---

## LXC Cannot Start in Docker Desktop on macOS (clone3 ENOSYS)

**Verified**: 2026-12-13 (investigation `lxc-start-docker`, EXP-001..014 — workspace since deleted from `.opencode/investigations/`; durable findings preserved in this section)

**Reusable fact**: The Docker Desktop for macOS LinuxKit kernel (`7.0.14-linuxkit`, observed Nov 2026 build) does **not** implement the `clone3` syscall (ENOSYS, errno 38) on either x86_64 or aarch64. Confirmed via direct C `syscall(SYS_clone3, …)` probes with positive controls (`getpid`/`getuid` succeed) and negative controls (invalid syscall number 9999 returns identical ENOSYS). A syscall-table probe shows `pidfd_open` (#434) implemented but `clone3` (#435) absent — a pattern impossible for any upstream kernel, confirming a custom trimmed LinuxKit build. `io_uring_setup` is also ENOSYS despite `io_uring_disabled=0`, consistent with compiled-out syscalls.

**Consequence**: LXC 7.0 (Alpine 3.24) requires `clone3` to spawn containers with namespaces. **No LXC container can start** inside the `saphir-dev` Docker container on macOS. Reproduced with a minimal busybox rootfs — the failure is not ESET-specific. Seccomp (on/off), capabilities (full/default), cgroup delegation, host architecture (amd64 emulation vs native arm64) were all ruled out by controlled experiments (EXP-010, EXP-011, EXP-014). `fork()` and `unshare()` work correctly; `runc` tolerates missing `clone3` via legacy `clone()` fallback, but LXC 7.0 does not.

**Secondary (confirmed, masked)**: cgroup v2 delegation EBUSY from a populated root cgroup is real and fixable (empty root → all controller enables succeed), but non-fatal — fixing it does not let the container start (EXP-006 Case B). It would only surface on a kernel where `clone3` exists.

**Operational consequence**: Packages whose `build()` invokes `lxc-start` (currently `saphir-container-eset`, issue #173) **cannot be built in Docker Desktop on macOS**. They require a real Linux host/VM with a standard kernel — as the `saphir-container-eset` APKBUILD header already warns ("must be built on a regular virtual machine"). The production Safecor appliance is unaffected (standard kernel, LXC works there).

**Contradiction (RESOLVED 2026-12-14, coordinator — kept for provenance)**: The originally flagged conflict — `building.md` §2.3 presenting the privileged Docker container as the supported build path while this investigation shows LXC cannot start there — never actually coexisted in a committed document: §2.3 does not exist in HEAD; it is part of the uncommitted working-tree diff of the in-progress #173 workstream. The working-tree §2.3 already leads with the validated constraint warning (clone3 ENOSYS; build on a regular Linux VM; cross-references this section). Coordinator additionally fixed the evidence line (deleted `lxc-start-docker/` workspace no longer cited) and the §4.4 anchor within that uncommitted text. Commit pending with #173.

**Diagnostic procedure** (reusable when `strace` cannot decode syscalls on emulated architectures): use direct C `syscall()` bisection with positive/negative controls to detect absent syscalls, then probe the syscall table around the gap to characterize trimmed kernels. Probe sources (`clone3test.c`, `clone3ctl.c`, `sysprobe.c`, `mechtest.c`) were part of the `lxc-start-docker` investigation workspace, since deleted; the diagnostic method itself is preserved in this section.

---

## Chroot Cannot Run the ESET Engine (sysinfod EINVAL Crash Loop)

**Verified**: 2026-12-13/14 (EXP-CHROOT-01 on the real ESET DomU appliance; strace + diagnostic captures)

**Reusable fact**: Running the ESET engine (`odscan` + `startd` daemon set) via `chroot` onto the container rootfs on the DomU — instead of an LXC container — fails. `odscan --version` succeeds (glibc encapsulation works; the container's only role is glibc-on-Alpine/MUSL), but actual scans fail immediately ("Cannot connect to Confd" without daemons) or hang silently (killed by SIGTERM after a 90 s timeout, zero output) even with `startd` running. The hang reproduces on a local target, ruling out sshfs/mount issues.

**Root cause (verified)**: `sysinfod` enters a silent crash loop — respawned by `startd` roughly every minute, each instance logs only "Daemon sysinfod starting" then dies with a C++ `std::system_error` exception: EINVAL ("Invalid argument"). The exact failing syscall producing EINVAL was **not identified**.

**Hang mechanism (strongly supported, NOT nominatively proven)**: `odfeeder` blocks forever in `epoll_wait` and never opens the scan target, so `odscan` hangs silently. The blocking behavior is consistent with clients connecting to `sysinfod.sock` receiving connections that die without answering; the `odfeeder`↔`sysinfod` dependency was **not proven** by nominal instrumentation.

**Refuted hypotheses**: missing `eset-eea-*` users (all present in the rootfs — an earlier "missing users" finding was a capture artifact); sshfs/target-specific; D-Bus dependency; odfeeder silent death; execd dispatch stall.

**Decision**: the chroot approach is **abandoned** (user, 2026-12-14); **LXC remains the chosen approach** for the ESET container. The investigation workspace `.opencode/investigations/chroot-odscan-runtime/` was deleted after this lesson was recorded. Distinct from — and unaffected by this abandonment — is the **build chroot** `setup/chroot/chroot-build.sh` (Alpine minirootfs used to build APKs); see `docs/development/building.md`. The separate LXC build constraint (#173) is tracked in `unresolved.md` and above.

---

## Antivirus Engine Capabilities (Appliance Probes, 2026-12-18)

**Verified**: 2026-12-18 on live Saphir appliance. Versions as reported by the investigation reports: ClamAV clamd 1.4.7 / DB 28208 running directly in the ClamAV DomU (no LXC; av-engine report §2); ESET Endpoint Antivirus 13.2.4.0 in LXC container `saphir-container-eset` (analysis-stall report). *(Earlier drafts of this line listed "Safecor 4.3.0, Alpine 3.20, ClamAV 1.4.4, ESET Endpoint 9.2, kernel 6.6.116" — those version strings appear in **no** investigation artifact; corrected 2026-12-18.)*
**Sources**: `.opencode/investigations/av-engine-capabilities/` (report.md, findings.md, hypotheses.md — T1–T7) + `.opencode/investigations/batch-probe-q12-t7/` (report.md, scripts/probe_a.py, scripts/probe_b.sh — Q12/T7). Both workspaces are the re-runnable probe artifacts for post-P1 appliance validation (KEEP); facts are consolidated below.

### ESET `odscan` Directory Target (T1, Q12)

**Fact**: ESET `odscan` accepts directory targets (`odscan --analyse-args='-M --ae --bv --nt --scan-files --file-mask *' -A -a /mnt/usbstick/<dir>`) and detects/auto-deletes embedded EICAR (rc=1, log: `objects: 1`, `threat:...is removed`, `cleaned: yes`). Verified twice.

**But**: directory target is ~3.8× slower than file-batch scan (Q12 verified: 50 clean files in 95 ms as batch args vs. 360 ms as directory target; ratio 3.8× for 50 files, 2.9× for 100 files, gap widening with volume).

**Consequence for ADR-0020**: `odscan --dir` is a **safety fallback only** (never lose a file). The primary lot path must remain per-file batch args — the only way to achieve the ~7× scan-time gain that justifies ADR-0020 (measured: 200-file batch ≈380 ms vs. ≈2.6 s sequential).

### ESET `lslog` Mid-Scan Limitations (T3/T4 + av-engine-capabilities T6)

**Fact**: `/opt/eset/tmp/lslog` grows during long scans (~248 KiB for a 60 s 100×EICAR scan) but **contains no `Scanning...` line** (verified by grep). Progress is only visible via the QML `statusText`.

**Appliance-level detail (av-engine-capabilities T6, verified twice)**: the ods `.dat` log grows once (~5 s) then stays flat — not incremental per-file progress. During an active scan with `log_name` known: `lslog --ods-details` returns zeroed counters; `-c --ods-events`/`--ods-notscanned` fail with "Invalid response: Unspecified error". Full results exist ONLY after completion. Practical notes: `lslog` lives at `/opt/eset/eea/sbin/lslog` in the container (bare name and `bin/` fail); backgrounding that survives is host-side `nohup lxc-attach ... &` (inner `nohup` inside `lxc-attach sh -c` does not).

**Consequence**: Do not design progress monitoring on lslog. It is unsuitable for mid-scan telemetry.

### ESET `odscan` Exit Codes (Q12, cross-referenced SPH-101)

**Observed**: 
- rc=1 = threat detected (log line: `infected: ... EICAR-Test-File` or `threat:...is removed`)
- rc=10 = scan of *damaged/corrupted* archive (`error: archive is damaged or password protected`, `objects: 0`, `cleaned: no`, threat still present on disk)

**Tension with SPH-101**: Code maps rc=10 → `FileClean` (security audit 2026-12-17). However, the probe shows rc=10 can mean *not fully scanned* (damaged archive, threat still present). This is **unresolved** — see `unresolved.md` SPH-101 entry.

### ClamAV Batch vs. Sequential (T7, Q12)

**Fact**: ClamAV batch is ~1.2× faster than sequential, NOT ~7× (T7/Q12 verified):
- 200 clean files: batch 14.42 s vs. sequential 17.31 s (1.2×)
- 100-file batch: 7.36 s vs. 7.77 s sequential (1.06×)

**Consequence**: The ~7× gain measured on ESET **must NOT be claimed for ClamAV**. ADR-0020's per-lot throughput gain is real but modest for ClamAV; its main benefits are per-file verdict attribution and abort safety, not wall-clock speed.

### ClamAV `--fdpass` Multi-File Batch (T2)

**Fact**: `clamdscan --fdpass --multiscan --stdout file1 file2 ...` prints one `file: FOUND/OK` line per file. On mixed lots (clean + EICAR): ClamAV flags only the EICAR, all others `OK` (rc=1).

**Consequence**: Full per-file attribution is confirmed. The ADR-0020 per-file verdict design is viable.

### ClamAV Damaged Archive Tolerance (T5)

**Fact**: ClamAV tolerates damaged/corrupted archives gracefully:
- rc=0 on zero-byte/corrupted/garbage-extension files
- `Heuristic.Encrypted.Doc.Unwanted` FOUND on password-protected docx
- Corrupted EICAR (truncated) is still detected

**No crash, no hang.** ClamAV is robust against malformed input.

### ClamAV Abort Safety (T6)

**Fact**: SIGTERM to worker mid-scan of a 300-file lot → clean exit rc=143 in ~3.6 s, no zombie clamd process, no orphaned file handles.

**Appliance-level corroboration** (av-engine-capabilities T4b/T4d, 2026-12-18): SIGTERM → rc=143 confirmed again on the appliance; product-style abort `killall -9 clamdscan` kills only the clamdscan **client** — `clamd` survives (`--ping` OK, next scan OK immediately after).

**Consequence**: The bounded-queue + worker-pool abort model is safe. Workers can be terminated cleanly at any point during a lot; a hard client kill does not damage the clamd daemon.

### ClamAV Concurrency (Q12)

**Fact**: 2 concurrent 100-file lots complete in ≈1.5× the time of 1 lot (no linear degradation, no deadlock).

**Consequence**: 2-worker pool is viable for ClamAV. Higher concurrency was not tested.

### `lxc-attach` argv Envelope (T7)

**Fact (Q12, batch-probe)**: 64 paths × 150 chars ≈ 9.7 KB, 128 paths × 300 chars ≈ 38.4 KB — both succeed (rc=0).

**Fact (av-engine-capabilities T7, multi-arg bisection)**: DomU `getconf ARG_MAX` = 131072, container = 2097152. N × 150-char path args through `lxc-attach -- /bin/echo`: OK up to 10000 paths (~1.55 MB argv); rc=126 "Argument list too long" at 13000 (~2.0 MB, container ARG_MAX boundary). Single arg: 100 KB OK, 200 KB fails (kernel MAX_ARG_STRLEN = 128 KiB cap).

**Envelope**: ~13× margin below the ~512 KB kernel `ARG_MAX` floor for the lot-size path.

**Safe lot cap for `lxc-attach` invocation**: ≤64 paths × ≤150 chars (Q12, 64-file lot succeeded). Do NOT raise the lot cap beyond this without re-probing.

### ClamAV File Permissions (Q12)

**Fact**: Root-copied USB files (mode 600, root:root) are unreadable by `clamscan` (user `clam`); `chmod 644` fixes it (`OK` instead of `Can't open file`).

**Consequence**: Any lot file must be world-readable before ClamAV scan. The copy stage must set mode 644 (or ensure `clam` can read the file).

### ClamAV Concurrency Ceiling (av-engine-capabilities T4d, 2026-12-18)

**Fact**: 8 concurrent `clamdscan` invocations (1 file each) → all rc=0, total wall 0.35 s; 3-way parallel also rc=0,0,0. No practical concurrency wall observed (clamd `MaxConnectionQueueLength=15`). `id clamav`: uid=102, groups `clamav` + `safecor` (gid 2000) → reads USB corpus `0770 1002:safecor` in place without copy.

**Consequence**: Higher ClamAV concurrency is viable beyond the 2-worker pool; the in-place read (no staging copy) is proven safe. (The earlier Q12 result — 2 concurrent 100-file lots at ≈1.5× single-lot time — remains the conservative reference.)

### ClamAV Dir-Scan Output Caveat (av-engine-capabilities T4b, 2026-12-18)

**Fact**: `clamdscan` on a directory target with an all-clean corpus prints ONE line `<dir>: OK` + summary — **no per-file attribution lines** (unlike multi-path invocation, which gives per-file `: OK`/FOUND lines). Damaged archives are tolerated: rc=0 OK (vs ESET rc=10).

**Consequence**: For per-file verdicts (ADR-0020 consensus), dispatch explicit file paths, never a directory target. Dir scans are fine only for whole-corpus sanity checks.

### Batch Output Parsing Contracts (2026-12-18 appliance probes; adopted by `feat/batch-analysis` a7ec2e9)

**Verified**: appliance probes (`.opencode/investigations/av-engine-capabilities/report.md`, `.opencode/investigations/batch-probe-q12-t7/`); parser contracts exercised by the batch pipeline regression suite (798 passed, 2026-12-19).

**ESET `odscan` batch contract**:
- stdout carries **only a 59-byte JSON header**; per-file verdicts exist **only** in the ods logs, read via `lslog` **after** the scan returns (rc).
- rc semantics: **0 / 10 / 100**; rc=100 = **too many paths** (must be split into lots).
- A file with **no lslog line after rc** = `not_scanned` (no verdict may be inferred).
- Speedup: the **>=5x** batch gain applies to **ESET ONLY** (measured ~7× for 200-file lots, Q12). ClamAV batch is **attribution/robustness only** (~1.2×, I/O-bound). End-to-end speedup is bounded by the **slowest engine** (consensus requires both verdicts).

**ClamAV batch contract** (`clamdscan --no-summary`):
- Per-path lines: `"<path>: OK"` / `"<Sig> FOUND"`.
- rc semantics: **0 / 1 / 2**; **rc not in {0, 1} => `not_scanned`** (no verdict).

**Lot sizing**: lot size **<=64 is safe** against the DomU `ARG_MAX` = 131072 envelope (Q12/T7, ~13× margin; safe cap <=64 paths x <=150 chars — see "lxc-attach argv envelope" above).

**Damaged-zip divergence**: same damaged archive → **ClamAV rc=0** vs **ESET rc=10** — cross-engine verdict divergence is a known probe-verified behavior (relates to the SPH-101 rc=10 ambiguity, tracked in `unresolved.md`).

---

## OpenCode Environment / Tooling

**Verified**: 2026-12-18 (this session)

- `rg` is not on PATH on this machine; use the `grep` tool (ripgrep-backed).
- **Reliable backgrounding on this host**: The Bash tool's `background:true` + `nohup ... &` pattern produced empty logs and never-fired triggers on 2026-12-18. The robust pattern is: host-side `nohup lxc-attach -n <domain> -- sh -c '<script>' > /tmp/<label>.log 2>&1 &` launched from a *foreground* shell command, then poll the log file. Do NOT rely on inner `nohup` inside the attached shell.

---

## Batch Bridge Lifecycle Patterns (feat/batch-analysis P2, verified by regression tests)

**Verified**: 2026-12-19 — branch `feat/batch-analysis`, commits `0ef7769`/`a7ec2e9`; regression suite 798 passed / 1 xfailed / 6 subtests / 0 errors; review verdicts final P2 APPROVE, N6-R1-B delta APPROVED with independent negative verification.

**Bridge discard-latch pattern** (`batch_analysis_bridge.py`): the discard state must be **set synchronously at `reset()`**; `on_run_complete` forwarding is gated on the latch (results arriving after reset are discarded, not forwarded to the controller); the latch is cleared **BEFORE** `orchestrator.start()` — on **both** the inline and the worker paths. Setting the latch after `start()` would drop a run that completes synchronously (see zero-lot below).

**run_id guard is the backstop**: the controller-side `run_id` guard — not FIFO ordering — is what protects against re-entrant pump-worker results (a stale lot completing for an older run is rejected by id, regardless of arrival order). Do not rely on queue ordering for correctness.

**Zero-lot run completes synchronously**: with no lots to process, `orchestrator.start()` returns having already completed the run — any pre-start state change (e.g. clearing the discard latch) therefore happens too late if placed after `start()`.

**Start handshake blocks the caller**: `start()` performs a handshake that blocks the calling thread up to **`START_APPLY_TIMEOUT_S = 10.0`** — callers must account for this synchronous stall (do not call from the UI thread path without justification).
