"""Unit tests for the CLI logic of ``build.py``.

``stage_odt``/``stage_pdf``/``ensure_template`` orchestrate pandoc and
soffice subprocesses; those paths are covered by the end-to-end builds
and each stage's self-verification. Here we test the pure CLI logic
(usage errors, stage preconditions) and the subprocess error path with
a fake language (the extract stage runs ``odt_extract.py`` as a real
subprocess, which must fail and be reported).
"""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.fixture
def build(load_module):
    return load_module("build.py")


class TestRunStage:
    def test_propagates_exit_code(self, build, capsys) -> None:
        code = build.run_stage([sys.executable, "-c", "import sys; sys.exit(3)"])
        assert code == 3
        # The command is echoed for the build log.
        assert "+ " in capsys.readouterr().out

    def test_success_code(self, build) -> None:
        assert build.run_stage([sys.executable, "-c", "pass"]) == 0


class TestMainCli:
    def test_usage_errors(self, build, monkeypatch, capsys) -> None:
        monkeypatch.setattr("sys.argv", ["build.py"])
        assert build.main() == 2
        assert "usage" in capsys.readouterr().err

        monkeypatch.setattr("sys.argv", ["build.py", "french", "bogus"])
        assert build.main() == 2
        assert "stage must be one of" in capsys.readouterr().err

    def test_fake_lang_odt_without_sources(self, build, monkeypatch, capsys) -> None:
        # No subprocess involved: the stage preconditions fail first.
        monkeypatch.setattr("sys.argv", ["build.py", "fakelang", "odt"])
        assert build.main() == 1
        assert "sources not found" in capsys.readouterr().err


class TestSubprocessErrorPath:
    def test_fake_lang_extract_reports_stage_failure(self, build) -> None:
        # The extract stage really runs odt_extract.py as a subprocess
        # with the fake language; odt_extract exits 1 (unknown language
        # directory) and build.py must report and propagate it.
        res = subprocess.run(
            [sys.executable, str(build.BUILD / "build.py"), "fakelang", "extract"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        assert res.returncode == 1
        assert "odt_extract.py exited with code 1" in res.stderr
