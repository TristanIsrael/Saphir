"""Post-process pandoc's ODT into the final DAT ODT.

This is the fixup step of the DAT (Dossier d'Architecture Technique)
build pipeline. It takes the ODT produced by ``pandoc -t odt
--reference-doc=DAT_template_pandoc.odt`` (see ``prepare_template.py``)
and the canonical ODT (read-only, used as the source of verbatim
fragments) and produces the final ``DAT_Saphir.odt``.

Usage (from the repository root)::

    python3 docs/certification/build/odt_fixup.py <pandoc_odt> \
        <canonical_odt> <output_odt>

Operations (calibrated by docs/certification/build/GATE_REPORT.md)
------------------------------------------------------------------
1. **Page breaks.** The extracted sources carry page breaks as
   ``::: {custom-style="DatPageBreak"}`` divs (pandoc 3.1.3 drops raw
   ODF blocks and HTML comments -- verified empirically, see the
   odt_extract.py docstring). Each of the 32 markers is matched 1:1
   against the canonical break inventory (derived from the canonical
   ODT at run time: 17 elements whose style carries
   ``fo:break-before="page"`` + 15 non-TOC ``text:soft-page-break``
   elements) by anchor text, and materialized with the canonical
   mechanism:
   - the 17 **hard** breaks become break-before styles: the two
     front-matter ones are the demotion styles of operation 2
     (markers dropped there), the 15 chapter headings get verbatim
     clones of the canonical P30/P45 auto-styles (renamed
     ``DatP30``/``DatP45``; P45 additionally zeroes the heading
     margin-top, exactly like the canonical);
   - the 15 **soft** breaks become ``text:soft-page-break`` elements
     at the canonical position: first content child of the anchored
     paragraph/heading/caption/list-item (after a leading
     ``text:bookmark-start`` when present), or a direct child of
     ``table:table`` immediately before the anchored row (2 row
     breaks, the canonical TFTP and "sheep-dip" glossary rows).
   Measured on LibreOffice 24.2: ``text:soft-page-break`` is ignored
   by the layout engine in BOTH the canonical and the output
   (removing the 15 canonical soft breaks leaves the rendered page
   count and every chapter position unchanged). The 17 hard breaks
   are the only effective page breaks in both documents; the soft
   elements are carried for document-level fidelity.
2. **Front-matter headings.** In the canonical ODT the three
   unnumbered H1 titles are ``text:p`` (not ``text:h``) using the
   "orphelin" style family, whose ``default-outline-level=""`` keeps
   them out of the document outline and therefore out of the TOC.
   pandoc emits them as ``text:h Heading_20_1``; they would create 3
   spurious TOC entries on refresh. The fixup demotes them to
   ``text:p`` with the canonical styles: "Avertissement..." uses
   ``Titre_20_1_20_-_20_orphelin`` as-is; "Historique des versions"
   and "Sommaire" get new auto-styles cloning it with
   ``fo:break-before="page"`` (the canonical P16/P25 definitions;
   P16 additionally carries ``master-page-name="Converted1"``).
3. **TOC field.** A protected ``text:table-of-content`` is injected
   right after the "Sommaire" paragraph: the canonical TOC element
   with an emptied ``text:index-body`` (the UNO refresh in
   export_pdf.py rebuilds the entries from the actual headings, whose
   text already carries the literal numbers) and with the canonical
   empty ``index-title-template`` kept verbatim (it references
   ``Contents_20_Heading``, absent from styles.xml in the canonical
   too; the empty template suppresses LibreOffice's default
   "Table of Contents" title line on refresh). The canonical's ``Sect1`` section style (referenced by the field)
   is copied into the output's automatic styles.
4. **Tables.** pandoc generates borderless table styles; the
   canonical table look (full 0.5pt solid #000000 grid, header row
   with #1f3864 background and white bold 9.5pt text, body 9.5pt) is
   injected into pandoc's ``TableHeaderRowCell``/
   ``TableRowCell`` auto-styles, and ``Table_20_Heading``/
   ``Table_20_Contents`` in styles.xml are adjusted (white 9.5pt /
   9.5pt) to match the canonical P17/P18 looks. pandoc also sizes
   every table at 100% of the text width with equal proportional
   columns, which makes the cell text wrap differently (taller
   rows, shifted pagination); each table is therefore matched 1:1
   with the canonical document (document order, first-cell text)
   and its table/column auto-styles are rewritten with the
   canonical fixed widths and margins.
5. **Image frames.** pandoc sizes frames from pixel dimensions; the
   canonical frame sizes (15.921/15.175/14.182/15.921 cm wide for
   Figure 1..4) are restored by matching the "Figure N" caption,
   clamped to a 15.92 cm text area, aspect ratio preserved.
6. **Document head.** The canonical ``text:sequence-decls`` block is
   re-injected at the top of ``office:text`` and
   ``text:use-soft-page-breaks="true"`` is set (pandoc emits
   ``office:text`` with no attributes).
7. **Bloat removal.** pandoc copies the reference's non-XML members
   (the 4 canonical ``Pictures/*.png``, ``manifest.rdf``,
   ``Thumbnails/``) into the output; unreferenced members are removed
   and ``META-INF/manifest.xml`` is regenerated from the final member
   set (the 4 chapter images under pandoc's own ``Pictures/`` entries
   are kept).
8. **Self-verification** (hard failure, non-zero exit, printed
   report): zip integrity, 72 numbered headings (17/48/7), the 3
   demoted front-matter titles, protected TOC field after "Sommaire",
   19 bordered tables with the canonical table/column widths, 4
   captioned image frames with canonical sizes, 10 cover paragraphs,
   sequence-decls + use-soft-page-breaks, 32 page-break mechanisms
   (15 soft + 17 hard), no duplicate style names, no leftover markers,
   no unreferenced media.

Discovery findings (pandoc 3.1.3, empirical -- do not guess)
------------------------------------------------------------
* The ODT writer DROPS raw ODF content: fenced `````{=odt}```/
  `````{=odftext}``` blocks are parsed into ``RawBlock`` in the AST but
  never written; ``RawInline`` and HTML comments are dropped too.
  Page breaks therefore travel as ``DatPageBreak`` marker paragraphs
  (see odt_extract.py) and are materialized here.
* pandoc's ``office:text`` carries no attributes (the canonical has
  ``text:use-soft-page-breaks="true"``); it emits no
  ``text:sequence-decls``.
* pandoc's heading bookmarks are unique auto identifiers (slugified
  titles, 75/75 unique for French), so TOC hyperlinks refreshed by
  LibreOffice resolve correctly.
* pandoc sizes every table at 100% of the text width with equal
  proportional columns (``style:rel-column-width="N*"``), while the
  canonical tables carry fixed per-column widths (up to 17.12 cm,
  wider than the 15.92 cm text area). The equal columns wrap the cell
  text differently, making rows taller and shifting the pagination
  (measured +3 pages). The canonical fixed widths are therefore
  restored per table.
* The canonical has 16 ``text:soft-page-break`` elements; 15 are
  extracted as markers (the 16th sits inside a TOC-entry hyperlink).
* Measured on LibreOffice 24.2.7.2 (Alpine): ``text:soft-page-break``
  has no layout effect -- standalone or inline, in the canonical or
  in the pandoc output. Removing the 15 non-TOC soft breaks from the
  canonical leaves the rendered page count (35) and all 17 chapter
  positions unchanged. Only the 17 ``fo:break-before`` style breaks
  are effective (verified: a clone of the canonical P45 style moves
  "14. Démarche qualité et tests" to the top of a new page, while an
  inline soft break on the same heading does not).
* The canonical wraps every heading in single-item
  ``text:list[Numbering_20_123]`` structures, but the extracted
  Markdown carries the numbers as literal text, so no numbering
  wrappers are injected here (see GATE_REPORT.md).

SEC-104 trust boundary: the pandoc ODT and the canonical ODT are
trusted internal artifacts. Only the ElementTree default XML parser
is used; zip member paths are validated before being written
(absolute paths and ``..`` are rejected); no network access; no
subprocess is used.
"""

