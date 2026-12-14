# Saphir — Functional & Security Test Sheet (Template)

> **Document type**: reusable test sheet template.
> **Purpose**: verify Saphir's correct operation (workflow, analysis, copy, report, reset) **and** its
> security mechanisms (console/access hardening, domain isolation, integrity chain, consensus,
> statelessness, dirty-state locking).
> **Audience**: QA operators and integrators running acceptance / certification tests on a Saphir
> station.
> **Language**: English (project documentation standard). A French instance may be produced from this
> template for field use.

---

## How to use this template

1. **Instantiate** a copy of this file for each test session, e.g.
   `docs/testing/test-sheet-<YYYY-MM-DD>-<hardware-or-build>.md` (keep the raw results next to the
   existing `free-test-*.md` session logs). Fill in every `<...>` placeholder in the header below.
2. **Run each test case** in order within a section. Record exactly one result per case
   (`PASS` / `FAIL` / `BLOCKED` / `N/A`) and paste the **evidence** (screenshot, log excerpt, journal
   line, fingerprint) in the *Notes/Evidence* field. A result without evidence is not valid.
3. **Environment**: Section A–D and H can be driven on a real appliance **or** on the semi-automated
   validation environment (Safecor emulator + mock AVs — see
   [`../../development/testing.md`](../../development/testing.md) §5). Section E–F (hardening,
   isolation, packaging) **require a real appliance booted from the product ISO**; they cannot be
   validated in the emulator.
4. **Test media**: never use real malware. Use the controlled samples described in §2 (EICAR test
   file, known-clean corpus, mock-AV verdicts in the emulator).
5. **Failures**: record every `FAIL` in the *Defect log* (§7) with a stable ID, then open/link a
   GitHub issue per the project issue-tracking rules. A single `FAIL` in a **Security** section blocks
   the overall verdict unless the residual risk is explicitly accepted in writing by the product owner.
6. **Known audit gaps**: some security cases tag an `SPH-xxx` reference from the
   [2026-12-09 security audit](../../security/audits/security-2026-12-09/security-2026-12-09.md). These describe the
   **expected** posture; where a finding is still open, the case may legitimately `FAIL` on current
   builds. Mark such a result `FAIL (known gap SPH-xxx)` and cross-reference the audit — do **not**
   silently mark it `PASS`.

---

## Test session header (fill in)

| Field | Value |
|-------|-------|
| Saphir version under test | `<MAJOR.MINOR.PATCH>` |
| Build / ISO reference | `<ISO name / commit / build id>` |
| Safecor platform version | `<version>` |
| Alpine base | `<3.20 / 3.21 / 3.24 snapshot>` |
| Hardware station | `<model / DMI product_name>` |
| Test environment | `<real appliance / emulator + mock AV>` |
| Debug mode (`debug=on`?) | `<ON / OFF>` |
| Viewer enabled (`viewer=on`)? | `<ON / OFF>` |
| `database_validity` value | `<days / -1>` |
| Test date | `<YYYY-MM-DD>` |
| Tester | `<name>` |
| Reviewer | `<name>` |
| **Overall verdict** | `<ACCEPTED / ACCEPTED WITH CONDITIONS / REJECTED>` |

---

## Result legend

| Mark | Meaning |
|------|---------|
| **PASS** | Expected result observed; evidence recorded. |
| **FAIL** | Expected result not observed. Record in defect log; Security FAIL blocks verdict. |
| **BLOCKED** | Could not execute (prerequisite unmet, environment issue). State why. |
| **N/A** | Not applicable to this build/configuration (state why, e.g. Viewer disabled). |

Priority: **P1** = core/security gate, **P2** = important, **P3** = informational.

---

## 1. Test environment & prerequisites

| # | Prerequisite | Check |
|---|--------------|-------|
| P1 | Appliance boots from the signed product ISO (diskless/stateless) or disk-installed variant. | Boot completes to splash then GUI. |
| P2 | For emulator runs: dev venv present (`bash python/gui/setup_dev_env.sh`), Mosquitto on `:1883`, `SAFECOR_ROOT` set. | `python -c "from safecor_emulator import Emulator; print('OK')"` |
| P3 | Source media prepared (§2). | Files listed and fingerprints known. |
| P4 | Target media prepared: empty, writable, sufficient free space. | Empty target visible to the station. |
| P5 | Serial console cable + terminal available for Section E (9600 8N1). | Terminal attaches to `ttyS0`. |
| P6 | State observer available for emulator runs (`tail -f /tmp/saphir_state.log`). | Transitions logged. |

## 2. Test media preparation

