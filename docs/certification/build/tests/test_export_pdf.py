"""Unit tests for the pure logic of ``export_pdf.py``.

The soffice/UNO round-trip (``run_uno``, ``run_fallback``) is
subprocess orchestration covered by the script's self-verification and
the end-to-end builds; here we test the pure helpers and the CLI error
paths (usage error, missing input ODT), which never start soffice.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def exp(load_module):
    return load_module("export_pdf.py")


class TestPdfPageCount:
    def test_counts_page_objects_only(self, exp, tmp_path: Path) -> None:
        pdf = tmp_path / "x.pdf"
        pdf.write_bytes(
            b"%PDF-1.7\n"
            b"1 0 obj\n<< /Type /Pages /Kids [2 0 R 3 0 R] >>\nendobj\n"
            b"2 0 obj\n<< /Type /Page >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page >>\nendobj\n"
        )
        assert exp.pdf_page_count(pdf) == 2

    def test_no_pages(self, exp, tmp_path: Path) -> None:
        pdf = tmp_path / "x.pdf"
        pdf.write_bytes(b"%PDF-1.7\n<< /Type /Catalog >>\n")
        assert exp.pdf_page_count(pdf) == 0


class TestPortsAndProfile:
    def test_find_free_port(self, exp) -> None:
        port = exp.find_free_port()
        assert isinstance(port, int)
        assert 0 < port < 65536

    def test_profile_url_fresh_directory(self, exp, tmp_path: Path) -> None:
        profile = tmp_path / "lo-profile"
        profile.mkdir()
        (profile / "stale.lock").write_bytes(b"stale")
        url = exp.profile_url(profile)
        assert url.startswith("file://")
        # The stale profile is wiped before startup.
        assert not (profile / "stale.lock").exists()
        assert profile.is_dir()


class TestTailLog:
    def test_missing_log(self, exp, tmp_path: Path) -> None:
        assert exp._tail_log(tmp_path / "no-profile") == ""

    def test_log_tail_truncated(self, exp, tmp_path: Path) -> None:
        (tmp_path / "soffice.log").write_text("x" * 1000, encoding="utf-8")
        tail = exp._tail_log(tmp_path)
        assert tail.endswith("x" * 400)
        assert len(tail) <= len(" | soffice: ") + 400


class TestMainCli:
    def test_usage_error(self, exp, monkeypatch, capsys) -> None:
        monkeypatch.setattr("sys.argv", ["export_pdf.py"])
        assert exp.main() == 2
        assert "usage" in capsys.readouterr().err

    def test_missing_input_odt(self, exp, monkeypatch, capsys, tmp_path: Path) -> None:
        monkeypatch.setattr(
            "sys.argv",
            ["export_pdf.py", str(tmp_path / "missing.odt"), str(tmp_path / "out.pdf")],
        )
        assert exp.main() == 1
        assert "input ODT not found" in capsys.readouterr().err
