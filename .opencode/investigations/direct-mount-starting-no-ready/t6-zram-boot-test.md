# T6 — zram swap boot test: safecor-sys-usb 2.0-r6 validation over 5 consecutive reboots

- **Date:** 2026-12-17, 16:35–16:56 UTC
- **Package under test:** `safecor-sys-usb` 2.0-r6 (Safecor commit `9b8b432a`, branch `fix-290`)
- **Baseline:** `safecor-sys-usb` 2.0-r5 (see `t4-oom-root-cause.md`)
- **Verdict:** **PASS — 5/5 boots** (details in §5)
- **Evidence:** `t6-logs/` (this directory); per-boot files listed in §9

## 1. Objective and scope

Validate that safecor-sys-usb 2.0-r6 removes the deterministic OOM
SIGKILL observed on r5, by running 5 consecutive clean reboots of the
`sys-usb` DomU on the Safecor appliance and collecting per-boot
evidence (including the K1/SEC-411 security-audit additions).

### r5 baseline (reference)

- Controller killed by the OOM killer at kernel t≈13.6 s, deterministic
  3/3 (evidence: `t4-oom-root-cause.md`).
- `safecor_direct_mount` (DMM) state stuck at `"starting"` since
  2026-12-16 23:14 (Dom0 MQTT journal).
- r5 kernel tuning included `vm.min_free_kbytes=102400`.

### r6 change set (commit `9b8b432a`)

1. Removal of the `vm.min_free_kbytes=102400` sysctl.
2. Addition of an idempotent zram swap setup executed before controller
   start: lz4 compression, 200 MiB (`disksize` 209715200), priority 100.

Scope note: T6 validates both changes together as one release. The boot
evidence does not isolate which of the two changes removes the OOM
(the r5 baseline bundled the min_free sysctl and had no zram).

### Success criterion

- DMM state reaches `"ready"` after each reboot (criterion from Safecor
  `docs/architecture/system-workflow.md`).
- No OOM events (DomU `dmesg` grep + `/proc/vmstat` `oom_kill`).
- Controller process alive after boot (`rc-service` status + `ps`).
- zram swap active and functional (lz4 selected, swap registered).

## 2. System and environment

| Item | Value |
|---|---|
| Appliance | Safecor (Xen), Dom0 host `saphir` |
| Domain under test | `sys-usb` DomU (max 2 vCPU, 512 MiB per `xl list -l`) |
| Dom0 access | SSH `admin@saphir` (password auth, sudo) |
| DomU access | serial console via helper `console-interact.py` (root, empty password) |
| Clocks | Dom0 `date -u` = UTC; Dom0 `messages.log` timestamps = local CET (UTC+1); DomU clocks in sync with Dom0 during this series |
| r6 artifact | CI run `50101746823` (workflow_dispatch, `force-safecor-sys-usb=true`, branch fix-290) |
| Deployment | `/tmp/deploy290r6.sh` on Dom0: apk copy → `apk index -d ALPINE` → `abuild-sign` → verify `V:2.0-r6` in index → mksquashfs (temp name) → atomic `mv`; rollback backup `/tmp/APKINDEX.tar.gz.bak-r6-1797525204` |
| Installed version | safecor-sys-usb 2.0-r6 — 122/122 packages installed and post-install executed at every boot (core-init runs `apk` each boot) |
| Reboot method | Dom0 `/usr/lib/safecor/bin/reboot-domain.sh sys-usb` (xl reboot; returns when domain is back with a new domid) |
| Domid progression | 6 → 7 → 8 → 9 → 10 → 11 |
| Final state at end of series | sys-usb domid 11 running, DMM `ready` |
## 3. Summary of the 5 boots

All times UTC (Dom0 clock). *Boot duration* = `xl reboot` start →
`reboot-domain.sh` return. *t-ready* = reboot start → first DMM
`"ready"` in Dom0 `messages.log` (MQTT journal; raw journal timestamps
are CET = UTC+1). Per-boot metrics are in §4.

