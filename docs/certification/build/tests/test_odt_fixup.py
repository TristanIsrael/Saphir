"""Unit tests for the pure logic of ``odt_fixup.py``.

Covered here (ElementTree only; no subprocess, no real ODT I/O beyond
``tmp_path``):

- small helpers: ``validate_member``, ``style_by_name``, ``text_of``,
  ``norm_text``, ``parse_cm``
- the canonical break inventory: ``canonical_breaks`` (hard / inline /
  row kinds, TOC soft break skipped)
- the DatPageBreak marker decision logic: ``_match``,
  ``_row_matches``, ``_insert_row_break``, ``_apply_hard_break``,
  ``_inject_soft_break``, ``op_pagebreaks`` (break-before heading,
  inline soft break, table-row soft break, ambiguity failure)
- the front-matter demotion: ``op_front_matter`` (marker drop + break
  consumption)
- table geometry matching: ``canonical_table_geometry`` and
  ``op_table_geometry`` (document order + first-cell text + column
  count; mismatch failures)
- zip assembly: ``build_manifest``, ``assemble_members``, ``write_odt``
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
)


@pytest.fixture
def fix(load_module):
    """The loaded odt_fixup.py module."""
    return load_module("odt_fixup.py")


def content_root(inner: str, auto: str = "") -> ET.Element:
    """Minimal content.xml: automatic styles ``auto`` + body ``inner``."""
    return ET.fromstring(
        f"<office:document-content {NS}>"
        f"<office:automatic-styles>{auto}</office:automatic-styles>"
        f"<office:body><office:text>{inner}</office:text></office:body>"
        f"</office:document-content>"
    )


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_validate_member(self, fix) -> None:
        fix.validate_member("content.xml")  # must not raise
        for bad in ("/abs/path.xml", "C:/win.xml", "a/../../evil.xml"):
            with pytest.raises(fix.Failure, match="member"):
                fix.validate_member(bad)

    def test_style_by_name(self, fix) -> None:
        root = content_root(
            "", auto='<style:style style:name="X"/><style:style style:name="Y"/>'
        )
        assert fix.style_by_name(root, "X") is not None
        assert fix.style_by_name(root, "Z") is None

    def test_text_of_and_norm_text(self, fix) -> None:
        el = ET.fromstring(f"<p {NS}>  a <b>nested</b> c  </p>")
        assert fix.text_of(el) == "a nested c"
        assert fix.norm_text("a\u2019b   c") == "a'b c"

    def test_parse_cm(self, fix) -> None:
        assert fix.parse_cm("15.92cm") == 15.92
        assert fix.parse_cm(None) is None
        assert fix.parse_cm("1.5in") is None
        assert fix.parse_cm("garbage") is None


# ---------------------------------------------------------------------------
# Canonical break inventory
# ---------------------------------------------------------------------------


class TestCanonicalBreaks:
    def test_inventory_kinds_and_anchors(self, fix) -> None:
        root = content_root(
            '<text:h text:style-name="P30" text:outline-level="1">'
            "2. P\u00e9rim\u00e8tre d'application</text:h>"
            '<text:p text:style-name="Text_20_body">'
            "Un texte qui contient <text:soft-page-break/>un saut de page."
            "</text:p>"
            '<text:table-of-content text:protected="true"><text:index-body>'
            "<text:p>entr\u00e9e TOC<text:soft-page-break/></text:p>"
            "</text:index-body></text:table-of-content>"
            "<table:table>"
            "<text:soft-page-break/>"
            "<table:table-row>"
            "<table:table-cell><text:p>ligne table A</text:p></table:table-cell>"
            "<table:table-cell><text:p>d\u00e9tail B</text:p></table:table-cell>"
            "</table:table-row>"
            "</table:table>",
            auto='<style:style style:name="P30" style:family="paragraph">'
            '<style:paragraph-properties fo:break-before="page"/>'
            "</style:style>",
        )
        breaks = fix.canonical_breaks(root)
        assert [b["kind"] for b in breaks] == ["hard", "inline", "row"]
        assert breaks[0]["anchor"] == "2. P\u00e9rim\u00e8tre d'application"
        assert breaks[0]["canon_style"] == "P30"
        # The soft break contributes no text; the anchor is the full
        # paragraph text with the whitespace run collapsed.
        assert breaks[1]["anchor"] == "Un texte qui contient un saut de page."
        # The row anchor is the normalized "cell | cell" text of the row
        # that follows the break.
        assert breaks[2]["anchor"] == "ligne table A | d\u00e9tail B"
        assert all(b["used"] is False for b in breaks)

    def test_row_break_without_following_row_fails(self, fix) -> None:
        root = content_root("<table:table><text:soft-page-break/></table:table>")
        with pytest.raises(fix.Failure, match="no following row"):
            fix.canonical_breaks(root)


# ---------------------------------------------------------------------------
# Break matching helpers
# ---------------------------------------------------------------------------


class TestMatch:
    def test_match_filters_used_and_short(self, fix) -> None:
        breaks = [
            {"kind": "hard", "anchor": "Titre complet A", "used": False},
            {"kind": "hard", "anchor": "Titre complet B", "used": True},
            {"kind": "hard", "anchor": "court", "used": False},  # < MIN_BREAK_MATCH
        ]
        out = fix._match(breaks, "Le Titre complet A se trouve ici")
        assert len(out) == 1
        assert out[0]["anchor"] == "Titre complet A"

    def test_match_substring_either_way(self, fix) -> None:
        breaks = [{"kind": "inline", "anchor": "long anchor text here", "used": False}]
        assert len(fix._match(breaks, "long anchor")) == 1
        assert fix._match(breaks, "completely different text") == []


class TestRowBreaks:
    @staticmethod
    def _table() -> ET.Element:
        return ET.fromstring(
            f"<table:table {NS}>"
            "<table:table-row>"
            "<table:table-cell><text:p>premi\u00e8re ligne</text:p></table:table-cell>"
            "</table:table-row>"
            "<table:table-row>"
            "<table:table-cell><text:p>seconde ligne cible</text:p></table:table-cell>"
            "</table:table-row>"
            "</table:table>"
        )

    def test_row_matches(self, fix) -> None:
        table = self._table()
        assert fix._row_matches(table, {"anchor": "seconde ligne cible"}) is True
        assert fix._row_matches(table, {"anchor": "inconnue"}) is False

    def test_insert_row_break_position(self, fix) -> None:
        table = self._table()
        fix._insert_row_break(table, {"anchor": "seconde ligne cible"})
        children = list(table)
        # The soft break lands as a direct table child, immediately
        # before the matched row (i.e. after the first row).
        assert children[0].tag == fix.T_ROW
        assert children[1].tag == fix.T_SOFT_BREAK
        assert children[2].tag == fix.T_ROW

    def test_insert_row_break_not_found_fails(self, fix) -> None:
        with pytest.raises(fix.Failure, match="not found in table"):
            fix._insert_row_break(self._table(), {"anchor": "aucune ligne ici"})


class TestHardBreak:
    @staticmethod
    def _canon() -> ET.Element:
        return content_root(
            "",
            auto='<style:style style:name="P30" '
            'style:family="paragraph" '
            'style:display-name="P 30">'
            "<style:paragraph-properties "
            'fo:break-before="page"/>'
            "</style:style>",
        )

    def test_apply_hard_break_clones_style(self, fix) -> None:
        canon = self._canon()
        auto = ET.Element(fix.OFFICE_AUTO)
        h = ET.Element(fix.T_H)
        b = {"kind": "hard", "anchor": "x", "canon_style": "P30", "used": False}
        fix._apply_hard_break(h, b, auto, canon)
        assert h.get(fix.T_STYLE_NAME) == "DatP30"
        clone = fix.style_by_name(auto, "DatP30")
        assert clone is not None
        # Verbatim clone of the canonical style, renamed, display name
        # stripped (auto-styles carry none).
        assert clone.get(fix.S_FAMILY) == "paragraph"
        assert clone.get(fix.q(fix.NS_STYLE, "display-name")) is None
        props = clone.find(fix.S_PARA_PROPS)
        assert props.get(fix.FO_BREAK_BEFORE) == "page"

    def test_apply_hard_break_reuses_existing_style(self, fix) -> None:
        canon = self._canon()
        auto = ET.Element(fix.OFFICE_AUTO)
        h1 = ET.Element(fix.T_H)
        h2 = ET.Element(fix.T_H)
        b = {"kind": "hard", "anchor": "x", "canon_style": "P30", "used": False}
        fix._apply_hard_break(h1, b, auto, canon)
        fix._apply_hard_break(h2, b, auto, canon)
        assert len(auto.findall(fix.S_STYLE)) == 1

    def test_apply_hard_break_missing_canonical_style_fails(self, fix) -> None:
        auto = ET.Element(fix.OFFICE_AUTO)
        h = ET.Element(fix.T_H)
        b = {"kind": "hard", "anchor": "x", "canon_style": "Nope", "used": False}
        with pytest.raises(fix.Failure, match="not found"):
            fix._apply_hard_break(h, b, auto, content_root("", auto=""))


class TestInjectSoftBreak:
    def test_insert_at_start(self, fix) -> None:
        p = ET.Element(fix.T_P)
        p.text = "x"
        fix._inject_soft_break(p)
        assert len(p) == 1
        assert p[0].tag == fix.T_SOFT_BREAK

    def test_insert_after_bookmark_on_heading(self, fix) -> None:
        h = ET.Element(fix.T_H)
        bm = ET.SubElement(h, fix.T_BOOKMARK_START)
        bm.tail = "titre"
        fix._inject_soft_break(h)
        assert h[0].tag == fix.T_BOOKMARK_START
        assert h[1].tag == fix.T_SOFT_BREAK


# ---------------------------------------------------------------------------
# DatPageBreak marker decision logic (op_pagebreaks)
# ---------------------------------------------------------------------------


class TestOpPagebreaks:
    def test_hard_break_on_heading(self, fix) -> None:
        canon = content_root(
            "",
            auto='<style:style style:name="P30" '
            'style:family="paragraph">'
            "<style:paragraph-properties "
            'fo:break-before="page"/>'
            "</style:style>",
        )
        auto = ET.Element(fix.OFFICE_AUTO)
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        h = ET.SubElement(ot, fix.T_H)
        h.set(fix.T_OUTLINE_LEVEL, "1")
        h.text = "3. D\u00e9marche qualit\u00e9"
        breaks = [
            {
                "kind": "hard",
                "anchor": "3. D\u00e9marche qualit\u00e9",
                "canon_style": "P30",
                "used": False,
            }
        ]
        stats = fix.op_pagebreaks(ot, breaks, auto, canon)
        assert stats == {"hard": 1, "inline": 0, "row": 0}
        # Marker removed, heading got the cloned break-before style,
        # the canonical record was consumed.
        assert list(ot) == [h]
        assert h.get(fix.T_STYLE_NAME) == "DatP30"
        assert breaks[0]["used"] is True
        assert fix.style_by_name(auto, "DatP30") is not None

    def test_inline_soft_break_on_paragraph(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        p = ET.SubElement(ot, fix.T_P)
        p.text = "Paragraphe cible du saut"
        breaks = [
            {"kind": "inline", "anchor": "Paragraphe cible du saut", "used": False}
        ]
        stats = fix.op_pagebreaks(
            ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root("")
        )
        assert stats["inline"] == 1
        assert list(ot) == [p]
        assert len(p) == 1
        assert p[0].tag == fix.T_SOFT_BREAK
        assert breaks[0]["used"] is True

    def test_inline_soft_break_after_bookmark_on_heading(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        h = ET.SubElement(ot, fix.T_H)
        h.set(fix.T_OUTLINE_LEVEL, "2")
        bm = ET.SubElement(h, fix.T_BOOKMARK_START)
        bm.tail = "2.1 Titre"
        breaks = [{"kind": "inline", "anchor": "2.1 Titre", "used": False}]
        stats = fix.op_pagebreaks(
            ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root("")
        )
        assert stats["inline"] == 1
        assert h[0].tag == fix.T_BOOKMARK_START
        assert h[1].tag == fix.T_SOFT_BREAK

    def test_soft_break_on_first_list_item(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        lst = ET.SubElement(ot, fix.T_LIST)
        item = ET.SubElement(lst, fix.T_LIST_ITEM)
        p = ET.SubElement(item, fix.T_P)
        p.text = "Premier \u00e9l\u00e9ment de liste"
        breaks = [
            {
                "kind": "inline",
                "anchor": "Premier \u00e9l\u00e9ment de liste",
                "used": False,
            }
        ]
        stats = fix.op_pagebreaks(
            ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root("")
        )
        assert stats["inline"] == 1
        assert len(p) == 1
        assert p[0].tag == fix.T_SOFT_BREAK

    def test_row_soft_break_before_table_row(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        table = ET.SubElement(ot, fix.T_TABLE)
        r1 = ET.SubElement(table, fix.T_ROW)
        c1 = ET.SubElement(r1, fix.T_CELL)
        p1 = ET.SubElement(c1, fix.T_P)
        p1.text = "ligne avant"
        r2 = ET.SubElement(table, fix.T_ROW)
        c2 = ET.SubElement(r2, fix.T_CELL)
        p2 = ET.SubElement(c2, fix.T_P)
        p2.text = "ligne TFTP cible"
        ot.append(self._mk(fix))  # marker right after its table
        trailing = ET.SubElement(ot, fix.T_P)
        trailing.text = "paragraphe suivant"
        breaks = [{"kind": "row", "anchor": "ligne TFTP cible", "used": False}]
        stats = fix.op_pagebreaks(
            ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root("")
        )
        assert stats["row"] == 1
        children = list(table)
        assert children[0].tag == fix.T_ROW
        assert children[1].tag == fix.T_SOFT_BREAK
        assert children[2].tag == fix.T_ROW
        # The marker is removed; the trailing paragraph survives.
        assert list(ot) == [table, trailing]
        assert breaks[0]["used"] is True

    def test_ambiguous_marker_fails(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        p = ET.SubElement(ot, fix.T_P)
        p.text = "Paragraphe ambigu"
        # Two unused canonical breaks anchor on the same text -> the
        # interpretation is not unique -> hard failure.
        breaks = [
            {"kind": "inline", "anchor": "Paragraphe ambigu", "used": False},
            {"kind": "inline", "anchor": "Paragraphe ambigu", "used": False},
        ]
        with pytest.raises(fix.Failure, match="ambiguous"):
            fix.op_pagebreaks(ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root(""))

    def test_no_interpretation_fails(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(self._mk(fix))
        table = ET.SubElement(ot, fix.T_TABLE)
        r = ET.SubElement(table, fix.T_ROW)
        c = ET.SubElement(r, fix.T_CELL)
        p = ET.SubElement(c, fix.T_P)
        p.text = "une ligne sans rapport"
        breaks = [{"kind": "row", "anchor": "une autre ligne", "used": False}]
        with pytest.raises(fix.Failure, match="ambiguous"):
            fix.op_pagebreaks(ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root(""))

    def test_marker_at_end_of_document_fails(self, fix) -> None:
        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(ET.Element(fix.T_P))
        ot.append(self._mk(fix))
        with pytest.raises(fix.Failure, match="end of document"):
            fix.op_pagebreaks(ot, [], ET.Element(fix.OFFICE_AUTO), content_root(""))

    def test_caption_interpretation(self, fix) -> None:
        # A marker right after a figure caption anchors on the caption
        # (the following paragraph matches no break at all).
        ot = ET.Element(fix.OFFICE_TEXT)
        caption = ET.SubElement(ot, fix.T_P)
        caption.set(fix.T_STYLE_NAME, fix.FIGURE_CAPTION)
        caption.text = "Figure 3 Sch\u00e9ma du r\u00e9seau"
        ot.append(self._mk(fix))
        nxt = ET.SubElement(ot, fix.T_P)
        nxt.text = "Paragraphe sans rapport"
        breaks = [
            {
                "kind": "inline",
                "anchor": "Figure 3 Sch\u00e9ma du r\u00e9seau",
                "used": False,
            }
        ]
        stats = fix.op_pagebreaks(
            ot, breaks, ET.Element(fix.OFFICE_AUTO), content_root("")
        )
        assert stats["inline"] == 1
        assert len(caption) == 1
        assert caption[0].tag == fix.T_SOFT_BREAK
        assert list(ot) == [caption, nxt]
        assert breaks[0]["used"] is True

    @staticmethod
    def _mk(fix) -> ET.Element:
        p = ET.Element(fix.T_P)
        p.set(fix.T_STYLE_NAME, fix.MARKER_STYLE)
        p.text = "PAGEBREAK"
        return p


# ---------------------------------------------------------------------------
# Front-matter demotion (marker drop + break consumption)
# ---------------------------------------------------------------------------


class TestOpFrontMatter:
    def test_demotion_and_marker_drop(self, fix) -> None:
        styles_root = ET.fromstring(
            f"<styles {NS}>"
            f'<style:style style:name="{fix.ORPH}" style:family="paragraph" '
            'style:display-name="Orph"/>'
            "</styles>"
        )
        auto = ET.Element(fix.OFFICE_AUTO)
        ot = ET.Element(fix.OFFICE_TEXT)

        def marker() -> ET.Element:
            p = ET.Element(fix.T_P)
            p.set(fix.T_STYLE_NAME, fix.MARKER_STYLE)
            p.text = "PAGEBREAK"
            return p

        def h1(title: str) -> ET.Element:
            h = ET.Element(fix.T_H)
            h.set(fix.T_STYLE_NAME, "Heading_20_1")
            h.text = title
            return h

        ot.append(marker())
        ot.append(h1("Historique des versions"))
        ot.append(marker())
        ot.append(h1("Sommaire"))
        ot.append(h1("Avertissement sur l'origine du document"))

        breaks = [
            {
                "kind": "hard",
                "anchor": "Historique des versions",
                "canon_style": "P16",
                "used": False,
            },
            {"kind": "hard", "anchor": "Sommaire", "canon_style": "P25", "used": False},
        ]
        removed = fix.op_front_matter(ot, styles_root, auto, breaks)
        assert removed == 2

        # All three unnumbered H1s demoted to text:p with the canonical
        # styles; only the two preceded by markers lose those markers.
        assert [e.tag for e in ot] == [fix.T_P, fix.T_P, fix.T_P]
        assert [e.get(fix.T_STYLE_NAME) for e in ot] == [
            fix.STY_HIST,
            fix.STY_SOMM,
            fix.ORPH,
        ]
        # The consumed hard breaks are marked used.
        assert all(b["used"] for b in breaks)
        # Demotion auto-styles appended: break-before, no display name;
        # the Historique one carries master-page-name="Converted1".
        hist = fix.style_by_name(auto, fix.STY_HIST)
        somm = fix.style_by_name(auto, fix.STY_SOMM)
        assert hist is not None and somm is not None
        assert hist.find(fix.S_PARA_PROPS).get(fix.FO_BREAK_BEFORE) == "page"
        assert hist.get(fix.S_MASTER_PAGE) == "Converted1"
        assert somm.get(fix.S_MASTER_PAGE) is None
        display = fix.q(fix.NS_STYLE, "display-name")
        for st in (hist, somm):
            assert st.get(display) is None

    def test_smart_apostrophe_title_still_demoted(self, fix) -> None:
        # pandoc's "smart" reader turns ' into U+2019; the demotion must
        # still match the front-matter title.
        styles_root = ET.fromstring(
            f"<styles {NS}>"
            f'<style:style style:name="{fix.ORPH}" style:family="paragraph"/>'
            "</styles>"
        )
        auto = ET.Element(fix.OFFICE_AUTO)
        ot = ET.Element(fix.OFFICE_TEXT)
        p = ET.SubElement(ot, fix.T_P)
        p.set(fix.T_STYLE_NAME, fix.MARKER_STYLE)
        p.text = "PAGEBREAK"
        h = ET.SubElement(ot, fix.T_H)
        h.set(fix.T_STYLE_NAME, "Heading_20_1")
        h.text = "Avertissement sur l\u2019origine du document"
        removed = fix.op_front_matter(ot, styles_root, auto, [])
        # The style is ORPH (not a break-carrying demotion), so the
        # preceding marker is kept.
        assert removed == 0
        assert [e.tag for e in ot] == [fix.T_P, fix.T_P]
        assert ot[1].get(fix.T_STYLE_NAME) == fix.ORPH

    def test_missing_orphelin_style_fails(self, fix) -> None:
        with pytest.raises(fix.Failure, match=fix.ORPH):
            fix.op_front_matter(
                ET.Element(fix.OFFICE_TEXT),
                ET.fromstring(f"<styles {NS}></styles>"),
                ET.Element(fix.OFFICE_AUTO),
                [],
            )


# ---------------------------------------------------------------------------
# Table geometry
# ---------------------------------------------------------------------------


class TestTableGeometry:
    @staticmethod
    def _canon() -> ET.Element:
        return content_root(
            '<table:table table:style-name="T1">'
            '<table:table-column table:style-name="C1a"/>'
            '<table:table-column table:style-name="C1b"/>'
            '<table:table-column table:style-name="C1c"/>'
            "<table:table-row><table:table-cell><text:p>Param\u00e8tre"
            "</text:p></table:table-cell></table:table-row>"
            "</table:table>"
            '<table:table table:style-name="T2">'
            '<table:table-column table:style-name="C2a"/>'
            '<table:table-column table:style-name="C2b"/>'
            "<table:table-row><table:table-cell><text:p>Niveau"
            "</text:p></table:table-cell></table:table-row>"
            "</table:table>",
            auto=(
                '<style:style style:name="T1" style:family="table">'
                '<style:table-properties style:width="15.92cm" '
                'table:align="left" fo:margin-left="0cm"/>'
                "</style:style>"
                '<style:style style:name="T2" style:family="table">'
                '<style:table-properties style:width="10cm"/>'
                "</style:style>"
                '<style:style style:name="C1a" style:family="table-column">'
                '<style:table-column-properties style:column-width="5cm"/>'
                "</style:style>"
                '<style:style style:name="C1b" style:family="table-column">'
                '<style:table-column-properties style:column-width="6cm"/>'
                "</style:style>"
                '<style:style style:name="C1c" style:family="table-column">'
                '<style:table-column-properties style:column-width="4.92cm"/>'
                "</style:style>"
                '<style:style style:name="C2a" style:family="table-column">'
                "<style:table-column-properties "
                'style:rel-column-width="1*"/>'
                "</style:style>"
                '<style:style style:name="C2b" style:family="table-column">'
                "<style:table-column-properties "
                'style:rel-column-width="2*"/>'
                "</style:style>"
            ),
        )

    @staticmethod
    def _pandoc(fix) -> tuple[ET.Element, ET.Element]:
        """Pandoc-like tables: 100% width, equal proportional columns."""
        auto = ET.Element(fix.OFFICE_AUTO)
        for name, family, rel in (
            ("TA", "table", None),
            ("TB", "table", None),
            ("CA1", "table-column", "1*"),
            ("CA2", "table-column", "1*"),
            ("CA3", "table-column", "1*"),
            ("CB1", "table-column", "1*"),
            ("CB2", "table-column", "1*"),
        ):
            st = ET.SubElement(auto, fix.S_STYLE)
            st.set(fix.S_NAME, name)
            st.set(fix.S_FAMILY, family)
            if rel is None:
                props = ET.SubElement(st, fix.S_TABLE_PROPS)
                props.set(fix.S_REL_WIDTH, "100%")
            else:
                cp = ET.SubElement(st, fix.S_TABLE_COL_PROPS)
                cp.set(fix.TABLE_REL_COL_WIDTH, rel)

        def table(style: str, col_styles: list[str], first_cell: str) -> ET.Element:
            t = ET.Element(fix.T_TABLE)
            t.set(fix.TABLE_STYLE_NAME, style)
            for cs in col_styles:
                col = ET.SubElement(t, fix.T_COLUMN)
                col.set(fix.TABLE_STYLE_NAME, cs)
            row = ET.SubElement(t, fix.T_ROW)
            cell = ET.SubElement(row, fix.T_CELL)
            p = ET.SubElement(cell, fix.T_P)
            p.text = first_cell
            return t

        ot = ET.Element(fix.OFFICE_TEXT)
        ot.append(table("TA", ["CA1", "CA2", "CA3"], "Param\u00e8tre"))
        ot.append(table("TB", ["CB1", "CB2"], "Niveau"))
        return ot, auto

    def test_canonical_geometry_records(self, fix) -> None:
        geo = fix.canonical_table_geometry(self._canon())
        assert len(geo) == 2
        assert geo[0] == {
            "first": "Param\u00e8tre",
            "width": "15.92cm",
            "align": "left",
            "margin_left": "0cm",
            "cols": ["5cm", "6cm", "4.92cm"],
        }
        assert geo[1] == {
            "first": "Niveau",
            "width": "10cm",
            "align": None,
            "margin_left": None,
            "cols": ["1*", "2*"],
        }

    def test_geometry_applied(self, fix) -> None:
        ot, auto = self._pandoc(fix)
        geo = fix.canonical_table_geometry(self._canon())
        n = fix.op_table_geometry(ot, auto, geo)
        assert n == 2

        props = fix.style_by_name(auto, "TA").find(fix.S_TABLE_PROPS)
        # Fixed canonical width replaces the proportional 100% width.
        assert props.get(fix.S_REL_WIDTH) is None
        assert props.get(fix.S_WIDTH) == "15.92cm"
        assert props.get(fix.TABLE_ALIGN) == "left"
        assert props.get(fix.FO_MARGIN_LEFT) == "0cm"
        cp1 = fix.style_by_name(auto, "CA1").find(fix.S_TABLE_COL_PROPS)
        assert cp1.get(fix.TABLE_COL_WIDTH) == "5cm"
        assert cp1.get(fix.TABLE_REL_COL_WIDTH) is None
        cp3 = fix.style_by_name(auto, "CA3").find(fix.S_TABLE_COL_PROPS)
        assert cp3.get(fix.TABLE_COL_WIDTH) == "4.92cm"

        # The relative-width table keeps its relative columns.
        tb_props = fix.style_by_name(auto, "TB").find(fix.S_TABLE_PROPS)
        assert tb_props.get(fix.S_WIDTH) == "10cm"
        assert tb_props.get(fix.TABLE_ALIGN) is None
        assert tb_props.get(fix.FO_MARGIN_LEFT) is None
        cb1 = fix.style_by_name(auto, "CB1").find(fix.S_TABLE_COL_PROPS)
        assert cb1.get(fix.TABLE_REL_COL_WIDTH) == "1*"
        assert cb1.get(fix.TABLE_COL_WIDTH) is None
        cb2 = fix.style_by_name(auto, "CB2").find(fix.S_TABLE_COL_PROPS)
        assert cb2.get(fix.TABLE_REL_COL_WIDTH) == "2*"

    def test_first_cell_mismatch_fails(self, fix) -> None:
        ot, auto = self._pandoc(fix)
        next(ot.iter(fix.T_P)).text = "Tout autre texte"
        with pytest.raises(fix.Failure, match="first cell does not match"):
            fix.op_table_geometry(ot, auto, fix.canonical_table_geometry(self._canon()))

    def test_column_count_mismatch_fails(self, fix) -> None:
        ot, auto = self._pandoc(fix)
        t1 = ot[0]
        t1.remove(list(t1)[2])  # drop one table-column
        with pytest.raises(fix.Failure, match="column count mismatch"):
            fix.op_table_geometry(ot, auto, fix.canonical_table_geometry(self._canon()))

    def test_table_count_mismatch_fails(self, fix) -> None:
        ot, auto = self._pandoc(fix)
        ot.remove(ot[1])
        with pytest.raises(fix.Failure, match="table count mismatch"):
            fix.op_table_geometry(ot, auto, fix.canonical_table_geometry(self._canon()))


# ---------------------------------------------------------------------------
# Zip assembly
# ---------------------------------------------------------------------------


class TestManifest:
    def test_build_manifest_entries(self, fix) -> None:
        xml = fix.build_manifest(
            {
                "mimetype": b"x",
                "content.xml": b"",
                "styles.xml": b"",
                "Pictures/a.png": b"",
                "other.txt": b"",
            }
        ).decode("utf-8")
        m_ns = fix.q(fix.NS_MANIFEST, "full-path")
        m_media = fix.q(fix.NS_MANIFEST, "media-type")
        root = ET.fromstring(xml)
        entries = list(root)
        # Root entry first, then the members in sorted order; mimetype
        # and the manifest itself are excluded.
        assert entries[0].get(m_ns) == "/"
        assert [e.get(m_ns) for e in entries[1:]] == [
            "Pictures/a.png",
            "content.xml",
            "other.txt",
            "styles.xml",
        ]
        media = {e.get(m_ns): e.get(m_media) for e in entries[1:]}
        assert media["content.xml"] == "application/xml"
        assert media["Pictures/a.png"] == "image/png"
        assert media["other.txt"] == "application/octet-stream"


class TestAssembleAndWrite:
    def test_assemble_members_drops_bloat(self, fix) -> None:
        pandoc = {
            "mimetype": b"application/vnd.oasis.opendocument.text",
            "content.xml": b"old",
            "styles.xml": b"old",
            "settings.xml": b"s",
            "meta.xml": b"m",
            "META-INF/manifest.xml": b"old-manifest",
            "Thumbnails/thumbnail.png": b"bloat",
            "manifest.rdf": b"bloat",
            "Pictures/": b"",  # directory entry (ends with /)
            "Pictures/kept.png": b"img",
            "Pictures/unused.png": b"img",
        }
        content = '<office:document-content xlink:href="Pictures/kept.png"/>'
        out = fix.assemble_members(pandoc, content, "<styles/>")
        assert "Thumbnails/thumbnail.png" not in out
        assert "manifest.rdf" not in out
        assert "Pictures/unused.png" not in out
        assert set(out) == {
            "mimetype",
            "content.xml",
            "styles.xml",
            "settings.xml",
            "meta.xml",
            "META-INF/manifest.xml",
            "Pictures/kept.png",
        }
        # The content/styles/manifest are regenerated.
        assert out["content.xml"] == content.encode("utf-8")
        assert out["styles.xml"] == b"<styles/>"
        assert b'full-path="Pictures/kept.png"' in out["META-INF/manifest.xml"]

    def test_assemble_members_missing_mimetype_fails(self, fix) -> None:
        with pytest.raises(fix.Failure, match="mimetype"):
            fix.assemble_members({"content.xml": b""}, "", "")

    def test_write_odt_layout(self, fix, tmp_path: Path) -> None:
        out = tmp_path / "out.odt"
        members = {"mimetype": b"mt", "content.xml": b"c", "styles.xml": b"s"}
        fix.write_odt(out, members)
        z = zipfile.ZipFile(out)
        names = z.namelist()
        # mimetype first; every member carries the fixed mtime
        # (byte-stable archives). ZipInfo defaults to stored, so the
        # archive is uncompressed (matching the pipeline output).
        assert names[0] == "mimetype"
        infos = {i.filename: i for i in z.infolist()}
        for i in infos.values():
            assert i.compress_type == zipfile.ZIP_STORED
            assert i.date_time == (1980, 1, 1, 0, 0, 0)
        assert z.read("mimetype") == b"mt"
