"""Extract a language DAT ODT template into Markdown sources and images.

This is the ODT -> Markdown step of the DAT (Dossier d'Architecture
Technique) build pipeline. It reads the single shared canonical ODT
template (``docs/certification/DAT_Saphir_original.odt``) and extracts, for
one language, the Markdown sources and the embedded images into
``docs/certification/<language>/source/``.

Usage (from the repository root)::

    python3 docs/certification/build/odt_extract.py french

The language name is the directory name under ``docs/certification/``
(e.g. ``french`` today, ``english`` later). The tooling is
language-agnostic: every count, check and file name is derived from the
document itself, so the same script serves every language.

What is produced
----------------
``<language>/source/`` contains:

* ``00-front.md`` -- the front matter: cover paragraphs (each kept as a
  pandoc ``::: {custom-style="CoverN"}`` div so the ODT generator can restore
  the exact template style), the unnumbered H1 sections ("Historique des
  versions" + version table, "Avertissement...", "Sommaire").
* ``NN-<slug>.md`` -- one file per numbered H1 chapter (e.g.
  ``01-objet-du-document.md``, ``17-references.md``).
* ``images/`` -- the embedded PNG figures, named from their caption.

Markdown conventions (supported subset, nothing else is emitted)
-----------------------------------------------------------------
* Headings with explicit numbers: ``# 1. Titre`` / ``## 2.1 Titre`` /
  ``### 3.2.1 Titre`` (front-matter H1s are unnumbered).
* Plain paragraphs, pipe tables, ``- `` bullet lists (2-space nesting),
  fenced code blocks (``json`` or ``text``), ``![alt](images/x.png)``
  images whose alt text is the full "Figure N — ..." caption,
  page-break markers (``DatPageBreak`` custom-style divs, see *Page
  breaks*) and the cover custom-style divs.
* Inline emphasis only: ``**bold**``, ``*italic*``, ``***both***``,
  `` `mono` ``.

Heading numbering
-----------------
In the ODT the chapter numbers are *automatic* (list style
``Numbering 123`` attached to the heading styles); the heading text itself
is unnumbered. The protected table-of-contents field of the ODT holds the
exact rendered numbering, and it is used as ground truth: the extractor
recomputes the numbering by walking the ``text:h`` elements in document
order (per-level counters) and **asserts that every computed
"number + title" matches the corresponding TOC entry** (hard failure
otherwise). The emitted Markdown headings therefore carry the explicit
number, which is the source of truth for the body's literal
"section N.M" cross-references. The ODT generator (a separate task)
strips the number before emission, because numbering is automatic in the
ODT.

Page breaks
-----------
* ``text:soft-page-break`` elements and paragraphs whose style chain sets
  ``fo:break-before="page"`` produce a page-break marker at that position,
  emitted as a pandoc custom-style div::

      ::: {custom-style="DatPageBreak"}
      PAGEBREAK
      :::

  (the ``PAGEBREAK`` line is a sentinel: an *empty* div is dropped by
  pandoc, and a div with content survives as
  ``text:p text:style-name="DatPageBreak"``). A break at the start of a
  block is emitted before the block; a break in the middle of a paragraph
  splits it into two paragraphs with the marker between; a break inside a
  table or at an image/caption boundary cannot be represented exactly and
  is approximated (marker after the block) with a warning.

  The marker form is a pandoc 3.1.3 limitation, verified empirically: the
  ODT writer DROPS raw ODF content (both ``RawBlock`` and ``RawInline``,
  fenced as `````{=odt}``` or `````{=odftext}``` -- the raw blocks are
  parsed into the AST but never written) as well as HTML comments, so no
  raw XML can be carried through the Markdown. ``odt_fixup.py`` matches
  every ``DatPageBreak`` paragraph 1:1 against the canonical break
  inventory (hard ``fo:break-before`` styles and
  ``text:soft-page-break`` elements, by anchor text) and materializes it
  with the canonical mechanism; the derived template carries the
  ``DatPageBreak`` style.

Self-verification
-----------------
The script hard-fails (non-zero exit) when: the TOC is missing, the
heading count differs from the TOC entry count, any computed heading
number/title mismatches its TOC entry, an image cannot be copied, a
covered-cell merge is found, or the normalized text coverage of the
Markdown output over the ODT body (TOC field excluded) drops below 98 %.
A full report (per-file summary + warnings) is printed on success.

Security constraints (SEC-104, build package security audit)
------------------------------------------------------------
* **Trust boundary**: the ODT template and the Markdown sources are
  *trusted internal certification artifacts*. Never run this pipeline on
  externally-sourced documents.
* **zipfile**: when copying image members out of the ODT, every member
  path is validated (no absolute paths, no ``..`` traversal) and only
  written under ``source/images/``.
* **XML parsing**: only the stdlib ``xml.etree.ElementTree`` default
  parser is used; it does not resolve external entities. No external
  entity handling is added.
* **Subprocess**: this script spawns no subprocess. Any future subprocess
  use in the build package must use argument lists (no ``shell=True``,
  no ``os.system``).
* **No network access, no secrets**: the script is stdlib-only.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# ODF namespaces
# ---------------------------------------------------------------------------

NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
NS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
NS_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
NS_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
NS_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
NS_XLINK = "http://www.w3.org/1999/xlink"


def q(ns: str, local: str) -> str:
    """Build a Clark-notation qualified name."""
    return f"{{{ns}}}{local}"


# text:*
T_P = q(NS_TEXT, "p")
T_H = q(NS_TEXT, "h")
T_LIST = q(NS_TEXT, "list")
T_LIST_ITEM = q(NS_TEXT, "list-item")
T_SPAN = q(NS_TEXT, "span")
T_S = q(NS_TEXT, "s")
T_TAB = q(NS_TEXT, "tab")
T_LINE_BREAK = q(NS_TEXT, "line-break")
T_SOFT_BREAK = q(NS_TEXT, "soft-page-break")
T_BM_START = q(NS_TEXT, "bookmark-start")
T_BM_END = q(NS_TEXT, "bookmark-end")
T_TOC = q(NS_TEXT, "table-of-content")
T_INDEX_BODY = q(NS_TEXT, "index-body")
T_SEQUENCE_DECLS = q(NS_TEXT, "sequence-decls")
T_STYLE_NAME = q(NS_TEXT, "style-name")
T_OUTLINE_LEVEL = q(NS_TEXT, "outline-level")
T_C = q(NS_TEXT, "c")

# table:*
T_TABLE = q(NS_TABLE, "table")
T_TABLE_ROW = q(NS_TABLE, "table-row")
T_TABLE_HEADER_ROWS = q(NS_TABLE, "table-header-rows")
T_TABLE_CELL = q(NS_TABLE, "table-cell")
T_COVERED_CELL = q(NS_TABLE, "covered-table-cell")
T_TABLE_COLUMN = q(NS_TABLE, "table-column")
TABLE_NAME = q(NS_TABLE, "name")

# draw:* / xlink:*
D_FRAME = q(NS_DRAW, "frame")
D_IMAGE = q(NS_DRAW, "image")
D_MIME_TYPE = q(NS_DRAW, "mime-type")
XLINK_HREF = q(NS_XLINK, "href")

# style:*
S_STYLE = q(NS_STYLE, "style")
S_NAME = q(NS_STYLE, "name")
S_PARENT = q(NS_STYLE, "parent-style-name")
S_FAMILY = q(NS_STYLE, "family")
S_PARA_PROPS = q(NS_STYLE, "paragraph-properties")
S_TEXT_PROPS = q(NS_STYLE, "text-properties")
S_FONT_FACE = q(NS_STYLE, "font-face")
S_FONT_NAME = q(NS_STYLE, "font-name")
S_FONT_FAMILY = q(NS_STYLE, "font-family")
FO_BREAK_BEFORE = q(NS_FO, "break-before")
FO_FONT_WEIGHT = q(NS_FO, "font-weight")
FO_FONT_STYLE = q(NS_FO, "font-style")
FO_COLOR = q(NS_FO, "color")
FO_FONT_SIZE = q(NS_FO, "font-size")
FO_FONT_NAME = q(NS_FO, "font-name")
FO_FONT_FAMILY = q(NS_FO, "font-family")

# office:*
OFFICE_BODY = q(NS_OFFICE, "body")
OFFICE_TEXT = q(NS_OFFICE, "text")
OFFICE_AUTOMATIC_STYLES = q(NS_OFFICE, "automatic-styles")
OFFICE_STYLES = q(NS_OFFICE, "styles")
OFFICE_FONT_FACE_DECLS = q(NS_OFFICE, "font-face-decls")

# pandoc 3.1.3 drops HTML comments and raw ODF blocks from ODT output, so
# page breaks are carried by a custom-style div with a sentinel line (an
# empty div would be dropped). odt_fixup.py turns the resulting
# DatPageBreak paragraphs into soft-page-break paragraphs.
PAGE_BREAK_DIV = [
    '::: {custom-style="DatPageBreak"}',
    "PAGEBREAK",
    ":::",
]
COVERAGE_THRESHOLD = 0.98


class Failure(Exception):
    """Hard extraction failure (reported, then non-zero exit)."""


def fatal(message: str) -> None:
    raise Failure(message)


# ---------------------------------------------------------------------------
# Text normalization helpers
# ---------------------------------------------------------------------------


def norm(s: str) -> str:
    """Normalize text for comparisons: NFKC, folded quotes, single spaces."""
    s = unicodedata.normalize("NFKC", s)
    for src, dst in (
        ("\u2018", "'"),
        ("\u2019", "'"),
        ("\u00ab", '"'),
        ("\u00bb", '"'),
        ("\u201c", '"'),
        ("\u201d", '"'),
    ):
        s = s.replace(src, dst)
    return re.sub(r"\s+", " ", s).strip()


def slugify(s: str) -> str:
    """File-name slug: lowercase, accents folded, separators collapsed.

    e.g. "Figure 1 — Vue d'ensemble" -> "figure-1-vue-d-ensemble".
    """
    s = unicodedata.normalize("NFKD", s).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def word_counter(s: str) -> Counter:
    """Word multiset of a normalized text (Unicode word characters)."""
    return Counter(re.findall(r"\w+", norm(s), re.UNICODE))


# ---------------------------------------------------------------------------
# Style resolution
# ---------------------------------------------------------------------------


@dataclass
class SpanProps:
    """Resolved properties of a character (span) style."""

    bold: bool = False
    italic: bool = False
    mono: bool = False
    color: str | None = None
    size: str | None = None
    rsid: bool = False

    @property
    def lost(self) -> str:
        """Description of the visual properties Markdown cannot carry."""
        parts = []
        if self.color:
            parts.append(f"color {self.color}")
        if self.size:
            parts.append(f"size {self.size}")
        if self.rsid and not (self.color or self.size):
            parts.append("rsid only")
        return ", ".join(parts)


class StyleTable:
    """Style hierarchy shared by styles.xml (named) and content.xml (auto)."""

    def __init__(self, content_root: ET.Element, styles_root: ET.Element) -> None:
        self._styles: dict[str, list[ET.Element]] = {}
        self._parents: dict[str, str] = {}
        self._font_faces: dict[str, str] = {}
        for container in (
            content_root.find(OFFICE_AUTOMATIC_STYLES),
            styles_root.find(OFFICE_STYLES),
        ):
            if container is None:
                continue
            for el in container.findall(S_STYLE):
                name = el.get(S_NAME)
                if name is None:
                    continue
                self._styles.setdefault(name, []).append(el)
                parent = el.get(S_PARENT)
                if parent:
                    self._parents.setdefault(name, parent)
        for root_el in (content_root, styles_root):
            decls = root_el.find(OFFICE_FONT_FACE_DECLS)
            if decls is None:
                continue
            for f in decls.findall(S_FONT_FACE):
                name = f.get(S_NAME)
                family = f.get(FO_FONT_FAMILY)
                if name and family:
                    self._font_faces[name] = family

    def chain(self, name: str | None) -> list[str]:
        """Style name followed by its ancestors (parent chain)."""
        out: list[str] = []
        seen: set[str] = set()
        cur = name
        while cur and cur not in seen:
            out.append(cur)
            seen.add(cur)
            cur = self._parents.get(cur)
        return out

    def _by_family(self, name: str, family: str) -> ET.Element | None:
        for el in self._styles.get(name, []):
            if el.get(S_FAMILY) == family:
                return el
        return None

    def _is_monospace(self, attrs: dict, font_face: str | None) -> bool:
        """True when the font (family, font-face decl, or font name) is Consolas.

        LibreOffice writes ``style:font-name`` (not ``fo:font-name``), so
        both namespaces are checked.
        """
        candidates = (
            attrs.get(FO_FONT_FAMILY),
            attrs.get(S_FONT_FAMILY),
            font_face,
            attrs.get(FO_FONT_NAME),
            attrs.get(S_FONT_NAME),
        )
        for f in candidates:
            if f and "consolas" in f.lower():
                return True
        return False

    def span_props(self, name: str | None) -> SpanProps:
        """Resolve a character style (chain walk; T# styles have no parent)."""
        if not name:
            fatal("text:span without a text:style-name")
        if self._by_family(name, "text") is None:
            fatal(f"span style '{name}' not found or not a character style")
        props = SpanProps()
        for sname in self.chain(name):
            el = self._by_family(sname, "text")
            if el is None:
                continue
            for child in el:
                if child.tag != S_TEXT_PROPS:
                    continue
                if child.get(FO_FONT_WEIGHT) == "bold":
                    props.bold = True
                if child.get(FO_FONT_STYLE) == "italic":
                    props.italic = True
                font_name = child.get(S_FONT_NAME) or child.get(FO_FONT_NAME) or ""
                font_face = self._font_faces.get(font_name)
                if self._is_monospace(child.attrib, font_face):
                    props.mono = True
                if child.get(FO_COLOR):
                    props.color = child.get(FO_COLOR)
                if child.get(FO_FONT_SIZE):
                    props.size = child.get(FO_FONT_SIZE)
                if any(k.split("}")[-1] == "rsid" for k in child.attrib):
                    props.rsid = True
        return props

    def _para_props(self, name: str) -> tuple[dict, dict]:
        el = self._by_family(name, "paragraph")
        text_props: dict = {}
        para_props: dict = {}
        font_face: str | None = None
        if el is not None:
            for child in el:
                if child.tag == S_TEXT_PROPS:
                    text_props = dict(child.attrib)
                    font_name = child.attrib.get(S_FONT_NAME) or child.attrib.get(
                        FO_FONT_NAME
                    )
                    font_face = self._font_faces.get(font_name or "")
                elif child.tag == S_PARA_PROPS:
                    para_props = dict(child.attrib)
        return (
            {**text_props, "_font_face": font_face},
            para_props,
        )

    def mono_para(self, name: str | None) -> bool:
        """True when the paragraph style chain carries a monospace font."""
        if not name:
            return False
        for sname in self.chain(name):
            text_props, _ = self._para_props(sname)
            if self._is_monospace(text_props, text_props.pop("_font_face", None)):
                return True
        return False

    def break_before_page(self, name: str | None) -> bool:
        """True when the paragraph style chain sets fo:break-before="page"."""
        if not name:
            return False
        for sname in self.chain(name):
            _, para_props = self._para_props(sname)
            if para_props.get(FO_BREAK_BEFORE) == "page":
                return True
        return False

    def is_unnumbered_h1(self, name: str | None) -> bool:
        """True for a paragraph style reaching the Heading 1 / Titre chain.

        This detects the unnumbered front-matter H1 paragraphs (e.g.
        "Historique des versions"). TOC entry styles (Contents_20_*) are
        excluded.
        """
        if not name:
            return False
        chain = self.chain(name)
        if any(n.startswith("Contents_20_") for n in chain):
            return False
        return "Heading_20_1" in chain


# ---------------------------------------------------------------------------
# Token-level content extraction
# ---------------------------------------------------------------------------


Token = str | ET.Element


def tokenize(el: ET.Element) -> list[Token]:
    """Flatten an element into a token stream (str text + child elements)."""
    toks: list[Token] = []
    if el.text:
        toks.append(el.text)
    for child in el:
        toks.append(child)
        if child.tail:
            toks.append(child.tail)
    return toks


def split_on_breaks(toks: list[Token]) -> list[list[Token]]:
    """Split a token stream into segments at each soft page break."""
    segments: list[list[Token]] = []
    current: list[Token] = []
    for tok in toks:
        if isinstance(tok, ET.Element) and tok.tag == T_SOFT_BREAK:
            segments.append(current)
            current = []
        else:
            current.append(tok)
    segments.append(current)
    return segments


def has_soft_break(toks: list[Token]) -> bool:
    return any(isinstance(t, ET.Element) and t.tag == T_SOFT_BREAK for t in toks)


def drop_soft_breaks(toks: list[Token]) -> list[Token]:
    return [
        t for t in toks if not (isinstance(t, ET.Element) and t.tag == T_SOFT_BREAK)
    ]


class Warnings:
    """Collected non-fatal warnings, deduplicated with occurrence counts."""

    def __init__(self) -> None:
        self._counts: Counter = Counter()
        self._order: list[str] = []

    def add(self, message: str) -> None:
        if not self._counts[message]:
            self._order.append(message)
        self._counts[message] += 1

    def lines(self) -> list[str]:
        return [f"{msg} (x{n})" if n > 1 else msg for msg, n in self._counts.items()]


class Emitter:
    """Walks the ODT body in document order and emits Markdown blocks."""

    def __init__(
        self,
        styles: StyleTable,
        zf: zipfile.ZipFile,
        out_dir: Path,
        parent_of: dict[ET.Element, ET.Element],
        warnings: Warnings,
    ) -> None:
        self.styles = styles
        self.zf = zf
        self.out_dir = out_dir
        self.parent_of = parent_of
        self.warnings = warnings
        self.files: dict[str, list[tuple[str, list[str]]]] = {}
        self.fstats: dict[str, FileStats] = {}
        self.current: str | None = None
        self.cover_mode = True
        self.counter = [0, 0, 0]
        self.code_lines: list[str] | None = None
        self.processed: set[int] = set()
        self.stats = Stats()

    # -- block emission ----------------------------------------------------

    def emit_block(self, kind: str, lines: list[str]) -> None:
        if self.current is None:
            self.current = "00-front.md"
        self.files.setdefault(self.current, []).append((kind, lines))
        fs = self.fstats.setdefault(self.current, FileStats())
        fs.lines += len(lines)
        fs.words += sum(len(line.split()) for line in lines)
        if kind == "heading":
            fs.headings += 1
        elif kind == "table":
            fs.tables += 1
        elif kind == "image":
            fs.images += 1

    def emit_pagebreak(self, soft: bool) -> None:
        self.emit_block("pagebreak", list(PAGE_BREAK_DIV))
        if soft:
            self.stats.soft_breaks += 1
        else:
            self.stats.hard_breaks += 1

    def emit_list_line(self, line: str) -> None:
        if self.current is not None and self.files.get(self.current):
            kind, lines = self.files[self.current][-1]
            if kind == "list":
                lines.append(line)
                self.fstats[self.current].lines += 1
                self.fstats[self.current].words += len(line.split())
                self.stats.bullet_items += 1
                return
        self.stats.bullet_items += 1
        self.emit_block("list", [line])

    def warn(self, message: str) -> None:
        self.warnings.add(message)

    def cover_style(self, style: str) -> str:
        """Map a cover paragraph style (P1..P15) to its Cover# alias.

        The pandoc reference template (prepare_template.py) carries the
        cover styles under the names ``Cover1``..``Cover15`` because the
        raw names ``P1``..``P6`` collide with pandoc's own auto-styles.
        Non-cover styles are returned unchanged.
        """
        m = re.fullmatch(r"P(\d+)", style)
        if m and 1 <= int(m.group(1)) <= 15:
            return f"Cover{m.group(1)}"
        return style

    # -- code blocks ---------------------------------------------------------

    def flush_code(self) -> None:
        if self.code_lines is None:
            return
        lines = self.code_lines
        self.code_lines = None
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return
        first = next((line for line in lines if line.strip()), "")
        lang = "json" if first.lstrip().startswith(("{", "[")) else "text"
        self.emit_block("code", ["```" + lang, *lines, "```"])
        self.stats.code_blocks += 1
        self.stats.code_lang[lang] += 1

    def emit_code_segments(self, segments: list[list[Token]]) -> None:
        for i, seg in enumerate(segments):
            if i > 0:
                self.flush_code()
                self.emit_pagebreak(soft=True)
            if self.code_lines is None:
                self.code_lines = []
            self.code_lines.append(self.render_code_line(seg))

    def render_code_line(self, seg: list[Token]) -> str:
        """Render one monospace paragraph.

        Leading ``text:s`` keeps its width (code indentation); inner
        ``text:s`` collapse to one space; trailing ``text:s`` are dropped.
        """
        parts: list[str] = []
        started = False
        for tok in seg:
            if isinstance(tok, str):
                parts.append(tok)
                started = True
            elif tok.tag == T_S:
                count = int(tok.get(T_C) or "1")
                parts.append(" " if started else " " * count)
            elif tok.tag == T_TAB:
                parts.append(" ")
                self.warn("text:tab in a code block replaced by a space")
            elif tok.tag == T_SPAN:
                props = self.styles.span_props(tok.get(T_STYLE_NAME))
                if props.bold or props.italic:
                    self.warn(
                        f"inline emphasis lost inside a code block "
                        f"(span style '{tok.get(T_STYLE_NAME)}')"
                    )
                parts.append(self.render_tokens(drop_soft_breaks(tokenize(tok))))
                started = True
            elif tok.tag in (T_BM_START, T_BM_END):
                continue
            elif tok.tag == T_LINE_BREAK:
                parts.append(" ")
                self.warn("text:line-break in a code block replaced by a space")
            else:
                fatal(f"unsupported inline element in code block: {tok.tag}")
        return "".join(parts).rstrip()

    # -- inline spans --------------------------------------------------------

    def render_span(self, span: ET.Element, in_code: bool, plain: bool) -> str:
        name = span.get(T_STYLE_NAME)
        inner = self.render_tokens(
            drop_soft_breaks(tokenize(span)), plain=plain, in_code=in_code
        )
        if in_code or plain:
            if not plain:
                props = self.styles.span_props(name)
                if props.bold or props.italic:
                    self.warn(
                        f"inline emphasis lost inside a code block "
                        f"(span style '{name}')"
                    )
            return inner
        props = self.styles.span_props(name)
        if props.mono:
            if props.bold or props.italic:
                self.warn(f"emphasis lost inside monospace span (span style '{name}')")
            return f"`{inner}`"
        if props.bold and props.italic:
            markup = "***"
        elif props.bold:
            markup = "**"
        elif props.italic:
            markup = "*"
        else:
            markup = ""
        if markup:
            if props.lost:
                label = {"***": "bold italic", "**": "bold", "*": "italic"}[markup]
                self.warn(
                    f"span style '{name}': visual properties lost "
                    f"({props.lost}) -- emitted as {label}"
                )
            return f"{markup}{inner}{markup}"
        if props.lost:
            self.warn(
                f"span style '{name}': visual properties lost "
                f"({props.lost}) -- emitted as plain text"
            )
        return inner

    def render_tokens(
        self, toks: list[Token], plain: bool = False, in_code: bool = False
    ) -> str:
        """Render a token stream to Markdown text.

        ``plain`` renders spans without any markup (used for image
        captions, which become plain alt text); ``in_code`` flags a
        monospace context so spans are kept verbatim.
        """
        out: list[str] = []
        for tok in toks:
            if isinstance(tok, str):
                out.append(tok)
            elif tok.tag in (T_S, T_TAB):
                out.append(" ")
            elif tok.tag == T_LINE_BREAK:
                out.append(" ")
                self.warn("text:line-break replaced by a space")
            elif tok.tag == T_SPAN:
                out.append(self.render_span(tok, in_code=in_code, plain=plain))
            elif tok.tag in (T_BM_START, T_BM_END):
                continue
            elif tok.tag == T_SOFT_BREAK:
                fatal("unexpected soft page break in inline content")
            else:
                fatal(f"unsupported inline element: {tok.tag}")
        return "".join(out)

    # -- body flow -----------------------------------------------------------

    def walk_body(self, text_el: ET.Element) -> None:
        for child in text_el:
            if child.tag == T_SEQUENCE_DECLS:
                continue
            if id(child) in self.processed:
                continue
            self.walk_block(child)
        self.flush_code()

    def walk_block(self, el: ET.Element) -> None:
        if id(el) in self.processed:
            return
        if el.tag == T_P:
            self.walk_paragraph(el)
        elif el.tag == T_H:
            self.walk_heading(el)
        elif el.tag == T_LIST:
            self.walk_list(el, depth=0, under_bullet=False)
        elif el.tag == T_TABLE:
            self.walk_table(el)
        elif el.tag == T_TOC:
            self.stats.toc_fields += 1
        else:
            fatal(f"unsupported body element: {el.tag}")

    # -- paragraphs ----------------------------------------------------------

    def walk_paragraph(self, p: ET.Element) -> None:
        if id(p) in self.processed:
            return
        style = p.get(T_STYLE_NAME) or ""
        if p.find(".//" + D_FRAME) is not None:
            self.handle_image(p)
            return
        if self.styles.mono_para(style):
            self.emit_code_segments(split_on_breaks(tokenize(p)))
            return
        self.flush_code()
        if self.styles.break_before_page(style):
            self.emit_pagebreak(soft=False)
        if self.styles.is_unnumbered_h1(style):
            self.emit_unnumbered_h1(p, split_on_breaks(tokenize(p)))
            return
        emitted = False
        for i, seg in enumerate(split_on_breaks(tokenize(p))):
            if i > 0:
                self.emit_pagebreak(soft=True)
            text = self.render_tokens(seg)
            if not text.strip():
                continue
            emitted = True
            if self.cover_mode and style:
                self.emit_block(
                    "div",
                    [f'::: {{custom-style="{self.cover_style(style)}"}}', text, ":::"],
                )
            else:
                if self.cover_mode:
                    self.warn(
                        f"cover paragraph without style name: emitted as plain "
                        f"paragraph ({text[:40]}...)"
                    )
                self.emit_block("para", [text])
        if not emitted:
            self.stats.empty_paras += 1

    def emit_unnumbered_h1(self, p: ET.Element, segments: list[list[Token]]) -> None:
        parts: list[str] = []
        for i, seg in enumerate(segments):
            if i > 0:
                self.emit_pagebreak(soft=True)
            text = self.render_tokens(seg).strip()
            if text:
                parts.append(text)
        if not parts:
            fatal("unnumbered H1 paragraph has no text")
        self.cover_mode = False
        self.stats.front_h1 += 1
        self.emit_block("heading", ["# " + " ".join(parts)])

    # -- headings -------------------------------------------------------------

    def walk_heading(self, h: ET.Element) -> None:
        if id(h) in self.processed:
            return
        self.flush_code()
        self.cover_mode = False
        style = h.get(T_STYLE_NAME) or ""
        try:
            level = int(h.get(T_OUTLINE_LEVEL) or "")
        except ValueError:
            fatal(f"heading without a valid text:outline-level: {h.text!r}")
        if level not in (1, 2, 3):
            fatal(f"unsupported heading outline level {level}")
        if level == 1:
            self.counter = [self.counter[0] + 1, 0, 0]
        elif level == 2:
            self.counter[1] += 1
            self.counter[2] = 0
        else:
            self.counter[2] += 1
        number = ".".join(str(c) for c in self.counter[:level])
        if level == 1:
            number += "."
        segments = split_on_breaks(tokenize(h))
        title_parts = [t.strip() for t in (self.render_tokens(seg) for seg in segments)]
        title = " ".join(t for t in title_parts if t)
        if not title:
            fatal("heading has no text")
        if level == 1:
            # Switch to the chapter file first, so the page-break marker
            # that precedes the chapter lands at the top of that file.
            slug = slugify(title)
            if not slug:
                fatal(f"chapter title '{title}' yields an empty slug")
            key = f"{self.counter[0]:02d}-{slug}.md"
            if key in self.files:
                fatal(f"duplicate chapter file name: {key}")
            self.current = key
        if self.styles.break_before_page(style):
            self.emit_pagebreak(soft=False)
        soft_breaks = len(segments) - 1
        if soft_breaks:
            if segments[0] and self.render_tokens(segments[0]).strip():
                self.warn(
                    f"soft page break inside heading '{title}' approximated "
                    f"before the heading"
                )
            for _ in range(soft_breaks):
                self.emit_pagebreak(soft=True)
        self.emit_block("heading", ["#" * level + " " + number + " " + title])
        self.stats.headings_by_level[level] += 1

    # -- lists -----------------------------------------------------------------

    def walk_list(self, lst: ET.Element, depth: int, under_bullet: bool) -> None:
        self.stats.lists += 1
        for item in lst:
            if item.tag != T_LIST_ITEM:
                fatal(f"unsupported child of text:list: {item.tag}")
            self.walk_list_item(item, depth, under_bullet)

    def walk_list_item(self, item: ET.Element, depth: int, under_bullet: bool) -> None:
        children = list(item)
        for child in children:
            if child.tag not in (T_H, T_P, T_LIST, T_TABLE):
                fatal(f"unsupported child of text:list-item: {child.tag}")
        has_direct_h = any(c.tag == T_H for c in children)
        n_paras = sum(1 for c in children if c.tag == T_P)
        if has_direct_h and under_bullet:
            fatal("a heading appears inside a bullet list: unsupported")
        if not has_direct_h and n_paras > 1:
            fatal("a bullet list item contains multiple paragraphs: unsupported")
        # Nesting semantics: a bullet item's nested list is a sub-bullet
        # list (indent one level deeper); a heading item's nested list
        # holds further headings (no indent change); an item with neither
        # a heading nor a paragraph is a transparent wrapper (LibreOffice
        # double- or triple-wraps headings) and passes the context through.
        if has_direct_h:
            child_depth, child_under = depth, False
        elif n_paras:
            child_depth, child_under = depth + 1, True
        else:
            child_depth, child_under = depth, under_bullet
        for child in children:
            if id(child) in self.processed:
                continue
            if child.tag == T_H:
                self.walk_heading(child)
            elif child.tag == T_P:
                if has_direct_h:
                    # Body paragraph attached to a heading list item (the
                    # chapter content may live inside the heading item).
                    self.walk_paragraph(child)
                else:
                    self.emit_bullet(child, depth)
            elif child.tag == T_LIST:
                self.walk_list(child, child_depth, under_bullet=child_under)
            elif child.tag == T_TABLE:
                self.walk_table(child)

    def emit_bullet(self, p: ET.Element, depth: int) -> None:
        self.flush_code()
        indent = "  " * depth
        for i, seg in enumerate(split_on_breaks(tokenize(p))):
            if i > 0:
                self.emit_pagebreak(soft=True)
            text = self.render_tokens(seg)
            if not text.strip():
                continue
            self.emit_list_line(f"{indent}- {text}")

    # -- tables -----------------------------------------------------------------

    def walk_table(self, t: ET.Element) -> None:
        self.flush_code()
        self._break_in_table = False
        rows: list[list[str]] = []
        for child in t:
            if child.tag == T_TABLE_COLUMN:
                continue
            if child.tag == T_TABLE_HEADER_ROWS:
                for row in child:
                    if row.tag != T_TABLE_ROW:
                        fatal(f"unsupported child of table header rows: {row.tag}")
                    rows.append(self.row_cells(row))
            elif child.tag == T_TABLE_ROW:
                rows.append(self.row_cells(child))
            elif child.tag == T_SOFT_BREAK:
                self._break_in_table = True
            else:
                fatal(f"unsupported child of table: {child.tag}")
        if not rows:
            fatal("table has no rows")
        ncol = len(rows[0])
        for cells in rows:
            if len(cells) != ncol:
                fatal("ragged table row (cell count mismatch)")
        # The first row is emitted as the pipe-table header row (the ODT
        # header-rows marker only affects cross-page repetition, which a
        # pipe table cannot express).
        header, *body = rows
        lines = [
            "| " + " | ".join(header) + " |",
            "| " + " | ".join("---" for _ in range(ncol)) + " |",
        ]
        lines += ["| " + " | ".join(cells) + " |" for cells in body]
        self.emit_block("table", lines)
        self.stats.tables += 1
        if self._break_in_table:
            self.emit_pagebreak(soft=True)
            self.warn(
                f"soft page break inside table '{t.get(TABLE_NAME)}' "
                f"approximated after the table"
            )

    def row_cells(self, row: ET.Element) -> list[str]:
        cells = []
        for child in row:
            if child.tag == T_TABLE_CELL:
                cells.append(self.cell_text(child))
            elif child.tag == T_COVERED_CELL:
                fatal("table cell merge (covered-table-cell) found: unsupported")
            else:
                fatal(f"unsupported child of table row: {child.tag}")
        return cells

    def cell_text(self, cell: ET.Element) -> str:
        for child in cell:
            if child.tag != T_P:
                fatal(f"unsupported child of table cell: {child.tag}")
        parts = []
        for p in cell:
            toks = tokenize(p)
            if has_soft_break(toks):
                self._break_in_table = True
            parts.append(self.render_tokens(drop_soft_breaks(toks)).strip())
        text = "<br>".join(part for part in parts if part)
        return text.replace("|", "\\|")

    # -- images -----------------------------------------------------------------

    def handle_image(self, p: ET.Element) -> None:
        self.flush_code()
        img = p.find(".//" + D_IMAGE)
        if img is None:
            fatal("draw:frame without a draw:image child: unsupported")
        href = img.get(XLINK_HREF)
        mime = img.get(D_MIME_TYPE)
        if not href:
            fatal("draw:image without an xlink:href")
        if mime != "image/png":
            fatal(f"unsupported image mime type: {mime!r}")
        parent = self.parent_of.get(p)
        if parent is None:
            fatal("image paragraph has no parent element")
        kids = list(parent)
        idx = kids.index(p)
        if idx + 1 >= len(kids) or kids[idx + 1].tag != T_P:
            fatal("image paragraph is not followed by a caption paragraph")
        caption_el = kids[idx + 1]
        self.processed.add(id(caption_el))
        cap_toks = tokenize(caption_el)
        cap_break = has_soft_break(cap_toks)
        caption = self.render_tokens(drop_soft_breaks(cap_toks), plain=True).strip()
        if not caption:
            fatal("image caption paragraph is empty")
        slug = slugify(caption)
        if not slug:
            fatal(f"image caption '{caption}' yields an empty slug")
        img_break = has_soft_break(tokenize(p))
        self.copy_image(href, slug)
        self.emit_block("image", [f"![{caption}](images/{slug}.png)"])
        self.stats.images += 1
        if img_break or cap_break:
            self.emit_pagebreak(soft=True)
            self.warn(
                f"soft page break at the image/caption boundary of "
                f"'{caption}' approximated after the image line"
            )

    def copy_image(self, href: str, slug: str) -> None:
        """Copy one PNG member out of the ODT into source/images/.

        SEC-104: member paths are validated (no absolute paths, no ``..``
        traversal) and only written under ``source/images/``.
        """
        if href.startswith(("/", "\\")) or "\\" in href:
            fatal(f"invalid image member path: {href!r}")
        parts = href.split("/")
        if any(part in ("", "..") for part in parts):
            fatal(f"invalid image member path (traversal): {href!r}")
        member = "/".join(parts)
        if member not in self.zf.namelist():
            fatal(f"image member not found in ODT: {member!r}")
        data = self.zf.read(member)
        if not data:
            fatal(f"image member is empty: {member!r}")
        images_dir = self.out_dir / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        target = images_dir / (slug + ".png")
        target.write_bytes(data)
        self.stats.images_bytes += len(data)

    # -- file output --------------------------------------------------------------

    def write_files(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        for name, blocks in self.files.items():
            if not blocks:
                continue
            content = "\n\n".join("\n".join(lines) for _, lines in blocks) + "\n"
            (self.out_dir / name).write_text(content, encoding="utf-8")


@dataclass
class FileStats:
    lines: int = 0
    words: int = 0
    headings: int = 0
    tables: int = 0
    images: int = 0


@dataclass
class Stats:
    headings_by_level: Counter = field(default_factory=Counter)
    front_h1: int = 0
    tables: int = 0
    images: int = 0
    images_bytes: int = 0
    lists: int = 0
    bullet_items: int = 0
    code_blocks: int = 0
    code_lang: Counter = field(default_factory=Counter)
    soft_breaks: int = 0
    hard_breaks: int = 0
    empty_paras: int = 0
    toc_fields: int = 0


# ---------------------------------------------------------------------------
# TOC ground truth and numbering validation
# ---------------------------------------------------------------------------


def toc_ids(toc_el: ET.Element) -> set[int]:
    return {id(el) for el in toc_el.iter()}


def extract_toc_entries(toc_el: ET.Element) -> list[str]:
    """Extract the TOC entries ("<number> <title>") in document order."""

    def entry_text(el: ET.Element) -> str:
        out = []
        if el.text:
            out.append(el.text)
        for child in el:
            if child.tag == T_TAB:
                out.append("\t")
            elif child.tag not in (T_BM_START, T_BM_END, T_S, T_SOFT_BREAK):
                out.append(entry_text(child))
            if child.tail:
                out.append(child.tail)
        return "".join(out)

    body = toc_el.find(T_INDEX_BODY)
    if body is None:
        fatal("the table-of-content field has no index-body")
    entries: list[str] = []
    for p in body.iter(T_P):
        raw = entry_text(p)
        entry = raw.partition("\t")[0].strip()
        if entry:
            entries.append(entry)
    if not entries:
        fatal("the table-of-content field holds no entries")
    return entries


def validate_numbering(headings: list[tuple[int, str]], toc_entries: list[str]) -> None:
    """Assert the computed numbering matches the TOC (ground truth)."""
    if len(headings) != len(toc_entries):
        fatal(
            f"heading count ({len(headings)}) does not match the "
            f"TOC entry count ({len(toc_entries)})"
        )
    counters = [0, 0, 0]
    for i, (level, title) in enumerate(headings):
        if level == 1:
            counters = [counters[0] + 1, 0, 0]
        elif level == 2:
            counters[1] += 1
            counters[2] = 0
        else:
            counters[2] += 1
        number = ".".join(str(c) for c in counters[:level])
        if level == 1:
            number += "."
        computed = norm(f"{number} {title}")
        expected = norm(toc_entries[i])
        if computed != expected:
            fatal(
                f"TOC mismatch at entry {i + 1}:\n"
                f"  computed: {computed}\n  toc:      {expected}"
            )


def collect_headings(text_el: ET.Element, skip_ids: set[int]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for h in text_el.iter(T_H):
        if id(h) in skip_ids:
            continue
        try:
            level = int(h.get(T_OUTLINE_LEVEL) or "")
        except ValueError:
            fatal(f"heading without a valid text:outline-level: {h.text!r}")
        # Same whitespace model as the coverage text (text:s / text:tab
        # count as spaces) so the comparison with the TOC is faithful.
        title = odt_body_text(h, frozenset()).strip()
        out.append((level, title))
    return out


# ---------------------------------------------------------------------------
# Text coverage check
# ---------------------------------------------------------------------------


# Block-level elements: a block boundary renders as whitespace in Markdown
# (new line), so the ODT-side text gets a space there too.
BLOCK_TAGS = {
    T_P,
    T_H,
    T_LIST,
    T_LIST_ITEM,
    T_TABLE,
    T_TABLE_ROW,
    T_TABLE_HEADER_ROWS,
    T_TABLE_CELL,
    T_COVERED_CELL,
    T_TABLE_COLUMN,
}


def odt_body_text(text_el: ET.Element, skip_ids: set[int]) -> str:
    """Full body text (TOC field excluded), whitespace modeled like Markdown."""
    parts: list[str] = []

    def rec(el: ET.Element) -> None:
        if id(el) in skip_ids:
            return
        if el.text:
            parts.append(el.text)
        for child in el:
            if id(child) in skip_ids:
                continue
            if child.tag in BLOCK_TAGS:
                parts.append(" ")
            elif child.tag == T_S:
                parts.append(" " * int(child.get(T_C) or "1"))
            elif child.tag == T_TAB:
                parts.append(" ")
            rec(child)
            if child.tail:
                parts.append(child.tail)
            if child.tag in BLOCK_TAGS:
                parts.append(" ")

    rec(text_el)
    return "".join(parts)


def markdown_dir_text(md_dir: Path) -> str:
    parts = []
    for f in sorted(md_dir.glob("*.md")):
        t = f.read_text(encoding="utf-8")
        t = re.sub(r"^:::.*$", "", t, flags=re.MULTILINE)
        t = re.sub(r"^```.*$", "", t, flags=re.MULTILINE)
        t = re.sub(r"^PAGEBREAK$", "", t, flags=re.MULTILINE)
        t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)
        t = re.sub(r"^#{1,6}\s+", "", t, flags=re.MULTILINE)
        t = re.sub(r"^\s*-\s+", "", t, flags=re.MULTILINE)
        t = re.sub(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$", "", t, flags=re.MULTILINE)
        t = t.replace("|", " ").replace("<br>", " ")
        t = t.replace("**", "").replace("*", "").replace("`", "")
        parts.append(t)
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def print_report(
    template: Path,
    language: str,
    out_dir: Path,
    emitter: Emitter,
    toc_count: int,
    coverage: float,
    odt_words: int,
    matched_words: int,
) -> None:
    s = emitter.stats
    lines = []
    add = lines.append
    add("=" * 64)
    add("DAT ODT extraction report")
    add("=" * 64)
    add(f"Template:   {template}")
    add(f"Language:   {language}")
    add(f"Output dir: {out_dir}")
    add("")
    add("Structure")
    add(
        f"  Numbered headings:      {sum(s.headings_by_level.values())} "
        f"(H1: {s.headings_by_level[1]}, H2: {s.headings_by_level[2]}, "
        f"H3: {s.headings_by_level[3]})"
    )
    add(f"  Unnumbered H1 (front):  {s.front_h1}")
    add(f"  TOC entries matched:    {toc_count}/{toc_count}")
    add(f"  Tables:                 {s.tables}")
    add(f"  Images:                 {s.images} (copied: {s.images_bytes} bytes)")
    add(f"  Lists (text:list):      {s.lists}")
    add(f"  Bullet items emitted:   {s.bullet_items}")
    add(
        f"  Code blocks:            {s.code_blocks} "
        f"(json: {s.code_lang['json']}, text: {s.code_lang['text']})"
    )
    add(
        f"  Page-break markers:     {s.soft_breaks + s.hard_breaks} "
        f"(soft: {s.soft_breaks}, hard: {s.hard_breaks})"
    )
    add(f"  Empty paragraphs:       {s.empty_paras}")
    add("")
    add(
        f"Text coverage: {coverage * 100:.1f}%  "
        f"(ODT words: {odt_words}, matched: {matched_words})"
    )
    add("")
    add("Files")
    name_w = max(len(n) for n in emitter.files)
    for name in emitter.files:
        fs = emitter.fstats[name]
        add(
            f"  {name.ljust(name_w)}  lines={fs.lines:4d}  words={fs.words:5d}  "
            f"headings={fs.headings}  tables={fs.tables}  images={fs.images}"
        )
    warnings = emitter.warnings.lines()
    if warnings:
        add("")
        add(f"Warnings ({len(warnings)})")
        for w in warnings:
            add(f"  - {w}")
    add("")
    add("OK: all checks passed")
    print("\n".join(lines))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def run(template: Path, out_dir: Path, language: str) -> None:
    zf = zipfile.ZipFile(template)
    try:
        _run(zf, template, out_dir, language)
    finally:
        zf.close()


def _run(zf: zipfile.ZipFile, template: Path, out_dir: Path, language: str) -> None:
    try:
        content_root = ET.fromstring(zf.read("content.xml"))
        styles_root = ET.fromstring(zf.read("styles.xml"))
    except KeyError as exc:
        fatal(f"ODT member not found: {exc}")

    styles = StyleTable(content_root, styles_root)
    body = content_root.find(OFFICE_BODY)
    text_el = body.find(OFFICE_TEXT) if body is not None else None
    if text_el is None:
        fatal("office:body/office:text not found in content.xml")

    parent_of = {c: p for p in content_root.iter() for c in p}
    warnings = Warnings()
    toc_el = next((el for el in text_el.iter() if el.tag == T_TOC), None)
    if toc_el is None:
        fatal("no table-of-content field found: cannot validate numbering")
    skip_ids = toc_ids(toc_el)
    toc_entries = extract_toc_entries(toc_el)
    headings = collect_headings(text_el, skip_ids)
    if not headings:
        fatal("no numbered headings (text:h) found in the document")
    validate_numbering(headings, toc_entries)

    emitter = Emitter(styles, zf, out_dir, parent_of, warnings)
    emitter.walk_body(text_el)
    emitter.write_files()

    # Text coverage: ODT body (minus TOC field) vs Markdown sources.
    odt_words = word_counter(odt_body_text(text_el, skip_ids))
    md_words = word_counter(markdown_dir_text(out_dir))
    matched = sum((odt_words & md_words).values())
    coverage = matched / sum(odt_words.values()) if odt_words else 1.0
    if coverage < COVERAGE_THRESHOLD:
        fatal(
            f"text coverage {coverage * 100:.1f}% is below the "
            f"{COVERAGE_THRESHOLD * 100:.0f}% threshold"
        )

    print_report(
        template,
        language,
        out_dir,
        emitter,
        len(toc_entries),
        coverage,
        sum(odt_words.values()),
        matched,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract a language DAT ODT into Markdown sources + images."
    )
    parser.add_argument(
        "language",
        help="language directory name under docs/certification/ (e.g. french)",
    )
    args = parser.parse_args(argv)
    # The script lives at <root>/docs/certification/build/odt_extract.py.
    root = Path(__file__).resolve().parents[3]
    template = root / "docs" / "certification" / "DAT_Saphir_original.odt"
    lang_dir = root / "docs" / "certification" / args.language
    out_dir = lang_dir / "source"
    if not template.is_file():
        print(f"error: ODT template not found: {template}", file=sys.stderr)
        return 1
    if not lang_dir.is_dir():
        print(
            f"error: language directory not found: {lang_dir} "
            f"(expected under {root / 'docs' / 'certification'})",
            file=sys.stderr,
        )
        return 1
    try:
        run(template, out_dir, args.language)
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except zipfile.BadZipFile:
        print(f"error: not a valid ODT (zip) file: {template}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
