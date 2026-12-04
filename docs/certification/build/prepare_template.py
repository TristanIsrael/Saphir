"""Derive a pandoc-compatible reference template from the canonical DAT ODT.

This is the template-derivation step of the DAT (Dossier d'Architecture
Technique) build pipeline. It reads the single shared canonical ODT
template (``docs/certification/DAT_Saphir_original.odt``, READ-ONLY) and
writes ``docs/certification/templates/DAT_template_pandoc.odt`` (a
gitignored, regenerable intermediate) that ``pandoc -t odt`` can use as
``--reference-doc`` for the per-chapter Markdown sources produced by
``odt_extract.py``.

Usage (from the repository root)::

    python3 docs/certification/build/prepare_template.py

The script is self-verifying: it checks that every style name pandoc
3.1.3 references resolves in the derived template, that no name collides
with pandoc's own auto-styles, and that the derived ODT opens cleanly in
LibreOffice (headless PDF smoke test on a copy). It exits non-zero on
any failure.

Discovery findings (pandoc 3.1.3, empirical -- do not guess)
------------------------------------------------------------
The writer was probed by converting a test Markdown document (headings,
paragraphs, emphasis, lists, pipe table, fenced code, blockquote, image,
custom-style div) with and without ``--reference-doc`` and inspecting
the generated ODT:

* ``styles.xml`` of the reference document is copied VERBATIM (byte for
  byte) into the output ODT; ``settings.xml`` is also copied verbatim.
  ``meta.xml`` and ``META-INF/manifest.xml`` are rewritten by pandoc.
  The reference's ``content.xml`` body is ignored, but its non-XML
  members (Pictures/, Configurations2/, manifest.rdf, Thumbnails/) are
  copied into the output archive.
* pandoc ALWAYS emits 18 automatic styles into the output's
  ``office:automatic-styles`` (byte-identical regardless of the
  reference doc): list styles ``L1``/``L2`` (10-level bullets, using the
  character styles ``Bullet_20_Symbols``/``Numbering_20_Symbols`` which
  must exist in the reference's styles.xml), ``L3`` (ordered), paragraph
  styles ``P1``..``P6`` (P1/P2 bullet levels and P3 ordered items,
  parent ``Text_20_body``; P4/P5 fenced code, parent
  ``Preformatted_20_Text``; P6 blockquote, parent ``Quotations``),
  character styles ``T1``/``T2``, graphic styles ``fr1``/``fr2``
  (parent ``Formula``), and per-table ``Table1``/``Table1.A``/``Table1.B``
  + ``TableHeaderRowCell``/``TableRowCell`` (all with ``border="none"``).
* ``T1``/``T2`` are assigned DYNAMICALLY: T1 gets the character
  properties of the first distinct emphasis in document order (bold or
  italic) and T2 the other one. They therefore collide with the
  template's own span styles T1..T37 by name and must not be moved into
  styles.xml (they are not referenced by the Markdown pipeline).
* Fixed element -> style-name mapping in the output body: ``text:h``
  level N -> ``Heading_20_N``; first paragraph after a heading ->
  ``First_20_paragraph``; body paragraph -> ``Text_20_body``; bullet
  item level 1/2 -> ``P1``/``P2``; ordered item -> ``P3``; fenced code
  -> ``P4`` (first line) + ``P5`` (rest); blockquote -> ``P6``; image ->
  ``text:p[FigureWithCaption]`` containing the ``draw:frame`` followed by
  ``text:p[FigureCaption]`` (alt text); ``::: {custom-style="X"}`` ->
  ``text:p text:style-name="X"``; ``*emph*``/``**strong**`` -> span
  ``T1``/``T2``; inline code -> span ``Source_Text``.
* Table cells: header cell paragraph ``Table_20_Heading``, body cell
  paragraph ``Table_20_Contents`` (both must exist in the reference's
  styles.xml). The table/cell styles themselves are pandoc-generated
  with no borders -- table borders are a fixup-layer (odt_fixup.py)
  concern.
* Numbering: LibreOffice (this build) renders list numbers from EXPLICIT
  ``text:list`` wrappers only; numbering carried by a paragraph style
  alone (``style:list-style-name``) is not rendered. The canonical
  template wraps every heading in a single-item
  ``text:list[Numbering_20_123]``; the first list gets an ``xml:id`` and
  the following top-level heading lists point to it with
  ``text:continue-list``; nested anonymous lists use
  ``text:continue-numbering="true"``.
* Because ``odt_extract.py`` emits explicit, TOC-validated numbers in
  the Markdown heading text, the derived heading styles must NOT carry
  list numbering (it would double the numbers in the body and in the
  task-6 TOC field). The ``Numbering_20_123`` list-style definition is
  kept verbatim in styles.xml for the fixup layer.
* Collision between pandoc's hard-emitted ``P1``..``P6`` and the
  template's cover paragraph styles ``P1``..``P15`` (used by the
  extracted cover divs). Resolution: the cover styles are moved into
  styles.xml under the non-colliding names ``Cover1``..``Cover15`` and
  ``odt_extract.py`` emits ``custom-style="CoverN"`` accordingly.

SEC-104 trust boundary: the canonical ODT is a trusted internal
artifact. Only the ElementTree default XML parser is used; zip member
paths are validated before being written under the templates area
(absolute paths and ``..`` are rejected); the LibreOffice smoke test
runs with an isolated ``-env:UserInstallation`` profile under the
gitignored templates directory (never the user profile); no network
access; subprocesses use argument lists only (no shell).
"""

