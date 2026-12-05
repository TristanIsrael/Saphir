"""Unit tests for the pure logic of ``export_pdf_uno_client.py``.

The client is normally executed under ``/usr/bin/python3`` (the only
interpreter with the ``uno`` module); its UNO imports live inside
functions, so the module loads fine under the test interpreter.
``count_toc_entries`` is pure duck-typed logic on the UNO document
object and is tested with a fake document/enumeration.
"""

from __future__ import annotations


class FakePara:
    def __init__(self, outline: object) -> None:
        self._outline = outline

    def supportsService(self, name: str) -> bool:
        return name == "com.sun.star.text.Paragraph"

    @property
    def OutlineLevel(self) -> int:
        if self._outline == "raise":
            raise RuntimeError("outline level unavailable")
        return self._outline


class FakeFrame:
    """A non-paragraph text child (page frame): never a TOC entry."""

    def supportsService(self, name: str) -> bool:
        return name == "com.sun.star.text.PageFrame"


class FakeEnum:
    def __init__(self, items: list[object]) -> None:
        self._items = items
        self._k = 0

    def hasMoreElements(self) -> bool:
        return self._k < len(self._items)

    def nextElement(self) -> object:
        it = self._items[self._k]
        self._k += 1
        return it


class FakeText:
    def __init__(self, items: list[object]) -> None:
        self._items = items

    def createEnumeration(self) -> FakeEnum:
        return FakeEnum(self._items)


class FakeDoc:
    def __init__(self, items: list[object]) -> None:
        self._text = FakeText(items)

    def getText(self) -> FakeText:
        return self._text


class TestCountTocEntries:
    def test_counts_outline_levels_1_to_3(self, load_module) -> None:
        mod = load_module("export_pdf_uno_client.py")
        doc = FakeDoc(
            [
                FakePara(1),
                FakePara(2),
                FakePara(3),
                FakePara(0),  # front-matter demotion: excluded
                FakePara(4),  # beyond TOC depth: excluded
                FakePara("raise"),  # failed query: skipped
                FakeFrame(),  # not a paragraph
                FakePara(1),
            ]
        )
        assert mod.count_toc_entries(doc) == 4

    def test_empty_document(self, load_module) -> None:
        mod = load_module("export_pdf_uno_client.py")
        assert mod.count_toc_entries(FakeDoc([])) == 0
