"""Unit tests for the pure logic of ``gate_fidelity.py``.

The pandoc/soffice conversions (``convert_odt``, ``convert_txt``) are
subprocess orchestration covered by the end-to-end gate run; here we
test the pure helpers: the PNG writer, the string checks (headings,
numbering, table, code, image, cover), the report assembly and the
gate-file creation (with ``GATE_DIR`` redirected to ``tmp_path``).
"""

from __future__ import annotations

import struct
import zipfile
import zlib
from pathlib import Path

import pytest


@pytest.fixture
def gate(load_module):
    return load_module("gate_fidelity.py")


class TestMakePng:
    @staticmethod
    def _parse_png(data: bytes) -> dict[bytes, bytes]:
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        chunks: dict[bytes, bytes] = {}
        pos = 8
        while pos < len(data):
            ln = struct.unpack(">I", data[pos : pos + 4])[0]
            typ = data[pos + 4 : pos + 8]
            payload = data[pos + 8 : pos + 8 + ln]
            crc = struct.unpack(">I", data[pos + 8 + ln : pos + 12 + ln])[0]
            assert crc == zlib.crc32(typ + payload) & 0xFFFFFFFF
            chunks[typ] = payload
            pos += 12 + ln
        return chunks

    def test_valid_png_with_expected_pixels(self, gate, tmp_path: Path) -> None:
        path = tmp_path / "img.png"
        rgb = (10, 20, 30)
        gate.make_png(path, size=4, rgb=rgb)
        data = path.read_bytes()
        chunks = self._parse_png(data)
        w, h = struct.unpack(">II", chunks[b"IHDR"][:8])
        assert (w, h) == (4, 4)
        raw = zlib.decompress(chunks[b"IDAT"])
        assert raw == b"".join(b"\x00" + bytes(rgb) * 4 for _ in range(4))

    def test_default_size_and_color(self, gate, tmp_path: Path) -> None:
        path = tmp_path / "img.png"
        gate.make_png(path)
        data = path.read_bytes()
        chunks = self._parse_png(data)
        w, h = struct.unpack(">II", chunks[b"IHDR"][:8])
        assert (w, h) == (40, 40)


class TestFindBlock:
    def test_found_block(self, gate) -> None:
        body = "before<table:table x='1'>cell</table:table>after"
        assert (
            gate.find_block(body, "<table:table ", "</table:table>")
            == "<table:table x='1'>cell</table:table>"
        )

    def test_missing_start(self, gate) -> None:
        assert gate.find_block("nothing", "<table:table ", "</table:table>") == ""

    def test_missing_stop_falls_back_to_800_chars(self, gate) -> None:
        body = "x<table:table " + "y" * 900
        out = gate.find_block(body, "<table:table ", "</table:table>")
        assert out.startswith("<table:table ")
        assert len(out) == 800


class TestCheckHeadings:
    def test_pass(self, gate) -> None:
        body = (
            '<text:h text:style-name="Heading_20_1" text:outline-level="1">1. T</text:h>'
            '<text:h text:style-name="Heading_20_2" text:outline-level="2">1.1 S</text:h>'
        )
        verdict, ev = gate.check_headings(body)
        assert verdict == "PASS"
        assert all("MISSING" not in e for e in ev)

    def test_fail_when_missing(self, gate) -> None:
        body = '<text:h text:style-name="Heading_20_1" text:outline-level="1">1. T</text:h>'
        verdict, ev = gate.check_headings(body)
        assert verdict == "FAIL"
        assert any("Heading_20_2" in e for e in ev)


class TestCheckNumbering:
    def test_pass(self, gate) -> None:
        txt = "1. Premier chapitre\n1.1 Sous-section\n"
        verdict, _ = gate.check_numbering(txt)
        assert verdict == "PASS"

    def test_fail(self, gate) -> None:
        verdict, ev = gate.check_numbering("2. Autre chose\n")
        assert verdict == "FAIL"
        assert any("MISSING" in e for e in ev)


class TestCheckTable:
    def test_pass_with_borders(self, gate) -> None:
        body = (
            '<table:table table:style-name="T"><table:table-row>'
            "<table:table-cell>"
            '<text:p text:style-name="Table_20_Heading">h</text:p>'
            "<style:table-cell-properties fo:border='0.5pt'/>"
            "</table:table-cell></table:table-row></table:table>"
        )
        # The border probe is a plain substring on the block.
        verdict, _ = gate.check_table(body)
        assert verdict == "PASS"

    def test_partial_without_borders(self, gate) -> None:
        body = (
            "<table:table table:style-name='T'><table:table-row>"
            "<table:table-cell>"
            '<text:p text:style-name="Table_20_Contents">c</text:p>'
            "</table:table-cell></table:table-row></table:table>"
        )
        verdict, ev = gate.check_table(body)
        assert verdict == "PARTIAL"
        assert any("borders" in e for e in ev)

    def test_no_table(self, gate) -> None:
        verdict, _ = gate.check_table("no table here at all")
        assert verdict == "PARTIAL"


