# 0020 — Lot-based batch analysis

> **Status**: Accepted
>
> **Date**: 2026-12-18
>
> **Source**: batch-analysis redesign proposal (Parts A/B/C + decisions D1, D2, Q6, Q8, Q12)
>
> **Amends**: none. Related: 0004 (hooks extended), 0005 (consensus unchanged), 0019 (invariants unchanged). 0013 is explicitly **not** amended (see below).
>
> **Amended**: 2026-12-18 — acceptance-time probes closed with appliance evidence (no decision change).

## Context

The v4 analysis flow publishes one `saphir/analysis/request` per file. On the appliance, per-file ESET scans cost ~0.41 s/file sequential, while one `odscan` invocation amortises its ~0.3 s fixed startup across many files (batch of 64 ≈ 0.058 s/file, ~7×). Per-file dispatch also serialises the GUI: each request waits for its own fingerprint round-trip before the next file is even queued.

## Decision

Analysis is dispatched in **lots**: the GUI orchestrator splits the enumerated file list into bounded lots and publishes **one `saphir/analysis/batch-request` per lot per AV component** (both components always — consensus needs both, `ANTIVIRUS_NEEDED = 2`). Payload: `{run_id, lot_id, disk, files: [{path, fingerprint}]}`. There is **no target mode**: whole-disk and selection analyses use the same enumerate→lot path; whole-disk/directory CLI scanning (`odscan <directory>`) is explicitly **out of scope** and deferred to a future performance increment.

- **Lot planning is orchestrator-side** (GUI): a lot planner uses the per-file `size` from `system/disks/list_files` to size lots — small files in lots of up to 64 (verified ~0.058 s/file); lots containing large files are smaller so per-file results stream fluidly to the GUI. The AV controllers receive already-planned lots and run exactly one engine invocation per lot; they do no internal chunking.
- **Fingerprint before analysis (NFR)**: the orchestrator computes each file's fingerprint on `sys-usb` (`get_file_fingerprint`) **before that file's lot is dispatched**. A small pipeline (fingerprint pool + dispatchable-when-ready lots) lets lot N+1 hash while lot N scans, so analysis starts after roughly one lot of hashing, not the whole disk.
- **Bounded in-flight window**: at most **4 lots in flight per AV component** (ESET: K=4 workers verified safe; hard limit 5 concurrent `odscan`, rc=100 beyond). A slot frees on the lot's `status` `phase: "done"` event.
- **Per-file state machine**: `FileStatus` is extended **append-only** (9 → 12) with `FileFingerprinting`, `FileFingerprintError` (terminal; excludes the file from the copy) and `FileAnalysisRequested`. Per-file progress is exposed through the existing `fileUpdated(filepath, roles)` → `RoleStatus`/`RoleProgress` MVVM path; `SystemState` stays global and `WorkflowController` is unchanged.
- **Lot reconciliation**: each AV component announces lot completion (`status` `phase: "done"`); files left without a terminal verdict are marked `FileAnalysisError` and flagged `skip_copy`. Integrity verification happens at every step: fingerprint recorded by the orchestrator, re-verified by the AV domain before scanning (mismatch ⇒ that file excluded from the lot's scan, lot continues), and re-checked at copy time (NFR-1 chain of 0019, unchanged).
- **Resume**: re-dispatches **only files without a terminal verdict**, and only to the components missing that verdict, under new `lot_id`s within the same `run_id`. Finalised files (`Clean`/`Infected`/`FileAnalysisError`/`FileFingerprintError`) are never re-scanned.
- **The per-file `request` topic is preserved unchanged, end-to-end**: its protocol contract (§3.2), the domain-side handler, and the GUI-side publish method all remain fully supported and tested. The batch flow coexists with it (the orchestrator dispatches lots in normal operation and does not use the per-file path); it is **not** deprecated. The base-class per-file loop remains the defensive default of `_analyse_batch` — it is the engines' fallback, distinct from the preserved per-file `request` topic path.
- **Batch is the default for ALL engines, including ClamAV** (Q12): ClamAV gets a batch override (one `clamdscan` over the lot, per-file responses, rc 0/1/2 mapping, lot-level abort). The per-file scan remains only as the defensive base-class default, not ClamAV's operating mode. **ADR-0013 is not amended**: it concerns ClamAV's 3 000 MB memory allocation, not the invocation pattern.

Template Method (0004) is respected: the base class gains an `_analyse_batch` hook with a per-file-loop default; engines override it (ESET: lot `odscan` + one lslog parse; ClamAV: lot `clamdscan`). Consensus (0005) is untouched: per-file `response` payloads keep their shape.

## Consequences

- ~7× scan-speed potential on the ESET side (batch of 64 ≈ 0.058 s/file vs ~0.41 s/file sequential). ClamAV lot batching does **not** yield a comparable speedup — measured ~1.2× vs sequential on cold files (I/O-bound, no startup cost to amortise); its value is per-file attribution, robustness and verdict granularity, **not** wall-clock optimisation. End-to-end speedup is bounded by the slowest engine (cold ClamAV ≈ 1.56 s/file).
- The GUI gains real per-file progress (fingerprinting → requested → analysing → verdict) animating the existing queue model; no new QML model.
- New protocol surface: `saphir/analysis/batch-request` (§3.7); additive `run_id`/`lot_id` on `response`/`status`. The per-file `request` topic and its end-to-end handling are **preserved unchanged** — it coexists with the batch flow with no deprecation, which also retains **mixed-version compatibility** (an old GUI can still drive a new AV domain per-file, and vice versa).
- Direct USB mount (0019) is unchanged: AV domains still read `/media/usb` read-only; the D3 source-hold and D4 dirty-point rules still apply (held files are re-fingerprinted before re-dispatch).
- Probe results (2026-12-18, appliance — all three acceptance-time probes closed):
  - **ClamAV lot attribution confirmed** (Probe A): path-qualified `<path>: OK` / `<path>: Eicar-Test-Signature FOUND` lines; mixed lot (64 clean + 1 EICAR) → rc=1 with exactly one FOUND line; rc 0/1/2 mapping as specified. Throughput gain only ~1.2× vs sequential (see Consequences) — no ClamAV speedup claim is made.
  - **`FileAnalysing` stays lot-granular** (T6, verified twice): mid-scan lslog exposes no partial per-file results (zeroed counters, lslog errors during scan); progress parsing happens once after the scan returns.
  - **Lot ≤64 is safe** (T7): 64 paths × ≤~150 chars ≈ 9.7 KB ≈ 7% of the lxc-attach ARG_MAX envelope (~13× margin); the binding limit for a single giant argument is the DomU ARG_MAX 131 072 (MAX_ARG_STRLEN 128 KiB). No `--file-list` staging is needed for ESET lot dispatch.