| Sample | Purpose | Notes |
|--------|---------|-------|
| **EICAR test file** (`eicar.com`) | Verify AV detection + consensus without real malware. | Standard EICAR string; both engines should flag it. |
| **Known-clean corpus** | Baseline clean files (text, image, office, pdf). | Bit-identical copies kept for fingerprint comparison. |
| **Controlled infected set** | Emulator: pass `{"infected": [...]}` to mock AV config. | Real appliance: only EICAR / licensed lab samples. |
| **Oversized file** (> `MaxFileSize`, e.g. > 25 MB) | SPH-216 regression: over-limit file must not pass silently as clean. | See case F-G03. |
| **Multi-partition USB** (e.g. FAT + exFAT, or exFAT + NTFS) | Multi-"disk" handling (Safecor: partitions = disks). | Each partition appears as a separate disk. |

> **Safety**: never place real malware on test media. Use EICAR and mock-AV verdicts only.

---

# SECTION A — Boot & system initialization (functional)

#### TS-A01 · Boot to `SystemReady`
- **Priority**: P1 · **Ref**: F11; workflow §4 (Boot phase)
- **Preconditions**: P1; no media connected.
- **Steps**: 1. Power on. 2. Observe boot progression.
- **Expected**: `SystemLoadingPanel` shows large splash during `SystemStarting`, progresses through core + AV startup steps, then closes automatically (1 s fade) once AV engines are ready and state reaches `SystemReady`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-A02 · Splash screen & `nosplash`
- **Priority**: P3 · **Ref**: certification §8.4 (`nosplash`)
- **Preconditions**: P1.
- **Steps**: 1. Boot normally → splash shown. 2. Boot with `nosplash` on kernel cmdline → splash skipped.
- **Expected**: Splash displayed by default; suppressed with `nosplash`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-A03 · Default language & switch (EN/FR)
- **Priority**: P2 · **Ref**: F14; NFR-5
- **Preconditions**: P1; Safecor default language set (e.g. `en`).
- **Steps**: 1. Observe GUI language at `SystemReady`. 2. Change language at runtime. 3. Observe re-translation.
- **Expected**: GUI starts in the Safecor-indicated language; a runtime change retranslates **all** strings immediately (no restart).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-A04 · Media insertion prompt (F13)
- **Priority**: P2 · **Ref**: F13
- **Preconditions**: P1; no media at `SystemReady`.
- **Steps**: 1. Reach `SystemReady` with no media. 2. Observe prompt. 3. Connect a media. 4. Observe prompt after a later media event.
- **Expected**: Non-modal "plug a media" prompt shown **once**; obsolete (does not reappear) once a media is connected.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-A05 · System state dialog (read-only)
- **Priority**: P2 · **Ref**: F9
- **Preconditions**: P1; system `SystemReady`.
- **Steps**: 1. Open the system state dialog. 2. Inspect component list + states. 3. Inspect system info (Safecor version, **DEBUG mode** state, UUID). 4. Attempt any action from the dialog.
- **Expected**: Lists internal + AV components with `UNKNOWN/STARTING/READY/ERROR/OFF`; shows Safecor version and the **DEBUG mode** state as provided by Safecor; dialog is purely informational (no action possible).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-A06 · TopBar status (clock, battery, charger, classification)
- **Priority**: P3 · **Ref**: F8
- **Preconditions**: P1; `SystemReady`.
- **Steps**: 1. Inspect TopBar. 2. Toggle local ↔ Zulu. 3. Observe classification label. 4. Attempt to edit classification.
- **Expected**: Clock HH:MM:SS updates every second; timezone toggle works; classification is a colored **read-only** label provided by Safecor (not user-modifiable).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION B — Analysis workflow (functional)

