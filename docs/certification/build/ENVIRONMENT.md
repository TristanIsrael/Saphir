# DAT build pipeline — environment configuration

> **Audience**: developers running the DAT (Dossier d'Architecture Technique)
> Markdown ↔ ODT/PDF build pipeline on a development workstation.
>
> **Scope**: this documents the **development environment** only. The pipeline is
> a documentation tooling — it has **no impact** on the Saphir Alpine packaging
> (no APKBUILD changes, no product dependency changes).

## 1. Target platform

- **Ubuntu 24.04 LTS (noble)** — validated on 24.04.5.
- Package management: `apt` (sudo required for installation, not for running the build).
- Python: the pipeline scripts use the **standard library only** and must run under
  both the system Python (3.12, `/usr/bin/python3`) and any modern Python ≥ 3.10.

## 2. Required components

| Component | Minimum | Validated version | Purpose |
|---|---|---|---|
| `pandoc` | 3.1 | 3.1.3 | Markdown → ODT conversion (`-t odt --reference-doc`) |
| `libreoffice-writer` | 24.2 | 24.2.7.2 | ODT → PDF export, document validation |
| `python3-uno` | (matches LibreOffice) | 24.2 | UNO bridge: TOC refresh + PDF export automation |
| `fonts-crosextra-carlito` | — | 20230309-2 | Metric-compatible **Calibri** substitute (document body font) |
| `fonts-crosextra-caladea` | — | 20200211-2 | Metric-compatible **Cambria** substitute |
| `python3` (system) | 3.10 | 3.12 (`/usr/bin/python3`) | pipeline scripts + UNO |

## 3. Installation

```sh
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    pandoc \
    libreoffice-writer \
    python3-uno \
    fonts-crosextra-carlito \
    fonts-crosextra-caladea
```

> **Note** — `fonts-crosextra-cousine` (metric-compatible Consolas) was **not
> available** in the apt mirror of the validated environment. The document's
> code blocks (styled with Consolas) therefore render with the fontconfig
> monospace fallback (**DejaVu Sans Mono**). This is a cosmetic difference
> limited to the few JSON/topology code listings; all other fonts resolve to
> metric-compatible substitutes. If exact Consolas rendering is ever required,
> provision the font manually (license permitting) into `~/.local/share/fonts/`
> and run `fc-cache -f`.

## 4. Verification

Run after installation (all must succeed):

```sh
# pandoc ≥ 3.1
pandoc --version | head -1

# LibreOffice ≥ 24.2 (soffice is provided by libreoffice-core)
soffice --version

# UNO bridge — MUST be tested with the SYSTEM python, see §5
/usr/bin/python3 -c "import uno; print('uno OK')"

# Font substitution (Calibri must resolve to Carlito)
fc-match "Calibri"     # → Carlito
fc-match "Cambria"     # → Caladea
fc-match "Consolas"    # → DejaVu Sans Mono (documented fallback)
```

## 5. Python environment caveat (UNO)

The `python3-uno` package installs the `uno` module for the **system** Python
(`/usr/bin/python3`, 3.12 on noble) — it is **not** importable from non-system
interpreters (e.g. a virtualenv or a custom Python such as `/opt/python`
Python 3.13).

Consequences:

- Pipeline scripts (pure stdlib) may be run with any Python ≥ 3.10.
- The PDF export step (`export_pdf.py`) invokes the UNO script **through the
  system Python** (the build script handles this internally; do not run the
  UNO script manually with a venv interpreter).

## 6. Font fidelity notes

- The DAT template declares **Calibri** (body), **Consolas** (code), Liberation
  Sans, Lucida Sans and OpenSymbol.
- Carlito/Caladea are **metric-compatible**: layout, line breaks and pagination
  match the original rendering.
- Consolas → DejaVu Sans Mono is **not** metric-compatible; code blocks may wrap
  slightly differently (see §3 note).
- If a workstation already has genuine Microsoft Core Fonts
  (`ttf-mscorefonts-installer`), Calibri/Consolas resolve to the originals —
  also acceptable.

## 7. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `E: Unable to locate package …` | Stale apt index → `sudo apt-get update` first |
| Fonts installed but `fc-match` unchanged | Font cache not refreshed → `fc-cache -f` |
| `ModuleNotFoundError: No module named 'uno'` | Run with `/usr/bin/python3` (system Python), not a venv/custom interpreter (§5) |
| `soffice` exits immediately / profile lock errors | Concurrent LibreOffice headless runs share `~/.config/libreoffice`. The build uses a dedicated `-env:UserInstallation` profile under the build `output/` dir; for manual runs add `-env:UserInstallation=file:///tmp/lo-profile` |
| PDF table of contents shows stale page numbers | The TOC is a protected field; the build refreshes it via the UNO step. If using a plain `soffice --convert-to pdf`, open the ODT in the LibreOffice GUI once and update the index (right-click → Update Index) |
| `pandoc` not found after install | PATH issue; the binary is `/usr/bin/pandoc` |

## 8. Security constraints (from the Security audit of this environment)

The environment audit (2026-12-04, tracked as SEC-101…SEC-106) approved this
toolchain **with conditions**. The pipeline's safety relies on the following
controls — they are documented here so they survive environment changes:

- **Trusted-input boundary**: the ODT template and the Markdown sources are
  *trusted internal certification artifacts*. The installed pandoc (3.1.3) and
  LibreOffice (24.2.7) carry known unpatched-for-noble CVEs that are only
  exploitable through **untrusted input** (crafted office documents, HTML
  iframes). **Never run this pipeline on externally-sourced documents.**
  (SEC-101, SEC-102, SEC-103.)
- **No Java**: do not install a JVM on this workstation — the dominant 2026
  LibreOffice RCE chains require a Java runtime. Keep it absent. (SEC-103.)
- **No `--extract-media`**: the build never invokes pandoc with
  `--extract-media` (pandoc 3.1.3 file-write CVEs). (SEC-101.)
- **Isolated LibreOffice profile**: `soffice --headless` always runs with a
  dedicated `-env:UserInstallation=file:///<build output dir>/lo-profile` so it
  never loads user macros or profile settings. (SEC-104.)
- **No shell**: every external command in the build scripts is invoked with an
  argument list (`shell=False`); no `os.system`, no `shell=True`. (SEC-104.)
- **Re-audit on code landing**: the build scripts and the `build-dat` skill
  must pass a code-level security re-audit (Bandit + ruff + manual review)
  **before the first certification deliverable is produced** from this host.
  (SEC-104 — **satisfied 2026-12-05**: code-level re-audit APPROVED; no
  shell, no `--extract-media`, isolated profiles on every soffice call, zip
  traversal validation, default-XML parsing only, loopback-only network, no
  secrets, UNO client pinned to `/usr/bin/python3`. Bandit was unavailable in
  this environment; the equivalent manual review was performed and `ruff
  check` passes.)
- **Loopback UNO socket (accepted residual risk)**: the PDF export starts a
  transient, loopback-only, unauthenticated UNO socket on an ephemeral port
  and tears the whole process group down in `finally` (SEC-110). Hardening
  (Unix-domain socket or UNO token) is tracked in the backlog, optional.

Tracked items & deadlines:

| ID | Severity | Item | Deadline |
|---|---|---|---|
| SEC-101 | Medium | pandoc 3.1.3 file-write CVEs (fixed upstream 3.1.4, no noble backport) — trusted-input boundary + no `--extract-media` + track noble backport | before first deliverable |
| SEC-102 | Low | pandoc CVE-2025-51591 (HTML iframe SSRF) — not applicable to ODT input; `--sandbox` if HTML ever ingested | track |
| SEC-103 | Medium | LibreOffice 24.2.7 — Nov-2026 TDF CVE batch not backported to noble; neutralized by trusted input + no JVM | before any non-internal document processing |
| SEC-104 | Medium (resolved) | Trust boundary codified + code-level audit of build scripts & skill | **resolved 2026-12-05** (code re-audit APPROVED) |
| SEC-105 | Low | WeasyPrint 70.0 in `/opt/python` (pre-existing, used by the GUI report renderer, **not** by this pipeline) — pin & review | track |
| SEC-106 | Low (resolved) | UNO interpreter — verified: `/usr/bin/python3` is 3.12.3 and imports `uno` correctly; the 3.13.15 interpreter in `/opt/python` is a different environment | resolved 2026-12-04 |
| SEC-110 | Low | Transient loopback-only unauthenticated UNO socket in `export_pdf.py` (TOCTOU port reservation + no auth); local-only, self-terminating, trusted single-user host — accepted residual risk; optional hardening (Unix socket / UNO token) in backlog | accepted 2026-12-05 |
| SEC-111 | Info | ElementTree internal-entity (billion-laughs) DoS inherent to stdlib parsing; external entities never resolved (verified); fully mitigated by the trusted-input boundary | no action |

## 9. Running the build (once the environment is ready)

```sh
# from the repository root
python3 docs/certification/build/build.py french odt   # Markdown -> ODT
python3 docs/certification/build/build.py french pdf   # ODT -> PDF (TOC refreshed)
python3 docs/certification/build/build.py french all   # both, in order
```

See `docs/certification/README.md` for the full usage, the supported Markdown
subset and the overall structure.