| Boot | domid | Reboot window (UTC) | Boot duration | Controller pid (start time) | Controller alive at check | DMM final state | t-ready | MemFree / MemAvailable (kB) | vmstat oom_kill | DomU dmesg OOM | "WARNING: lz4" |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 6→7 | 16:35:25→16:36:04 | 39 s | 2651 (16:36:15) | yes | ready | 56 s | 83400 / 165140 | 0 | none | none |
| 2 | 7→8 | 16:42:07→16:42:48 | 41 s | 2651 (16:42:58) | yes | ready | 59 s | 83140 / 164864 | 0 | none | none |
| 3 | 8→9 | 16:45:27→16:46:09 | 42 s | 2649 (16:46:20) | yes | ready | 59 s | 83592 / 165312 | 0 | none | none |
| 4 | 9→10 | 16:50:03→16:50:45 | 42 s | 2650 (16:50:56) | yes | ready | 124 s | 68596 / 150204 | 0 | none | none |
| 5 | 10→11 | 16:52:54→16:53:36 | 42 s | 2416 (16:53:43) | yes | ready | 56 s | 81744 / 164372 | 0 | none | none |

Note on boot 4: t-ready = 124 s due to transient `my_config` query
timeouts (anomaly A1, §6); the delay is in topology discovery, not in
memory behavior or r6-specific code.

OOM column note: Dom0 `messages.log` is the MQTT journal only (no
kernel events); OOM evidence is therefore taken from DomU `dmesg` and
`/proc/vmstat` (see §4). No OOM-related entries were observed in the
Dom0 journal during the series.
## 4. Per-boot detail

Metrics captured post-boot via console (checks ran ~90–220 s after
reboot start). "not captured" = value not present in the retained
evidence for that boot.

### 4.1 Boot 1 (domid 6→7) — evidence: `t6-logs/boot1-evidence.log`

| Metric | Observed value |
|---|---|
| Controller pid / user | pid 2651, started 16:36:15; user `svc-sys-usb-controller` (ps w column truncated `svc-sys-`; numeric uid not captured separately) |
| Controller service | `rc-service safecor-sys-usb-controller status`: started |
| DMM state sequence (Dom0 journal) | starting (17:36:15) → starting (17:36:17) → **ready (17:36:21)** — first "ready" ever observed |
| DMM final state | ready |
| min_free_kbytes | 2520 (default; NOT 102400) |
| /proc/swaps | `/dev/zram0 partition 204796 used 0 priority 100` |
| SwapTotal / SwapFree / SwapCached | 204796 / 204796 / 0 kB |
| zram comp_algorithm | `lzo-rle lzo [lz4] zstd` — lz4 ACTIVE |
| zram disksize | 209715200 (200 MiB) |
| zram mm_stat | `4096 63 20480 0 20480 0 0 0 0` (orig 4096 B, compressed 63 B — lz4 working) |
| MemFree / MemAvailable | 83400 / 165140 kB |
| vmstat oom_kill / allocstall / pgscan / pgsteal | 0 / 0 / 0 / 0 |
| DomU dmesg OOM grep | EMPTY (no oom / out of memory lines) |
| DomU dmesg zram | `zram: Added device: zram0` t=9.60 s; `Adding 204796k swap on /dev/zram0. Priority:100` t=9.61 s |
| Boot duration | 39 s; controller start ≈ kernel t+9 s; DMM ready 56 s after reboot start |
| OOM in Dom0 messages.log | none (journal is MQTT-only) |
| "WARNING: lz4" line | none (zram block silent on success) |
| min_free sysctl line in boot output | none (only `vm.vfs_cache_pressure=200`, `vm.compaction_proactiveness=100`) |
| Install | (122/122) safecor-sys-usb 2.0-r6; post-install executed; controller `[ ok ]` |
| Cores | `/var/log/safecor/cores/` empty |
| DMM sftp sandboxes | bwrap/setpriv running (reuid 1002) |
| Anomalies | none (boot watch retained tail only; full ring-buffer not saved for boot 1) |