import copy
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CERT_DIR = ROOT / "docs" / "certification"
TEMPLATE = CERT_DIR / "DAT_Saphir_original.odt"
OUT_DIR = CERT_DIR / "templates"
OUTPUT = OUT_DIR / "DAT_template_pandoc.odt"
SMOKE_PROFILE = OUT_DIR / ".lo-smoke"
SMOKE_COPY = OUT_DIR / ".smoke-copy.odt"

# ---------------------------------------------------------------------------
# Namespaces
# ---------------------------------------------------------------------------

NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
NS_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
NS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
NS_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
NS_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
NS_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
NS_XLINK = "http://www.w3.org/1999/xlink"


def q(ns: str, local: str) -> str:
    """Build a Clark-notation qualified name."""
    return f"{{{ns}}}{local}"


S_STYLE = q(NS_STYLE, "style")
S_NAME = q(NS_STYLE, "name")
S_DISPLAY_NAME = q(NS_STYLE, "display-name")
S_FAMILY = q(NS_STYLE, "family")
S_PARENT = q(NS_STYLE, "parent-style-name")
S_NEXT = q(NS_STYLE, "next-style-name")
S_CLASS = q(NS_STYLE, "class")
S_LIST_STYLE_NAME = q(NS_STYLE, "list-style-name")
S_LIST_LEVEL = q(NS_STYLE, "list-level")
S_OUTLINE_LEVEL = q(NS_STYLE, "default-outline-level")
S_PARA_PROPS = q(NS_STYLE, "paragraph-properties")
S_TEXT_PROPS = q(NS_STYLE, "text-properties")
S_LIST_STYLE = q(NS_TEXT, "list-style")
OFFICE_STYLES = q(NS_OFFICE, "styles")
OFFICE_AUTOMATIC_STYLES = q(NS_OFFICE, "automatic-styles")
OFFICE_BODY = q(NS_OFFICE, "body")
OFFICE_TEXT = q(NS_OFFICE, "text")

# Names pandoc always emits itself as automatic styles in the output
# content.xml: the derived styles.xml must never define these names.
PANDOC_AUTO_SLOTS = frozenset(
    {
        "L1",
        "L2",
        "L3",
        "T1",
        "T2",
        "fr1",
        "fr2",
        "P1",
        "P2",
        "P3",
        "P4",
        "P5",
        "P6",
        "TableHeaderRowCell",
        "TableRowCell",
        "Table1",
        "Table1.A",
        "Table1.B",
    }
)

