"""Unit tests for the pure logic of ``prepare_template.py``.

``derive`` is a pure function of the canonical ODT zip (no
subprocess, no writes); it is tested against the real read-only
canonical template. The LibreOffice smoke test (``smoke_test``) is
subprocess orchestration covered by the end-to-end runs.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest


@pytest.fixture
def tmpl(load_module):
    return load_module("prepare_template.py")


class TestMakeStyle:
    def test_attributes(self, tmpl) -> None:
        st = tmpl.make_style(
            "MyStyle",
            "paragraph",
            parent="Standard",
            display="My Style",
            cls="text",
            next_style="Text_20_body",
        )
        assert st.get(tmpl.S_NAME) == "MyStyle"
        assert st.get(tmpl.S_FAMILY) == "paragraph"
        assert st.get(tmpl.S_PARENT) == "Standard"
        assert st.get(tmpl.S_DISPLAY_NAME) == "My Style"
        assert st.get(tmpl.S_CLASS) == "text"
        assert st.get(tmpl.S_NEXT) == "Text_20_body"

    def test_optional_attributes_absent(self, tmpl) -> None:
        st = tmpl.make_style("Plain", "paragraph")
        assert st.get(tmpl.S_PARENT) is None
        assert st.get(tmpl.S_DISPLAY_NAME) is None
        assert st.get(tmpl.S_CLASS) is None
        assert st.get(tmpl.S_NEXT) is None


class TestAddProps:
    def test_namespace_routing(self, tmpl) -> None:
        st = tmpl.make_style("X", "paragraph")
        tmpl.add_props(
            st,
            "paragraph-properties",
            {
                "margin-left": "1cm",  # FO attribute
                "number-lines": "false",  # text attribute
                "keep-with-next": "always",  # FO attribute (per _FO_ATTRS)
            },
        )
        props = st[0]
        assert props.get(tmpl.q(tmpl.NS_FO, "margin-left")) == "1cm"
        assert props.get(tmpl.q(tmpl.NS_TEXT, "number-lines")) == "false"
        assert props.get(tmpl.q(tmpl.NS_FO, "keep-with-next")) == "always"

    def test_text_props_font(self, tmpl) -> None:
        st = tmpl.make_style("X", "text")
        tmpl.add_props(st, "text-properties", {"font-name": "Consolas"})
        # font-name is routed to the FO namespace by the _FO_ATTRS table.
        assert st[0].get(tmpl.q(tmpl.NS_FO, "font-name")) == "Consolas"


class TestBuildAddedStyles:
    def test_style_set_and_clone(self, tmpl) -> None:
        code = ET.fromstring(
            '<style:style xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
            'style:name="Code" style:family="text">'
            '<style:text-properties style:font-name="Consolas"/>'
            "</style:style>"
        )
        out = tmpl.build_added_styles(code)
        names = [st.get(tmpl.S_NAME) for st in out]
        assert names == [
            "Preformatted_20_Text",
            "Quotations",
            "First_20_paragraph",
            "Source_Text",
            "Figure",
            "FigureWithCaption",
            "FigureCaption",
            "DatPageBreak",
            "Formula",
        ]
        pre = out[0]
        # Preformatted_20_Text is a clone of the document's Code style
        # (the Consolas text-properties travel with it).
        assert pre.get(tmpl.S_DISPLAY_NAME) == "Preformatted Text"
        assert pre.get(tmpl.S_CLASS) == "html"
        tp = pre.find(tmpl.S_TEXT_PROPS)
        assert tp is not None
        assert tp.get(tmpl.q(tmpl.NS_STYLE, "font-name")) == "Consolas"
        # The input style is not mutated.
        assert code.get(tmpl.S_NAME) == "Code"

    def test_datpagebreak_is_tiny_and_inert(self, tmpl) -> None:
        code = ET.fromstring(
            '<style:style xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
            'style:name="Code" style:family="text"/>'
        )
        out = {st.get(tmpl.S_NAME): st for st in tmpl.build_added_styles(code)}
        pb = out["DatPageBreak"]
        tp = pb.find(tmpl.S_TEXT_PROPS)
        assert tp.get(tmpl.q(tmpl.NS_FO, "font-size")) == "0.1pt"
        pp = pb.find(tmpl.S_PARA_PROPS)
        assert pp.get(tmpl.q(tmpl.NS_FO, "margin-top")) == "0in"


class TestValidateMember:
    def test_rejects_unsafe_paths(self, tmpl) -> None:
        tmpl.validate_member("content.xml")
        for bad in ("/abs.xml", "D:/abs.xml", "a/../b.xml"):
            with pytest.raises(tmpl.Failure, match="member"):
                tmpl.validate_member(bad)


class TestNamedStyles:
    def test_collects_named_styles(self, tmpl) -> None:
        root = ET.fromstring(
            '<styles xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">'
            '<style:style style:name="A" style:family="paragraph"/>'
            '<style:style style:name="B" style:family="text"/>'
            '<style:style style:family="paragraph"/>'
            "</styles>"
        )
        assert set(tmpl.named_styles(root)) == {"A", "B"}


class TestDerive:
    """derive() on the real canonical ODT (read-only, pure zip parse)."""

    def test_derivation_report_and_members(self, tmpl, canonical_odt: Path) -> None:
        assert canonical_odt.is_file()
        with zipfile.ZipFile(canonical_odt) as z:
            result = tmpl.derive(z)
            canon_names = [n for n in z.namelist() if not n.endswith("/")]
            canon_styles = z.read("styles.xml")
        members = result["members"]
        # All canonical members are carried over (no directory entries),
        # the mimetype is fixed, styles.xml is the derived one.
        assert set(members) == set(canon_names)
        assert members["mimetype"] == tmpl.MIMETYPE
        assert members["styles.xml"] != canon_styles

    def test_headings_lose_list_numbering(self, tmpl, canonical_odt: Path) -> None:
        with zipfile.ZipFile(canonical_odt) as z:
            result = tmpl.derive(z)
        derived = tmpl.named_styles(
            ET.fromstring(result["members"]["styles.xml"].decode("utf-8"))
        )
        # The 3 heading styles must be in the report's "changed" list
        # (their list attributes were removed) and be attribute-free.
        assert len(result["changed"]) == 3
        for name in ("Heading_20_1", "Heading_20_2", "Heading_20_3"):
            assert any(c.startswith(name) for c in result["changed"])
            assert derived[name].get(tmpl.S_LIST_STYLE_NAME) is None
            assert derived[name].get(tmpl.S_LIST_LEVEL) is None
            assert derived[name].get(tmpl.S_OUTLINE_LEVEL) == name[-1]

    def test_cover_styles_moved(self, tmpl, canonical_odt: Path) -> None:
        with zipfile.ZipFile(canonical_odt) as z:
            content = ET.fromstring(z.read("content.xml"))
            result = tmpl.derive(z)
        auto_names = {
            st.get(tmpl.S_NAME)
            for st in content.iter(tmpl.S_STYLE)
            if st.get(tmpl.S_NAME)
        }
        expected = [
            f"Cover{i} (from P{i})" for i in range(1, 16) if f"P{i}" in auto_names
        ]
        assert sorted(result["moved"]) == sorted(expected)
        derived = tmpl.named_styles(
            ET.fromstring(result["members"]["styles.xml"].decode("utf-8"))
        )
        for i in range(1, 16):
            if f"P{i}" in auto_names:
                assert f"Cover{i}" in derived

    def test_pandoc_referenced_styles_all_present(
        self, tmpl, canonical_odt: Path
    ) -> None:
        with zipfile.ZipFile(canonical_odt) as z:
            result = tmpl.derive(z)
        derived = tmpl.named_styles(
            ET.fromstring(result["members"]["styles.xml"].decode("utf-8"))
        )
        missing = [n for n in tmpl.PANDOC_REFERENCED if n not in derived]
        assert missing == []
        # No collision with pandoc's auto-style slots.
        assert not (tmpl.PANDOC_AUTO_SLOTS & set(derived))
        # The style count grew by exactly added + moved.
        assert result["n_styles_out"] == result["n_styles_in"] + len(
            result["added"]
        ) + len(result["moved"])


class TestDeriveFailures:
    """derive() failure branches, exercised on mutated copies of the
    canonical (the real template is never modified)."""

    @staticmethod
    def _derive_mutated(tmpl, canonical_odt: Path, mutate) -> None:
        with zipfile.ZipFile(canonical_odt) as z:
            data = {n: z.read(n) for n in z.namelist()}
        mutate(data)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, d in data.items():
                z.writestr(name, d)
        buf.seek(0)
        with zipfile.ZipFile(buf) as z:
            tmpl.derive(z)

    def test_missing_code_style_fails(self, tmpl, canonical_odt: Path) -> None:
        def mutate(data: dict[str, bytes]) -> None:
            # The Code style is a *named* paragraph style in the canonical
            # styles.xml; remove the whole element by name.
            data["styles.xml"] = re.sub(
                rb'<style:style style:name="Code".*?</style:style>',
                b"",
                data["styles.xml"],
                flags=re.DOTALL,
            ).decode("utf-8")

        with pytest.raises(tmpl.Failure, match="Code style"):
            self._derive_mutated(tmpl, canonical_odt, mutate)

    def test_missing_automatic_styles_fails(self, tmpl, canonical_odt: Path) -> None:
        def mutate(data: dict[str, bytes]) -> None:
            # The element must be absent entirely: a self-closing
            # <office:automatic-styles/> is still a found element.
            data["content.xml"] = re.sub(
                rb"<office:automatic-styles>.*?</office:automatic-styles>",
                b"",
                data["content.xml"],
                flags=re.DOTALL,
            )

        with pytest.raises(tmpl.Failure, match="automatic-styles"):
            self._derive_mutated(tmpl, canonical_odt, mutate)

    def test_auto_slot_overlap_fails(self, tmpl, canonical_odt: Path) -> None:
        def mutate(data: dict[str, bytes]) -> None:
            # A named style on a pandoc auto slot (P4) must be rejected
            # by the derivation self-check.
            data["styles.xml"] = data["styles.xml"].replace(
                b"</office:styles>",
                b'<style:style style:name="P4" '
                b'style:family="paragraph"/></office:styles>',
            )

        with pytest.raises(tmpl.Failure, match="collides"):
            self._derive_mutated(tmpl, canonical_odt, mutate)