### 4.2 Boot 2 (domid 7→8) — evidence: `t6-logs/boot2-evidence.log` + `boot2-full.log`

| Metric | Observed value |
|---|---|
| Controller pid / user | pid 2651, started 16:42:58; user `svc-sys-usb-controller` (confirmed via directory listing in full capture) |
| Controller service | started |
| DMM state sequence (Dom0 journal) | off (17:42:10) → starting (17:42:58) → starting (17:43:00) → **ready (17:43:06)** |
| DMM final state | ready |
| min_free_kbytes | 2520 (default; NOT 102400) |
| /proc/swaps | `/dev/zram0 partition 204796 used 0 priority 100` |
| SwapTotal / SwapFree / SwapCached | 204796 / 204796 / 0 kB |
| zram comp_algorithm | lz4 ACTIVE |
| zram disksize | 209715200 |
| zram mm_stat | `4096 63 20480 0 ...` (lz4 working) |
| MemFree / MemAvailable | 83140 / 164864 kB |
| vmstat oom_kill / allocstall / pgscan / pgsteal | 0 / 0 / 0 / 0 |
| DomU dmesg OOM grep | EMPTY |
| DomU dmesg zram | t=9.85 s added; swap added t=9.88 s, Priority:100 |
| Boot duration | 41 s; DMM ready 59 s after reboot start |
| OOM in Dom0 messages.log | none (journal is MQTT-only) |
| "WARNING: lz4" line | none (only the usual `WARNING: setup-vchan has already been started`) |
| Install | (122/122) 2.0-r6; post-install executed |
| Cores | empty; tmpfs / 382M, 119M used (32%) |
| Anomalies | A2 (transient clamav liveness failure, recovered — §6); APKINDEX warning at t=5.04 s (§6) |
### 4.3 Boot 3 (domid 8→9) — evidence: `t6-logs/boot3-evidence.log` + `boot3-full.log`

| Metric | Observed value |
|---|---|
| Controller pid / user | pid 2649, started 16:46:20 (controller log line in full capture); user `svc-sys-usb-controller` (directory listing in full capture) |
| Controller service | started |
| DMM state sequence (Dom0 journal) | off (17:45:31) → starting (17:46:20) → starting (17:46:22) → **ready (17:46:26)** |
| DMM final state | ready |
| min_free_kbytes | 2520 (default; NOT 102400) |
| /proc/swaps | `/dev/zram0 partition 204796 used 0 priority 100` |
| SwapTotal / SwapFree / SwapCached | 204796 / 204796 / 0 kB |
| zram comp_algorithm | lz4 ACTIVE |
| zram disksize | 209715200 |
| zram mm_stat | `4096 63 20480 0 ...` (lz4 working) |
| MemFree / MemAvailable | 83592 / 165312 kB |
| vmstat oom_kill / allocstall / pgscan / pgsteal | 0 / 0 / 0 / 0 |
| DomU dmesg OOM grep | EMPTY |
| DomU dmesg zram | swap added with Priority:100 (grep count 1 in full capture) |
| Boot duration | 42 s; DMM ready 59 s after reboot start |
| OOM in Dom0 messages.log | none (journal is MQTT-only) |
| "WARNING: lz4" line | none (grep -c on full capture = 0; also 0 for 'invoked oom-killer', 'Out of memory', 'min_free_kbytes =') |
| Install | (122/122) 2.0-r6; post-install executed |
| Cores | empty |
| Anomalies | APKINDEX warning at t≈5 s (§6, pre-existing) |

### 4.4 Boot 4 (domid 9→10) — evidence: `t6-logs/boot4-evidence.log` + `boot4-full.log`

