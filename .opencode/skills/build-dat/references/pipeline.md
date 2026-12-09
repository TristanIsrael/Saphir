# DAT build pipeline — reference

## Stage responsibilities

All under `docs/certification/build/`; every script is standard-library only
(the PDF export additionally uses the `uno` module under the system Python).

| Stage | Script | Input -> Output |
|---|---|---|
| extract | `odt_extract.py <lang>` | canonical ODT -> `<lang>/source/*.md` + `source/images/` |
| template | `prepare_template.py` | canonical ODT -> `templates/DAT_template_pandoc.odt` (re-run automatically by `build.py` when missing or stale) |
| odt | `build.py <lang> odt` | `<lang>/source/` + derived template -> `<lang>/output/DAT_Saphir.odt` |
| fixup | `odt_fixup.py` | pandoc ODT -> final ODT: TOC field, table borders, page breaks, image frame sizes, `sequence-decls`, zip bloat removal |
| pdf | `export_pdf.py` | ODT -> `DAT_Saphir.pdf` (UNO TOC refresh + export; fallback plain headless convert) |

## Key mechanics

- **Chapter numbers are literal text** in the Markdown headings, validated at
  extraction against the ODT table of contents (72/72 for French). The
  derived template's heading styles carry **no** list numbering (it would
  double the numbers); the TOC field is rebuilt by LibreOffice at PDF time and
  picks the literal numbers up from the headings.
- pandoc copies the reference's `styles.xml` **verbatim** and maps elements
  to fixed style names (`Heading_20_N`, `Text_20_body`, `P1..P6`,
  `Table_20_Contents`/`Table_20_Heading`, `FigureWithCaption`/
  `FigureCaption`, ...). The full verified mapping and the task-6 scope are
  in `build/gate_report.md`.
- **Cover page**: `::: {custom-style="CoverN"}` divs in `00-front.md`
  (N = original template style number). pandoc hard-emits its own `P1..P6`
  auto-styles into every output, so the cover styles were renamed
  `Cover1..Cover15` in the derived template to avoid collisions.
- pandoc resolves image paths against the **working directory**: `build.py`
  runs pandoc with cwd = `<lang>/source/` so `images/…` resolves.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `pandoc: image not found` | image file missing in `source/images/`; check the `![](...)` path |
| PDF TOC empty or stale page numbers | UNO refresh failed and the fallback convert was used; check `/usr/bin/python3 -c "import uno"`, then re-run `pdf` |
| `soffice` lock / profile errors | another headless instance is running on the same isolated profile; wait or kill it |
| Calibri renders as a non-metric font | `fc-match Calibri` must return Carlito; run `fc-cache -f` |
| extraction report fails after a canonical ODT edit | the ODT changed; re-run `extract`, review the report, keep the new sources deliberately |

## After a toolchain upgrade

Re-run, in order: `gate_fidelity.py` (rewrites `gate_report.md`), then
`build.py <lang> all`, and compare the output against the baseline.