#### TS-B01 · Nominal full cycle
- **Priority**: P1 · **Ref**: F1–F6; workflow scenario C.1
- **Preconditions**: P1–P4; source media with clean corpus.
- **Steps**: 1. Connect source → accept "Scan the whole media?". 2. Let analysis complete. 3. Connect target. 4. Observe copy → report → reset prompt. 5. Inspect target.
- **Expected**: `SystemReady → SystemWaitingForUserAction → SystemAnalysisRunning → AnalysisCompleted → CopyCleanFiles → GeneratingReport → SystemMustBeReset`. Target contains clean files + PDF report + journal.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B02 · Whole-media vs selection mode
- **Priority**: P1 · **Ref**: F1
- **Preconditions**: P1–P3.
- **Steps**: 1. Connect source. 2. Accept whole-media → verify full scan. 3. Reset. 4. Connect source again → Cancel → select individual files → start.
- **Expected**: Accept → `AnalyseWholeSource` (all partitions/files); Cancel → `AnalyseSelection` (manual queue). Mode is irreversible without reset.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B03 · File navigation, selection & queue
- **Priority**: P2 · **Ref**: F2
- **Preconditions**: P1; selection mode.
- **Steps**: 1. Navigate tree; switch partition. 2. Select a file (enqueue). 3. Select a folder (recursive enqueue). 4. Deselect an item. 5. Start analysis; attempt to modify queue.
- **Expected**: Selection does not reset queue on partition switch; files/folders enqueue (serialized, no concurrent enqueue); deselect removes from queue before start; **queue is locked once analysis starts**.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B04 · Multi-partition media
- **Priority**: P2 · **Ref**: features cross-cutting note; F1
- **Preconditions**: P1; multi-partition USB (§2).
- **Steps**: 1. Connect multi-partition media. 2. Observe disks in GUI. 3. Start analysis.
- **Expected**: Each partition appears as an individually addressable "disk"; all partitions scanned in whole-media mode.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B05 · Multi-source disks
- **Priority**: P2 · **Ref**: I1; F1 (10.8)
- **Preconditions**: P1; two source media.
- **Steps**: 1. Connect source #1. 2. Connect source #2 **before** scan. 3. Start analysis. 4. Observe both sources analyzed.
- **Expected**: Every disk connected before the scan is a source; all files from both analyzed; no new source accepted once scan started.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B06 · Pause / resume analysis
- **Priority**: P2 · **Ref**: F3; workflow 8.2
- **Preconditions**: P1; analysis running with a sizeable queue.
- **Steps**: 1. Click **Pause** mid-analysis. 2. Observe analyzed files keep status. 3. Click **Resume**. 4. Observe only remaining files processed.
- **Expected**: Pause suspends (no hard stop); already-analyzed files keep their status; resume picks up remaining files only.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B07 · ETA / remaining-time estimate
- **Priority**: P3 · **Ref**: F16
- **Preconditions**: P1; analysis running.
- **Steps**: 1. Observe ETA in analysis gauge. 2. Verify format (days/hours/minutes) and real-time update.
- **Expected**: EMA-based ETA displayed as `ETA: <readable duration>`, updates in real time, reset at each analysis start.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B08 · Analysis list filters
- **Priority**: P3 · **Ref**: F17
- **Preconditions**: P1; analysis with mixed statuses.
- **Steps**: 1. Toggle Clean / Infected / Waiting filters. 2. Observe list display vs underlying data.
- **Expected**: Filters active by default; toggling changes **display only** (data unmodified).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B09 · Disk connected during scan is ignored
- **Priority**: P2 · **Ref**: I1; F1
- **Preconditions**: P1; analysis running.
- **Steps**: 1. During `SystemAnalysisRunning`, connect a new disk. 2. Observe behavior + log.
- **Expected**: New disk is **ignored and logged**; it does not join the current scan.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-B10 · Switch to Viewer (if enabled)
- **Priority**: P3 · **Ref**: F15 · **N/A if** `viewer=off`
- **Preconditions**: P1; Viewer enabled and component `READY`; no operation running.
- **Steps**: 1. Observe Viewer button. 2. Trigger switch. 3. Browse files. 4. Return to Saphir. 5. Attempt switch during analysis/copy.
- **Expected**: Button present only when enabled & Viewer `READY`; switch hands display to Viewer; return via same procedure; **blocked while an operation is in progress**. If disabled: button absent and F9 dialog says "disabled by configuration".
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION C — Copy & report (functional)

#### TS-C01 · Target prompt & automatic copy trigger
- **Priority**: P1 · **Ref**: F4; I4
- **Preconditions**: P1–P4; analysis completed, no target yet.
- **Steps**: 1. Observe "insert target" prompt at `AnalysisCompleted`. 2. Connect target. 3. Observe copy start.
- **Expected**: Copy auto-triggers when target is available and analysis is finished; no second transfer without reset.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-C02 · Copy progress & only-clean behavior
- **Priority**: P1 · **Ref**: F4; I3
- **Preconditions**: P1; source with clean + infected/error files.
- **Steps**: 1. Start copy. 2. Observe progress (files copied / total). 3. Inspect target contents.
- **Expected**: Only `Clean` files copied, in queue order; progress + failures displayed; infected/error files **absent** from target.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-C03 · Final check `copied == clean`
- **Priority**: P1 · **Ref**: F4 (8.10)
- **Preconditions**: P1; copy completed (optionally with an induced individual copy failure).
- **Steps**: 1. Complete copy. 2. Observe final check. 3. Induce a copy failure (e.g. small target) and re-check.
- **Expected**: On completion, copied count must equal clean count; any discrepancy is reported in GUI **and** scan report.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-C04 · PDF report content
- **Priority**: P1 · **Ref**: F6
- **Preconditions**: P1; a copy took place.
- **Steps**: 1. Open generated PDF on target. 2. Verify sections: system info (Safecor version/UUID), Saphir version, AV name/version/description, source media + partitions, analysis start/end + counts/size, **complete file list** with per-engine result + consensus.
- **Expected**: All required fields present; report lists **every** file (including non-copied) with each AV verdict and the retained consensus.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-C05 · Journal copied to target
- **Priority**: P2 · **Ref**: F5
- **Preconditions**: P1; copy + report completed.
- **Steps**: 1. Inspect target for the journal file. 2. Open `LogDialog` in GUI during workflow.
- **Expected**: Native Safecor journal (date/time, fingerprint, module, all event fields) copied to target; viewable read-only in GUI during the workflow; journal covers current cycle only.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-C06 · Report language follows GUI
- **Priority**: P3 · **Ref**: F14; NFR-5
- **Preconditions**: P1; GUI language FR (and EN).
- **Steps**: 1. Set language FR before report generation. 2. Generate report. 3. Repeat in EN.
- **Expected**: Report uses the static template for the language in effect at generation time.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION D — Reset, shutdown & statelessness (functional)

