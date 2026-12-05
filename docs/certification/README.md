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
│   ├── ENVIRONMENT.md            # toolchain setup, security constraints
│   ├── GATE_REPORT.md            # pandoc fidelity gate (verified style mapping)
│   ├── build.py                  # CLI: <lang> {extract|odt|pdf|all}
│   ├── odt_extract.py            # ODT -> Markdown extraction (stdlib only)
│   ├── prepare_template.py       # canonical ODT -> pandoc-compatible template
│   ├── gate_fidelity.py          # regenerates GATE_REPORT.md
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
gitignored) from it; `build/GATE_REPORT.md` records the verified
element-to-style mapping produced by the fidelity gate.

## Environment & security

See `build/ENVIRONMENT.md`: required toolchain (pandoc, LibreOffice,
python3-uno, Carlito/Caladea fonts), installation, verification, the
system-Python UNO caveat, and the **security constraints** of this
environment (trusted internal documents only, no JVM, no pandoc
`--extract-media`, isolated LibreOffice profiles).

## Tooling notes

- `python3 docs/certification/build/gate_fidelity.py` re-runs the pandoc
  fidelity gate and rewrites `build/GATE_REPORT.md`. Run it (then
  `prepare_template.py` and a full `build.py <lang> all`) after any pandoc or
  LibreOffice upgrade.
- All build scripts are standard-library only; the PDF export additionally
  uses the `uno` module, which `export_pdf.py` runs under the system Python
  (`/usr/bin/python3`, the only interpreter with the module).
