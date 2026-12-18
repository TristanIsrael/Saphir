# T5 — Memory-demand delta vs #288/#289 era + `min_free_kbytes` facts + freeable-file cleanup

Issue: **#290** (sys-usb DomU `safecor-sys-usb-controller` OOM-killed at cold boot, DMM stuck
"starting", clamav channel dead). Investigation-only, **strictly read-only** on the appliance.
Workspace: `.opencode/investigations/direct-mount-starting-no-ready/` (shared with T1–T4).
Evidence: `logs/EXP-011`…`EXP-014`. DomU = sys-usb **domid 6**, guest RAM **402 MB**, kernel 6.18.63-0-safecor-virt.

> Chronology note: DomU clock is skewed ~1 h. All timings below are Dom0-log or dmesg boot-relative offsets.

---

## 0. Problem statement & scope

Determine (a) **what increased memory demand** relative to the functional #288/#289 era, and
(b) **facts about `vm.min_free_kbytes`** (current value, where set, kernel default for this RAM,
effect of removing/lowering it). Plus a newly-requested angle: **quantify memory freeable by
deleting useless files** on the tmpfs root (identify only — nothing deleted). Remediation is a
**separate, later, authorized** step.

---

## 1. VERIFIED FACTS (measured / traced)

### 1a. Code delta since #288/#289 is nil — the regression is NOT a post-merge code change
- #288 merge `03338261` and #289 merge `d4903de5` (Dec 16 09:38/09:39) are **lib/docs-level**:
  retained per-component state topics; sshfs `allow_other` + `fuse.conf` moved sys-usb→domu-base.
  **No memory impact.**
- `git log d4903de5..HEAD` shows exactly **one** commit since: `69c562c8` (instrumentation:
  stderr logging + core dumps). **Observation-only — no memory impact.**
- ⇒ Whatever changed, it is **environmental** (repo / base-image / package drift), not a code
  change landed after #288/#289.

### 1b. Guest is a pure-tmpfs root with no swap — the whole OS lives in RAM
- `/proc/mounts`: `tmpfs / … size=391108k` — **no overlay, no squashfs lower** (only `.modloop`
  is squashfs). Every file on `/` consumes RAM directly.
- `du -xsk /*`: `/usr`=112588 kB, `/bin`=3180, `/sbin`=2384, `/etc`=2148, `/lib`=920, `/run`=296,
  `/var`=68 → **sum ≈ 121.6 MB == `Shmem` 121604 kB (exact match)**.
- `SwapTotal: 0` → tmpfs pages and anon pages are **unreclaimable**; OOM log shows
  `all_unreclaimable: yes`.

### 1c. Live memory state (post-OOM) — the 100 MB watermark pins MemAvailable at 0
- `MemTotal 411688 kB`, `MemFree 105288 kB`, **`MemAvailable 0 kB`**, `Shmem 121604 kB`,
  `Cached 122004 kB`, `Active(anon) 17908`, `Inactive(anon) 130700`, `Slab 23496`.
- Live vm sysctls: **`min_free_kbytes=102400`**, `watermark_scale_factor=10`,
  `watermark_boost_factor=15000`, `vfs_cache_pressure=200`, `compaction_proactiveness=100`.
- ⇒ With ~105 MB free but a **100 MB `min_free` floor**, the kernel treats the guest as out of
  free memory: `MemAvailable ≈ 0`. This is the binding constraint (see §3).

### 1d. Boot-time OOM (deterministic, 3/3 boots today) — global OOM kills the controller
- `dmesg`: `python3 invoked oom-killer … gfp_mask=0x140dca … order=0` at **t=13.609 s**;
  `Out of memory: Killed process 2640 (python3) … anon-rss:20536kB … shmem-rss:8856kB, UID:1001`.
- **Global OOM** (not a cgroup limit). Victim = `python3`, **UID 1001 = svc-sys-usb-controller**.
- Concurrent at the OOM instant: **4 concurrent `python3`** (~25–29 MB RSS each, ~77 MB anon total),
  `mosquitto` (~6.4 MB), `socat`×2 (vchan tunnel), `vchan-socket-proxy`×3, `udevd`×11,
  `mdev-usb-storage`×6, `syslogd`, `init`, `getty`, `login`.
  (Earlier boot captured victim PID 3406 with 5 python3 — same pattern, different PID per boot.)

### 1e. `min_free_kbytes` provenance (Q2 mechanism)
- Current DomU value: **102400 kB (100 MB)** — ≈ **25 % of the 402 MB guest**, ≈ **42×** the
  kernel default (Dom0 shows the default **2425 kB** for comparison).
- **Sole source:** `safecor-sys-usb.post-install` line 70, `sysctl -w vm.min_free_kbytes=102400`
  (alongside `vfs_cache_pressure=200`, `compaction_proactiveness=100`). Applied at DomU boot
  because the diskless fresh-root boot runs the post-install.