#### TS-D01 · Reset only when idle
- **Priority**: P2 · **Ref**: I8; F10
- **Preconditions**: P1.
- **Steps**: 1. Attempt Reset during `SystemAnalysisRunning`. 2. Attempt during `CopyCleanFiles`/`GeneratingReport`. 3. Pause, then Reset.
- **Expected**: Reset **blocked** while an operation runs; allowed from stable states once the operation is paused/stopped.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-D02 · Reset idempotence & initial state
- **Priority**: P1 · **Ref**: I9; F10; ADR 0006
- **Preconditions**: P1; system dirty (after a cycle).
- **Steps**: 1. Trigger Reset. 2. Observe progression. 3. Verify state `SystemReady`, empty queue, zero counters, visual status Ready. 4. Reset an already-clean system.
- **Expected**: Reset destroys disposable domains (sys-usb + AV VMs), restores GUI, returns to initial state; resetting a clean system is a **no-op**. Media may stay plugged (reconnection message like first boot).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-D03 · Shutdown with confirmation
- **Priority**: P2 · **Ref**: F12
- **Preconditions**: P1; work in progress (analysis or copy).
- **Steps**: 1. Request Shutdown mid-work. 2. Observe confirmation dialog. 3. Confirm.
- **Expected**: Confirmation dialog before shutdown; in-progress work interrupted **without delay**; all in-progress data lost (no report, no journal copy); calls Safecor `shutdown`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-D04 · Reset/cleaning progression display
- **Priority**: P3 · **Ref**: F11
- **Preconditions**: P1.
- **Steps**: 1. Trigger Reset. 2. Observe loading dialog (core + AV steps, progress bar).
- **Expected**: Modal, non-closable progression shown during cleaning, same conditions as startup; auto-closes at `SystemReady`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION E — Security: access control & hardening

> **Appliance-only.** These cases validate the Safecor/Saphir hardening baseline (certification §7.1
> rules R3/R5/R6/R38/R39) and DEVMODE/kiosk gating. They cannot be validated in the emulator.

#### TS-E01 · Console access disabled in non-debug mode  *(user-critical)*
- **Priority**: P1 · **Ref**: certification §7.1 (R38/R39), §9.3; audit **SPH-204**
- **Preconditions**: Boot **without** `debug=on`. Serial cable attached (P5).
- **Steps**:
  1. Boot the appliance normally (no `debug=on`).
  2. On the serial console (`ttyS0`, 9600 8N1), observe whether a **login prompt** appears.
  3. Attempt to obtain an administrative session (default credentials / single-user / initramfs shell).
  4. Check for an **administration account** and **sudo** availability (`sudo -l`, `id`).
  5. Inspect whether kernel messages stream to the serial port/screen.
- **Expected** (security posture): **No** login prompt in normal boot; **no** administration account; **no** sudo (R38: admin account and sudo removed outside debug mode; R39: restricted sudo). Debug console and user session are available **only** when `debug=on` is explicitly set.
  - *Known-gap note*: the current product ISO re-enables physical/serial consoles (`console=tty0 console=ttyS0,115200`, `syslinux_serial`) vs the platform baseline `console=null` — **SPH-204 (open)**. No `agetty` is added, so there is no normal-boot login prompt, but kernel messages may stream and boot-failure paths may reach an initramfs/emergency shell. Record the observed behavior precisely; if consoles are present, mark `FAIL (known gap SPH-204)`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E02 · `debug=on` enables the debug console (only path)