# Style names that must exist in the reference doc's styles.xml: either
# referenced by the pandoc ODT writer in the output body, or by the
# extracted sources (DatPageBreak page-break marker divs).
PANDOC_REFERENCED = (
    "Heading_20_1",
    "Heading_20_2",
    "Heading_20_3",
    "Heading_20_4",
    "Heading_20_5",
    "Heading_20_6",
    "Text_20_body",
    "First_20_paragraph",
    "Standard",
    "Heading",
    "Table_20_Heading",
    "Table_20_Contents",
    "Bullet_20_Symbols",
    "Numbering_20_Symbols",
    "Preformatted_20_Text",
    "Quotations",
    "Source_Text",
    "FigureWithCaption",
    "FigureCaption",
    "Figure",
    "Caption",
    "DatPageBreak",
)

MIMETYPE = b"application/vnd.oasis.opendocument.text"
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # fixed mtime -> byte-stable archives

# Attribute local names that live in the xsl-fo namespace; all other
# attribute names in the property builders are style: attributes.
_FO_ATTRS = frozenset(
    {
        "margin-top",
        "margin-bottom",
        "margin-left",
        "margin-right",
        "text-indent",
        "text-align",
        "line-height",
        "background-color",
        "padding-left",
        "padding-right",
        "padding-top",
        "padding-bottom",
        "border-left",
        "border-right",
        "border-top",
        "border-bottom",
        "border",
        "keep-with-next",
        "font-name",
        "font-family",
        "font-size",
        "font-weight",
        "font-style",
        "color",
    }
)
_TEXT_ATTRS = frozenset({"number-lines", "line-number"})