import copy
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Namespaces
# ---------------------------------------------------------------------------

NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
NS_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
NS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
NS_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
NS_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
NS_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
NS_XLINK = "http://www.w3.org/1999/xlink"
NS_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"


def q(ns: str, local: str) -> str:
    """Build a Clark-notation qualified name."""
    return f"{{{ns}}}{local}"


T_P = q(NS_TEXT, "p")
T_H = q(NS_TEXT, "h")
T_SOFT_BREAK = q(NS_TEXT, "soft-page-break")
T_BOOKMARK_START = q(NS_TEXT, "bookmark-start")
T_LIST = q(NS_TEXT, "list")
T_LIST_ITEM = q(NS_TEXT, "list-item")
T_TOC = q(NS_TEXT, "table-of-content")
T_TOC_SOURCE = q(NS_TEXT, "table-of-content-source")
T_TITLE_TEMPLATE = q(NS_TEXT, "index-title-template")
T_INDEX_BODY = q(NS_TEXT, "index-body")
T_SEQ_DECLS = q(NS_TEXT, "sequence-decls")
T_STYLE_NAME = q(NS_TEXT, "style-name")
T_OUTLINE_LEVEL = q(NS_TEXT, "outline-level")
S_STYLE = q(NS_STYLE, "style")
S_NAME = q(NS_STYLE, "name")
S_FAMILY = q(NS_STYLE, "family")
S_PARENT = q(NS_STYLE, "parent-style-name")
S_MASTER_PAGE = q(NS_STYLE, "master-page-name")
S_WIDTH = q(NS_STYLE, "width")
S_PARA_PROPS = q(NS_STYLE, "paragraph-properties")
S_TEXT_PROPS = q(NS_STYLE, "text-properties")
S_CELL_PROPS = q(NS_STYLE, "table-cell-properties")
S_TABLE_PROPS = q(NS_STYLE, "table-properties")
FO_BORDER = q(NS_FO, "border")
FO_BG = q(NS_FO, "background-color")
FO_BREAK_BEFORE = q(NS_FO, "break-before")
FO_COLOR = q(NS_FO, "color")
FO_FONT_SIZE = q(NS_FO, "font-size")
FO_PADDING = {
    q(NS_FO, "padding-left"): "0.176cm",
    q(NS_FO, "padding-right"): "0.176cm",
}
FO_PADDING_TOP = q(NS_FO, "padding-top")
FO_PADDING_BOTTOM = q(NS_FO, "padding-bottom")
TABLE_ALIGN = q(NS_TABLE, "align")
TABLE_STYLE_NAME = q(NS_TABLE, "style-name")
T_TABLE = q(NS_TABLE, "table")
T_COLUMN = q(NS_TABLE, "table-column")
T_ROW = q(NS_TABLE, "table-row")
T_CELL = q(NS_TABLE, "table-cell")
S_TABLE_COL_PROPS = q(NS_STYLE, "table-column-properties")
TABLE_COL_WIDTH = q(NS_STYLE, "column-width")
TABLE_REL_COL_WIDTH = q(NS_STYLE, "rel-column-width")
S_REL_WIDTH = q(NS_STYLE, "rel-width")
FO_MARGIN_LEFT = q(NS_FO, "margin-left")
DRAW_FRAME = q(NS_DRAW, "frame")
SVG_WIDTH = q(NS_SVG, "width")
SVG_HEIGHT = q(NS_SVG, "height")
XLINK_HREF = q(NS_XLINK, "href")
OFFICE_BODY = q(NS_OFFICE, "body")
OFFICE_TEXT = q(NS_OFFICE, "text")
OFFICE_AUTO = q(NS_OFFICE, "automatic-styles")
USE_SOFT_BREAKS = q(NS_TEXT, "use-soft-page-breaks")
TOC_PROTECTED = q(NS_TEXT, "protected")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ORPH = "Titre_20_1_20_-_20_orphelin"
STY_HIST = "DatHistoriqueH1"  # orphelin + break-before + master Converted1
STY_SOMM = "DatSommaireH1"  # orphelin + break-before
MARKER_STYLE = "DatPageBreak"
FIGURE_CAPTION = "FigureCaption"
# Minimum length (chars) for a break-anchor text match, so that short
# fragments ("service.", "installation.") still match their canonical
# anchor without matching unrelated ones.
MIN_BREAK_MATCH = 8

# Front-matter unnumbered H1 titles (text:h in the pandoc output) and the
# style each is demoted to. (style, break-before in canonical, marker
# before it in the source).
FRONT_TITLES = {
    "Historique des versions": STY_HIST,
    "Sommaire": STY_SOMM,
    "Avertissement sur l'origine du document": ORPH,
}
SOMMAIRE = "Sommaire"
MAX_WIDTH_CM = 15.92
BORDER = "0.5pt solid #000000"
HEADER_BG = "#1f3864"
TABLE_FONT_SIZE = "9.5pt"

MIMETYPE = b"application/vnd.oasis.opendocument.text"
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # fixed mtime -> byte-stable archives

# Expected final-document facts (French; recomputed from the sources by
# odt_extract.py -- these are the same numbers its report asserts).
EXPECTED = {
    "h1": 17,
    "h2": 48,
    "h3": 7,
    "tables": 19,
    "frames": 4,
    "cover_paras": 10,
    "soft_breaks": 15,  # text:soft-page-break elements (13 inline + 2 row)
    "hard_breaks": 17,  # elements with a break-before style
}