| Metric | Observed value |
|---|---|
| Controller pid / user | pid 2650, started 16:50:56; user `svc-sys-usb-controller` |
| Controller service | started |
| DMM state sequence (Dom0 journal) | off (17:50:07) → starting ×3 (retry loop) → **ready (17:52:07)** |
| DMM final state | ready |
| min_free_kbytes | 2520 (default; NOT 102400) |
| /proc/swaps | `/dev/zram0 partition 204796 used 0 priority 100` |
| SwapTotal / SwapFree / SwapCached | 204796 / 204796 / 0 kB |
| zram comp_algorithm | lz4 ACTIVE |
| zram disksize | 209715200 |
| zram mm_stat | `4096 63 20480 0 ...` (lz4 working) |
| MemFree / MemAvailable | 68596 / 150204 kB (lowest of the series; still healthy) |
| vmstat oom_kill / allocstall / pgscan / pgsteal | 0 / 0 / 0 / 0 |
| DomU dmesg OOM grep | EMPTY |
| DomU dmesg zram | t=10.02 s added; swap added t=10.05 s, Priority:100 |
| Boot duration | 42 s; DMM ready 124 s after reboot start (anomaly A1 delay) |
| OOM in Dom0 messages.log | none (journal is MQTT-only) |
| "WARNING: lz4" line | none (grep -c on full capture = 0; also 0 for 'invoked oom-killer', 'Out of memory', 'min_free_kbytes =') |
| Install | (122/122) 2.0-r6; post-install executed |
| Cores | empty; uptime at check 84.63 s, load 0.62 |
| Anomalies | A1 (my_config timeout retries, self-healed — §6) |

### 4.5 Boot 5 (domid 10→11) — evidence: `t6-logs/boot5-evidence.log` + `boot5-full.log`

| Metric | Observed value |
|---|---|
| Controller pid / user | pid 2416, started 16:53:43; user `svc-sys-usb-controller` |
| Controller service | started |
| DMM state sequence (Dom0 journal) | starting (17:53:43) → starting (17:53:45) → **ready (17:53:50)** |
| DMM final state | ready |
| min_free_kbytes | 2520 (default; NOT 102400) |
| /proc/swaps | `/dev/zram0 partition 204796 used 0 priority 100` |
| SwapTotal / SwapFree / SwapCached | 204796 / 204796 / 0 kB |
| zram comp_algorithm | lz4 ACTIVE |
| zram disksize | 209715200 |
| zram mm_stat | `4096 63 20480 0 ...` (lz4 working) |
| MemFree / MemAvailable | 81744 / 164372 kB |
| vmstat oom_kill / allocstall / pgscan / pgsteal | 0 / 0 / 0 / 0 |
| DomU dmesg OOM grep | EMPTY |
| DomU dmesg zram | t=6.91 s added; swap added t=6.93 s, Priority:100 |
| Boot duration | 42 s; controller start ≈ kernel t+7 s; DMM ready 56 s after reboot start |
| OOM in Dom0 messages.log | none (journal is MQTT-only) |
| "WARNING: lz4" line | none (grep -c on full capture = 0; also 0 for 'invoked oom-killer', 'Out of memory', 'min_free_kbytes =', 'my_config timeout') |
| Install | (122/122) 2.0-r6; post-install executed |
| Cores | empty; uptime at check 85.71 s, load 0.55 |
| Anomalies | A2 (transient liveness failures on both channels, recovered in 3 s — §6) |
## 5. Verdict

**PASS — 5/5 boots.**

Observed on every one of the 5 consecutive reboots (never observed
under r5):

1. `safecor_direct_mount` reached state `"ready"` (DMM was stuck
   `"starting"` under r5 since 2026-12-16 23:14).
2. Zero OOM events: DomU `dmesg` OOM grep empty on all boots;
   `/proc/vmstat` `oom_kill`, `allocstall_*`, `pgscan_*`, `pgsteal_*`
   all 0 on all boots; no `invoked oom-killer` / `Out of memory` lines
   in any full console capture (grep -c = 0).
3. zram swap active and functional on all boots: `/dev/zram0` 204796 kB
   priority 100 in `/proc/swaps`; SwapTotal 204796 kB; lz4 selected
   (`[lz4]`); mm_stat shows real lz4 compression (4096 B → 63 B).