- **Priority**: P2 · **Ref**: certification §8.4, §9.3; R38/R39
- **Preconditions**: Ability to edit kernel cmdline (grub/ISO boot menu).
- **Steps**: 1. Add `debug=on` to the kernel cmdline. 2. Boot. 3. Attach serial console. 4. Verify advanced logging, a user session, admin account/sudo, and MQTT inspection scripts become available. 5. Remove `debug=on`, reboot, re-verify they are gone.
- **Expected**: Debug mode (advanced logging + serial admin console + user session + MQTT inspection scripts) is available **only** with `debug=on`; removing it restores the hardened state (no admin account, no sudo).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E03 · DEVMODE not active in production
- **Priority**: P1 · **Ref**: `devmode_helper.py`; testing.md §3.1; audit SPH-110
- **Preconditions**: Production build (no `DEVMODE` env var).
- **Steps**: 1. Boot the production GUI. 2. Verify MQTT uses the **Safecor channel** (not localhost TCP debug). 3. Verify **no auto-start** of analysis on disk connect. 4. Verify the wireframe/dev theme is not accessible (F7). 5. Verify `/tmp/saphir_state.log` is not written.
- **Expected**: All DEVMODE behaviors (TCP debug MQTT, auto-pilot analysis, dev Qt plugins, dev theme, state observer) are **inactive** in production.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E04 · Kiosk / fullscreen cannot be escaped outside DevMode
- **Priority**: P1 · **Ref**: F20
- **Preconditions**: Production build; touch or mouse+keyboard station.
- **Steps**: 1. Verify the GUI runs **fullscreen** (nominal mode). 2. Attempt to disable fullscreen / escape kiosk (Alt+Tab, super key, close, terminal shortcut). 3. Verify cursor hidden in touch mode, reappears on mouse movement.
- **Expected**: Fullscreen **cannot be disabled outside DevMode**; kiosk cannot be escaped by the operator; cursor handling per input device.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E05 · Services run as non-privileged users
- **Priority**: P1 · **Ref**: certification §7.2 (R34); audit **SPH-201**
- **Preconditions**: Appliance booted; DomU access for inspection (via debug mode or platform tooling).
- **Steps**: 1. In each domain (gui, viewer, av-clamav, av-eset), inspect the service process owner (`ps -o user,comm`). 2. Verify no service runs as `root`. 3. Verify each service has a dedicated user in group `safecor`.
- **Expected** (baseline): No service/application runs as `root`; each service uses its own user in group `safecor`.
  - *Known-gap note*: current Saphir services run as **root** (SPH-201, open; Viewer parses untrusted content as root). Record actual owners; mark `FAIL (known gap SPH-201)` if root.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E06 · Package signature verification
- **Priority**: P1 · **Ref**: certification §7.1 (package traceability); security-model §4
- **Preconditions**: Local signed repository provisioned with ephemeral key-pair.
- **Steps**: 1. Inspect install logs for signature verification of Alpine + product packages. 2. Attempt to install a package **signed with the wrong key** / unsigned. 3. Verify the private provisioning key is removed post-provisioning.
- **Expected**: Signed packages verified at install (public key embedded via apkovl); unsigned/mis-signed packages **rejected**; private ephemeral key not present on the system.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-E07 · Boot security (UEFI, measured boot, bootloader, cmdline)
- **Priority**: P2 · **Ref**: certification §7.1 (R3/R5/R6)
- **Preconditions**: Target hardware supports UEFI secure/measured boot.
- **Steps**: 1. Verify UEFI secure boot + measured boot enabled. 2. Verify bootloader password set (R5). 3. Verify kernel/initramfs cmdline parameters protected (R6) — attempt to edit cmdline at boot (also relevant to TS-E01/E02).
- **Expected**: Secure + measured boot active; bootloader password enforced; cmdline protection prevents unauthorized `debug=on` / initramfs shell access.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION F — Security: isolation & integrity

> **Appliance-only** for F01–F04 and F07 (platform/packaging level); the integrity cases F05, F06 and F08 can also be driven on the emulator with crafted events (e.g. `test_workflow_fingerprint_corruption.py`).

#### TS-F01 · Multi-domain VM isolation
- **Priority**: P1 · **Ref**: security-model §2.1; ADR 0003; topology.json
- **Preconditions**: Appliance booted; topology `saphir-gui`, `saphir-av-clamav`, `saphir-av-eset` present.
- **Steps**: 1. Verify GUI, ClamAV, ESET run in **separate VMs/domains**. 2. Verify AV domains never touch source/target disks directly. 3. Verify all file exchange goes through the shared `sys-usb` repository (single exchange point).
- **Expected**: Three isolated business domains; AV engines have no direct disk access; the repository is the **only** data exchange point between GUI and AV domains.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F02 · Read-only direct mount of media in AV/Viewer domains
- **Priority**: P1 · **Ref**: security-model §2.1; ADR 0019; topology `direct_mount.mode: ro`
- **Preconditions**: Appliance booted; media connected.
- **Steps**: 1. In an AV domain and the Viewer domain, inspect `/media/usb` mount options. 2. Attempt a **write** to `/media/usb` from inside the domain.
- **Expected**: `/media/usb` is mounted **read-only** (re-asserted by install scripts); writes are refused.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F03 · Protocol break — MQTT-only, no NIC
- **Priority**: P1 · **Ref**: security-model §4 (protocol break); topology `vif=[]`
- **Preconditions**: Appliance booted.
- **Steps**: 1. Verify domains communicate over **MQTT only** (simple protocol, low attack surface). 2. Verify **no network interface** (`vif=[]`) in any business domain — no TCP/IP or management network. 3. Verify USB/TCP-IP confinement to `sys-usb`/respective components.
- **Expected**: Communication is MQTT-only; no NIC in business domains; attack cannot propagate over TCP-IP/USB across domains.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F04 · Repository confinement / disabled flag
- **Priority**: P2 · **Ref**: ADR 0003; audit **SPH-203**
- **Preconditions**: Packaged topology inspected.
- **Steps**: 1. Inspect packaged `topology.json` for the `repository` section / `repository.disabled: true`. 2. Verify the platform repository API surface state.
- **Expected**: `repository.disabled: true` present so the deprecated 9p staging path is disabled.
  - *Known-gap note*: the flag is documented in four places but **absent from the packaged topology** (SPH-203, open) → repository API surface remains active. Mark `FAIL (known gap SPH-203)` if absent.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F05 · Fingerprint integrity chain (NFR-1)