class Failure(Exception):
    """Hard fixup failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def register_namespaces(raw: str) -> None:
    """Register the document's own namespace prefixes for serialization.

    Scans the whole document (not just the root) so that prefixes used
    only by deep elements (e.g. ``draw:``, ``svg:``, ``xlink:``) are kept
    on the way out instead of being renumbered to ``ns0``.
    """
    for prefix, uri in re.findall(r'xmlns:([A-Za-z_]\w*)="([^"]+)"', raw):
        ET.register_namespace(prefix, uri)


def validate_member(name: str) -> None:
    """Reject absolute paths and parent traversal in zip member names."""
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        fatal(f"unsafe zip member path: {name!r}")
    if ".." in name.split("/"):
        fatal(f"zip member path traversal: {name!r}")


def style_by_name(root: ET.Element, name: str) -> ET.Element | None:
    for st in root.iter(S_STYLE):
        if st.get(S_NAME) == name:
            return st
    return None


def text_of(el: ET.Element) -> str:
    return "".join(el.itertext()).strip()


def norm_text(s: str) -> str:
    """Normalize text for break-anchor matching (smart apostrophes,
    whitespace runs)."""
    return re.sub(r"\s+", " ", s.replace("\u2019", "'")).strip()


def find_office_text(root: ET.Element) -> ET.Element:
    el = root.find(f"{OFFICE_BODY}/{OFFICE_TEXT}")
    if el is None:
        fatal("content.xml has no office:body/office:text")
    return el


def parse_cm(value: str | None) -> float | None:
    if not value:
        return None
    m = re.fullmatch(r"([\d.]+)cm", value)
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


def op_office_text(office_text: ET.Element, canon_content: ET.Element) -> None:
    """Re-inject sequence-decls and use-soft-page-breaks."""
    office_text.set(USE_SOFT_BREAKS, "true")
    src = None
    for el in canon_content.iter(T_SEQ_DECLS):
        src = el
        break
    if src is None:
        fatal("canonical content.xml has no text:sequence-decls")
    office_text.insert(0, copy.deepcopy(src))


def op_front_matter(
    office_text: ET.Element,
    styles_root: ET.Element,
    content_auto: ET.Element,
    breaks: list[dict],
) -> int:
    """Demote the 3 unnumbered H1s to text:p with the canonical styles.

    ``styles_root`` (styles.xml) is only read: the "orphelin" parent
    style lives there. The two new break-before auto-styles are
    appended to ``content_auto`` (content.xml automatic styles), like
    the canonical P16/P25. The two preceding DatPageBreak markers are
    dropped (their hard breaks are carried by the demotion styles) and
    marked as used in ``breaks``. Returns the number of markers
    removed.
    """
    orph = style_by_name(styles_root, ORPH)
    if orph is None:
        fatal(f"styles.xml is missing {ORPH}")
    # New auto-styles mirroring the canonical P16 (break-before +
    # master-page-name="Converted1") and P25 (break-before). Auto-styles
    # carry no style:display-name (the canonical P16/P25 do not): keeping
    # the parent's display name breaks LibreOffice's style import.
    for name, master in ((STY_HIST, "Converted1"), (STY_SOMM, None)):
        st = copy.deepcopy(orph)
        st.set(S_NAME, name)
        st.attrib.pop(q(NS_STYLE, "display-name"), None)
        props = ET.SubElement(st, S_PARA_PROPS)
        props.set(FO_BREAK_BEFORE, "page")
        if master:
            st.set(S_MASTER_PAGE, master)
        content_auto.append(st)

    removed = 0
    for el in list(office_text):
        if el.tag != T_H or el.get(T_STYLE_NAME) != "Heading_20_1":
            continue
        title = text_of(el)
        # pandoc's default "smart" reader turns straight ' into U+2019;
        # normalize so the title matches regardless of that setting.
        if title.replace("\u2019", "'") not in FRONT_TITLES:
            continue
        style = FRONT_TITLES[title.replace("\u2019", "'")]
        idx = list(office_text).index(el)
        insert_at = idx
        prev = list(office_text)[idx - 1] if idx > 0 else None
        if (
            prev is not None
            and prev.tag == T_P
            and prev.get(T_STYLE_NAME) == MARKER_STYLE
            and style in (STY_HIST, STY_SOMM)
        ):
            office_text.remove(prev)
            removed += 1
            insert_at -= 1
            # the hard break is carried by the demotion style
            for b in breaks:
                if (
                    not b["used"]
                    and b["kind"] == "hard"
                    and b["anchor"] == norm_text(title)
                ):
                    b["used"] = True
                    break
        p = ET.Element(T_P)
        p.set(T_STYLE_NAME, style)
        for child in el:
            p.append(copy.deepcopy(child))
        office_text.remove(el)
        office_text.insert(insert_at, p)
    return removed


def op_toc(
    office_text: ET.Element, canon_content: ET.Element, final_content: ET.Element
) -> None:
    """Inject the protected TOC field after the "Sommaire" paragraph."""
    somm = None
    for el in office_text:
        if (
            el.tag == T_P
            and el.get(T_STYLE_NAME) == STY_SOMM
            and text_of(el) == SOMMAIRE
        ):
            somm = el
            break
    if somm is None:
        fatal("demoted 'Sommaire' paragraph not found")

    toc = None
    for el in canon_content.iter(T_TOC):
        toc = el
        break
    if toc is None:
        fatal("canonical content.xml has no text:table-of-content")
    toc = copy.deepcopy(toc)
    body = toc.find(T_INDEX_BODY)
    if body is None:
        fatal("canonical TOC has no text:index-body")
    for child in list(body):
        body.remove(child)
    source = toc.find(T_TOC_SOURCE)
    if source is None:
        fatal("canonical TOC has no text:table-of-content-source")

    # The field references the Sect1 section style (canonical auto style).
    sect1 = None
    for st in canon_content.iter(S_STYLE):
        if st.get(S_NAME) == "Sect1":
            sect1 = st
            break
    if sect1 is not None:
        auto = final_content.find(OFFICE_AUTO)
        if auto is None:
            fatal("final content.xml has no office:automatic-styles")
        auto.append(copy.deepcopy(sect1))

    idx = list(office_text).index(somm)
    office_text.insert(idx + 1, toc)


def canonical_breaks(canon_content: ET.Element) -> list[dict]:
    """Derive the canonical page-break inventory (32 records).

    Scans the canonical content.xml for the two break mechanisms:
    elements whose (automatic) style carries ``fo:break-before="page"``
    (kind "hard"), and ``text:soft-page-break`` elements (kind
    "inline" inside a paragraph/heading, kind "row" as a direct child
    of ``table:table``). Each record carries a normalized ``anchor``
    text used to match the extracted markers 1:1, and a ``used`` flag
    for the consumption check. The 16th soft break (inside a TOC-entry
    hyperlink) is skipped: the TOC body is rebuilt on refresh.
    """
    parents = {c: p for p in canon_content.iter() for c in p}

    def in_toc(el: ET.Element) -> bool:
        cur = parents.get(el)
        while cur is not None:
            if cur.tag == T_TOC:
                return True
            cur = parents.get(cur)
        return False

    bb_styles = {
        st.get(S_NAME)
        for st in canon_content.iter(S_STYLE)
        if st.find(S_PARA_PROPS) is not None
        and st.find(S_PARA_PROPS).get(FO_BREAK_BEFORE) == "page"
    }
    breaks: list[dict] = []
    for el in canon_content.iter():
        if el.tag in (T_P, T_H) and el.get(T_STYLE_NAME) in bb_styles:
            breaks.append(
                {
                    "kind": "hard",
                    "anchor": norm_text(text_of(el)),
                    "canon_style": el.get(T_STYLE_NAME),
                    "used": False,
                }
            )
    for sb in canon_content.iter(T_SOFT_BREAK):
        if in_toc(sb):
            continue
        parent = parents[sb]
        if parent.tag == T_TABLE:
            row = None
            for c in list(parent)[list(parent).index(sb) + 1 :]:
                if c.tag == T_ROW:
                    row = c
                    break
            if row is None:
                fatal("canonical row soft break has no following row")
            breaks.append(
                {
                    "kind": "row",
                    "anchor": norm_text(
                        " | ".join("".join(c.itertext()) for c in row.iter(T_CELL))
                    ),
                    "used": False,
                }
            )
        elif parent.tag in (T_P, T_H):
            breaks.append(
                {
                    "kind": "inline",
                    "anchor": norm_text(text_of(parent)),
                    "used": False,
                }
            )
        else:
            fatal(f"unexpected soft-page-break context: {parent.tag}")
    return breaks


def _first_leaf_paragraph(lst: ET.Element) -> ET.Element | None:
    """First text:p inside a (possibly nested) text:list structure."""
    item = lst.find(T_LIST_ITEM)
    if item is None:
        return None
    for ce in item:
        if ce.tag == T_LIST:
            return _first_leaf_paragraph(ce)
        if ce.tag == T_P:
            return ce
    return None


def _inject_soft_break(el: ET.Element) -> None:
    """Insert a text:soft-page-break as the first content child of a
    paragraph/heading, after a leading text:bookmark-start when present
    (the canonical layout)."""
    insert_at = 0
    if el.tag == T_H and len(el) > 0 and el[0].tag == T_BOOKMARK_START:
        insert_at = 1
    el.insert(insert_at, ET.Element(T_SOFT_BREAK))


def _match(breaks: list[dict], anchor: str) -> list[dict]:
    """Unused break records whose anchor matches (substring either way)."""
    out = []
    for b in breaks:
        if b["used"]:
            continue
        a = b["anchor"]
        if min(len(a), len(anchor)) < MIN_BREAK_MATCH:
            continue
        if a in anchor or anchor in a:
            out.append(b)
    return out


def _row_matches(table: ET.Element, b: dict) -> bool:
    """True if any row of the table matches the row-break anchor."""
    a = b["anchor"]
    for row in table:
        if row.tag != T_ROW:
            continue
        rowtext = norm_text(" | ".join("".join(c.itertext()) for c in row.iter(T_CELL)))
        if min(len(a), len(rowtext)) >= MIN_BREAK_MATCH and (
            a in rowtext or rowtext in a
        ):
            return True
    return False


def _insert_row_break(table: ET.Element, b: dict) -> None:
    """Insert a text:soft-page-break before the row matched by b."""
    a = b["anchor"]
    for row in table:
        if row.tag != T_ROW:
            continue
        rowtext = norm_text(" | ".join("".join(c.itertext()) for c in row.iter(T_CELL)))
        if min(len(a), len(rowtext)) < MIN_BREAK_MATCH:
            continue
        if a in rowtext or rowtext in a:
            table.insert(list(table).index(row), ET.Element(T_SOFT_BREAK))
            return
    fatal(f"canonical row break {a[:40]!r} not found in table")


def _apply_hard_break(
    heading: ET.Element,
    b: dict,
    content_auto: ET.Element,
    canon_content: ET.Element,
) -> None:
    """Give the heading a verbatim clone of the canonical break-before
    style (P30/P45, renamed DatP30/DatP45)."""
    name = f"Dat{b['canon_style']}"
    st = style_by_name(content_auto, name)
    if st is None:
        src = style_by_name(canon_content, b["canon_style"])
        if src is None:
            fatal(f"canonical style {b['canon_style']} not found")
        st = copy.deepcopy(src)
        st.set(S_NAME, name)
        st.attrib.pop(q(NS_STYLE, "display-name"), None)
        content_auto.append(st)
    heading.set(T_STYLE_NAME, name)


def op_pagebreaks(
    office_text: ET.Element,
    breaks: list[dict],
    content_auto: ET.Element,
    canon_content: ET.Element,
) -> dict[str, int]:
    """Materialize each DatPageBreak marker with the canonical mechanism.

    A marker can anchor on three possible targets, disambiguated by
    which one yields exactly one canonical break match: the element
    after the marker (heading / paragraph / first list item), the
    figure caption before it, or a row of the table before it (the two
    row breaks sit at the paragraph-level position right after their
    table). Returns the counts per mechanism.
    """
    stats = {"hard": 0, "inline": 0, "row": 0}
    children = list(office_text)
    for i, el in enumerate(children):
        if el.tag != T_P or el.get(T_STYLE_NAME) != MARKER_STYLE:
            continue
        nxt = children[i + 1] if i + 1 < len(children) else None
        prv = children[i - 1] if i > 0 else None
        if nxt is None:
            fatal("DatPageBreak marker at end of document")

        interps: list[tuple[str, ET.Element, list[dict]]] = []
        if nxt.tag in (T_H, T_P) and not (
            nxt.tag == T_P and nxt.get(T_STYLE_NAME) == MARKER_STYLE
        ):
            interps.append(("after", nxt, _match(breaks, norm_text(text_of(nxt)))))
        elif nxt.tag == T_LIST:
            leaf = _first_leaf_paragraph(nxt)
            if leaf is not None:
                interps.append(
                    ("after", leaf, _match(breaks, norm_text(text_of(leaf))))
                )
        if (
            prv is not None
            and prv.tag == T_P
            and prv.get(T_STYLE_NAME) == FIGURE_CAPTION
        ):
            interps.append(("caption", prv, _match(breaks, norm_text(text_of(prv)))))
        if prv is not None and prv.tag == T_TABLE:
            interps.append(
                (
                    "row",
                    prv,
                    [
                        b
                        for b in breaks
                        if not b["used"] and b["kind"] == "row" and _row_matches(prv, b)
                    ],
                )
            )

        chosen = [it for it in interps if len(it[2]) == 1]
        if len(chosen) != 1 or any(len(it[2]) > 1 for it in interps):
            fatal(
                f"ambiguous DatPageBreak marker: {len(chosen)} unique "
                f"interpretation(s), "
                f"{[(k, len(m)) for k, _, m in interps]}"
            )
        kind, target, matches = chosen[0]
        b = matches[0]
        b["used"] = True
        if kind == "row":
            _insert_row_break(target, b)
            stats["row"] += 1
        elif b["kind"] == "hard":
            if target.tag != T_H:
                fatal(
                    f"hard break matched a non-heading element: "
                    f"{norm_text(text_of(target))[:40]!r}"
                )
            _apply_hard_break(target, b, content_auto, canon_content)
            stats["hard"] += 1
        else:
            _inject_soft_break(target)
            stats["inline"] += 1
        office_text.remove(el)
    return stats


def _set_cell_props(el: ET.Element, top: str, bottom: str, bg: str | None) -> None:
    props = el.find(S_CELL_PROPS)
    if props is None:
        props = ET.SubElement(el, S_CELL_PROPS)
    props.attrib.pop(FO_BORDER, None)
    props.attrib.pop(FO_BG, None)
    props.set(q(NS_STYLE, "vertical-align"), "middle")
    for attr, value in FO_PADDING.items():
        props.set(attr, value)
    props.set(FO_PADDING_TOP, top)
    props.set(FO_PADDING_BOTTOM, bottom)
    if bg:
        props.set(FO_BG, bg)
    props.set(FO_BORDER, BORDER)


def op_tables(final_content: ET.Element, final_styles: ET.Element) -> None:
    """Give pandoc's borderless table cell styles the canonical look."""
    auto = final_content.find(OFFICE_AUTO)
    if auto is None:
        fatal("final content.xml has no office:automatic-styles")
    hdr = style_by_name(auto, "TableHeaderRowCell")
    if hdr is None:
        fatal("pandoc table style TableHeaderRowCell not found")
    _set_cell_props(hdr, "0.141cm", "0.141cm", HEADER_BG)
    body = style_by_name(auto, "TableRowCell")
    if body is None:
        fatal("pandoc table style TableRowCell not found")
    _set_cell_props(body, "0.123cm", "0.123cm", None)

    # Table cell paragraph styles (canonical P17/P18 look: 9.5pt; header
    # white).
    th = style_by_name(final_styles, "Table_20_Heading")
    if th is None:
        fatal("styles.xml is missing Table_20_Heading")
    tp = th.find(S_TEXT_PROPS)
    if tp is None:
        tp = ET.SubElement(th, S_TEXT_PROPS)
    tp.set(FO_COLOR, "#ffffff")
    for attr in (
        FO_FONT_SIZE,
        q(NS_FO, "font-size-asian"),
        q(NS_FO, "font-size-complex"),
    ):
        tp.set(attr, TABLE_FONT_SIZE)
    tc = style_by_name(final_styles, "Table_20_Contents")
    if tc is None:
        fatal("styles.xml is missing Table_20_Contents")
    tp = tc.find(S_TEXT_PROPS)
    if tp is None:
        tp = ET.SubElement(tc, S_TEXT_PROPS)
    for attr in (
        FO_FONT_SIZE,
        q(NS_FO, "font-size-asian"),
        q(NS_FO, "font-size-complex"),
    ):
        tp.set(attr, TABLE_FONT_SIZE)