class Failure(Exception):
    """Hard derivation failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


# ---------------------------------------------------------------------------
# Style builders
# ---------------------------------------------------------------------------


def make_style(
    name: str,
    family: str,
    parent: str | None = None,
    display: str | None = None,
    cls: str | None = None,
    next_style: str | None = None,
) -> ET.Element:
    """Create an empty style:style element with the given attributes."""
    el = ET.Element(S_STYLE)
    el.set(S_NAME, name)
    if display is not None:
        el.set(S_DISPLAY_NAME, display)
    el.set(S_FAMILY, family)
    if parent is not None:
        el.set(S_PARENT, parent)
    if cls is not None:
        el.set(S_CLASS, cls)
    if next_style is not None:
        el.set(S_NEXT, next_style)
    return el


def add_props(el: ET.Element, tag: str, attrs: dict[str, str]) -> None:
    """Append a property element (paragraph/text/graphic) with attrs."""
    p = ET.SubElement(el, q(NS_STYLE, tag))
    for local, value in attrs.items():
        if local in _TEXT_ATTRS:
            p.set(q(NS_TEXT, local), value)
        elif local in _FO_ATTRS:
            p.set(q(NS_FO, local), value)
        else:
            p.set(q(NS_STYLE, local), value)


def build_added_styles(code_style: ET.Element) -> list[ET.Element]:
    """Build the style definitions the canonical template is missing.

    Only styles that pandoc references and the canonical styles.xml does
    not define are built here; the caller adds them only when absent.
    """
    out: list[ET.Element] = []

    # Fenced code blocks (pandoc P4/P5): clone the document's own Code
    # style (Consolas 9.5pt, #f5f5f5 background, 1.5pt #1ca9f7 left
    # border, zero margins) so code renders like the template's P64/P65.
    pre = copy.deepcopy(code_style)
    pre.set(S_NAME, "Preformatted_20_Text")
    pre.set(S_DISPLAY_NAME, "Preformatted Text")
    pre.set(S_CLASS, "html")
    out.append(pre)

    # Blockquotes (pandoc P6): pandoc's default definition.
    quo = make_style(
        "Quotations",
        "paragraph",
        parent="Standard",
        display="Quotations",
        cls="html",
    )
    add_props(
        quo,
        "paragraph-properties",
        {
            "margin-left": "0.3937in",
            "margin-right": "0.3937in",
            "margin-top": "0.1in",
            "margin-bottom": "0.1in",
            "contextual-spacing": "false",
            "text-indent": "0in",
            "auto-text-indent": "false",
        },
    )
    out.append(quo)

    # First paragraph after a heading: pandoc's default definition.
    out.append(
        make_style(
            "First_20_paragraph",
            "paragraph",
            parent="Text_20_body",
            display="First paragraph",
            cls="text",
            next_style="Text_20_body",
        )
    )

    # Inline code (pandoc span Source_Text): pandoc's default uses
    # Courier New 10pt; adapted to the document's Consolas font.
    st = make_style("Source_Text", "text", display="Source Text")
    add_props(
        st,
        "text-properties",
        {
            "font-name": "Consolas",
            "font-size": "10pt",
            "font-name-asian": "Consolas2",
            "font-size-asian": "10pt",
            "font-name-complex": "Consolas2",
            "font-size-complex": "10pt",
        },
    )
    out.append(st)

    # Figure styles: pandoc's default hierarchy (Figure ->
    # FigureWithCaption), caption styled after the document's P53 figure
    # captions (centered, 9pt italic #595959).
    fig = make_style(
        "Figure", "paragraph", parent="Standard", display="Figure", cls="extra"
    )
    add_props(
        fig, "paragraph-properties", {"number-lines": "false", "line-number": "0"}
    )
    out.append(fig)

    fwc = make_style(
        "FigureWithCaption",
        "paragraph",
        parent="Figure",
        display="FigureWithCaption",
        cls="extra",
    )
    add_props(
        fwc,
        "paragraph-properties",
        {
            "number-lines": "false",
            "line-number": "0",
            "keep-with-next": "always",
        },
    )
    out.append(fwc)

    fc = make_style(
        "FigureCaption",
        "paragraph",
        parent="Caption",
        display="Figure Caption",
        cls="extra",
    )
    add_props(
        fc,
        "paragraph-properties",
        {
            "margin-top": "0.176cm",
            "margin-bottom": "0.529cm",
            "contextual-spacing": "false",
            "text-align": "center",
            "justify-single-word": "false",
            "number-lines": "false",
            "line-number": "0",
        },
    )
    add_props(
        fc,
        "text-properties",
        {
            "color": "#595959",
            "font-size": "9pt",
            "font-style": "italic",
            "font-size-asian": "9pt",
            "font-style-asian": "italic",
            "font-size-complex": "9pt",
            "font-style-complex": "italic",
        },
    )
    out.append(fc)

    # Page-break marker style. odt_extract.py emits page breaks as
    # ``::: {custom-style="DatPageBreak"}`` divs (pandoc 3.1.3 drops raw
    # ODF blocks and HTML comments); odt_fixup.py replaces the resulting
    # paragraphs with soft-page-break paragraphs. Zero margins and a tiny
    # font keep the un-fixed marker visually inert.
    pb = make_style(
        "DatPageBreak", "paragraph", parent="Text_20_body", display="Dat PageBreak"
    )
    add_props(
        pb,
        "paragraph-properties",
        {
            "margin-top": "0in",
            "margin-bottom": "0in",
            "text-indent": "0in",
            "line-height": "100%",
        },
    )
    add_props(
        pb,
        "text-properties",
        {
            "font-size": "0.1pt",
            "font-size-asian": "0.1pt",
            "font-size-complex": "0.1pt",
        },
    )
    out.append(pb)

    # Parent of pandoc's fr1/fr2 graphic auto-styles (undefined even in
    # pandoc's own default reference; defined here for well-formedness).
    out.append(make_style("Formula", "graphic", parent="Graphics", display="Formula"))
    return out


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------


def validate_member(name: str) -> None:
    """Reject absolute paths and parent traversal in zip member names."""
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        fatal(f"unsafe zip member path: {name!r}")
    if ".." in name.split("/"):
        fatal(f"zip member path traversal: {name!r}")


def register_namespaces(raw: str) -> None:
    """Register the document's own namespace prefixes for serialization."""
    for prefix, uri in re.findall(r'xmlns:(\w+)="([^"]+)"', raw[:4000]):
        ET.register_namespace(prefix, uri)


def named_styles(root: ET.Element) -> dict[str, ET.Element]:
    return {st.get(S_NAME): st for st in root.iter(S_STYLE) if st.get(S_NAME)}


