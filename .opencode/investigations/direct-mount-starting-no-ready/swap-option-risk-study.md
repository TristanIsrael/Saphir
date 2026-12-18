# Security Report — SWAP as a fix lever for the sys-usb boot-time OOM (#290)

Auditor: Security Agent | Requested by: Coordinator
Scope: Risk study — feasibility & security of adding SWAP to the diskless
`sys-usb` DomU to mitigate the boot-time OOM-kill of
`safecor-sys-usb-controller` (issue #290). READ-ONLY study; no config, no
reboot, no install/removal, no kernel-parameter change, no source edit.
Date: 2026-12-17 (probing conducted 2026-12-16)
Verdict: **APPROVED_WITH_CONDITIONS** (the swap lever is technically viable via
the platform-sanctioned mechanism, but file-backed swap on the `sys-usb`
isolation domain introduces a MEDIUM data-at-rest / isolation regression; a
security-cleaner path should be preferred — see §7).

> Numbering note: this study uses a dedicated `SEC-4xx` block. `SEC-001` is
> already used in `t4-oom-root-cause.md`, and `SEC-1xx/2xx/3xx` are used by the
> Safecor audits (`docs/security/audits/`). `SEC-4xx` avoids every collision.

---

## 1. Executive Summary

The question is whether adding SWAP to `sys-usb` is a **viable and safe** fix
for the boot-time OOM-kill of `safecor-sys-usb-controller` (#290). SWAP is
**technically viable**: the platform already ships a sanctioned, production-proven
swap mechanism (`swap_size` → orchestrator `create_swap_disk()` → `xvdf` vbd →
` safecor-domu-base.post-install` `mkswap`/`swapon /dev/xvdf1`), and that hook is
generic and already reaches `sys-usb` via its `safecor-domu-base` dependency.
However, **file-backed swap on `sys-usb` is not a safe, unconditional fix**: it
persists the isolation domain's memory (controller state, sandbox credentials,
possibly untrusted-media content) as an **unencrypted file on Dom0**, blurring the
isolation boundary and expanding the data-at-rest surface (SEC-401). `zram` is the
security-cleaner swap variant (no persistence) but its loadability and effectiveness
are **unverified**. The security-preferred levers are **non-swap footprint reduction**
and **raising `sys-usb` memory** (host has ample headroom). SWAP should be a
last-resort mitigation, not a substitute for fixing the root cause.

---

## 2. Grounding — VERIFIED vs HYPOTHESIS

Facts below were observed on the live appliance (Dom0 SSH + DomU console) or read
directly from source. Anything not listed as VERIFIED is a hypothesis and is
labelled as such in §3–§6.

### 2.1 VERIFIED — Dom0 (host) memory & storage

| Fact | Value | Source |
|---|---|---|
| Dom0 RAM (config-level) | ~384 MB total, ~8–28 MB available | `free -k` on Dom0 |
| Dom0 swap | `/dev/nvme0n1p2` partition, 4 GB, ~181 MB used, **unencrypted** | `/proc/swaps`, `lsblk -f` |
| Dom0 root FS | `/dev/nvme0n1p3` **ext4, unencrypted** (no `cryptsetup`, no dm-crypt mapper) | `/proc/mounts`, `ls /dev/mapper`, `which cryptsetup` |
| Host physical RAM | 16 GB total, ~8.6 GB free (Dom0's 384 MB is a config ceiling, not hardware) | earlier grounding |
| Swap-image dir | `/usr/lib/safecor/tmp` = `drwxrwx--- root:safecor` (770) | `ls -ld` |
| `safecor` group members | `svc-mqtt-tunnels`, `svc-vchan-tunnels`, `svc-tty-tunnels`, `svc-tty-terminal`, `svc-mqtt-logger`, `svc-orchestrator`, `svc-safecor-controller` | `getent group safecor` |
| `admin` (uid 1000) groups | `admin, wheel, audio, input, video, netdev` — **not** in `safecor`, but in `wheel` (sudo) | `id admin` |

**Implication:** any DomU swap image lands as an **unencrypted** file on Dom0's
unencrypted ext4 root. It is `770 root:safecor`, so non-privileged users cannot
read it, but Dom0 `admin` (in `wheel`) can read it via sudo → effectively
**host-root readable**.

### 2.2 VERIFIED — sys-usb DomU

| Fact | Value | Source |
|---|---|---|
| Type | **PV** (`type = "pv"`), `driver_domain = 1` | `sys-usb.conf` (live) + `create-domains.py:130,139` |
| Memory | **512 MB hardcoded**, no topology knob | `_system.py:454`; live conf `memory=512` |
| Swap | **SwapTotal 0**, `MemAvailable 0` | DomU `/proc/meminfo` |
| Shmem | ~119–121 MB (tmpfs root holds essentially all files) | DomU `/proc/meminfo` |
| Block devices | **read-only only**: `xvdc` (ISO), `xvdd` (config img), `xvde` (packages.squashfs) + transient USB disk. **No persistent writable block device.** | live conf `disk=[...]` (`create-domains.py:141-145`) |
| Network | `vif=[]` (no VIF) | live conf |
| PCI passthrough | `['0000:00:0d.0','0000:00:0d.2','0000:00:14.0']` | live conf |
| `min_free_kbytes` | `102400` (~25% of RAM; vs Dom0 default 2425 kB) | `safecor-sys-usb.post-install` |
| USB disk mount | observed mounted **rw** at `/media/usb/*` | DomU console |

**Implication:** sys-usb has **no persistent writable block device** of its own.
Swap must therefore be an **external `xvdf`** block device (a swap-file image on
Dom0), exactly as the platform does for business domains. tmpfs cannot back swap
(no swapfile on tmpfs).

### 2.3 VERIFIED — the platform swap mechanism (end-to-end, production-proven)

1. **Topology knob:** `swap_size` per business domain (`topology.json`; live
   `saphir-av-clamav`/`saphir-av-eset` have `swap_size: 1024`). `_system.py:328,486`
   reads it. sys-usb dict (`_system.py:451-459`) has **no `swap_size` key**.
2. **Image creation:** `orchestrator.create_swap_disk(domain_name, size_in_mb)`
   (`orchestrator.py:573`) → `create-swapdisk.sh` (fallocate + fdisk type-82) →
   `/usr/lib/safecor/tmp/<domain>-swap.img`, **recreated every boot** (no
   cross-reboot persistence). Called **only** inside `start_business_domains()`
   (`orchestrator.py:628-630`); **never called for sys-usb**.
3. **xl conf vbd:** `__create_xl_conf_pvh` (`create-domains.py:229-230`) and
   `__create_xl_conf_hvm` (`:263-264`) append
   `'format=raw, vdev=xvdf, access=rw, target=/usr/lib/safecor/tmp/<domain>-swap.img'`
   when `swap_size > 0`. `__create_xl_conf_sys_usb` (`:123-149`) has **no swap vbd**.
4. **DomU activation:** `safecor-domu-base.post-install:18-22`:
   `if [ -e /dev/xvdf1 ]; then mkswap /dev/xvdf1; swapon /dev/xvdf1; fi` —
   **generic**, reaches any domain with an `xvdf1`, including sys-usb (via its
   `safecor-domu-base` dependency).
5. **Live proof:** on `saphir-av-clamav`, `SwapTotal 1047548 kB`, `/dev/xvdf1`
   active (prio -2); swap img 1 GB `svc-orchestrator:safecor` 770 in
   `/usr/lib/safecor/tmp/`.

**Implication:** giving sys-usb swap via this mechanism needs **code changes** in
`_system.py` (add `swap_size` to the sys-usb dict) + `create-domains.py` (add a
swap vbd to `__create_xl_conf_sys_usb`) + `orchestrator.py` (call
`create_swap_disk("sys-usb", …)` before sys-usb boots). **No DomU-side change is
needed** — the post-install hook already handles activation.

### 2.4 VERIFIED — boot ordering (timing)

The controller is started during boot-time `apk add`
(`safecor-core-init` → `safecor-sys-usb.post-install` → `rc-service … start`).
The swap hook lives in `safecor-domu-base.post-install`. Because
`safecor-sys-usb` **depends on** `safecor-domu-base`, `apk` installs and runs
`domu-base`'s post-install (the `swapon`) **before** `safecor-sys-usb` (the
controller start). → **If** sys-usb gets an `xvdf`, swap would be active **before**
the controller starts. (Dependency order + hook content verified; the exact wall-clock
margin vs the t≈13 s OOM is **not** measured — see SEC-404.)

### 2.5 VERIFIED — zram availability

| Fact | Value | Source |
|---|---|---|
| zram loaded on Dom0? | **No** | `lsmod \| grep zram` |
| zram module in kernel tree | **Yes** — `/lib/modules/6.18.66-0-lts/.../zram/zram.ko.gz` | `find /lib/modules` |
| Kernel config | `CONFIG_ZRAM=m`, `CONFIG_ZRAM_BACKEND_LZ4=y` | `/boot/config-*` |
| `zramctl` | present (`/sbin/zramctl`) | `which zramctl` |

**Implication:** the kernel supports zram (LZ4) and Dom0 has `zramctl`, but it is
**not loaded**, and enabling it requires `modprobe` + userspace init. DomU is a PV
guest sharing the host kernel, but the **DomU initramfs/modloop** must carry the
module and a setup path. **Loadability/effectiveness on the DomU is UNVERIFIED**
(BusyBox `modprobe` has no `-n` dry-run; actually loading it is a forbidden config
change). See SEC-402.

### 2.6 Root cause recap (from t4/t5)

OOM-killer SIGKILL at t≈13 s, uid 1001; 4–5 concurrent `python3` (~20–28 MB each);
pure tmpfs root (Shmem ≈ all files); `MemAvailable 0` pinned by
`min_free_kbytes=102400`. SWAP addresses the **anonymous-memory reclaim** side of
this (gives the kernel an out-target for python anon pages), not the tmpfs/Shmem
side.

---

## 3. Feasibility — per option

| # | Option | Technically feasible? | Mechanism / effort | Adds RAM capacity? | Security posture | Key blocker / risk |
|---|---|---|---|---|---|---|
| A | **File-backed swap** (reuse platform `swap_size`→`xvdf`) | **Yes** — platform-sanctioned, production-proven | Code: `_system.py` + `create-domains.py` + `orchestrator.py`; DomU hook already generic | Yes (off-DomU capacity, on Dom0 disk) | **Regression** — DomU memory persisted unencrypted on Dom0 (SEC-401) | Boot-order margin unverified (SEC-404); data-at-rest on isolation domain |
| B | **zram** (compressed swap in RAM) | **Unverified** — module present, not loaded, DomU path unknown | DomU boot script: `modprobe zram` + `zramctl` init | **No** — compresses within the same 512 MB | **Cleaner** — no persistence, RAM-only (wiped on reboot) | Loadability + effectiveness unverified (SEC-402); CPU overhead; new boot config surface |
| C | **Raise sys-usb memory** | Yes — but hardcoded, needs a knob | Make `memory` configurable (topology), raise from 512 MB | Yes (real RAM, host has ~8.6 GB free) | **Cleanest** — no swap, no data-at-rest, no isolation change | Deployment-dependent: must not starve Dom0/other domains on smaller appliances |
| D | **Non-swap footprint reduction** | Yes — app/code change | Reduce controller concurrency / lazy-load / trim per-process footprint | No (uses less) | **Cleanest** — no security trade-off | Requires app work; may not fully cover burst scenarios |

**Net:** A is the only option that is *both* feasible today *and* adds real capacity
*and* is already proven — but it carries the only security regression. B is
security-cleaner but unproven. C and D are security-clean and address capacity/
footprint respectively, but need code work and (for C) a deployment-safety argument.

---

## 4. Security risk per option (detail)

### Option A — File-backed swap on sys-usb  →  **MEDIUM regression**

- **Data-at-rest:** swapped-out DomU pages are written to
  `/usr/lib/safecor/tmp/sys-usb-swap.img` on Dom0's **unencrypted** ext4 root
  (§2.1). The image is `770 root:safecor`; non-privileged users cannot read it, but
  Dom0 `admin` (wheel) can via sudo → **host-root readable** (§2.1).
- **Isolation-boundary erosion:** sys-usb is the USB **isolation/sheep-dip** domain.
  Its memory holds the controller's state, `SANDBOX_PASSWD` (written at runtime),
  xenstore-derived data, and DMM/mount state. Swapping converts **transient, contained
  DomU memory** into **persistent, inspectable host-side data**. Even though Dom0 is
  already trusted, this expands "where does sensitive domain state live" and leaves
  residue on the host disk.
- **Untrusted-media contamination (reinforces SEC-401):** sys-usb mounts USB disks
  **rw** (§2.2). Swapped pages can contain fragments of **untrusted-media content**
  read into memory. Persisting those to host disk = untrusted-media-derived data at
  rest on Dom0 — a persistence/contamination concern for a sheep-dip.
- **Mitigating context:** access-controlled (770); **session-scoped** (image recreated
  each boot, wiped on reboot); Dom0 already runs an **unencrypted swap partition**
  (SEC-406 precedent). These keep it at MEDIUM, not HIGH.
- **Why it still deserves scrutiny:** the platform applies this pattern to
  *business* domains (clamav/eset), which are controlled AV workers. `sys-usb` is the
  **hardware isolation boundary** — arguably a more sensitive context — so copying the
  pattern there is not a free decision.

### Option B — zram  →  **security-cleaner, but unproven**

- **No data-at-rest:** pages stay compressed in RAM, never touch disk; wiped on
  reboot. **No isolation-boundary persistence.** From a security standpoint this is
  strictly safer than Option A for an isolation domain.
- **New config surface:** enabling zram needs `modprobe zram` + `zramctl`/udev init in
  the DomU boot path → a **new boot-script/config change** in a minimal diskless
  DomU. More moving parts = more surface to get wrong.
- **Effectiveness ceiling:** zram does **not add RAM**. It compresses anon pages to
  defer OOM within the same 512 MB. Under genuine sustained pressure it **thrashes**
  (compress/decompress) and eventually OOMs anyway, while adding **CPU overhead** on a
  2-vCPU, memory-starved domain — which can worsen boot timing.
- **Unverified:** loadability on the DomU (modloop/initramfs carry the module? setup
  path present?) and real OOM relief are **not confirmed** (§2.5). Must be validated
  before any adoption.

### Option C — Raise sys-usb memory  →  **cleanest, deployment-dependent**

- **No security trade-off:** more RAM, no swap, no persistence, no isolation change.
- **Constraints:** memory is **hardcoded 512 MB** with no topology knob (§2.2) → needs
  a code change to make it configurable. The host has ~8.6 GB free, so headroom exists
  **on this appliance**, but the product must work across appliances; raising sys-usb
  memory unconditionally could **starve Dom0 or other domains on smaller-RAM targets**.
  Any increase must be bounded and deployment-aware.

### Option D — Non-swap footprint reduction  →  **cleanest long-term**

- **No security trade-off.** Addresses the actual root cause (#290: 4–5 concurrent
  python3 + controller burst). Reducing concurrency / lazy-loading / trimming the
  per-process footprint removes the pressure without any swap semantics.
- Requires application/code work; may not fully cover worst-case bursts, but it is the
  "right" fix and carries zero security regression.

---

## 5. Findings by Severity

### CRITICAL
- *(none)*

### HIGH
- *(none)*

### MEDIUM

- **[SEC-401] File-backed swap persists sys-usb (isolation domain) memory unencrypted on Dom0**
  — `create-domains.py:229-230` (xvdf target) + `safecor-domu-base.post-install:18-22`
  (swapon) + Dom0 root unencrypted (§2.1) — Swapping sys-usb memory writes a file
  `/usr/lib/safecor/tmp/sys-usb-swap.img` on Dom0's unencrypted ext4; pages include
  controller state, `SANDBOX_PASSWD`, xenstore-derived data, and possibly rw-mounted
  untrusted-media content (§2.2, §4-A). **Exploitability/exposure:** not remotely
  exploitable; it is a **data-at-rest / isolation regression** readable by Dom0 root
  (admin-via-sudo), session-scoped. **Recommendation:** prefer Options C/D; if swap is
  required, prefer zram (B). If file-backed swap is accepted, treat as a documented
  trade-off with the conditions in §7 and explicit Coordinator sign-off. Do **not**
  make the image world-readable, persist it across reboots, or place it on
  shared/persistent storage.

- **[SEC-404] Boot-order margin between swap activation and the controller memory spike is unverified**
  — `safecor-domu-base.post-install:18-22` vs `safecor-sys-usb.post-install` /
  `safecor-core-init` `apk add` (§2.4) — Dependency order implies `swapon` runs before
  the controller starts, but the wall-clock margin vs the **t≈13 s OOM** is **not
  measured**. If the hook runs after the peak allocation, swap provides **no relief**
  and the change adds risk for zero benefit. **Recommendation:** before adoption,
  measure the boot timeline (swap `swapon` timestamp vs controller RSS peak) on a
  test bench; make "swap active before controller peak" an explicit acceptance
  condition.

### LOW

- **[SEC-402] zram: security-cleaner but loadability/effectiveness unverified; adds a DomU boot-config surface**
  — kernel `CONFIG_ZRAM=m` + `zram.ko.gz` + `zramctl` present, **not loaded** (§2.5);
  BusyBox `modprobe` lacks `-n` so dry-run is impossible; actually loading is a
  forbidden change. Enabling zram requires a new DomU boot-script/config path.
  **Recommendation:** if zram is chosen, first verify on a test bench that (a) the
  module loads in the DomU, (b) `zramctl` setup succeeds in the initramfs/modloop,
  (c) it measurably reduces/defers the OOM without excessive CPU thrash. Until then
  treat zram as a **hypothesis**, not a solution.

- **[SEC-405] sys-usb mounts untrusted USB media rw; swapped pages may carry media content to host disk**
  — DomU console observation (§2.2) — Reinforces SEC-401: the data at risk in the swap
  image is not only controller state but potentially **untrusted-media content**. For a
  sheep-dip, writing such memory to host storage is a contamination/persistence
  concern. **Recommendation:** covered by SEC-401 conditions; additionally, review
  whether sys-usb needs rw (vs ro) mount of untrusted media during scanning, which
  would reduce the amount of media-derived data resident in memory.

### INFORMATIONAL

- **[SEC-406] Dom0 already runs an unencrypted swap partition (platform precedent)**
  — `/dev/nvme0n1p2`, 4 GB, ~181 MB used, unencrypted (§2.1) — Unencrypted swap at rest
  on Dom0 is an **existing accepted pattern**. This is context/mitigation for SEC-401
  (the platform already tolerates unencrypted swap), but Dom0's swap holds **Dom0's
  own** memory, not an **isolation domain's** memory — different sensitivity. Recorded
  for completeness; not a finding against the change.

- **[SEC-407] Positive: the swap mechanism is platform-sanctioned and production-proven**
  — `swap_size`→`create_swap_disk`→`xvdf`→post-install hook, live-verified on
  `saphir-av-clamav` (§2.3) — Reusing this mechanism for sys-usb is **lower risk than
  inventing a new one**, and the DomU-side hook is already generic (no DomU change
  needed). Recorded as a positive that constrains the design space.

---

## 6. Attack Surface

- **New entry point / privilege introduced by Option A:** a new **read/write block
  device (`xvdf`)** attached to sys-usb, backed by a Dom0 file; and a new
  **data-at-rest artifact** (`sys-usb-swap.img`) on Dom0 readable by host root. No new
  network entry point (sys-usb stays `vif=[]`). No new local account.
- **New config surface introduced by Option B:** a new DomU boot-time module-load +
  `zramctl` init path (new script/config in a minimal diskless DomU).
- **Options C/D:** no new entry point, privilege, or artifact; C changes a memory
  allocation, D changes code footprint.
- **Net evolution vs the current sys-usb (no swap):** Option A adds **+1 rw vbd** and
  **+1 host-side data-at-rest file**; B adds **+1 boot-config path** (no new persistent
  artifact); C/D add **0** entry points/artifacts. From a pure attack-surface standpoint,
  **C and D are neutral-to-negative (better), A is the only option that grows the
  surface** (via the data-at-rest artifact).

---

## 7. Recommendation, Conditions and Red Lines

### 7.1 Security-preferred order of levers

1. **D — Reduce the controller's memory footprint / concurrency** (root-cause fix for
   #290). No security trade-off. *Preferred first.*
2. **C — Raise sys-usb memory** (make the hardcoded 512 MB configurable and bounded).
   Cleanest capacity fix; host headroom exists here, but must be deployment-aware so
   smaller appliances are not starved.
3. **B — zram**, only after verifying loadability + effectiveness + CPU impact on a
   test bench. Security-cleaner swap, but unproven.
4. **A — File-backed swap**, **last resort**, and only with the conditions below plus
   explicit Coordinator (and, given the isolation-domain sensitivity, user) sign-off on
   the data-at-rest trade-off.

### 7.2 Conditions if file-backed swap (Option A) is adopted

- **C1 — Boot order proven:** measure that `swapon /dev/xvdf1` completes **before** the
  controller's RSS peak / the t≈13 s OOM window (resolves SEC-404). Reject the change if
  the margin is negative.
- **C2 — Session-scoped only:** the swap image MUST be recreated every boot and never
  persisted across reboots (matches `create_swap_disk` behaviour). No cross-session
  residue of isolation-domain memory.
- **C3 — Access control preserved:** image stays `770 root:safecor`; never world- or
  group-broadened; never placed on shared or domain-writable storage.
- **C4 — No cross-domain leakage:** sys-usb's swap image is distinct and not shared with
  any business domain.
- **C5 — Effectiveness measured:** confirm swap actually prevents the OOM (or defers it
  acceptably) rather than page-thrashing the 2-vCPU domain into worse timing.
- **C6 — Documented trade-off:** record the data-at-rest / isolation-boundary regression
  (SEC-401) in the security model; obtain explicit sign-off. SWAP is a **mitigation, not
  a fix** — do not let it close #290 in place of D/C.

### 7.3 Red lines (must not be crossed)

- **R1 — No persistent (cross-reboot) swap on sys-usb.** Isolation-domain memory must
  not persist across sessions.
- **R2 — No swap on shared/persistent storage or any domain-writable device.**
- **R3 — No relaxation of swap-image access control** (keep `770 root:safecor`).
- **R4 — No adoption of file-backed swap without verifying boot order (C1).**
- **R5 — No use of swap as a substitute for fixing the #290 root cause.**

---

## 8. Positive Points

- The platform already provides a **sanctioned, production-proven** swap mechanism
  (§2.3, SEC-407); reusing it for sys-usb avoids inventing a bespoke, unaudited path.
- The DomU-side activation hook is **generic** and already reaches sys-usb via the
  `safecor-domu-base` dependency — **no DomU-side change** is required for Option A.
- **zram** is available in the kernel (LZ4) and offers a persistence-free swap variant
  should a swap-based mitigation ever be justified.
- The host has ample **RAM headroom** (~8.6 GB free), making the cleanest fixes (C/D)
  realistically achievable without hardware change.

---

## 9. To Be Confirmed / Open Questions

- **Q1 (SEC-404):** Exact wall-clock margin between `swapon` and the controller RSS
  peak / t≈13 s OOM — **must be measured** on a test bench before adopting Option A.
- **Q2 (SEC-402):** Can the zram module be loaded and set up inside the sys-usb
  initramfs/modloop, and does it measurably relieve the OOM without CPU thrash? —
  **unverified** (no dry-run possible; loading is forbidden in this study).
- **Q3:** DomU runlevel enumeration (which services autostart and in what order) was not
  completed in the prior probe; boot-ordering conclusions for Option A rest on package
  dependency order, not a full runlevel trace. Re-confirm if Option A proceeds.
- **Q4 (Option C):** What is the minimum guaranteed host RAM across all target
  appliances, to bound any sys-usb memory increase safely?
- **Q5:** Does sys-usb truly need **rw** mount of untrusted media during scanning, or can
  it be ro (reduces media-derived data resident in memory — relevant to SEC-405)?

---

## Verdict (concise, for the Coordinator)

**The swap lever is technically VIABLE but only CONDITIONALLY SAFE.**

- **Viable:** Yes — the platform-sanctioned `swap_size`→`xvdf`→post-install mechanism is
  production-proven and its DomU hook already reaches sys-usb; only orchestrator/lib code
  changes are needed (§2.3).
- **Safe unconditionally:** **No** — file-backed swap on the sys-usb **isolation** domain
  persists its memory (controller state, sandbox credentials, possibly untrusted-media
  content) as an **unencrypted, host-root-readable, session-scoped** file on Dom0,
  eroding the isolation boundary and growing the data-at-rest surface (**SEC-401,
  MEDIUM**). Boot-order relief is also **unverified** (**SEC-404**).
- **Security-preferred:** fix the root cause by **reducing the controller footprint (D)**
  and/or **raising sys-usb memory (C)** — both carry no security trade-off. **zram (B)** is
  the cleaner swap variant but is unproven here.
- **If file-backed swap is nonetheless chosen:** adopt **only** with conditions C1–C6 and
  red lines R1–R5 (§7), and obtain explicit sign-off on the documented data-at-rest
  trade-off. SWAP is a mitigation, **not** a fix for #290.

**Verdict: APPROVED_WITH_CONDITIONS** — do not ship file-backed swap to sys-usb without
the §7 conditions and sign-off; prefer Options D/C first.