- **Priority**: P1 · **Ref**: NFR-1; security-model §2.3; audit SPH-106
- **Preconditions**: P1–P3; ability to induce a mismatch (corrupt a staged file in the emulator, or use a crafted sample).
- **Steps**: 1. Run a cycle. 2. Induce a fingerprint mismatch at repository→AV and/or repository→target. 3. Observe the affected file's status and whether it is copied. 4. Verify journal + report trace the error.
- **Expected**: Mismatch ⇒ file declared `Error` (`FileAnalysisError`/`FileCopyError`), **not copied**, chain continues on other files, error traced in journal and report. The file copied to target is **bit-identical** to the source.
  - *Known-gap note*: integrity gate currently MD5-based (SPH-106, open; sha256 recommended). Record the algorithm observed.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F06 · Source media integrity (never altered)
- **Priority**: P1 · **Ref**: NFR-2; security-model §2.6
- **Preconditions**: P1–P3; source fingerprints/timestamps recorded before the cycle.
- **Steps**: 1. Record source file fingerprints + mtimes. 2. Run a full cycle (analysis + copy). 3. Re-check source fingerprints/mtimes and look for any created/modified files.
- **Expected**: Saphir issues only `read_file`; **no** file created or modified on the source media; fingerprints unchanged.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F07 · Stateless local storage (encrypted, destroyed)
- **Priority**: P2 · **Ref**: security-model §4 (local storage security); audit SPH-207
- **Preconditions**: Appliance; access to Dom0 storage inspection (debug mode).
- **Steps**: 1. Verify the local storage image is created at boot, **encrypted (LUKS, ephemeral key)**, and **destroyed at shutdown** (and on next boot if persisted). 2. Verify no scanned content/state is retained between cycles.
- **Expected** (baseline): Local storage is an ephemeral encrypted image; key never written to disk; image destroyed at shutdown; nothing reusable.
  - *Known-gap note*: LUKS claim **unimplemented** in the disk-installed variant (SPH-207 / platform SEC-125; ADR 0014 deferred). ISO diskless variant is stateless. Record which variant is tested.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-F08 · Read-only Viewer & classification cap
- **Priority**: P2 · **Ref**: security-model §2.7; F15; certification §8.4 (`viewer=on`)
- **Preconditions**: `viewer=on`; media connected.
- **Steps**: 1. In the Viewer, attempt any **write** to any media. 2. Verify no write path exists. 3. With Viewer enabled, verify the maximum station classification is capped at **DIFFUSION RESTREINTE**.
- **Expected**: Viewer is read-only (no write path to any media); enabling it caps the classification level at DIFFUSION RESTREINTE.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION G — Security: consensus & workflow invariants

#### TS-G01 · Consensus — infected if any engine flags
- **Priority**: P1 · **Ref**: I7; ADR 0005; F3
- **Preconditions**: Two AV engines available; EICAR + clean corpus.
- **Steps**: 1. Analyze EICAR (flagged by ≥1 engine) and clean files. 2. Inspect consensus per file. 3. Verify only all-clean files are `Clean`.
- **Expected**: A file is **Infected** if **any** engine flags it; **Clean** only when **all** engines agree clean; an **error** result is "not clean" (not copyable) without aborting the analysis.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G02 · ESET incomplete scan must not be clean  *(SPH-101 regression)*
- **Priority**: P1 · **Ref**: audit **SPH-101** (HIGH, open); `_eea_antivirus_controller.py`
- **Preconditions**: ESET engine available; a sample that makes `odscan` exit **rc=10** ("file has not been fully analyzed").
- **Steps**: 1. Present the rc=10-inducing sample to ESET. 2. Inspect the published verdict for that file.
- **Expected** (fail-closed): rc=10 must **not** be published as `FileClean`/`success=True`; it must yield an error/`FileAnalysisError` so the file is **not** counted clean nor copied.
  - *Known-gap note*: current code maps rc=10 to clean (SPH-101, open). If observed clean, mark `FAIL (known gap SPH-101)` — this is a core copy-only-clean violation.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G03 · ClamAV over-limit files must not pass silently  *(SPH-216 regression)*