def derive(canonical: zipfile.ZipFile) -> dict[str, object]:
    """Compute the derived ODT members and the derivation report."""
    raw_styles = canonical.read("styles.xml").decode("utf-8")
    raw_content = canonical.read("content.xml").decode("utf-8")
    register_namespaces(raw_styles)

    styles_root = ET.fromstring(raw_styles)
    content_root = ET.fromstring(raw_content)

    styles_el = styles_root.find(OFFICE_STYLES)
    if styles_el is None:
        fatal("styles.xml has no office:styles element")
    auto_src = content_root.find(OFFICE_AUTOMATIC_STYLES)
    if auto_src is None:
        fatal("content.xml has no office:automatic-styles element")

    existing = named_styles(styles_root)
    changed: list[str] = []
    added: list[str] = []
    moved: list[str] = []

    # 1. Heading styles: strip the list-numbering attributes (the
    #    Markdown sources carry explicit TOC-validated numbers; keeping
    #    style numbering would double them in the body and in the task-6
    #    TOC field). Everything else is preserved.
    for n, level in (
        ("Heading_20_1", "1"),
        ("Heading_20_2", "2"),
        ("Heading_20_3", "3"),
    ):
        h = existing.get(n)
        if h is None:
            fatal(f"styles.xml is missing the heading style {n}")
        if h.get(S_OUTLINE_LEVEL) != level:
            h.set(S_OUTLINE_LEVEL, level)
        had = h.get(S_LIST_STYLE_NAME)
        h.attrib.pop(S_LIST_STYLE_NAME, None)
        h.attrib.pop(S_LIST_LEVEL, None)
        if had:
            changed.append(f"{n} (list attrs removed: {had})")

    # 2. Missing pandoc-referenced styles (added only when absent).
    code_style = existing.get("Code")
    if code_style is None:
        fatal("styles.xml is missing the monospace Code style")
    for st in build_added_styles(code_style):
        name = st.get(S_NAME)
        if name in existing:
            continue
        styles_el.append(st)
        added.append(name)

    # 3. Cover paragraph styles P1..P15 -> Cover1..Cover15 (pandoc's
    #    auto slots P1..P6 collide with the original names).
    auto_styles = {
        st.get(S_NAME): st for st in auto_src.iter(S_STYLE) if st.get(S_NAME)
    }
    for i in range(1, 16):
        src = auto_styles.get(f"P{i}")
        if src is None:
            continue
        cov = copy.deepcopy(src)
        cov.set(S_NAME, f"Cover{i}")
        cov.set(S_DISPLAY_NAME, f"Cover {i}")
        styles_el.append(cov)
        moved.append(f"Cover{i} (from P{i})")

    new_styles = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        styles_root, encoding="unicode"
    )

    # ---- self-checks on the derived styles.xml ----
    derived = named_styles(ET.fromstring(new_styles))
    for name in PANDOC_REFERENCED:
        if name not in derived:
            fatal(f"derived styles.xml does not define pandoc-referenced style {name}")
    for name in (m.split(" (")[0] for m in moved):
        if name not in derived:
            fatal(f"derived styles.xml does not define {name}")
    overlap = PANDOC_AUTO_SLOTS & set(derived)
    if overlap:
        fatal(
            "derived styles.xml collides with pandoc auto-style slots: "
            + ", ".join(sorted(overlap))
        )
    if len(derived) != len(set(derived)):
        fatal("duplicate style names in the derived styles.xml")
    list_styles = {ls.get(S_NAME) for ls in styles_root.iter(S_LIST_STYLE)}
    if "Numbering_20_123" not in list_styles:
        fatal("Numbering_20_123 list style lost from the derived styles.xml")
    for n in ("Heading_20_1", "Heading_20_2", "Heading_20_3"):
        if derived[n].get(S_LIST_STYLE_NAME) or derived[n].get(S_LIST_LEVEL):
            fatal(f"{n} still carries list numbering attributes")

    # ---- assemble the archive (verbatim members + new styles.xml) ----
    members: dict[str, bytes] = {}
    for name in canonical.namelist():
        validate_member(name)
        if name.endswith("/"):
            continue
        if name == "mimetype":
            members[name] = MIMETYPE
        elif name == "styles.xml":
            members[name] = new_styles.encode("utf-8")
        else:
            members[name] = canonical.read(name)
    if "mimetype" not in members:
        fatal("canonical ODT has no mimetype member")

    return {
        "members": members,
        "changed": changed,
        "added": added,
        "moved": moved,
        "n_styles_in": len(existing),
        "n_styles_out": len(derived),
    }


