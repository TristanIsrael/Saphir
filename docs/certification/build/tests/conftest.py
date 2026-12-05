"""Shared fixtures for the DAT build pipeline unit tests.

The build scripts (``docs/certification/build/*.py``) are standalone
files, not a package: there is no ``__init__.py`` and the directory is
not on any Python path. Each test module therefore loads the script it
needs with ``importlib.util.spec_from_file_location`` through the
``load_module`` fixture below, so the tests exercise exactly the file
the pipeline runs (no copied code under test).

Loading a module has no side effects: every script guards its entry
point with ``if __name__ == "__main__":`` and imports only the standard
library at module level (``export_pdf_uno_client.py`` imports the
LibreOffice ``uno`` binding inside functions, never at import time).

Scope note: these unit tests cover the *pure* logic of the build
scripts (text/slug normalization, TOC numbering validation, page-break
and table-geometry matching, manifest/zip assembly, style derivation,
CLI error paths). The subprocess/orchestration glue (pandoc, soffice,
UNO round-trip, stage chaining) is deliberately not unit-tested here:
it is covered by each script's built-in self-verification and by the
end-to-end ``build.py <lang> all`` runs.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

BUILD_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[4]

_cache: dict[str, ModuleType] = {}


def load_build_module(filename: str) -> ModuleType:
    """Load a build script as a module, cached by file name."""
    if filename in _cache:
        return _cache[filename]
    path = BUILD_DIR / filename
    spec = importlib.util.spec_from_file_location(f"dat_build_{filename[:-3]}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load build script: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _cache[filename] = module
    return module


@pytest.fixture
def load_module() -> callable[[str], ModuleType]:
    return load_build_module


@pytest.fixture
def canonical_odt() -> Path:
    """Path of the read-only canonical DAT ODT (shared pipeline input)."""
    return ROOT / "docs" / "certification" / "DAT_Saphir_original.odt"
