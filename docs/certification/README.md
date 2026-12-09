# Saphir certification documents (DAT)

The Dossier d'Architecture Technique (DAT) is maintained as **Markdown
sources** and regenerated **on demand** into ODT (using the canonical style
template) and PDF. This is documentation tooling only: it has no impact on
the Saphir product packaging (no APKBUILD changes, no product dependencies).

## Layout

```
docs/certification/
├── README.md                     # this file
├── DAT_Saphir_original.odt       # canonical style template (SHARED, all languages)
├── build/                        # shared, language-agnostic tooling
│   ├── environment.md            # toolchain setup, security constraints
│   ├── gate_report.md            # pandoc fidelity gate (verified style mapping)
│   ├── build.py                  # CLI: <lang> {extract|odt|pdf|all}
│   ├── odt_extract.py            # ODT -> Markdown extraction (stdlib only)
│   ├── prepare_template.py       # canonical ODT -> pandoc-compatible template
│   ├── gate_fidelity.py          # regenerates gate_report.md
│   ├── odt_fixup.py              # structural join: TOC field, tables, page breaks, frames
│   └── export_pdf.py             # ODT -> PDF (UNO TOC refresh + export)
├── templates/                    # (generated, gitignored) derived template + gate artifacts
└── french/
    ├── source/                   # 00-front.md + 01-*.md ... 17-*.md + images/
    └── output/                   # (generated, gitignored) DAT_Saphir.odt, DAT_Saphir.pdf
```

An `english/` directory follows the same layout when the English DAT exists;
the build tooling is parameterized by language and the canonical ODT template
is common to all languages.

## System dependencies (prerequisites)

The pipeline scripts are Python **standard-library only** — there is no
`requirements.txt` for them. The external tools are **system packages**
(apt on Ubuntu, Homebrew on macOS), installed once per workstation:

| Package | Minimum | Purpose |
|---|---|---|
| `pandoc` | 3.1 | Markdown -> ODT conversion |
| `libreoffice-writer` | 24.2 | ODT -> PDF export, fidelity gate |
| `python3-uno` | (matches LibreOffice) | UNO bridge: TOC refresh + PDF export (system Python only) |
| `fonts-crosextra-carlito` | — | metric-compatible Calibri (document body font) |
| `fonts-crosextra-caladea` | — | metric-compatible Cambria |

```sh
sudo apt-get update
sudo apt-get install -y pandoc libreoffice-writer python3-uno \
    fonts-crosextra-carlito fonts-crosextra-caladea
```

Quick verification (all must succeed):

```sh
pandoc --version | head -1            # >= 3.1
soffice --version                     # >= 24.2
/usr/bin/python3 -c "import uno"      # UNO on the system Python
fc-match Calibri                      # -> Carlito
```

> **Note**: `fonts-crosextra-cousine` (metric-compatible Consolas) was not
> available in the validated apt mirror; code blocks fall back to DejaVu Sans
> Mono (cosmetic, limited to the JSON/topology listings). Full details,
> font-fidelity notes and troubleshooting: `build/environment.md`.

### macOS (Homebrew)

```sh
brew install pandoc
brew install --cask libreoffice
```

Differences vs Ubuntu (details: `build/environment.md` §7):

- **No `python3-uno` package**: the `uno` module ships inside LibreOffice.app;
  `export_pdf.py` auto-detects its bundled Python (override with
  `DAT_UNO_PYTHON=/path/to/python3` if needed).
- **Fonts**: install Carlito/Caladea/Cousine TTFs into `~/Library/Fonts/`
  (no Homebrew formula); the Calibri→Carlito (etc.) substitution is seeded
  automatically into the isolated LibreOffice profile from
  `build/profile-seed/registrymodifications.xcu` — no manual configuration.
- **Status**: implemented and unit-tested; validate the `pdf` stage once on a
  real Mac before producing a certification deliverable from one.

## Workflow

1. **Edit** the Markdown sources in `<lang>/source/` (one file per chapter,
   plus `00-front.md` for the cover page, version history and foreword).
   Heading numbers are **explicit in the text** (`# 1. …`, `## 2.1 …`,
   `### 3.2.1 …`) and are the source of truth: keep them consistent with the
   body's literal cross-references ("voir §8.3").
2. **Regenerate** (from the repository root):

   ```sh
   python3 docs/certification/build/build.py french odt   # Markdown -> ODT
   python3 docs/certification/build/build.py french pdf   # ODT -> PDF (TOC refreshed)
   python3 docs/certification/build/build.py french all   # both, in order
   ```

   Outputs: `docs/certification/french/output/DAT_Saphir.{odt,pdf}`.
3. **Compare** the generated PDF against the baseline of the canonical ODT
   (`<lang>/output/baseline/`) when layout fidelity matters.

`build.py <lang> extract` re-runs the ODT -> Markdown extraction. Use it when
the canonical ODT gains content that should flow back into the Markdown
sources; review the extraction report (heading numbering is validated against
the document table of contents) before keeping the changes.

## Supported Markdown subset

The sources use a restricted, pipeline-supported subset: headings with
explicit numbers, plain paragraphs, `**bold**` / `*italic*` /
`` `inline code` ``, `- ` bullet lists (2-space nesting), pipe tables, fenced
code blocks (```json / ```text), one `![Figure N — …](images/<file>.png)`
image line per figure, `<!-- page-break -->` markers, and
`::: {custom-style="CoverN"}` divs (cover page only). Do not introduce other
Markdown constructs (links, footnotes, raw HTML, ...) — the pipeline does not
support them.

## Style template (single, shared)

`DAT_Saphir_original.odt` is the **only** style source of truth, common to all
languages. It is read-only: the pipeline never modifies it. The ODT build
derives a pandoc-compatible template (`templates/DAT_template_pandoc.odt`,
gitignored) from it; `build/gate_report.md` records the verified
element-to-style mapping produced by the fidelity gate.

## Environment & security

See `build/environment.md`: required toolchain (pandoc, LibreOffice,
python3-uno, Carlito/Caladea fonts), installation, verification, the
system-Python UNO caveat, and the **security constraints** of this
environment (trusted internal documents only, no JVM, no pandoc
`--extract-media`, isolated LibreOffice profiles).

## Tooling notes

- `python3 docs/certification/build/gate_fidelity.py` re-runs the pandoc
  fidelity gate and rewrites `build/gate_report.md`. Run it (then
  `prepare_template.py` and a full `build.py <lang> all`) after any pandoc or
  LibreOffice upgrade.
- All build scripts are standard-library only; the PDF export additionally
  uses the `uno` module, which `export_pdf.py` runs under the system Python
  (`/usr/bin/python3`, the only interpreter with the module).
- The unit tests require **pytest** (already declared in
  `python/gui/requirements-dev.txt`): run them with the GUI dev venv —
  `python/gui/.venv/bin/python -m pytest docs/certification/build/tests/`.