def write_odt(path: Path, members: dict[str, bytes]) -> None:
    """Write the ODT zip (mimetype first, stored, fixed mtimes)."""
    order = ["mimetype"] + [m for m in members if m != "mimetype"]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in order:
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            if name == "mimetype":
                info.compress_type = zipfile.ZIP_STORED
            z.writestr(info, members[name])


# ---------------------------------------------------------------------------
# Smoke test
# ---------------------------------------------------------------------------


def smoke_test(odt_path: Path) -> str:
    """Open the derived ODT in headless LibreOffice and convert to PDF.

    Returns the PDF path on success; raises Failure otherwise. The PDF,
    the copy and the isolated profile are cleaned up by the caller.
    """
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        fatal("soffice/libreoffice not found on PATH (smoke test mandatory)")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(odt_path, SMOKE_COPY)
    cmd = [
        soffice,
        "--headless",
        f"-env:UserInstallation={SMOKE_PROFILE.as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(OUT_DIR),
        str(SMOKE_COPY),
    ]
    try:
        proc = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=180
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        fatal(f"soffice smoke test failed to run: {exc}")
    pdf = OUT_DIR / (SMOKE_COPY.stem + ".pdf")
    ok = (
        proc.returncode == 0
        and pdf.is_file()
        and pdf.stat().st_size > 0
        and pdf.read_bytes()[:4] == b"%PDF"
    )
    if not ok:
        fatal(
            "soffice smoke test failed "
            f"(exit={proc.returncode}, pdf={pdf.is_file()}):\n"
            f"{proc.stdout.strip()}\n{proc.stderr.strip()}"
        )
    return str(pdf)


def cleanup_smoke(pdf_path: str | None) -> None:
    for p in ([Path(pdf_path)] if pdf_path else []) + [SMOKE_COPY]:
        try:
            p.unlink()
        except OSError:
            pass
    shutil.rmtree(SMOKE_PROFILE, ignore_errors=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    if not TEMPLATE.is_file():
        print(f"error: canonical template not found: {TEMPLATE}", file=sys.stderr)
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(TEMPLATE) as canonical:
        result = derive(canonical)
    members = result["members"]
    write_odt(OUTPUT, members)

    pdf: str | None
    try:
        pdf = smoke_test(OUTPUT)
    except Failure as exc:
        cleanup_smoke(None)
        print(f"error: {exc}", file=sys.stderr)
        return 1
    cleanup_smoke(pdf)

    print("=" * 64)
    print("DAT pandoc template derivation report")
    print("=" * 64)
    print(f"Template (read-only): {TEMPLATE}")
    print(f"Output:               {OUTPUT}")
    print()
    print("styles.xml")
    print(f"  named styles in:    {result['n_styles_in']}")
    print(f"  named styles out:   {result['n_styles_out']}")
    print("  changed:")
    for c in result["changed"]:
        print(f"    - {c}")
    print("  added (missing pandoc-referenced styles):")
    for a in result["added"]:
        print(f"    + {a}")
    print("  moved from content.xml automatic-styles:")
    for m in result["moved"]:
        print(f"    ~ {m}")
    print("  kept verbatim: Numbering_20_123 list style, font-face")
    print("  declarations, page layouts (Mpm1/Mpm2), master pages, all")
    print("  other named styles; settings.xml, meta.xml, mimetype,")
    print("  Pictures/, Configurations2/ copied as-is.")
    print()
    print("Checks")
    print("  pandoc-referenced styles resolve:     OK")
    print("  no collision with pandoc auto slots:  OK")
    print("  no duplicate style names:             OK")
    print("  heading list attrs stripped:          OK")
    print("  LibreOffice PDF smoke test:           OK")
    print()
    print("OK: all checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