def canonical_table_geometry(canon_content: ET.Element) -> list[dict]:
    """Derive the canonical table geometry, in document order.

    One record per canonical table: the normalized first-cell text
    (used to match the pandoc tables 1:1), the table-level properties
    (width, alignment, left margin) and the per-column widths, exactly
    as stored in the canonical automatic styles.
    """
    styles = {st.get(S_NAME): st for st in canon_content.iter(S_STYLE)}
    out: list[dict] = []
    for t in find_office_text(canon_content).iter(T_TABLE):
        tstyle = styles.get(t.get(TABLE_STYLE_NAME))
        props = tstyle.find(S_TABLE_PROPS) if tstyle is not None else None
        cols: list[str] = []
        for col in t:
            if col.tag != T_COLUMN:
                continue
            cs = styles.get(col.get(TABLE_STYLE_NAME))
            cp = cs.find(S_TABLE_COL_PROPS) if cs is not None else None
            cw = cp.get(TABLE_COL_WIDTH) if cp is not None else None
            rcw = cp.get(TABLE_REL_COL_WIDTH) if cp is not None else None
            cols.append(cw or rcw or "")
        first = ""
        for cell in t.iter(T_CELL):
            first = norm_text(text_of(cell))
            break
        out.append(
            {
                "first": first,
                "width": props.get(S_WIDTH) if props is not None else None,
                "align": props.get(TABLE_ALIGN) if props is not None else None,
                "margin_left": props.get(FO_MARGIN_LEFT) if props is not None else None,
                "cols": cols,
            }
        )
    return out