- **Not** in the DomU/Dom0 kernel cmdline, **not** in any persistent `sysctl.d`/config file.
- Origin: commit `d536e1c6` (**#174, Mar 11**) — **pre-dates #288/#289**; it is a **baseline
  constant, not the regression trigger**.

### 1f. Memory-relevant environmental additions present now (the actual demand drivers)
- **#258** `725b1ebc` (Nov 19 21:40): added **mosquitto + socat** as deps of `safecor-domu-base`
  → new resident processes (mosquitto ~6.4 MB + 2×socat).
- **#278** `e10d6a61` (Dec 3 14:05): added **restart-monitor** openrc service.
- **Alpine base bump 3.21→3.24** `feb1fea7` (Nov 12 19:30) → DomU now runs **Python 3.14.11**;
  repo `APKINDEX` (rebuilt Dec 16 23:02) serves `python3 3.14.11-r0`; `/usr/lib/python3.14` ≈ 37 MB.
- These are **present in the current image** and raise the steady-state floor and the boot spike.

### 1g. Ruled out as memory factors
- **hardening.sh re-enable** (`791bc91b`, Dec 15 17:14): `hardening.sh` contains **no memory/sysctl
  content** (module unloads, securetty truncation, random root password only). **REJECTED.**
- **Instrumentation** `69c562c8` (2.0-r5): observation-only. **Not a memory factor.**
- **min_free_kbytes** as the *trigger*: pre-dates #288/#289 (#174). **REJECTED as trigger**
  (but CONFIRMED as a major aggravator — §3).

---

## 2. Q1 — What increased memory demand vs the functional #288/#289 era?

**Confirmed:** #288/#289 added **zero** memory, and the only commit after them is observation-only
instrumentation. So the demand increase is **environmental**, accumulated around/after the
event-driven direct-mount work and the Alpine bump:

| Factor | When | Effect on demand | Status |
|---|---|---|---|
| mosquitto + 2×socat (#258) | Nov 19 | +~8–10 MB resident (broker + vchan tunnel) | **PRESENT — PROBABLE contributor** |
| restart-monitor (#278) | Dec 3 | +1 resident service | **PRESENT — PROBABLE contributor** |
| Alpine 3.21→3.24 / Python 3.14 (`feb1fea7` + repo rebuild) | Nov 12 / Dec 16 | larger `/usr` (~110 MB), Python 3.14 runtime | **PRESENT — PROBABLE, unmeasured before/after** |
| Pure-tmpfs root, no swap | structural | 121 MB OS image is **unreclaimable** RAM | **CONFIRMED amplifier** |
| `min_free_kbytes=102400` | #174 (Mar 11) | 100 MB floor ⇒ `MemAvailable=0` | **CONFIRMED aggravator, NOT the trigger** |

**Interpretation (probable, not confirmed):** the guest's memory floor is set by a ~121 MB tmpfs
OS image plus a boot-time storm of 4–5 concurrent `python3` + mosquitto/socat/vchan/udev. The
100 MB `min_free` watermark then reserves nearly all remaining free RAM, so the global OOM fires at
t≈13.6 s and kills the controller. The **environmental additions** (mosquitto/socat,
restart-monitor, newer Python/base) are the most plausible reason the floor crossed the OOM
threshold — but **no working-era measurement exists to confirm a specific one** (see UNRESOLVED).

---

## 3. Q2 — `vm.min_free_kbytes` facts

- **Current value:** `102400` kB (100 MB) in the sys-usb DomU.
- **Where configured:** only `safecor-sys-usb.post-install:70` (`sysctl -w`), re-applied each boot.
  No cmdline, no persistent sysctl config.
- **Kernel default for this RAM:** a few MB (Dom0 default = 2425 kB). 100 MB is ~42× default.
- **Mechanism:** `min_free_kbytes` sets the `WMARK_MIN` floor; with `watermark_scale_factor=10` the
  low/high watermarks sit a few percent above it. With ~105 MB free and a ~100–108 MB watermark
  band, the kernel considers free memory exhausted → **`MemAvailable=0`**, aggressive
  reclaim/compaction, and an **earlier global OOM**.
- **Effect of removing/lowering it:** `MemAvailable` would rise roughly 1:1 with the reduction
  (e.g. dropping to the ~2.4 MB default frees ~98 MB of headroom before OOM). **Caveat:** the
  reserve exists to protect atomic/high-order allocations and limit fragmentation under burst
  pressure; removing it entirely is risky. A **moderate lowering (e.g. 16–32 MB)** is the safer
  candidate to test. **This is a separate authorized remediation step — NOT changed here.**

---

## 4. Freeable memory (file cleanup) — identify & quantify ONLY (nothing deleted)

The tmpfs root means **files = RAM**. Quantified freeable candidates (read-only survey):

| Candidate | Size | Runtime need | Safety |
|---|---|---|---|
| `/usr/lib/debug` (xen-shim-syms, xen-*.elf, xen-syms) | **13.4 MB** | none (debug symbols) | **SAFE to remove** |
| `.pyc` bytecode aggregate (70 `__pycache__` dirs) | **15.1 MB** | regenerated on import | **FRAGILE** — `rm` only helps until next import; durable fix = `PYTHONDONTWRITEBYTECODE` |
| `/usr/lib/python3.14/ensurepip` (bundled pip-26.3 wheel) | **1.9 MB** | none | **SAFE to remove** |
| `/usr/lib/xen/tests` (test_x86_emulator, …) | **1.5 MB** | none | **SAFE to remove** |

- **Safe reclaim ≈ 16.8 MB**; **ceiling incl. `.pyc` ≈ 32 MB**.
- No leftover `.apk` install artifacts; apk/temp caches already clean (`/var`=68 kB, `/tmp`=0).
- Largest single files are runtime libraries (`libpython3.14.so` 5.2 MB, `libcrypto` 4.8 MB,
  `xen-shim` 6.2 MB) — **not** freeable.
- **Critical caveat:** freeing ~17–32 MB raises `MemFree`, but **`MemAvailable` stays pinned by the
  100 MB `min_free` watermark**. Cleanup **alone cannot relieve the OOM**; it must be combined with
  lowering `min_free_kbytes` (and/or trimming the boot-time concurrent-python spike) to matter.
  Cleanup is a **complementary, smaller** lever, not the fix.

---

## 5. HYPOTHESES (register)

| # | Hypothesis | Status |
|---|---|---|
| H1 | #288/#289 merges increased memory demand | **REJECTED** (lib/docs; only instrumentation since) |
| H2 | hardening.sh re-enable increased memory | **REJECTED** (no memory/sysctl content) |
| H3 | `min_free_kbytes=102400` is the regression trigger | **REJECTED as trigger** (constant since #174) / **CONFIRMED as aggravator** (`MemAvailable=0`) |
| H4 | mosquitto+socat (#258) + restart-monitor (#278) raised the floor | **PROBABLE** (present, adds resident procs; no working-era baseline) |
| H5 | Alpine 3.24 / Python 3.14 raised per-image/per-proc memory | **PROBABLE / UNRESOLVED** (no before/after RSS) |
| H6 | Pure-tmpfs root + no swap makes the 121 MB OS unreclaimable | **CONFIRMED** (Shmem 121 MB, SwapTotal 0, all_unreclaimable) |
| H7 | File cleanup frees meaningful memory | **CONFIRMED quantification** (~17 MB safe / ~32 MB ceiling) but **insufficient alone** given the watermark |

---

## 6. UNRESOLVED / limitations

- **No working-era baseline:** Dom0 `/var/log/safecor/messages.log` covers only today's 3 boots;
  rotated syslogs (Nov 21→Dec 16) contain **no DMM/controller history**. The "last working boot"
  cannot be bracketed, so H4/H5 causal link to the regression stays **probable, not confirmed**.
- **Python/Alpine before-after RSS** not measured (H5). Would need a boot on the old base to compare.
- OOM process table captured partially (key rows + kill line); full table remains in on-appliance dmesg.
- `min_free_kbytes` removal/lowering **not tested** (requires authorized change + reboot).

---

## 7. Recommended next actions (for Coordinator — all require authorization)

1. **Test lowering `min_free_kbytes`** (e.g. 102400 → 32768 or 16384) on a scratch boot; measure
   `MemAvailable` and whether the controller survives t=13.6 s. This is the highest-leverage lever.
2. **Trim boot-time concurrency** if possible (stagger the 4–5 python3 starts / restart-monitor), to
   reduce the t≈13 s spike.
3. **Optional file cleanup** (~17 MB safe: debug symbols, xen tests, ensurepip) as a complementary
   reduction — only alongside #1, since cleanup alone won't move `MemAvailable`.
4. **Capture a working-era baseline** (or identify one) to convert H4/H5 from probable to confirmed.

---

## 8. Artifact references

- Report: this file. Logs: `logs/EXP-011-dom0-baseline.log`, `EXP-012-domu-meminfo-rss-watermark.log`,
  `EXP-013-domu-tmpfs-cleanup-quantification.log`, `EXP-014-domu-oom-process-table.log`.
- Source traces: `Safecor/setup/packages/safecor/safecor-sys-usb/safecor-sys-usb.post-install:70`
  (min_free + hardening), `…/safecor-sys-usb/hardening.sh` (memory-neutral),
  `…/safecor-core/domu_apkovl.tmpl/etc/init.d/safecor-core-init` (tmpfs root + apk at boot),
  `…/safecor-domu-base/init/{restart-monitor,direct-mount}.initd`.
- Related: `t4-oom-root-cause.md` (OOM victim + memory context), `findings.md`, `hypotheses.md`,
  `commands.md` (EXP-012…014).
