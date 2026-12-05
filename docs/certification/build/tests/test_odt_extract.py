"""Unit tests for the pure logic of ``odt_extract.py``.

Covered here (no subprocess, no filesystem beyond ``tmp_path``):

- text normalization helpers: ``norm``, ``slugify``, ``word_counter``
- token stream helpers: ``tokenize``, ``split_on_breaks``,
  ``has_soft_break``, ``drop_soft_breaks``
- style resolution: ``StyleTable.chain``, ``span_props``, ``mono_para``,
  ``break_before_page``, ``is_unnumbered_h1``
- ``Warnings`` deduplication
- TOC extraction and numbering validation: ``extract_toc_entries``,
  ``validate_numbering`` (including a crafted mismatch that must fail)
- the ODT-side / Markdown-side whitespace models used by the coverage
  check: ``odt_body_text``, ``markdown_dir_text``, and the coverage
  formula of ``main`` on synthetic samples (a >2% loss must be detected)
- CLI failure modes: missing language directory, bad zip, missing ODT
  member (through ``main``/``run``; the zip is a temp file, the canonical
  is never touched)
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

# ---------------------------------------------------------------------------
# Synthetic XML builders (namespaces of the ODT content model)
# ---------------------------------------------------------------------------

NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"'
)


def text_body(inner: str) -> ET.Element:
    """Wrap ``inner`` in a minimal office:body/office:text document."""
    return ET.fromstring(
        f"<office:document-content {NS}><office:body>"
        f"<office:text>{inner}</office:text></office:body>"
        f"</office:document-content>"
    )


def styles_xml(inner: str) -> ET.Element:
    """Minimal styles.xml with an office:styles element holding ``inner``."""
    return ET.fromstring(
        f"<office:document-styles {NS}><office:styles>"
        f"{inner}</office:styles></office:document-styles>"
    )


def content_xml(inner: str) -> ET.Element:
    """Minimal content.xml with automatic styles ``inner`` (may be empty)."""
    return ET.fromstring(
        f"<office:document-content {NS}>"
        f"<office:automatic-styles>{inner}</office:automatic-styles>"
        f"</office:document-content>"
    )


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


class TestNorm:
    def test_folds_typographic_quotes(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.norm("l\u2019origine") == "l'origine"
        assert mod.norm("\u00abcd\u00bb") == '"cd"'
        assert mod.norm("\u201ca\u201d") == '"a"'

    def test_collapses_whitespace(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.norm("  a \t\n b  ") == "a b"

    def test_nfkc_normalization(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # Ligature U+FB01 normalizes to "fi" under NFKC.
        assert mod.norm("\ufb01le") == "file"


class TestSlugify:
    def test_figure_caption(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # The documented example (em dash + apostrophe both dropped).
        assert mod.slugify("Figure 1 — Vue d'ensemble") == "figure-1-vue-d-ensemble"

    def test_accents_folded(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.slugify("Démarche qualité et tests") == "demarche-qualite-et-tests"

    def test_separators_collapsed(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.slugify("a - b -- c / d") == "a-b-c-d"

    def test_punctuation_only_is_empty(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.slugify("") == ""
        assert mod.slugify("— - .") == ""

    def test_chapter_file_naming(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # Chapter files are named "<NN>-<slug>.md".
        name = f"01-{mod.slugify('Objet du document')}.md"
        assert name == "01-objet-du-document.md"


class TestWordCounter:
    def test_multiset(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        c = mod.word_counter("a b a")
        assert c["a"] == 2
        assert c["b"] == 1
        assert sum(c.values()) == 3

    def test_normalized_before_counting(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # NFKC: the ligature counts as the word "file".
        assert mod.word_counter("\ufb01le")["file"] == 1


# ---------------------------------------------------------------------------
# Token stream helpers
# ---------------------------------------------------------------------------


class TestTokens:
    def test_tokenize(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # Parent text, one child element, child tail.
        p = ET.Element(mod.T_P)
        p.text = "abc"
        sb = ET.SubElement(p, mod.T_SOFT_BREAK)
        sb.tail = "def"
        toks = mod.tokenize(p)
        assert toks == ["abc", sb, "def"]

    def test_split_on_breaks(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        p = ET.Element(mod.T_P)
        p.text = "a"
        sb = ET.SubElement(p, mod.T_SOFT_BREAK)
        sb.tail = "b"
        segments = mod.split_on_breaks(mod.tokenize(p))
        assert segments == [["a"], ["b"]]

    def test_has_and_drop_soft_breaks(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        p = ET.Element(mod.T_P)
        p.text = "a"
        sb = ET.SubElement(p, mod.T_SOFT_BREAK)
        sb.tail = "b"
        toks = mod.tokenize(p)
        assert mod.has_soft_break(toks) is True
        dropped = mod.drop_soft_breaks(toks)
        assert dropped == ["a", "b"]
        assert mod.has_soft_break(dropped) is False

    def test_no_break_single_segment(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.split_on_breaks(["x", "y"]) == [["x", "y"]]
        assert mod.has_soft_break(["x", "y"]) is False


# ---------------------------------------------------------------------------
# StyleTable
# ---------------------------------------------------------------------------


class TestStyleTable:
    @pytest.fixture
    def table(self, load_module) -> object:
        mod = load_module("odt_extract.py")
        # H2 -> Heading_20_1 -> orphelin; P25 -> Heading_20_1; C1 -> Contents_20_1.
        # T1: bold; T2: parent T1 + italic (chain accumulation).
        # Pmono: Consolas font via a font-face declaration.
        # PB: fo:break-before="page".
        auto = content_xml(
            '<style:style style:name="PB" style:family="paragraph">'
            '<style:paragraph-properties fo:break-before="page"/>'
            "</style:style>"
            '<style:style style:name="Pmono" style:family="paragraph">'
            '<style:text-properties style:font-name="Consolas"/>'
            "</style:style>"
        )
        named = styles_xml(
            '<style:style style:name="Heading_20_1" style:family="paragraph"/>'
            '<style:style style:name="H2" style:family="paragraph" '
            'style:parent-style-name="Heading_20_1"/>'
            '<style:style style:name="P25" style:family="paragraph" '
            'style:parent-style-name="Heading_20_1"/>'
            '<style:style style:name="C1" style:family="paragraph" '
            'style:parent-style-name="Contents_20_1"/>'
            '<style:style style:name="T1" style:family="text">'
            '<style:text-properties fo:font-weight="bold"/>'
            "</style:style>"
            '<style:style style:name="T2" style:family="text" '
            'style:parent-style-name="T1">'
            '<style:text-properties fo:font-style="italic"/>'
            "</style:style>"
        )
        return mod.StyleTable(auto, named)

    def test_chain(self, table) -> None:
        assert table.chain("H2") == ["H2", "Heading_20_1"]
        assert table.chain(None) == []
        assert table.chain("unknown") == ["unknown"]

    def test_span_props_bold_only(self, table) -> None:
        p = table.span_props("T1")
        assert p.bold is True
        assert p.italic is False
        assert p.mono is False

    def test_span_props_chain_accumulation(self, table) -> None:
        # T2 is italic itself and inherits bold from its parent T1.
        p = table.span_props("T2")
        assert p.bold is True
        assert p.italic is True

    def test_span_props_mono_via_font_face(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        auto = ET.fromstring(
            f"<office:document-content {NS}>"
            "<office:automatic-styles>"
            '<style:style style:name="Tmono" style:family="text">'
            '<style:text-properties style:font-name="Consolas"/>'
            "</style:style>"
            "</office:automatic-styles>"
            "<office:font-face-decls>"
            '<style:font-face style:name="Consolas" fo:font-family="Consolas"/>'
            "</office:font-face-decls>"
            "</office:document-content>"
        )
        table = mod.StyleTable(auto, styles_xml(""))
        assert table.span_props("Tmono").mono is True

    def test_mono_para(self, table) -> None:
        assert table.mono_para("Pmono") is True
        assert table.mono_para("H2") is False
        assert table.mono_para(None) is False

    def test_break_before_page(self, table) -> None:
        assert table.break_before_page("PB") is True
        assert table.break_before_page("H2") is False
        assert table.break_before_page(None) is False

    def test_is_unnumbered_h1(self, table) -> None:
        assert table.is_unnumbered_h1("H2") is True
        # A Contents_* ancestor disqualifies the chain (TOC entry style).
        assert table.is_unnumbered_h1("C1") is False
        assert table.is_unnumbered_h1("T1") is False
        assert table.is_unnumbered_h1(None) is False


class TestSpanProps:
    def test_lost_empty(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        assert mod.SpanProps().lost == ""

    def test_lost_lists_visual_properties(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        p = mod.SpanProps(color="#ff0000", size="9pt")
        assert p.lost == "color #ff0000, size 9pt"
        # rsid alone is only reported when nothing else is carried.
        assert mod.SpanProps(rsid=True).lost == "rsid only"
        assert mod.SpanProps(rsid=True, size="9pt").lost == "size 9pt"


class TestCollectHeadings:
    def test_headings_in_order_with_skip(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        el = text_body(
            '<text:h text:style-name="Heading_20_1" text:outline-level="1">'
            "1. Objet du document</text:h>"
            '<text:h text:style-name="Heading_20_2" text:outline-level="2">'
            "1.1 Objectif fonctionnel</text:h>"
            '<text:h text:style-name="Heading_20_3" text:outline-level="3">'
            "1.1.1 Sous-partie</text:h>"
        )
        text_el = el.find(f"{{{mod.NS_OFFICE}}}body/{{{mod.NS_OFFICE}}}text")
        skipped = list(text_el)[1]  # the level-2 heading
        out = mod.collect_headings(text_el, {id(skipped)})
        assert out == [(1, "1. Objet du document"), (3, "1.1.1 Sous-partie")]

    def test_missing_outline_level_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        el = text_body('<text:h text:style-name="Heading_20_1">Sans niveau</text:h>')
        text_el = el.find(f"{{{mod.NS_OFFICE}}}body/{{{mod.NS_OFFICE}}}text")
        with pytest.raises(mod.Failure, match="outline-level"):
            mod.collect_headings(text_el, set())


class TestWarnings:
    def test_dedup_with_counts_and_order(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        w = mod.Warnings()
        w.add("second")
        w.add("first")
        w.add("second")
        w.add("second")
        assert w.lines() == ["second (x3)", "first"]


# ---------------------------------------------------------------------------
# TOC extraction and numbering validation
# ---------------------------------------------------------------------------


class TestExtractTocEntries:
    def test_entries_in_document_order(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        toc = ET.fromstring(
            f"<text:table-of-content {NS}>"
            "<text:index-body>"
            "<text:p>1. Objet du document<text:tab/>2</text:p>"
            "<text:p>2.1 Objectif fonctionnel"
            "<text:bookmark-start text:name='b1'/>"
            "<text:bookmark-end text:name='b1'/><text:tab/>12</text:p>"
            "<text:p><text:s text:c='2'/></text:p>"
            "<text:p>3.2.1 Sous-partie<text:tab/>30</text:p>"
            "</text:index-body>"
            "</text:table-of-content>"
        )
        entries = mod.extract_toc_entries(toc)
        assert entries == [
            "1. Objet du document",
            "2.1 Objectif fonctionnel",
            "3.2.1 Sous-partie",
        ]

    def test_missing_index_body_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        toc = ET.fromstring(f"<text:table-of-content {NS}></text:table-of-content>")
        with pytest.raises(mod.Failure, match="index-body"):
            mod.extract_toc_entries(toc)

    def test_no_entries_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        toc = ET.fromstring(
            f"<text:table-of-content {NS}><text:index-body>"
            "<text:p></text:p>"
            "</text:index-body></text:table-of-content>"
        )
        with pytest.raises(mod.Failure, match="no entries"):
            mod.extract_toc_entries(toc)


class TestValidateNumbering:
    def test_real_entries_pass(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        headings = [
            (1, "Objet du document"),
            (2, "Objectif fonctionnel"),
            (3, "Sous-partie"),
        ]
        toc = [
            "1. Objet du document",
            "1.1 Objectif fonctionnel",
            "1.1.1 Sous-partie",
        ]
        mod.validate_numbering(headings, toc)  # must not raise

    def test_counter_resets_per_chapter(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        headings = [
            (1, "Premier"),
            (2, "Sous A"),
            (2, "Sous B"),
            (1, "Second"),
            (2, "Sous C"),
        ]
        toc = [
            "1. Premier",
            "1.1 Sous A",
            "1.2 Sous B",
            "2. Second",
            "2.1 Sous C",
        ]
        mod.validate_numbering(headings, toc)

    def test_crafted_mismatch_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        # Computed number is "1." but the TOC says "2." -> must fail.
        headings = [(1, "Objet du document")]
        toc = ["2. Objet du document"]
        with pytest.raises(mod.Failure, match="TOC mismatch at entry 1"):
            mod.validate_numbering(headings, toc)

    def test_title_mismatch_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        headings = [(2, "Objectif fonctionnel")]
        toc = ["1.1 Objectif different"]
        with pytest.raises(mod.Failure, match="TOC mismatch"):
            mod.validate_numbering(headings, toc)

    def test_count_mismatch_fails(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        with pytest.raises(mod.Failure, match="does not match"):
            mod.validate_numbering([(1, "A"), (1, "B")], ["1. A"])


# ---------------------------------------------------------------------------
# Whitespace models and coverage
# ---------------------------------------------------------------------------


class TestOdtBodyText:
    def test_whitespace_model(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        el = text_body(
            "<text:p>Pre</text:p>"
            "<text:p>deux<text:s text:c='2'/>mots</text:p>"
            "<text:p>colonne A<text:tab/>colonne B</text:p>"
            "<text:list><text:list-item><text:p>élément</text:p>"
            "</text:list-item></text:list>"
        )
        out = mod.odt_body_text(
            el.find(f"{{{mod.NS_OFFICE}}}body/{{{mod.NS_OFFICE}}}text"), set()
        )
        # text:s text:c="2" is modeled as exactly two spaces (a single
        # space would collapse the model); text:tab as one space; block
        # boundaries (p, list, list-item) as spaces.
        assert "deux  mots" in out
        assert "colonne A colonne B" in out
        # Every token survives.
        for word in ("Pre", "deux", "mots", "colonne", "élément"):
            assert word in out

    def test_skip_ids_excluded(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        el = text_body("<text:p>visible</text:p><text:p>hidden</text:p>")
        text_el = el.find(f"{{{mod.NS_OFFICE}}}body/{{{mod.NS_OFFICE}}}text")
        p2 = list(text_el)[1]
        out = mod.odt_body_text(text_el, {id(p2)})
        assert "visible" in out
        assert "hidden" not in out


class TestMarkdownDirText:
    @pytest.fixture
    def md_dir(self, tmp_path: Path) -> Path:
        (tmp_path / "01-chapitre.md").write_text(
            "# 1. Premier chapitre\n"
            "\n"
            '::: {custom-style="P2"}\n'
            "Ligne de couverture\n"
            ":::\n"
            "\n"
            "PAGEBREAK\n"
            "\n"
            "Un paragraphe avec **gras**, *italique* et `code` <br> ligne.\n"
            "\n"
            "- élément A\n"
            "- élément B\n"
            "\n"
            "![Figure 1 — Test](images/x.png)\n"
            "\n"
            "| C1 | C2 |\n"
            "| --- | --- |\n"
            "| a | b |\n"
            "\n"
            "```json\n"
            '{"x": 1}\n'
            "```\n",
            encoding="utf-8",
        )
        return tmp_path

    def test_markdown_dir_text_strips_syntax(self, load_module, md_dir) -> None:
        mod = load_module("odt_extract.py")
        t = mod.markdown_dir_text(md_dir)
        # Syntax markers gone.
        for token in (":::", "```", "PAGEBREAK", "|", "<br>", "**", "`"):
            assert token not in t
        # Image alt text substituted, headings de-prefixed, list dashes
        # stripped, bold/italic/inline-code markers removed.
        assert "Figure 1 — Test" in t
        assert "1. Premier chapitre" in t
        assert "Ligne de couverture" in t
        assert "gras, italique et code" in t
        assert "élément A" in t
        # Table separator row removed, data cells kept (pipes -> spaces).
        assert "---" not in t
        assert "C1" in t and "C2" in t
        # Code fence lines removed but the code content is kept.
        assert '"x": 1' in t


class TestCoverage:
    """The coverage formula of main(): matched/total on word multisets."""

    def _coverage(self, mod, odt_text: str, md_dir: Path) -> float:
        el = text_body(f"<text:p>{odt_text}</text:p>")
        text_el = el.find(f"{{{mod.NS_OFFICE}}}body/{{{mod.NS_OFFICE}}}text")
        odt_words = mod.word_counter(mod.odt_body_text(text_el, set()))
        md_words = mod.word_counter(mod.markdown_dir_text(md_dir))
        matched = sum((odt_words & md_words).values())
        return matched / sum(odt_words.values()) if odt_words else 1.0

    def test_full_coverage(self, load_module, tmp_path: Path) -> None:
        mod = load_module("odt_extract.py")
        words = " ".join(f"w{i:02d}" for i in range(20))
        (tmp_path / "a.md").write_text(f"# t\n\n{words}\n", encoding="utf-8")
        cov = self._coverage(mod, words, tmp_path)
        assert cov == 1.0
        assert cov >= mod.COVERAGE_THRESHOLD

    def test_loss_above_threshold_is_detected(
        self, load_module, tmp_path: Path
    ) -> None:
        mod = load_module("odt_extract.py")
        # 100 ODT words; the Markdown side is missing 10 of them ->
        # coverage 0.90, below the 0.98 threshold: must be detected.
        odt_words = " ".join(f"w{i:02d}" for i in range(100))
        (tmp_path / "a.md").write_text(
            f"# t\n\n{' '.join(f'w{i:02d}' for i in range(90))}\n", encoding="utf-8"
        )
        cov = self._coverage(mod, odt_words, tmp_path)
        assert cov < mod.COVERAGE_THRESHOLD
        assert cov == pytest.approx(0.90)


# ---------------------------------------------------------------------------
# CLI failure modes
# ---------------------------------------------------------------------------


class TestFailureModes:
    def test_missing_language_directory(self, load_module, capsys) -> None:
        mod = load_module("odt_extract.py")
        rc = mod.main(["definitely-not-a-language"])
        assert rc == 1
        assert "language directory not found" in capsys.readouterr().err

    def test_usage_error_exits_2(self, load_module) -> None:
        mod = load_module("odt_extract.py")
        with pytest.raises(SystemExit) as exc:
            mod.main([])
        assert exc.value.code == 2

    def test_bad_zip_rejected(self, load_module, tmp_path: Path) -> None:
        mod = load_module("odt_extract.py")
        bad = tmp_path / "notanodt.zip"
        bad.write_bytes(b"this is not a zip archive")
        with pytest.raises(zipfile.BadZipFile):
            mod.run(bad, tmp_path / "out", "french")

    def test_missing_content_member(self, load_module, tmp_path: Path) -> None:
        mod = load_module("odt_extract.py")
        z = tmp_path / "nobody.odt"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        with pytest.raises(mod.Failure, match="ODT member not found"):
            mod.run(z, tmp_path / "out", "french")
