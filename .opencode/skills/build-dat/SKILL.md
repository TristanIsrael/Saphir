---
name: Build DAT
description: Generate or regenerate the Saphir DAT (Dossier d'Architecture Technique) ODT/PDF from the Markdown sources in docs/certification/ via the pandoc + LibreOffice pipeline. Use when the user asks to build, generate, refresh, export or re-extract the DAT document (French or any supported language).
---

# Build DAT

Regenerate the DAT document from its Markdown sources. Run all commands from
the repository root.

## Workflow

1. **Determine the language.** Default: `french`. Ask if the user did not
   specify and more than one language directory exists under
   `docs/certification/`. `build.py` fails with a clear message for a
   language without a `source/` directory — do not create the directory
   yourself.

2. **Check the environment** (once per session). If any check fails, stop and
   point the user to `docs/certification/build/ENVIRONMENT.md` (installation
   commands); do not install packages without asking first.

   ```sh
   pandoc --version | head -1        # >= 3.1
   soffice --version                 # >= 24.2
   /usr/bin/python3 -c "import uno"  # UNO must work on the system python
   ```

3. **Run the build** (never with `--extract-media`):

   ```sh
   python3 docs/certification/build/build.py <lang> all
   ```

   - `odt`: Markdown -> `docs/certification/<lang>/output/DAT_Saphir.odt`
   - `pdf`: ODT -> `DAT_Saphir.pdf` (requires the ODT to exist)
   - `all`: both, in order
   - `extract`: re-extract Markdown from the canonical ODT (use only when the
     canonical ODT gained content that must flow back into the sources; the
     report must be reviewed before the new sources are kept)

4. **Verify from the actual output — never claim success without it.** Read
   the printed reports and confirm:
   - the ODT self-verification reports all checks passed (numbered headings
     match the table of contents, tables, images, TOC field, page breaks);
   - the PDF report states which export path was used (UNO = TOC refreshed;
     fallback = **TOC NOT refreshed**) and the PDF page count;
   - the output files exist with a non-zero size.

   If the report flags anything, surface it verbatim to the user before doing
   anything else.

5. **On failure:** read the error, then consult `references/pipeline.md`
   (stage responsibilities + troubleshooting). Fix environment issues per
   `ENVIRONMENT.md`; for pipeline bugs, report them. Do not hand-edit
   generated artifacts in `templates/` or `<lang>/output/` (gitignored,
   regenerated on each build).

## Constraints

- The ODT template and the Markdown sources are **trusted internal
  artifacts**: never point the pipeline at externally sourced documents
  (`build/ENVIRONMENT.md` §8 — security constraints).
- The canonical template `docs/certification/DAT_Saphir_original.odt` is
  **read-only** — never modify it.
- The `pdf` stage runs its UNO client under `/usr/bin/python3` (system
  Python); `build.py` handles this — do not run the UNO client with a venv
  or custom interpreter.
- After pandoc or LibreOffice upgrades, re-run the fidelity gate before the
  build: `python3 docs/certification/build/gate_fidelity.py`.
