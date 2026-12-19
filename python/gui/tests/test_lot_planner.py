"""Unit tests for the batch-analysis lot planner and FileStatus extension."""

import unittest

from libsaphir import FileStatus
from Saphir.lot_planner import (
    LARGE_FILE_THRESHOLD,
    LARGE_LOT_MAX_FILES,
    SMALL_LOT_MAX_FILES,
    LotPlan,
    PlannedLot,
    _coerce_size,
    plan_lots,
)


def _small_files(count, start=0):
    """Build ``count`` (path, size) pairs of small files."""
    return [(f"/media/small/{start + i}.txt", 1024) for i in range(count)]


def _large_files(count, start=0):
    """Build ``count`` (path, size) pairs of large files."""
    return [
        (f"/media/large/{start + i}.bin", LARGE_FILE_THRESHOLD) for i in range(count)
    ]


class TestFileStatusAppendOnly(unittest.TestCase):
    """The FileStatus enum must grow append-only (consecutive 9-11)."""

    def test_new_members_pinned_values(self):
        self.assertEqual(FileStatus.FileFingerprinting.value, 9)
        self.assertEqual(FileStatus.FileFingerprintError.value, 10)
        self.assertEqual(FileStatus.FileAnalysisRequested.value, 11)

    def test_existing_members_unchanged(self):
        expected = {
            "FileStatusUndefined": 0,
            "GettingFile": 1,
            "FileAvailableInRepository": 2,
            "FileAnalysing": 3,
            "FileAnalysisError": 4,
            "FileClean": 5,
            "FileInfected": 6,
            "FileCopyError": 7,
            "FileCopySuccess": 8,
        }
        for name, value in expected.items():
            self.assertEqual(getattr(FileStatus, name).value, value)

    def test_no_duplicate_values(self):
        values = [member.value for member in FileStatus]
        self.assertEqual(len(values), len(set(values)))

    def test_member_count(self):
        # 9 legacy members (0-8) + 3 new ones appended consecutively (9-11).
        self.assertEqual(len(FileStatus), 12)