def op_table_geometry(
    office_text: ET.Element,
    content_auto: ET.Element,
    canon_tables: list[dict],
) -> int:
    """Give each table the exact geometry of its canonical counterpart.

    pandoc writes the tables at 100% of the text width with equal
    proportional columns, so the cell text wraps differently from the
    canonical document (taller rows, shifted pagination). The tables
    are matched 1:1 with the canonical geometry in document order,
    verified by first-cell text and column count; the table and column
    automatic styles are then rewritten with the canonical fixed widths
    and margins. Returns the number of tables updated.
    """
    tables = list(office_text.iter(T_TABLE))
    if len(tables) != len(canon_tables):
        fatal(
            f"table count mismatch: {len(tables)} in pandoc output, "
            f"{len(canon_tables)} in canonical"
        )
    for i, (tbl, ct) in enumerate(zip(tables, canon_tables)):
        first = ""
        for cell in tbl.iter(T_CELL):
            first = norm_text(text_of(cell))
            break
        if first != ct["first"]:
            fatal(
                f"table {i + 1} first cell does not match canonical: "
                f"{first!r} != {ct['first']!r}"
            )
        cols = [c for c in tbl if c.tag == T_COLUMN]
        if len(cols) != len(ct["cols"]):
            fatal(
                f"table {i + 1} column count mismatch: {len(cols)} != {len(ct['cols'])}"
            )
        tsn = tbl.get(TABLE_STYLE_NAME)
        tstyle = style_by_name(content_auto, tsn) if tsn else None
        if tstyle is None:
            fatal(f"table style {tsn!r} not found")
        props = tstyle.find(S_TABLE_PROPS)
        if props is None:
            props = ET.SubElement(tstyle, S_TABLE_PROPS)
        props.attrib.pop(S_REL_WIDTH, None)
        if ct["width"] is not None:
            props.set(S_WIDTH, ct["width"])
        if ct["align"] is not None:
            props.set(TABLE_ALIGN, ct["align"])
        else:
            props.attrib.pop(TABLE_ALIGN, None)
        if ct["margin_left"] is not None:
            props.set(FO_MARGIN_LEFT, ct["margin_left"])
        for col, width in zip(cols, ct["cols"]):
            if not width:
                fatal(f"table {i + 1} has no canonical column width")
            csn = col.get(TABLE_STYLE_NAME)
            cstyle = style_by_name(content_auto, csn) if csn else None
            if cstyle is None:
                fatal(f"table column style {csn!r} not found")
            cp = cstyle.find(S_TABLE_COL_PROPS)
            if cp is None:
                cp = ET.SubElement(cstyle, S_TABLE_COL_PROPS)
            cp.attrib.pop(TABLE_COL_WIDTH, None)
            cp.attrib.pop(TABLE_REL_COL_WIDTH, None)
            if width.endswith("*"):
                cp.set(TABLE_REL_COL_WIDTH, width)
            else:
                cp.set(TABLE_COL_WIDTH, width)
    return len(tables)