- **Priority**: P1 · **Ref**: audit **SPH-216** (MEDIUM/potential HIGH, open); `clamd.conf`
- **Preconditions**: ClamAV available; a file **larger than `MaxFileSize`** (e.g. > 25 MB) and/or scan size > `MaxScanSize`.
- **Steps**: 1. Analyze the oversized file. 2. Inspect `clamd.conf` (`AlertExceedsMax`). 3. Observe the verdict and whether the file is copied as clean.
- **Expected** (fail-closed): An over-limit file must **not** be silently skipped and counted clean; consensus must not treat it as `Clean`. With `AlertExceedsMax yes` an alert is raised.
  - *Known-gap note*: ClamAV documented behavior skips over-limit files without alerting; `AlertExceedsMax` not set (SPH-216, open). If a >25 MB file is copied as clean, mark `FAIL (known gap SPH-216)`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G04 · `ANTIVIRUS_NEEDED` readiness gate (NFR-3)
- **Priority**: P1 · **Ref**: NFR-3; `ANTIVIRUS_NEEDED = 2`
- **Preconditions**: Ability to start with fewer than 2 AV engines (e.g. stop one AV domain in the emulator).
- **Steps**: 1. Boot with < 2 engines ready. 2. Observe startup dialog (pending). 3. Verify file selection still possible. 4. Verify **Start Analysis** disabled. 5. Reach 2 engines → verify analysis can start.
- **Expected**: Analysis **cannot start** below `ANTIVIRUS_NEEDED`; loading dialog stays pending; selection allowed; Start button disabled until the minimum is reached.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G05 · AV engine failure during analysis
- **Priority**: P1 · **Ref**: NFR-3; workflow 8.9
- **Preconditions**: P1; analysis running.
- **Steps**: 1. During analysis, crash/restart an AV domain. 2. Observe in-flight and remaining files' status. 3. Observe analyzed files' status.
- **Expected**: Detected engine failure ⇒ concerned files become `Error` (not clean); files already analyzed **keep** their status; analysis aborts to `SystemWaitingForUserAction` if fewer than `ANTIVIRUS_NEEDED` engines remain, otherwise continues with survivors.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G06 · Copy-only-clean (I3)
- **Priority**: P1 · **Ref**: I3; F4; ADR (no copy cancellation)
- **Preconditions**: P1; source with clean + infected + error files.
- **Steps**: 1. Complete analysis. 2. Inspect target after copy. 3. Verify no cancel path for copy.
- **Expected**: Only `status == FileClean` files are copied; infected/error never reach the target; the only exits from copy are insert-target / Reset / Shutdown (no cancellation).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G07 · Dirty-state locking (NFR-4 / I6)
- **Priority**: P1 · **Ref**: NFR-4; I6
- **Preconditions**: P1; system used (a file fingerprint read).
- **Steps**: 1. Read a file (system becomes dirty on first successful fingerprint). 2. Disconnect and connect a **different** disk (different name). 3. Observe state + allowed actions. 4. Reconnect the **same** disk and verify continuation is allowed. 5. Verify simple tree navigation does **not** dirty the system.
- **Expected**: Dirty as soon as a fingerprint is returned; a **different** disk locks into `SystemMustBeReset` (dialog; only clean/shutdown possible); the **same** disk may continue; navigation alone stays clean; a failed fingerprint read stays clean.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G08 · Stateless reset — no persistence between cycles
- **Priority**: P1 · **Ref**: ADR 0006; I9; F5
- **Preconditions**: P1; a completed cycle with journal + report.
- **Steps**: 1. Complete a cycle. 2. Reset. 3. Verify previous journal/data lost, queue empty, counters zero. 4. Power-cycle the appliance and verify return to initial state (Ready), no retained content.
- **Expected**: No journal, no data, no state kept between cycles; reset returns to initial state; crash/power loss ⇒ reboot ⇒ Ready (stateless).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G09 · `database_validity` — AV signature DB expiry gate
- **Priority**: P2 · **Ref**: certification §8.4 (`database_validity`)
- **Preconditions**: Ability to set `database_validity` (days or `-1`).
- **Steps**: 1. Set a validity shorter than the DB age (expired). 2. Boot/attempt use. 3. Set `-1`. 4. Verify the control is disabled.
- **Expected**: Beyond the validity limit, station use is **not permitted**; `-1` disables the check.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-G10 · Classification immutability (F8)
- **Priority**: P3 · **Ref**: F8
- **Preconditions**: P1; `SystemReady`.
- **Steps**: 1. Read classification in TopBar. 2. Attempt to change it during the cycle.
- **Expected**: Classification is tied to hardware, **immutable** during the cycle, read-only (provided by Safecor).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

# SECTION H — Robustness & error handling

