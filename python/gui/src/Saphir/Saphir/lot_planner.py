"""Pure-Python planner that splits a file list into batch analysis lots.

Batch analysis (ADR-0020) dispatches files to the AV domains one lot at a
time instead of one file at a time.  Lot sizing keeps every engine
invocation well inside the DomU command-line budget: a small-file lot is
capped at 64 files (probe T7 measured ``ARG_MAX`` = 131072 on the target,
leaving a ~13x margin even with long relative paths), while lots of large
files (>= 16 MiB) are capped at 8 files so a few heavy files cannot
exhaust the batch slot budget on their own.

The planner is deliberately pure (no Qt, no I/O): it consumes
``(path, size)`` pairs as reported by the ``list_files`` protocol and
returns a deterministic plan.  ``size`` may arrive as ``int``, as ``str``
or be missing entirely (protocol section 4.1); unparseable, negative or
non-finite sizes are treated as unknown and the file is classified as
large, so it never ends up in a small-file lot.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

# A file is "large" when its size is at or above this threshold (16 MiB).
LARGE_FILE_THRESHOLD = 16 * 1024 * 1024

# Maximum number of files per lot, by file class.
SMALL_LOT_MAX_FILES = 64
LARGE_LOT_MAX_FILES = 8


@dataclass
class PlannedFile:
    """One file scheduled for batch analysis.

    ``size`` is the coerced size in bytes, or ``None`` when the reported
    size was missing or unparseable; such files are classified as large.
    """

    path: str
    size: int | None = None
    is_large: bool = False


@dataclass
class PlannedLot:
    """A lot of files dispatched together as one engine invocation."""

    files: list[PlannedFile] = field(default_factory=list)


@dataclass
class LotPlan:
    """The full lot plan for one analysis run."""

    lots: list[PlannedLot] = field(default_factory=list)


def plan_lots(files: Iterable[tuple[str, object]]) -> LotPlan:
    """Group ``(path, size)`` pairs into batch lots.

    Small files (< 16 MiB) fill lots of up to 64 files; large files
    (>= 16 MiB, or with an unknown size) fill lots of up to 8 files.  Files
    keep their input order within a lot, and lots appear in the plan in the
    order their first file was seen.  Empty input yields an empty plan.
    """
    lots: list[PlannedLot] = []
    small_lot: list[PlannedFile] = []
    large_lot: list[PlannedFile] = []
    small_open_index: int | None = None
    large_open_index: int | None = None

    for index, (path, size) in enumerate(files):
        coerced_size = _coerce_size(size)
        is_large = coerced_size is None or coerced_size >= LARGE_FILE_THRESHOLD
        planned = PlannedFile(path=path, size=coerced_size, is_large=is_large)
        if is_large:
            if len(large_lot) >= LARGE_LOT_MAX_FILES:
                lots.append(PlannedLot(files=large_lot))
                large_lot = []
            if not large_lot:
                large_open_index = index
            large_lot.append(planned)
        else:
            if len(small_lot) >= SMALL_LOT_MAX_FILES:
                lots.append(PlannedLot(files=small_lot))
                small_lot = []
            if not small_lot:
                small_open_index = index
            small_lot.append(planned)

    # Flush the trailing partial lots, earliest-opened first.
    if small_open_index is not None and large_open_index is not None:
        if small_open_index < large_open_index:
            lots.append(PlannedLot(files=small_lot))
            lots.append(PlannedLot(files=large_lot))
        else:
            lots.append(PlannedLot(files=large_lot))
            lots.append(PlannedLot(files=small_lot))
    elif small_open_index is not None:
        lots.append(PlannedLot(files=small_lot))
    elif large_open_index is not None:
        lots.append(PlannedLot(files=large_lot))

    return LotPlan(lots=lots)


def _coerce_size(size: object) -> int | None:
    """Coerce a ``list_files`` size value to an int, or None if unusable.

    The protocol may report sizes as strings or omit them (folders);
    negative or non-finite values are protocol garbage.  Anything that
    cannot be trusted becomes None so the file is treated as large.
    """
    if size is None:
        return None
    try:
        value = int(size)
    except (TypeError, ValueError, OverflowError):
        try:
            value = int(float(size))
        except (TypeError, ValueError, OverflowError):
            return None
    if value < 0:
        return None
    return value