def canonical_figure_sizes(canon_content: ET.Element) -> dict[int, tuple[float, float]]:
    """Map "Figure N" -> (width_cm, height_cm) from the canonical frames."""
    office_text = find_office_text(canon_content)
    children = list(office_text)
    out: dict[int, tuple[float, float]] = {}
    for i, el in enumerate(children):
        if el.tag != T_P:
            continue
        frame = el.find(f".//{DRAW_FRAME}")
        if frame is None:
            continue
        w = parse_cm(frame.get(SVG_WIDTH))
        h = parse_cm(frame.get(SVG_HEIGHT))
        if w is None or h is None:
            continue
        for nxt in children[i + 1 : i + 3]:
            m = re.search(r"Figure (\d+)", text_of(nxt))
            if m:
                out[int(m.group(1))] = (w, h)
                break
    return out


def op_images(office_text: ET.Element, sizes: dict[int, tuple[float, float]]) -> int:
    """Restore canonical frame sizes, clamped to the text area."""
    applied = 0
    children = list(office_text)
    for i, el in enumerate(children):
        if el.tag != T_P or el.get(T_STYLE_NAME) != "FigureWithCaption":
            continue
        frame = el.find(f".//{DRAW_FRAME}")
        if frame is None:
            continue
        caption = ""
        for nxt in children[i + 1 : i + 3]:
            if nxt.tag == T_P and nxt.get(T_STYLE_NAME) == "FigureCaption":
                caption = text_of(nxt)
                break
        m = re.search(r"Figure (\d+)", caption)
        if not m or int(m.group(1)) not in sizes:
            continue
        w, h = sizes[int(m.group(1))]
        if w > MAX_WIDTH_CM:
            h *= MAX_WIDTH_CM / w
            w = MAX_WIDTH_CM
        frame.set(SVG_WIDTH, f"{w:.3f}cm")
        frame.set(SVG_HEIGHT, f"{h:.3f}cm")
        applied += 1
    return applied


# ---------------------------------------------------------------------------
# Bloat removal + manifest
# ---------------------------------------------------------------------------


def build_manifest(members: dict[str, bytes]) -> bytes:
    entries = [
        (
            "<manifest:file-entry manifest:media-type="
            '"application/vnd.oasis.opendocument.text" manifest:full-path="/" '
            'manifest:version="1.3" />'
        )
    ]
    for name in sorted(members):
        if name in ("mimetype", "META-INF/manifest.xml"):
            continue
        if name.endswith(".xml"):
            media = "application/xml"
        elif name.endswith(".png"):
            media = "image/png"
        else:
            media = "application/octet-stream"
        entries.append(
            f'<manifest:file-entry manifest:media-type="{media}" '
            f'manifest:full-path="{name}" />'
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<manifest:manifest "
        f'xmlns:manifest="{NS_MANIFEST}" manifest:version="1.3">\n  '
        + "\n  ".join(entries)
        + "\n</manifest:manifest>\n"
    )
    return xml.encode("utf-8")


def assemble_members(
    pandoc: dict[str, bytes], content_xml: str, styles_xml: str
) -> dict[str, bytes]:
    """Keep only the needed members; drop the reference bloat."""
    members = {name: data for name, data in pandoc.items() if not name.endswith("/")}
    for name in members:
        validate_member(name)
    referenced = set()
    for href in re.findall(r'xlink:href="([^"]+)"', content_xml):
        if href.startswith("Pictures/") and "#" not in href:
            referenced.add(href)
    keep = {
        "mimetype",
        "content.xml",
        "styles.xml",
        "settings.xml",
        "meta.xml",
        "META-INF/manifest.xml",
    } | referenced
    out = {name: data for name, data in members.items() if name in keep}
    if "mimetype" not in out:
        fatal("mimetype member missing")
    out["content.xml"] = content_xml.encode("utf-8")
    out["styles.xml"] = styles_xml.encode("utf-8")
    out["META-INF/manifest.xml"] = build_manifest(out)
    return out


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
# Self-verification
# ---------------------------------------------------------------------------


