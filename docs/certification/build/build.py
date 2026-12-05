"""Build the DAT (Dossier d'Architecture Technique) documents.

This is the top-level driver of the DAT build pipeline. It chains the
per-stage scripts that live next to it:

Usage (from any working directory)::

    python3 docs/certification/build/build.py <lang> {extract|odt|pdf|all}

Stages:

``extract``
    Re-extract ``<lang>/source/`` (Markdown + images) from the canonical
    ODT by running ``odt_extract.py <lang>``.
``odt``
    Convert the ``<lang>/source/`` Markdown sources into the final
    ``<lang>/output/DAT_Saphir.odt``: ``pandoc -f markdown-smart -t odt``
    (run with the source directory as working directory so that image
    paths resolve, against the derived reference template) followed by
    ``odt_fixup.py`` (TOC field, page breaks, tables, figure frames,
    zip cleanup, self-verification). The derived reference template
    (``templates/DAT_template_pandoc.odt``, gitignored) is regenerated
    by ``prepare_template.py`` when it is missing or older than the
    canonical ODT.
``pdf``
    Export ``<lang>/output/DAT_Saphir.odt`` to
    ``<lang>/output/DAT_Saphir.pdf`` via ``export_pdf.py`` (UNO TOC
    refresh + export; plain headless conversion as fallback).
``all``
    ``extract`` + ``odt`` + ``pdf``.

The temporary workspace lives in ``<lang>/output/.work/`` and is
removed when the ``odt`` stage succeeds; it is left in place (for
diagnosis) when the stage fails.

SEC-104 trust boundary: the canonical ODT and the language sources are
trusted internal pipeline artifacts. All subprocesses use argument
lists (never a shell); the only third-party processes launched are
``pandoc`` and (via ``export_pdf.py``) LibreOffice with isolated user
profiles. Python standard library only.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BUILD = Path(__file__).resolve().parent
CERT = ROOT / "docs" / "certification"
CANONICAL = CERT / "DAT_Saphir_original.odt"
TEMPLATE = CERT / "templates" / "DAT_template_pandoc.odt"
ODT_NAME = "DAT_Saphir.odt"
PDF_NAME = "DAT_Saphir.pdf"


class StageError(Exception):
    """A build stage failed (reported, then non-zero exit)."""


def stage_banner(name: str, lang: str) -> None:
    print("=" * 64)
    print(f"build.py: stage '{name}' (language: {lang})")
    print("=" * 64)


def run_stage(cmd: list[str], cwd: Path | None = None) -> int:
    """Run a stage subprocess (argument list, no shell); return its code."""
    print("+ " + " ".join(str(c) for c in cmd))
    res = subprocess.run([str(c) for c in cmd], check=False, cwd=cwd)
    return res.returncode


def stage_extract(lang: str) -> None:
    stage_banner("extract", lang)
    if not CANONICAL.is_file():
        raise StageError(f"canonical ODT not found: {CANONICAL}")
    code = run_stage([sys.executable, BUILD / "odt_extract.py", lang])
    if code != 0:
        raise StageError(f"odt_extract.py exited with code {code}")
    print(f"extract: OK ({CERT / lang / 'source'})")


def ensure_template() -> None:
    """Regenerate the derived pandoc template when missing or stale."""
    if not CANONICAL.is_file():
        raise StageError(f"canonical ODT not found: {CANONICAL}")
    stale = not TEMPLATE.is_file() or (
        TEMPLATE.stat().st_mtime < CANONICAL.stat().st_mtime
    )
    if not stale:
        print("template: up to date")
        return
    if not TEMPLATE.is_file():
        print("template: missing, deriving")
    else:
        print("template: older than the canonical ODT, re-deriving")
    code = run_stage([sys.executable, BUILD / "prepare_template.py"])
    if code != 0:
        raise StageError(f"prepare_template.py exited with code {code}")
    if not TEMPLATE.is_file():
        raise StageError(f"prepare_template.py did not produce {TEMPLATE}")
    print(f"template: OK ({TEMPLATE})")


def stage_odt(lang: str) -> Path:
    stage_banner("odt", lang)
    src = CERT / lang / "source"
    if not src.is_dir():
        raise StageError(f"sources not found: {src} (run 'build.py {lang} extract')")
    mds = sorted(src.glob("*.md"))
    if not mds:
        raise StageError(f"no Markdown sources in {src}")
    pandoc = shutil.which("pandoc")
    if pandoc is None:
        raise StageError("pandoc not found in PATH")
    ensure_template()

    out_dir = CERT / lang / "output"
    work = out_dir / ".work"
    work.mkdir(parents=True, exist_ok=True)
    draft = work / "draft.odt"
    out_odt = out_dir / ODT_NAME

    # pandoc resolves image paths against the working directory, so run
    # it with cwd = the source directory. markdown-smart keeps straight
    # apostrophes straight (pandoc's default 'smart' reader would turn
    # them into U+2019, which breaks matching against the canonical).
    code = run_stage(
        [
            pandoc,
            "-f",
            "markdown-smart",
            "-t",
            "odt",
            "--reference-doc",
            TEMPLATE,
            *mds,
            "-o",
            draft,
        ],
        cwd=src,
    )
    if code != 0:
        raise StageError(f"pandoc exited with code {code} (workspace kept: {work})")
    code = run_stage(
        [
            sys.executable,
            BUILD / "odt_fixup.py",
            draft,
            CANONICAL,
            out_odt,
        ]
    )
    if code != 0:
        raise StageError(
            f"odt_fixup.py exited with code {code} (workspace kept: {work})"
        )
    shutil.rmtree(work, ignore_errors=True)
    print(f"odt: OK ({out_odt})")
    return out_odt


def stage_pdf(lang: str, out_odt: Path | None = None) -> None:
    stage_banner("pdf", lang)
    if out_odt is None:
        out_odt = CERT / lang / "output" / ODT_NAME
    if not out_odt.is_file():
        raise StageError(f"ODT not found: {out_odt} (run 'build.py {lang} odt')")
    out_pdf = CERT / lang / "output" / PDF_NAME
    code = run_stage(
        [
            sys.executable,
            BUILD / "export_pdf.py",
            out_odt,
            out_pdf,
        ]
    )
    if code != 0:
        raise StageError(f"export_pdf.py exited with code {code}")
    if not out_pdf.is_file():
        raise StageError(f"export_pdf.py did not produce {out_pdf}")
    print(f"pdf: OK ({out_pdf})")


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: build.py <lang> {extract|odt|pdf|all}", file=sys.stderr)
        return 2
    lang, stage = sys.argv[1], sys.argv[2]
    if stage not in ("extract", "odt", "pdf", "all"):
        print(
            "error: stage must be one of: extract, odt, pdf, all",
            file=sys.stderr,
        )
        return 2
    try:
        if stage in ("extract", "all"):
            stage_extract(lang)
        if stage in ("odt", "all"):
            out_odt = stage_odt(lang)
        elif stage == "pdf" and (CERT / lang / "output" / ODT_NAME).is_file():
            out_odt = CERT / lang / "output" / ODT_NAME
        else:
            out_odt = None
        if stage in ("pdf", "all"):
            stage_pdf(lang, out_odt)
    except StageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print()
    print(f"build.py: '{stage}' completed for language '{lang}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