class TestCheckCode:
    def test_pass(self, gate) -> None:
        body = (
            '<text:p text:style-name="P4">a</text:p>'
            '<text:p text:style-name="P5">b</text:p>'
        )
        styles = (
            '<style:style style:name="Preformatted_20_Text">'
            '<style:text-properties style:font-name="Consolas"/></style:style>'
        )
        verdict, _ = gate.check_code(body, styles)
        assert verdict == "PASS"

    def test_fail_missing_font(self, gate) -> None:
        body = (
            '<text:p text:style-name="P4">a</text:p>'
            '<text:p text:style-name="P5">b</text:p>'
        )
        verdict, ev = gate.check_code(body, "<styles/>")
        assert verdict == "FAIL"
        assert any("MISSING" in e for e in ev)


class TestCheckImage:
    def test_pass(self, gate, tmp_path: Path) -> None:
        odt = tmp_path / "gate.odt"
        with zipfile.ZipFile(odt, "w") as z:
            z.writestr("images/gate-test.png", b"png")
        body = (
            '<text:p text:style-name="FigureWithCaption"><draw:frame '
            'svg:width="10cm"><draw:image '
            'xlink:href="images/gate-test.png"/></draw:frame></text:p>'
            '<text:p text:style-name="FigureCaption">Figure 1 — Test</text:p>'
        )
        verdict, _ = gate.check_image(body, odt)
        assert verdict == "PASS"

    def test_fail_media_not_embedded(self, gate, tmp_path: Path) -> None:
        odt = tmp_path / "gate.odt"
        with zipfile.ZipFile(odt, "w") as z:
            z.writestr("images/other.png", b"png")
        body = (
            '<text:p text:style-name="FigureWithCaption"><draw:frame>'
            '<draw:image xlink:href="images/gate-test.png"/>'
            "</draw:frame></text:p>"
            '<text:p text:style-name="FigureCaption">Figure 1 — Test</text:p>'
        )
        verdict, ev = gate.check_image(body, odt)
        assert verdict == "FAIL"
        assert any("no" in e for e in ev)


class TestCheckCover:
    def test_pass(self, gate) -> None:
        body = (
            '<text:p text:style-name="Cover2">c</text:p>'
            '<text:p text:style-name="P2">p</text:p>'
        )
        styles = '<style:style style:name="Cover2"/>'
        verdict, _ = gate.check_cover(body, styles)
        assert verdict == "PASS"

    def test_fail_missing_cover_style(self, gate) -> None:
        body = (
            '<text:p text:style-name="Cover2">c</text:p>'
            '<text:p text:style-name="P2">p</text:p>'
        )
        verdict, _ = gate.check_cover(body, "<styles/>")
        assert verdict == "FAIL"


class TestFence:
    def test_fence_wraps_stripped_xml(self, gate) -> None:
        assert gate.fence("  <x/>\n") == "```xml\n<x/>\n```"


class TestBuildReport:
    @staticmethod
    def _results(**overrides: str) -> dict[str, tuple[str, list[str]]]:
        base = {k: ("PASS", ["  ok"]) for k in "abcdef"}
        base.update(overrides)
        return base

    def test_all_pass(self, gate) -> None:
        report = gate.build_report(self._results(), [], "pandoc 3.1.3", "LO 24.2")
        assert "Overall gate: **PASSED**" in report
        assert "| a. Heading styles | PASS |" in report

    def test_hard_fail(self, gate) -> None:
        report = gate.build_report(
            self._results(d=("FAIL", ["  bad"])), [], "pandoc 3.1.3", "LO 24.2"
        )
        assert "Overall gate: **FAILED**" in report

    def test_c_partial_is_not_hard_fail(self, gate) -> None:
        report = gate.build_report(
            self._results(c=("PARTIAL", ["  note"])), [], "pandoc 3.1.3", "LO 24.2"
        )
        assert "Overall gate: **PASSED**" in report
        # The PARTIAL table note is emitted for task 6.
        assert "Table styling" in report

    def test_wrappers_and_b_fail_note(self, gate) -> None:
        wrappers = [
            (
                "'1. Premier chapitre':\n"
                "<text:list xml:id='l1'><text:list-item/></text:list>"
            ),
        ]
        report = gate.build_report(
            self._results(b=("FAIL", ["  numbers missing"])),
            wrappers,
            "pandoc 3.1.3",
            "LO 24.2",
        )
        assert "Overall gate: **FAILED**" in report
        # The reference wrappers are fenced in the report...
        assert "### '1. Premier chapitre'" in report
        assert "```xml" in report
        assert "xml:id='l1'" in report
        # ...and the b-FAIL verdict triggers the injection note.
        assert "MUST inject" in report


class TestBuildGateFiles:
    def test_creates_gate_md_and_png(self, gate, monkeypatch, tmp_path: Path) -> None:
        monkeypatch.setattr(gate, "GATE_DIR", tmp_path / "gate")
        gate.build_gate_files()
        g = tmp_path / "gate"
        assert (g / "gate.md").read_text(encoding="utf-8") == gate.GATE_MD
        png = g / "images" / "gate-test.png"
        assert png.is_file()
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    def test_rebuild_replaces_stale_content(
        self, gate, monkeypatch, tmp_path: Path
    ) -> None:
        g = tmp_path / "gate"
        g.mkdir()
        (g / "stale.txt").write_text("stale", encoding="utf-8")
        monkeypatch.setattr(gate, "GATE_DIR", g)
        gate.build_gate_files()
        # The whole directory is recreated from scratch.
        assert not (g / "stale.txt").exists()
        assert (g / "gate.md").read_text(encoding="utf-8") == gate.GATE_MD