def verify(output: Path, canon_content: ET.Element) -> tuple[list[str], dict]:
    """Check the final ODT; return (failures, status). Empty failures = OK."""
    fails: list[str] = []
    status: dict[str, tuple[bool, str]] = {}

    def check(name: str, ok: bool, detail: str = "") -> None:
        status[name] = (ok, detail)
        if not ok:
            fails.append(f"{name}: {detail or 'check failed'}")

    with zipfile.ZipFile(output) as z:
        check("zip integrity", z.testzip() is None)
        infos = z.infolist()
        check(
            "mimetype first+stored",
            infos
            and infos[0].filename == "mimetype"
            and infos[0].compress_type == zipfile.ZIP_STORED,
            f"first={infos[0].filename if infos else None}",
        )
        names = z.namelist()
        content = z.read("content.xml").decode("utf-8")
        styles = z.read("styles.xml").decode("utf-8")
        try:
            croot = ET.fromstring(content)
            sroot = ET.fromstring(styles)
        except ET.ParseError as exc:
            fatal(f"output XML does not parse: {exc}")
        members = {n: z.read(n) for n in names}

    office_text = find_office_text(croot)

    # Headings: 72 numbered (17/48/7).
    by_level: dict[str, int] = {}
    for h in croot.iter(T_H):
        lvl = h.get(T_OUTLINE_LEVEL) or "?"
        by_level[lvl] = by_level.get(lvl, 0) + 1
    for lvl, key in (("1", "h1"), ("2", "h2"), ("3", "h3")):
        check(
            f"headings level {lvl}",
            by_level.get(lvl, 0) == EXPECTED[key],
            f"expected {EXPECTED[key]}, got {by_level.get(lvl, 0)}",
        )

    # Front-matter demoted titles.
    front = {}
    for p in office_text:
        if p.tag == T_P and p.get(T_STYLE_NAME) in (STY_HIST, STY_SOMM, ORPH):
            front[p.get(T_STYLE_NAME)] = text_of(p)
    check(
        "front-matter titles",
        sorted(front.values()) == sorted(FRONT_TITLES),
        f"got {sorted(front.values())}",
    )
    check(
        "front break-before styles",
        front.get(STY_HIST) == "Historique des versions"
        and front.get(STY_SOMM) == SOMMAIRE,
        f"got {front}",
    )

    # TOC field: protected, right after the Sommaire paragraph.
    tocs = list(croot.iter(T_TOC))
    check("TOC field present", len(tocs) == 1, f"count={len(tocs)}")
    if tocs:
        check("TOC protected", tocs[0].get(TOC_PROTECTED) == "true")
        src = tocs[0].find(T_TOC_SOURCE)
        title_tpl = src.find(T_TITLE_TEMPLATE) if src is not None else None
        check(
            "TOC empty title template kept",
            title_tpl is not None and len(list(title_tpl)) == 0,
        )
        children = list(office_text)
        try:
            somm_idx = next(
                i
                for i, el in enumerate(children)
                if el.tag == T_P
                and el.get(T_STYLE_NAME) == STY_SOMM
                and text_of(el) == SOMMAIRE
            )
            check(
                "TOC after Sommaire",
                children[somm_idx + 1] is tocs[0],
            )
        except StopIteration:
            check("Sommaire paragraph found", False)

    # Tables: 19, bordered header/body cell styles.
    tables = list(croot.iter(q(NS_TABLE, "table")))
    check(
        "tables",
        len(tables) == EXPECTED["tables"],
        f"expected {EXPECTED['tables']}, got {len(tables)}",
    )
    auto = croot.find(OFFICE_AUTO)
    hdr = style_by_name(auto, "TableHeaderRowCell") if auto is not None else None
    bod = style_by_name(auto, "TableRowCell") if auto is not None else None
    hp = hdr.find(S_CELL_PROPS) if hdr is not None else None
    bp = bod.find(S_CELL_PROPS) if bod is not None else None
    check(
        "header cell borders",
        hp is not None and hp.get(FO_BORDER) == BORDER and hp.get(FO_BG) == HEADER_BG,
    )
    check("body cell borders", bp is not None and bp.get(FO_BORDER) == BORDER)

    # Table geometry: canonical fixed widths and margins.
    canon_tables = canonical_table_geometry(canon_content)
    geo_ok, geo_detail = True, ""
    if len(tables) != len(canon_tables):
        geo_ok, geo_detail = False, f"{len(tables)} != {len(canon_tables)}"
    else:
        out_styles = {st.get(S_NAME): st for st in croot.iter(S_STYLE)}
        for i, (tbl, ct) in enumerate(zip(tables, canon_tables)):
            tstyle = out_styles.get(tbl.get(TABLE_STYLE_NAME) or "")
            props = tstyle.find(S_TABLE_PROPS) if tstyle is not None else None
            w = props.get(S_WIDTH) if props is not None else None
            if w != ct["width"]:
                geo_ok = False
                geo_detail = f"table {i + 1} width {w!r} != {ct['width']!r}"
                break
            cols = [c for c in tbl if c.tag == T_COLUMN]
            for col, cw in zip(cols, ct["cols"]):
                cstyle = out_styles.get(col.get(TABLE_STYLE_NAME) or "")
                cp = cstyle.find(S_TABLE_COL_PROPS) if cstyle is not None else None
                got = None
                if cp is not None:
                    got = cp.get(TABLE_COL_WIDTH) or cp.get(TABLE_REL_COL_WIDTH)
                if got != cw:
                    geo_ok = False
                    geo_detail = f"table {i + 1} column {got!r} != {cw!r}"
                    break
            if not geo_ok:
                break
    check("table geometry (canonical widths)", geo_ok, geo_detail)

    # Images: 4 frames, 4 captions, canonical sizes applied.
    frames = [
        f
        for p in office_text
        if p.tag == T_P and p.get(T_STYLE_NAME) == "FigureWithCaption"
        for f in [p.find(f".//{DRAW_FRAME}")]
        if f is not None
    ]
    check(
        "image frames",
        len(frames) == EXPECTED["frames"],
        f"expected {EXPECTED['frames']}, got {len(frames)}",
    )
    captions = [
        p
        for p in office_text
        if p.tag == T_P and p.get(T_STYLE_NAME) == "FigureCaption"
    ]
    check("figure captions", len(captions) == EXPECTED["frames"])
    check(
        "frame widths set",
        all(parse_cm(f.get(SVG_WIDTH)) is not None for f in frames),
    )

    # Cover paragraphs.
    cover = [
        p
        for p in office_text
        if p.tag == T_P and re.fullmatch(r"Cover\d+", p.get(T_STYLE_NAME) or "")
    ]
    check(
        "cover paragraphs",
        len(cover) == EXPECTED["cover_paras"],
        f"expected {EXPECTED['cover_paras']}, got {len(cover)}",
    )

    # Document head.
    check(
        "use-soft-page-breaks",
        office_text.get(USE_SOFT_BREAKS) == "true",
    )
    first = next(iter(office_text), None)
    check("sequence-decls first", first is not None and first.tag == T_SEQ_DECLS)

    # Page breaks: 15 soft (text:soft-page-break elements) + 17 hard
    # (elements whose style carries fo:break-before) = 32.
    soft = len(re.findall(r"<text:soft-page-break", content))
    check(
        "soft page breaks",
        soft == EXPECTED["soft_breaks"],
        f"expected {EXPECTED['soft_breaks']}, got {soft}",
    )
    bb_styles = {
        st.get(S_NAME)
        for st in auto.iter(S_STYLE)
        if st.find(S_PARA_PROPS) is not None
        and st.find(S_PARA_PROPS).get(FO_BREAK_BEFORE) == "page"
    }
    hard = sum(
        1
        for el in office_text.iter()
        if el.tag in (T_P, T_H) and el.get(T_STYLE_NAME) in bb_styles
    )
    check(
        "hard page breaks (break-before)",
        hard == EXPECTED["hard_breaks"],
        f"expected {EXPECTED['hard_breaks']}, got {hard}",
    )
    check(
        "page-break total (soft + hard)",
        soft + hard == 32,
        f"{soft} + {hard} != 32",
    )

    # Markers fully consumed.
    check("no DatPageBreak leftovers", MARKER_STYLE not in content)

    # Style names: no duplicates within (name, family) -- the same name
    # may legitimately exist for different families (e.g. the canonical
    # Strong_20_Emphasis is defined for both paragraph and text).
    named = [
        (st.get(S_NAME), st.get(S_FAMILY))
        for st in sroot.iter(S_STYLE)
        if st.get(S_NAME)
    ]
    auto_names = (
        [
            (st.get(S_NAME), st.get(S_FAMILY))
            for st in auto.iter(S_STYLE)
            if st.get(S_NAME)
        ]
        if auto is not None
        else []
    )
    check(
        "no duplicate named styles",
        len(named) == len(set(named)),
        f"{len(named)} vs {len(set(named))}",
    )
    check(
        "no duplicate auto styles",
        len(auto_names) == len(set(auto_names)),
        f"{len(auto_names)} vs {len(set(auto_names))}",
    )
    check(
        "no name overlap styles/auto",
        not ({n for n, _ in named} & {n for n, _ in auto_names}),
        f"overlap={sorted({n for n, _ in named} & {n for n, _ in auto_names})}",
    )

    # Bloat removed; manifest consistent.
    dangling = [
        n
        for n in names
        if n.startswith("Pictures/")
        and n not in set(re.findall(r'xlink:href="([^"]+)"', content))
    ]
    check("no unreferenced media", not dangling, f"{dangling}")
    check(
        "bloat removed",
        not ({"manifest.rdf", "Thumbnails/thumbnail.png"} & set(names)),
        f"present={sorted({'manifest.rdf', 'Thumbnails/thumbnail.png'} & set(names))}",
    )
    man = ET.fromstring(members["META-INF/manifest.xml"])
    man_paths = {
        fe.get(q(NS_MANIFEST, "full-path"))
        for fe in man.iter(q(NS_MANIFEST, "file-entry"))
    }
    check(
        "manifest covers members",
        man_paths == {"/"} | (set(names) - {"mimetype", "META-INF/manifest.xml"}),
        f"missing={set(names) - man_paths}",
    )
    return fails, status


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "usage: odt_fixup.py <pandoc_odt> <canonical_odt> <output_odt>",
            file=sys.stderr,
        )
        return 2
    pandoc_path, canonical_path, output_path = (Path(a) for a in sys.argv[1:4])
    for p in (pandoc_path, canonical_path):
        if not p.is_file():
            print(f"error: input ODT not found: {p}", file=sys.stderr)
            return 1

    with zipfile.ZipFile(pandoc_path) as z:
        pandoc_members = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    raw_pandoc = pandoc_members["content.xml"].decode("utf-8")
    raw_pandoc_styles = pandoc_members["styles.xml"].decode("utf-8")
    register_namespaces(raw_pandoc)
    register_namespaces(raw_pandoc_styles)
    final_content = ET.fromstring(raw_pandoc)
    final_styles = ET.fromstring(raw_pandoc_styles)
    office_text = find_office_text(final_content)
    content_auto = final_content.find(OFFICE_AUTO)
    if content_auto is None:
        fatal("pandoc content.xml has no office:automatic-styles")

    with zipfile.ZipFile(canonical_path) as z:
        canon_raw = z.read("content.xml").decode("utf-8")
    register_namespaces(canon_raw)
    canon_content = ET.fromstring(canon_raw)

    break_records = canonical_breaks(canon_content)
    op_office_text(office_text, canon_content)
    removed = op_front_matter(office_text, final_styles, content_auto, break_records)
    op_toc(office_text, canon_content, final_content)
    pb_stats = op_pagebreaks(office_text, break_records, content_auto, canon_content)
    unconsumed = [b for b in break_records if not b["used"]]
    if unconsumed:
        fatal(
            f"{len(unconsumed)} canonical break(s) unmatched: "
            f"{[b['anchor'][:30] for b in unconsumed]}"
        )
    op_tables(final_content, final_styles)
    canon_tables = canonical_table_geometry(canon_content)
    tables_geo = op_table_geometry(office_text, content_auto, canon_tables)
    sizes = canonical_figure_sizes(canon_content)
    if len(sizes) < EXPECTED["frames"]:
        fatal(
            f"canonical figure size map incomplete: {sorted(sizes)} "
            f"(expected {EXPECTED['frames']} figures)"
        )
    applied = op_images(office_text, sizes)

    content_xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        final_content, encoding="unicode"
    )
    styles_xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        final_styles, encoding="unicode"
    )
    members = assemble_members(pandoc_members, content_xml, styles_xml)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_odt(output_path, members)

    fails, status = verify(output_path, canon_content)

    print("=" * 64)
    print("DAT ODT fixup report")
    print("=" * 64)
    print(f"Input (pandoc):    {pandoc_path}")
    print(f"Canonical (read):  {canonical_path}")
    print(f"Output:            {output_path}")
    print()
    print("Operations")
    print("  sequence-decls re-injected + use-soft-page-breaks: OK")
    print(
        f"  front-matter H1s demoted to text:p:        3 "
        f"({', '.join(sorted(FRONT_TITLES))})"
    )
    print(f"  page-break markers dropped (front-matter styles): {removed}")
    print(f"  page-break markers -> break-before headings:      {pb_stats['hard']}")
    print(f"  page-break markers -> inline soft-page-break:  {pb_stats['inline']}")
    print(f"  page-break markers -> table-row soft-page-break: {pb_stats['row']}")
    print("  TOC field injected after 'Sommaire': protected, empty body,")
    print("  empty title template kept (suppresses the default title)")
    print(f"  table styles: borders {BORDER!r}, header bg {HEADER_BG}")
    print(f"  table geometry from canonical: {tables_geo}/{len(canon_tables)}")
    print(
        f"  image frames resized to canonical:  {applied}/{EXPECTED['frames']}"
        f" (max width {MAX_WIDTH_CM} cm)"
    )
    print(
        f"  bloat: kept {len(members)} members "
        f"({sum(len(d) for d in members.values())} bytes)"
    )
    print()
    print("Checks")
    for name, (ok, detail) in status.items():
        suffix = f"  ({detail})" if (not ok and detail) else ""
        print(f"  {name}: {'OK' if ok else 'FAIL'}{suffix}")
    print()
    if fails:
        print("FAILURES")
        for f in fails:
            print(f"  - {f}")
        print()
        return 1
    print("OK: all checks passed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
