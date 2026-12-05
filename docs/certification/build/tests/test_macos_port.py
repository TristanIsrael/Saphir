"""Unit tests for the macOS portability layer of the PDF stage.

All of these run on the host platform (Linux in CI): the new logic
is factored into pure functions that take the platform, environment
and candidate locations as arguments, so the darwin branches are
exercised by injecting values (and ``sys.platform`` is never read
unless explicitly asked to). The committed font seed file is checked
for well-formedness and content; the real LibreOffice round-trip on
a Mac is covered by the "to be validated on a real Mac" checklist.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

OOR = "{http://openoffice.org/2001/registry}"
BUILD_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def exp(load_module):
    return load_module("export_pdf.py")


@pytest.fixture
def client(load_module):
    return load_module("export_pdf_uno_client.py")


# ---------------------------------------------------------------------------
# UNO interpreter resolution (export_pdf.resolve_uno_python)
# ---------------------------------------------------------------------------


class TestResolveUnoPython:
    def test_env_override_wins_on_darwin(self, exp, tmp_path: Path) -> None:
        py = tmp_path / "python3"
        py.write_text("", encoding="utf-8")
        out = exp.resolve_uno_python(
            "darwin",
            {exp.UNO_PYTHON_ENV: str(py)},
            [
                (
                    "/Applications/LibreOffice.app/Contents/Frameworks/"
                    "Python.framework/Versions/3.11/bin/python3"
                )
            ],
        )
        assert out == str(py)

    def test_env_override_wins_on_linux(self, exp, tmp_path: Path) -> None:
        py = tmp_path / "python3"
        py.write_text("", encoding="utf-8")
        assert exp.resolve_uno_python(
            "linux", {exp.UNO_PYTHON_ENV: str(py)}, []
        ) == str(py)

    def test_env_override_missing_file_fails(self, exp) -> None:
        for platform in ("darwin", "linux"):
            with pytest.raises(exp.Failure, match="DAT_UNO_PYTHON"):
                exp.resolve_uno_python(
                    platform, {exp.UNO_PYTHON_ENV: "/no/such/python"}, []
                )

    def test_darwin_picks_highest_version(self, exp) -> None:
        a = (
            "/Applications/LibreOffice.app/Contents/Frameworks/"
            "Python.framework/Versions/3.10.13/bin/python3"
        )
        b = (
            "/opt/homebrew/Caskroom/libreoffice/24.2.5/LibreOffice.app/"
            "Contents/Frameworks/Python.framework/Versions/3.11.9/bin/python3"
        )
        c = (
            "/opt/homebrew/Caskroom/libreoffice/24.8.0/LibreOffice.app/"
            "Contents/Frameworks/Python.framework/Versions/3.13.1/bin/python3"
        )
        assert exp.resolve_uno_python("darwin", {}, [a, b, c]) == c

    def test_darwin_highest_version_across_both_locations(self, exp) -> None:
        apps = (
            "/Applications/LibreOffice.app/Contents/Frameworks/"
            "Python.framework/Versions/3.11.2/bin/python3"
        )
        cask = (
            "/opt/homebrew/Caskroom/libreoffice/25.2.2/LibreOffice.app/"
            "Contents/Frameworks/Python.framework/Versions/3.12.4/bin/python3"
        )
        # Version order wins over location order.
        assert exp.resolve_uno_python("darwin", {}, [apps, cask]) == cask
        assert exp.resolve_uno_python("darwin", {}, [cask, apps]) == cask

    def test_darwin_version_minor_beats_major_prefix(self, exp) -> None:
        base = (
            "/Applications/LibreOffice.app/Contents/Frameworks/"
            "Python.framework/Versions/{}"
        )
        short = base.format("3.11")
        dotted = base.format("3.11.9")
        assert exp.resolve_uno_python("darwin", {}, [short, dotted]) == dotted

    def test_darwin_no_candidates_fails(self, exp) -> None:
        with pytest.raises(exp.Failure, match="no LibreOffice Python.framework"):
            exp.resolve_uno_python("darwin", {}, [])

    def test_other_platforms_keep_the_system_default(self, exp) -> None:
        for platform in ("linux", "freebsd14", "netbsd10"):
            assert (
                exp.resolve_uno_python(platform, {}, ["/irrelevant/candidate"])
                == exp.DEFAULT_UNO_PYTHON
            )
        assert exp.DEFAULT_UNO_PYTHON == "/usr/bin/python3"


# ---------------------------------------------------------------------------
# soffice discovery (export_pdf.select_soffice)
# ---------------------------------------------------------------------------


class TestSelectSoffice:
    def test_path_result_wins_everywhere(self, exp) -> None:
        assert (
            exp.select_soffice("/usr/bin/soffice", "darwin", ["/Applications/x"])
            == "/usr/bin/soffice"
        )
        assert exp.select_soffice("/usr/bin/soffice", "linux", []) == "/usr/bin/soffice"

    def test_darwin_fallback_order(self, exp, tmp_path: Path) -> None:
        first = tmp_path / "A" / "soffice"
        first.parent.mkdir(parents=True)
        first.write_text("", encoding="utf-8")
        second = tmp_path / "B" / "soffice"
        second.parent.mkdir(parents=True)
        second.write_text("", encoding="utf-8")
        missing = tmp_path / "C" / "soffice"
        # The first existing candidate, in the given order, wins.
        assert exp.select_soffice(None, "darwin", [str(first), str(second)]) == str(
            first
        )
        assert exp.select_soffice(None, "darwin", [str(missing), str(second)]) == str(
            second
        )

    def test_darwin_no_candidate_fails(self, exp) -> None:
        with pytest.raises(exp.Failure, match="soffice not found"):
            exp.select_soffice(None, "darwin", [])

    def test_non_darwin_behavior_unchanged(self, exp) -> None:
        # No soffice on PATH, non-darwin: the legacy bare name is
        # returned so the OS error surfaces at launch time, as before.
        assert exp.select_soffice(None, "linux", ["/whatever/soffice"]) == "soffice"


# ---------------------------------------------------------------------------
# Font-substitution seed (export_pdf.apply_font_seed + committed file)
# ---------------------------------------------------------------------------


class TestFontSeed:
    def test_seed_copied_into_user(self, exp, tmp_path: Path) -> None:
        seed = tmp_path / "seed.xcu"
        seed.write_text("<items/>", encoding="utf-8")
        profile = tmp_path / "profile"
        assert exp.apply_font_seed(profile, seed) is True
        out = profile / "user" / "registrymodifications.xcu"
        assert out.read_text(encoding="utf-8") == "<items/>"

    def test_seed_absent_is_a_noop(self, exp, tmp_path: Path) -> None:
        profile = tmp_path / "profile"
        assert exp.apply_font_seed(profile, tmp_path / "missing.xcu") is False
        assert not (profile / "user").exists()

    def test_profile_url_applies_the_committed_seed(self, exp, tmp_path: Path) -> None:
        profile = tmp_path / "lo-profile"
        exp.profile_url(profile)
        out = profile / "user" / "registrymodifications.xcu"
        committed = BUILD_DIR / "profile-seed" / "registrymodifications.xcu"
        assert out.is_file()
        assert out.read_bytes() == committed.read_bytes()

    def test_committed_seed_rows(self) -> None:
        """The committed seed parses and carries the 4 pairs + enable flag.

        The element names are unqualified (``<item>``, ``<node>``,
        ``<prop>``, ``<value>``) and only the attributes carry the
        ``oor:`` namespace -- exactly as LibreOffice generates the
        file.
        """
        seed = BUILD_DIR / "profile-seed" / "registrymodifications.xcu"
        items = ET.parse(seed).getroot().findall("item")
        assert len(items) == 5
        pairs = [i for i in items if i.get(f"{OOR}path").endswith("/FontPairs")]
        assert len(pairs) == 4
        rows = {}
        for item in pairs:
            node = item.find("node")
            assert node is not None
            props = {
                p.get(f"{OOR}name"): p.findtext("value") for p in node.findall("prop")
            }
            rows[props["ReplaceFont"]] = props
        assert set(rows) == {"Calibri", "Calibri Light", "Cambria", "Consolas"}
        assert rows["Calibri"]["SubstituteFont"] == "Carlito"
        assert rows["Calibri Light"]["SubstituteFont"] == "Carlito"
        assert rows["Cambria"]["SubstituteFont"] == "Caladea"
        assert rows["Consolas"]["SubstituteFont"] == "Cousine"
        assert all(r["Always"] == "true" for r in rows.values())
        assert all(r["OnScreenOnly"] == "false" for r in rows.values())
        flags = [i for i in items if i.get(f"{OOR}path").endswith("/Substitution")]
        assert len(flags) == 1
        flag = flags[0].find("prop")
        assert flag.get(f"{OOR}name") == "Replacement"
        assert flag.findtext("value") == "true"


# ---------------------------------------------------------------------------
# UNO client sys.path bootstrap (export_pdf_uno_client)
# ---------------------------------------------------------------------------


class TestClientBootstrap:
    def test_darwin_inserts_existing_resource_dir(self, client, tmp_path: Path) -> None:
        app = tmp_path / "LibreOffice.app"
        core = app / "Contents" / "Resources" / "python-core"
        core.mkdir(parents=True)
        # The older-layout directory does not exist -> not inserted.
        assert client.darwin_uno_paths([str(app)]) == [str(core)]

    def test_darwin_older_layout(self, client, tmp_path: Path) -> None:
        app = tmp_path / "LibreOffice.app"
        old = app / "Contents" / "Resources" / "python"
        old.mkdir(parents=True)
        assert client.darwin_uno_paths([str(app)]) == [str(old)]

    def test_darwin_first_existing_app_wins(self, client, tmp_path: Path) -> None:
        missing = tmp_path / "nope.app"
        app = tmp_path / "LibreOffice.app"
        core = app / "Contents" / "Resources" / "python-core"
        core.mkdir(parents=True)
        assert client.darwin_uno_paths([str(missing), str(app)]) == [str(core)]

    def test_darwin_nothing_found(self, client, tmp_path: Path) -> None:
        assert client.darwin_uno_paths([str(tmp_path / "nope.app")]) == []

    def test_bootstrap_non_darwin_is_a_noop(self, client) -> None:
        before = list(sys.path)
        client.bootstrap_uno_path("linux")
        assert sys.path == before

    def test_bootstrap_darwin_prepends_paths(
        self, client, tmp_path: Path, monkeypatch
    ) -> None:
        app = tmp_path / "LibreOffice.app"
        core = app / "Contents" / "Resources" / "python-core"
        core.mkdir(parents=True)
        monkeypatch.setattr(client, "darwin_app_dirs", lambda: [str(app)])
        saved = list(sys.path)
        try:
            client.bootstrap_uno_path("darwin")
            assert sys.path[0] == str(core)
            # Idempotent: a second call does not duplicate the entry.
            client.bootstrap_uno_path("darwin")
            assert sys.path.count(str(core)) == 1
        finally:
            sys.path[:] = saved