4. `vm.min_free_kbytes` = 2520 (default) on all boots; no
   `min_free_kbytes =` line in any boot output (r5's 102400 removed).
5. Controller alive on all boots (`rc-service` started; process present
   in `ps`; start ≈ kernel t+7–10 s; r5 baseline: SIGKILL at t≈13.6 s).
6. safecor-sys-usb 2.0-r6 installed (122/122) with post-install executed
   at every boot; no `WARNING: lz4` line (the zram block is silent on
   success; the warning would appear only on lz4 fallback).

Comparison with r5 baseline (3/3 deterministic failure):

| | r5 | r6 (T6) |
|---|---|---|
| OOM SIGKILL of controller | 3/3 at t≈13.6 s | 0/5 |
| DMM state after boot | stuck "starting" | "ready" 5/5 (56–124 s) |
| min_free_kbytes | 102400 | 2520 (default) |
| Swap | none | zram0 lz4 200 MiB prio 100 |

Limitations: single appliance, 5 consecutive reboots, idle DomU (no scan
workload); does not cover long-run soak or memory pressure under active
analysis. r6 change attribution (min_free removal vs zram) is not
isolated by this test (see §1 scope note).

## 6. Anomalies (all observed, none fatal, none attributed to r6)

**A1 — `my_config` query timeouts (boot 4 only).** DomU direct-mount
log: `The direct_mount domains could not be determined (my_config
timeout); the channel supervisor will retry the query until the topology
is known` at 16:51:06, then 4 retries at 15 s cadence (16:51:16,
16:51:31, 16:51:46, 16:52:01); topology resolved 16:52:06; channels
started; READY 16:52:07. Self-healed by the supervisor retry-by-design;
memory healthy (MemFree 68 MB); r6 does not touch my_config/MQTT.
Boots 1–3, 5 resolved domains immediately at start.

**A2 — transient SFTP liveness-verification failures (boots 2 and 5).**
Initial channel liveness verification failed while peer DomU channels
were not yet up (boot 2: clamav, recovered 16:43:03–05; boot 5: clamav
and eset, recovered 16:53:48–50). Component stayed STARTING during the
failures and reached READY within 3 s. Timing artifact of concurrent
DomU startup; not memory-related (no OOM/allocstall).

**APKINDEX warning (all 5 boots, t≈5 s, pre-existing).** During
safecor-core-init first phase (28 pkgs): `WARNING: opening
/mnt/packages/alpine/x86_64/APKINDEX.tar.gz: No such file or directory`
— packages.squashfs mount race in core-init. Present before r6; apk
retried and completed all installs (122/122) including r6 post-install
in the second phase. Unrelated to r6.

**Xen display note (not a fault).** `xl list` shows state `-b----` for
guest domains in steady state on this Xen build (`r-----` only
transiently after boot). Confirmed normal via `xl list -l` config
(max_vcpus=2, max_memkb=524288); domains were running throughout.

No new anomaly was observed that can be attributed to r6.
## 7. Short raw log excerpts

Full captures retained in `t6-logs/`; excerpts below are verbatim
subsets.

**zram setup in DomU dmesg (boot 1 — `boot1-evidence.log`):**
```
[    9.600997] zram: Added device: zram0
[    9.608889] zram0: detected capacity change from 0 to 409600
[    9.612597] Adding 204796k swap on /dev/zram0.  Priority:100
             extents:1 across:204796k SS
```

**zram runtime state, boot 1 post-boot check (`boot1-evidence.log`):**
```
/proc/swaps:  /dev/zram0  partition  204796  0  100
vm.min_free_kbytes: 2520
/sys/block/zram0/comp_algorithm: lzo-rle lzo [lz4] zstd
/sys/block/zram0/mm_stat: 4096 63 20480 0 20480 0 0 0 0
/proc/vmstat: oom_kill 0; allocstall_* 0; pgscan_* 0; pgsteal_* 0
```

**r6 install + post-install, boot 1 console watch (`boot1-evidence.log`):**
```
(122/122) Installing safecor-sys-usb (2.0-r6)
  Executing safecor-sys-usb-2.0-r6.post-install
  *  * Starting Safecor sys-usb controller ... [ ok ]
  * vm.vfs_cache_pressure = 200
  * vm.compaction_proactiveness = 100
```
(No `min_free_kbytes` sysctl line; no `WARNING: lz4` line.)

**DMM ready in Dom0 MQTT journal, boot 1 (`boot1-evidence.log`; CET = UTC+1):**
```
[2026-12-17 17:36:21] ... "state": "ready"     FIRST "ready" EVER
```

**direct-mount READY, boot 1 DomU log (`boot1-evidence.log`):**
```
16:36:21 All SFTP channels started and verified alive — component READY
16:36:21 Direct USB mount component state: ready
```

**A1 excerpt, boot 4 DomU direct-mount log (`boot4-evidence.log`):**
```
16:51:06 The direct_mount domains could not be determined
         (my_config timeout); the channel supervisor will retry ...
16:52:06 Direct_mount domains determined: [saphir-av-clamav, saphir-av-eset]
16:52:07 Direct USB mount component state -> ready
```

**A2 excerpt, boot 5 DomU direct-mount log (`boot5-evidence.log`):**
```
16:53:47 Starting the SFTP channel for saphir-av-clamav failed (liveness verification)
16:53:49 SFTP channel start completed with failures: saphir-av-clamav, saphir-av-eset — component stays STARTING
16:53:50 All SFTP channels are alive — component READY
```

**APKINDEX warning (pre-existing), boot 2 (`boot2-evidence.log`):**
```
t=5.04 s: Installing packages to root filesystem: WARNING: opening
/mnt/packages/alpine/x86_64/APKINDEX.tar.gz: No such file or directory
```

## 8. CI change-detection bug (reported to Coordinator; not fixed here)

Push run `50100312723` on branch `fix-290` skipped ALL package builds:
the workflow checks out with `fetch-depth: 1` and diffs against base SHA
`69c562c8`, which is not present in the shallow clone → `git diff`
fails with `fatal: bad object` → no package detected as changed.
Workaround used for T6: `workflow_dispatch` run `50101746823` with
`force-safecor-sys-usb=true` (build-safecor-sys-usb SUCCESS, 44 s).
Recommended fix (owner: Coordinator/Developer): full-depth fetch or
merge-base fallback in the change-detection step.

## 9. Evidence inventory (`t6-logs/`)

| File | Content |
|---|---|
| `boot1-evidence.log` | Boot 1: timeline, console watch tail, all post-boot checks, DMM journal sequence, verdict |
| `boot2-evidence.log` | Boot 2: timeline, checks, direct-mount log, anomalies A2 + APKINDEX, verdict |
| `boot2-full.log` | Boot 2 full console capture (72020 bytes, ring-buffer replay) |
| `boot3-evidence.log` | Boot 3: timeline, checks, grep counts (0/0/0), DMM sequence, verdict |
| `boot3-full.log` | Boot 3 full console capture (71779 bytes); contains controller pid 2649 line |
| `boot4-evidence.log` | Boot 4: timeline, A1 my_config retry log, checks, verdict |
| `boot4-full.log` | Boot 4 full console capture (68071 bytes) |
| `boot5-evidence.log` | Boot 5: timeline, A2 log, checks, verdict |
| `boot5-full.log` | Boot 5 full console capture (70345 bytes) |
| `steps-t6-check_one.txt` | Console step file: post-boot check sequence (login + metrics) |
| `steps-t6-proc_one.txt` | Console step file: controller process check |

Helpers used (tester workspace): `console-interact.py` (DomU console
driver), `deploy290r6.sh` (r6 deploy). Dom0-side artifacts:
`/tmp/deploy290r6.sh`, `/tmp/steps-t6-check_one.txt`,
`/tmp/console-interact.py`, rollback backup
`/tmp/APKINDEX.tar.gz.bak-r6-1797525204`.

— End of report —