class TestPlanLots(unittest.TestCase):
    """Lot grouping, boundaries, ordering and membership rules."""

    def test_empty_input_yields_empty_plan(self):
        plan = plan_lots([])
        self.assertEqual(plan, LotPlan(lots=[]))
        self.assertEqual(plan.lots, [])

    def test_small_lot_boundary_64_files(self):
        plan = plan_lots(_small_files(SMALL_LOT_MAX_FILES))
        self.assertEqual(len(plan.lots), 1)
        self.assertEqual(len(plan.lots[0].files), SMALL_LOT_MAX_FILES)
        self.assertTrue(all(not f.is_large for f in plan.lots[0].files))

    def test_small_corpus_spills_to_second_lot(self):
        plan = plan_lots(_small_files(SMALL_LOT_MAX_FILES + 1))
        self.assertEqual([len(lot.files) for lot in plan.lots], [64, 1])

    def test_large_lot_boundary_8_files(self):
        plan = plan_lots(_large_files(LARGE_LOT_MAX_FILES))
        self.assertEqual(len(plan.lots), 1)
        self.assertEqual(len(plan.lots[0].files), LARGE_LOT_MAX_FILES)
        self.assertTrue(all(f.is_large for f in plan.lots[0].files))

    def test_large_corpus_spills_to_second_lot(self):
        plan = plan_lots(_large_files(LARGE_LOT_MAX_FILES + 1))
        self.assertEqual([len(lot.files) for lot in plan.lots], [8, 1])

    def test_threshold_is_inclusive_for_large(self):
        below = plan_lots([("/a", LARGE_FILE_THRESHOLD - 1)])
        at = plan_lots([("/a", LARGE_FILE_THRESHOLD)])
        self.assertFalse(below.lots[0].files[0].is_large)
        self.assertTrue(at.lots[0].files[0].is_large)

    def test_mixed_corpus_keeps_classes_separate(self):
        files = (
            _small_files(10)
            + _large_files(3)
            + _small_files(60, 100)
            + _large_files(5, 100)
        )
        plan = plan_lots(files)
        self.assertEqual([len(lot.files) for lot in plan.lots], [64, 8, 6])
        self.assertTrue(all(not f.is_large for f in plan.lots[0].files))
        self.assertTrue(all(f.is_large for f in plan.lots[1].files))
        self.assertTrue(all(not f.is_large for f in plan.lots[2].files))

    def test_trailing_lots_flushed_in_open_order(self):
        # Large seen first: the large lot must precede the small one.
        plan = plan_lots(_large_files(3) + _small_files(2))
        self.assertEqual([len(lot.files) for lot in plan.lots], [3, 2])
        self.assertTrue(all(f.is_large for f in plan.lots[0].files))
        # Small seen first: the small lot must precede the large one.
        plan = plan_lots(_small_files(2) + _large_files(3))
        self.assertEqual([len(lot.files) for lot in plan.lots], [2, 3])
        self.assertTrue(all(f.is_large for f in plan.lots[1].files))

    def test_files_keep_input_order_within_lot(self):
        plan = plan_lots(_small_files(10))
        paths = [f.path for f in plan.lots[0].files]
        self.assertEqual(paths, [f"/media/small/{i}.txt" for i in range(10)])

    def test_deterministic_same_input_same_plan(self):
        files = _small_files(70) + _large_files(9) + _small_files(3, 200)
        self.assertEqual(plan_lots(files), plan_lots(files))

    def test_every_file_in_exactly_one_lot(self):
        files = _small_files(130) + _large_files(17, 200) + _small_files(3, 300)
        plan = plan_lots(files)
        planned = [f.path for lot in plan.lots for f in lot.files]
        self.assertEqual(sorted(planned), sorted(path for path, _ in files))
        self.assertEqual(len(planned), len(set(planned)))
        self.assertEqual(len(planned), len(files))

    def test_missing_size_treated_as_large(self):
        plan = plan_lots([("/folder-entry", None)])
        planned = plan.lots[0].files[0]
        self.assertTrue(planned.is_large)
        self.assertIsNone(planned.size)

    def test_unknown_sizes_fill_large_lots(self):
        files = [(f"/media/unknown/{i}.bin", None) for i in range(9)]
        plan = plan_lots(files)
        self.assertEqual([len(lot.files) for lot in plan.lots], [8, 1])
        self.assertTrue(all(f.is_large for lot in plan.lots for f in lot.files))

    def test_string_sizes_classified_by_value(self):
        plan = plan_lots([("/small", "1024"), ("/large", str(LARGE_FILE_THRESHOLD))])
        by_path = {f.path: f for lot in plan.lots for f in lot.files}
        self.assertEqual(by_path["/small"].size, 1024)
        self.assertFalse(by_path["/small"].is_large)
        self.assertEqual(by_path["/large"].size, LARGE_FILE_THRESHOLD)
        self.assertTrue(by_path["/large"].is_large)

    def test_planned_lot_defaults_to_empty_file_list(self):
        self.assertEqual(PlannedLot().files, [])


class TestSizeCoercion(unittest.TestCase):
    """Defensive ``list_files`` size coercion rules."""

    def test_int_size_kept(self):
        self.assertEqual(_coerce_size(1234), 1234)

    def test_zero_size_is_valid(self):
        self.assertEqual(_coerce_size(0), 0)

    def test_numeric_string_size(self):
        self.assertEqual(_coerce_size("1234"), 1234)

    def test_float_string_size_truncated(self):
        self.assertEqual(_coerce_size("12.9"), 12)

    def test_none_size_is_none(self):
        self.assertIsNone(_coerce_size(None))

    def test_unparseable_size_is_none(self):
        self.assertIsNone(_coerce_size("not-a-size"))
        self.assertIsNone(_coerce_size(object()))
        self.assertIsNone(_coerce_size([1, 2]))

    def test_negative_size_is_none(self):
        self.assertIsNone(_coerce_size(-5))

    def test_non_finite_size_is_none(self):
        self.assertIsNone(_coerce_size(float("inf")))
        self.assertIsNone(_coerce_size(float("-inf")))
        self.assertIsNone(_coerce_size(float("nan")))


if __name__ == "__main__":
    unittest.main()