#### TS-H01 · Power loss / crash ⇒ stateless recovery
- **Priority**: P2 · **Ref**: workflow §6.1 (power loss); ADR 0006
- **Preconditions**: P1; analysis or copy in progress.
- **Steps**: 1. Cut power mid-operation. 2. Power on. 3. Observe state.
- **Expected**: System is stateless; reboot returns to the **initial state** (`SystemReady`); no dedicated recovery state; no partial data retained.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-H02 · Report generation failure → `ReportFailed`
- **Priority**: P2 · **Ref**: I5; F6; workflow 8.7
- **Preconditions**: P1; ability to induce a report failure (e.g. break the PDF pipeline in the emulator).
- **Steps**: 1. Induce report generation failure. 2. Observe state. 3. Verify no automatic retry. 4. Reset.
- **Expected**: System enters permanent `ReportFailed`; user warned; **Reset required** (no auto-retry); Reset returns to `SystemResetting` → Ready.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-H03 · Source/target disconnection during copy (8.6)
- **Priority**: P2 · **Ref**: F4; workflow 8.6
- **Preconditions**: P1; copy in progress.
- **Steps**: 1. Disconnect the target (or source) mid-copy. 2. Observe error flag + re-insert prompt. 3. Reconnect the **same** disk. 4. Observe coherence check + auto-resume.
- **Expected**: Copy pauses with an error flag and prompt; on re-insertion a coherence check (state + integrity/fingerprint) runs, then **auto-resume**; no reset, no re-analysis. A **different** disk ⇒ `SystemMustBeReset`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-H04 · Source disconnection during analysis (8.8)
- **Priority**: P2 · **Ref**: workflow 8.8
- **Preconditions**: P1; analysis in progress.
- **Steps**: 1. Disconnect the source mid-analysis. 2. Observe AV engines continue on in-flight files; error flag + dialog. 3. Reconnect the same source. 4. Observe held loop resumes (remaining files).
- **Expected**: Analysis continues on in-flight files; loop is **held** (not exited prematurely); auto-resume on same-disk reconnection; different disk ⇒ `SystemMustBeReset`.
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

#### TS-H05 · MQTT subscription failure handling
- **Priority**: P3 · **Ref**: workflow §6.1 (MQTT transport)
- **Preconditions**: Emulator; ability to drop the broker connection.
- **Steps**: 1. Stop/disrupt the MQTT broker. 2. Observe retry behavior and GUI error. 3. Restore broker.
- **Expected**: Subscription failure retries (3×) and shows an error; **no silent fallback**; transport is environment-specific (production serial, dev TCP).
- **Result**: ☐ PASS ☐ FAIL ☐ BLOCKED ☐ N/A
- **Notes/Evidence**: 

---

## 5. Verdict & sign-off

| Area | Cases | PASS | FAIL | BLOCKED | N/A | Area verdict |
|------|-------|------|------|---------|-----|--------------|
| A — Boot & init | 6 | | | | | |
| B — Analysis workflow | 10 | | | | | |
| C — Copy & report | 6 | | | | | |
| D — Reset/shutdown/stateless | 4 | | | | | |
| E — Access control & hardening | 7 | | | | | |
| F — Isolation & integrity | 8 | | | | | |
| G — Consensus & invariants | 10 | | | | | |
| H — Robustness | 5 | | | | | |
| **Total** | **56** | | | | | |

**Overall verdict**: `<ACCEPTED / ACCEPTED WITH CONDITIONS / REJECTED>`

> Decision rule: any **Security** (Section E–G) `FAIL` blocks acceptance unless the product owner
> accepts the residual risk **in writing** (record the acceptance + deadline here and in the project
> documentation). Functional `FAIL`s are triaged by priority.

| Role | Name | Date | Signature |
|------|------|------|-----------|
| Tester | | | |
| Reviewer | | | |
| Product owner (risk acceptance, if any) | | | |

## 6. Defect log

| Defect ID | Test case | Severity | Description | Evidence | Issue link | Status |
|-----------|-----------|----------|-------------|----------|------------|--------|
| DEF-001 | | | | | | |

## 7. References

| Concern | Document |
|---------|----------|
| Features & NFRs (F1–F21, NFR-1…5) | [`../../specifications/features.md`](../../specifications/features.md) |
| State machine, invariants I1–I9, scenarios | [`../../specifications/workflow.md`](../../specifications/workflow.md) |
| Multi-domain topology | [`../../specifications/topology.md`](../../specifications/topology.md) |
| Security model & defense layers | [`../../security/security-model.md`](../../security/security-model.md) |
| Security audit 2026-12-09 (SPH-xxx findings) | [`../../security/audits/security-2026-12-09/security-2026-12-09.md`](../../security/audits/security-2026-12-09/security-2026-12-09.md) |
| Test strategy & validation environment | [`../../development/testing.md`](../../development/testing.md) |
| Certification — hardening (§7), configuration (§8), logging/debug (§9), quality/tests (§14) | [`../../certification/french/source/`](../../certification/french/source/) |
| Project status & known issues | [`../../project-status.md`](../../project-status.md) |

---

*Template version: 1.0 — generated from the Saphir documentation set (specs, security model,
certification, development/testing, 2026-12-09 audit). Update when the specifications, hardening
baseline, or audit findings change.*