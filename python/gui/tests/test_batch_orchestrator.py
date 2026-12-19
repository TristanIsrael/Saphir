"""Unit tests for the P2 batch orchestration core (batch_orchestrator).

Tests cover:

- run registry (uuid4 run/lot ids, reset discarding the registry);
- both AV components dispatched per lot and the <=4 in-flight window;
- fingerprint-before-dispatch and fingerprinting overlap with the scan;
- fingerprint failure exclusion (FileFingerprintError, no dispatch);
- consensus aggregation (>=2 verdicts, terminal statuses, skip_copy);
- stop halts dispatch while in-flight lots resolve, resume re-dispatches
  only files lacking a verdict (to components missing it), keeping the
  run_id and issuing new lot_ids;
- reset clears everything;
- deterministic lot ordering.

The orchestrator is pure: dispatch, fingerprinting and status updates are
injected callables, so no broker, Qt event loop or filesystem is needed.
"""

import unittest
import uuid

from libsaphir import ANTIVIRUS_NEEDED, FileStatus
from Saphir.batch_orchestrator import (
    MAX_IN_FLIGHT_LOTS_PER_COMPONENT,
    BatchOrchestrator,
)
from Saphir.lot_planner import SMALL_LOT_MAX_FILES

COMPONENT_A = "saphir-av-clamav"
COMPONENT_B = "saphir-av-eset"
DISK = "/dev/sdb"
SMALL_SIZE = 1024
LARGE_SIZE = 16 * 1024 * 1024

# One file more than the in-flight window allows: forces more planned lots
# than the window can hold at once.
OVER_WINDOW_FILES = MAX_IN_FLIGHT_LOTS_PER_COMPONENT * SMALL_LOT_MAX_FILES + 1


class DispatchRecorder:
    """Collects dispatched lots per component (component -> AnalysisLots)."""

    def __init__(self):
        self.calls = {}

    def __call__(self, component, lot):
        self.calls.setdefault(component, []).append(lot)

    def lots(self, component):
        return self.calls.get(component, [])

    def dispatched_paths(self, component):
        paths = set()
        for lot in self.lots(component):
            for file in lot.files:
                paths.add(file.path)
        return paths


class FingerprintProvider:
    """Fingerprints paths; failing paths raise (provider failure)."""

    def __init__(self, failing=()):
        self.failing = set(failing)
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path in self.failing:
            raise RuntimeError("fingerprint unavailable")
        return "fp:" + path


def make_small_files(count):
    return [(f"/disk/file_{i:03d}.txt", SMALL_SIZE) for i in range(count)]


def _noop_file_updated(path, status):
    """Default file_updated callback: records nothing."""


def make_orchestrator(
    dispatch,
    fingerprint=None,
    file_updated=None,
    on_run_complete=None,
):
    """Build a two-component orchestrator over the test doubles."""
    return BatchOrchestrator(
        components=[COMPONENT_A, COMPONENT_B],
        dispatch_lot=dispatch,
        fingerprint=fingerprint if fingerprint is not None else FingerprintProvider(),
        file_updated=file_updated if file_updated is not None else _noop_file_updated,
        on_run_complete=on_run_complete,
    )


class TestConstruction(unittest.TestCase):
    def test_requires_at_least_antivirus_needed_components(self):
        with self.assertRaises(ValueError):
            BatchOrchestrator(
                components=[COMPONENT_A],
                dispatch_lot=lambda component, lot: None,
                fingerprint=lambda path: "fp",
                file_updated=_noop_file_updated,
            )
        self.assertEqual(ANTIVIRUS_NEEDED, 2)

    def test_rejects_duplicate_components(self):
        with self.assertRaises(ValueError):
            BatchOrchestrator(
                components=[COMPONENT_A, COMPONENT_A],
                dispatch_lot=lambda component, lot: None,
                fingerprint=lambda path: "fp",
                file_updated=_noop_file_updated,
            )

    def test_components_property(self):
        orch = make_orchestrator(DispatchRecorder())
        self.assertEqual(orch.components, (COMPONENT_A, COMPONENT_B))


class TestRunRegistry(unittest.TestCase):
    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.fingerprint = FingerprintProvider()

    def test_run_id_is_uuid4(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        run_id = orch.start(DISK, make_small_files(3))
        uuid.UUID(run_id)  # raises ValueError when malformed

    def test_start_raises_when_run_active(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(DISK, make_small_files(2))
        with self.assertRaises(RuntimeError):
            orch.start(DISK, make_small_files(2))

    def test_start_without_files_completes_immediately(self):
        summaries = []
        orch = make_orchestrator(
            self.dispatch, self.fingerprint, on_run_complete=summaries.append
        )
        orch.start(DISK, [])
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0].total, 0)

    def test_duplicate_paths_deduplicated(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(
            DISK,
            [("/disk/a.txt", 10), ("/disk/a.txt", 99), ("/disk/b.txt", 20)],
        )
        orch.pump()
        self.assertEqual(
            self.dispatch.dispatched_paths(COMPONENT_A),
            {"/disk/a.txt", "/disk/b.txt"},
        )

    def test_fingerprints_computed_before_dispatch(self):
        files = make_small_files(4)
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(DISK, files)
        orch.pump()
        # Every file of the dispatched lot was fingerprinted first.
        self.assertEqual(
            sorted(self.fingerprint.calls),
            sorted(path for path, _ in files),
        )
        dispatched = self.dispatch.dispatched_paths(COMPONENT_A)
        self.assertTrue(dispatched)
        self.assertTrue(dispatched.issubset(set(self.fingerprint.calls)))

    def test_dispatched_lot_carries_run_and_disk(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        run_id = orch.start(DISK, make_small_files(2))
        orch.pump()
        for lots in self.dispatch.calls.values():
            for lot in lots:
                self.assertEqual(lot.run_id, run_id)
                self.assertEqual(lot.disk, DISK)
                self.assertTrue(all(f.fingerprint for f in lot.files))

    def test_lot_ids_unique_per_component_and_shared(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(DISK, make_small_files(OVER_WINDOW_FILES))
        for _ in range(MAX_IN_FLIGHT_LOTS_PER_COMPONENT + 1):
            orch.pump()
        for component in (COMPONENT_A, COMPONENT_B):
            ids = [lot.lot_id for lot in self.dispatch.lots(component)]
            self.assertEqual(len(ids), MAX_IN_FLIGHT_LOTS_PER_COMPONENT)
            self.assertEqual(len(ids), len(set(ids)))
        # One shared lot_id across components for each lot.
        self.assertEqual(
            [lot.lot_id for lot in self.dispatch.lots(COMPONENT_A)],
            [lot.lot_id for lot in self.dispatch.lots(COMPONENT_B)],
        )

    def test_reset_discards_registry(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        first_run = orch.start(DISK, make_small_files(3))
        orch.reset()
        second_run = orch.start(DISK, make_small_files(3))
        self.assertNotEqual(first_run, second_run)
        self.assertEqual(orch.run_id, second_run)

    def test_unknown_file_returns_none(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(DISK, make_small_files(1))
        self.assertIsNone(orch.get_file_status("/disk/unknown.txt"))
        self.assertFalse(orch.is_copy_skipped("/disk/unknown.txt"))


class TestDispatchWindow(unittest.TestCase):
    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.orch = make_orchestrator(self.dispatch)

    def _complete_lot(self, lot, components, verdict=FileStatus.FileClean):
        """Report every file's verdict, then close the lot on all components."""
        for file in lot.files:
            for component in components:
                self.orch.report_file_result(component, file.path, verdict)
        for component in components:
            self.orch.report_lot_done(component, lot.lot_id)

    def test_both_components_dispatched_for_every_lot(self):
        self.orch.start(DISK, make_small_files(8))
        self.orch.pump()
        self.assertTrue(self.dispatch.lots(COMPONENT_A))
        self.assertEqual(
            [lot.lot_id for lot in self.dispatch.lots(COMPONENT_A)],
            [lot.lot_id for lot in self.dispatch.lots(COMPONENT_B)],
        )

    def test_in_flight_window_capped(self):
        self.orch.start(DISK, make_small_files(OVER_WINDOW_FILES))
        for _ in range(MAX_IN_FLIGHT_LOTS_PER_COMPONENT + 2):
            self.orch.pump()
        self.assertEqual(
            len(self.dispatch.lots(COMPONENT_A)),
            MAX_IN_FLIGHT_LOTS_PER_COMPONENT,
        )
        self.assertEqual(
            self.orch.in_flight_lot_count(COMPONENT_A),
            MAX_IN_FLIGHT_LOTS_PER_COMPONENT,
        )
        self.assertEqual(
            self.orch.in_flight_lot_count(COMPONENT_B),
            MAX_IN_FLIGHT_LOTS_PER_COMPONENT,
        )

    def test_resolving_lot_frees_window_slot(self):
        self.orch.start(DISK, make_small_files(OVER_WINDOW_FILES))
        for _ in range(MAX_IN_FLIGHT_LOTS_PER_COMPONENT + 1):
            self.orch.pump()
        first_lot = self.dispatch.lots(COMPONENT_A)[0]
        self._complete_lot(first_lot, (COMPONENT_A, COMPONENT_B))
        self.orch.pump()
        self.assertEqual(
            len(self.dispatch.lots(COMPONENT_A)),
            MAX_IN_FLIGHT_LOTS_PER_COMPONENT + 1,
        )

    def test_file_status_lifecycle(self):
        updates = []
        orch = make_orchestrator(
            self.dispatch,
            file_updated=lambda path, status: updates.append((path, status)),
        )
        orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.assertEqual(
            orch.get_file_status("/disk/f.txt"), FileStatus.FileStatusUndefined
        )
        orch.pump()
        self.assertEqual(
            orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisRequested
        )
        lot = self.dispatch.lots(COMPONENT_A)[0]
        for component in (COMPONENT_A, COMPONENT_B):
            orch.report_file_result(component, "/disk/f.txt", FileStatus.FileClean)
            orch.report_lot_done(component, lot.lot_id)
        self.assertEqual(orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)
        # Transitions observed through the injected file_updated callback.
        self.assertIn(("/disk/f.txt", FileStatus.FileFingerprinting), updates)
        self.assertIn(("/disk/f.txt", FileStatus.FileAnalysisRequested), updates)
        self.assertIn(("/disk/f.txt", FileStatus.FileClean), updates)


class TestFingerprintFailure(unittest.TestCase):
    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.fingerprint = FingerprintProvider(failing={"/disk/bad.txt"})

    def test_fingerprint_error_excluded_and_not_dispatched(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(
            DISK, [("/disk/bad.txt", SMALL_SIZE), ("/disk/good.txt", SMALL_SIZE)]
        )
        orch.pump()
        self.assertEqual(
            orch.get_file_status("/disk/bad.txt"), FileStatus.FileFingerprintError
        )
        self.assertNotIn("/disk/bad.txt", self.dispatch.dispatched_paths(COMPONENT_A))
        self.assertIn("/disk/good.txt", self.dispatch.dispatched_paths(COMPONENT_A))
        self.assertEqual(
            orch.get_file_status("/disk/good.txt"), FileStatus.FileAnalysisRequested
        )

    def test_fingerprint_error_marks_copy_skipped(self):
        orch = make_orchestrator(self.dispatch, self.fingerprint)
        orch.start(DISK, [("/disk/bad.txt", SMALL_SIZE)])
        orch.pump()
        self.assertTrue(orch.is_copy_skipped("/disk/bad.txt"))

    def test_fingerprint_error_completes_run(self):
        summaries = []
        orch = make_orchestrator(
            self.dispatch, self.fingerprint, on_run_complete=summaries.append
        )
        orch.start(DISK, [("/disk/bad.txt", SMALL_SIZE)])
        orch.pump()
        self.assertEqual(len(summaries), 1)
        self.assertEqual(summaries[0].total, 1)
        self.assertEqual(summaries[0].fingerprint_error, 1)
        self.assertEqual(summaries[0].skipped_copy, 1)

    def test_file_updated_callback_on_fingerprint_error(self):
        updates = []
        orch = make_orchestrator(
            self.dispatch,
            self.fingerprint,
            file_updated=lambda path, status: updates.append((path, status)),
        )
        orch.start(DISK, [("/disk/bad.txt", SMALL_SIZE)])
        orch.pump()
        self.assertIn(("/disk/bad.txt", FileStatus.FileFingerprintError), updates)


class TestVerdictAggregation(unittest.TestCase):
    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.orch = make_orchestrator(self.dispatch)
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        self.lot = self.dispatch.lots(COMPONENT_A)[0]

    def _close_lot(self):
        self.orch.report_lot_done(COMPONENT_A, self.lot.lot_id)
        self.orch.report_lot_done(COMPONENT_B, self.lot.lot_id)

    def _verdicts(self, verdict_a, verdict_b=None):
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", verdict_a)
        if verdict_b is not None:
            self.orch.report_file_result(COMPONENT_B, "/disk/f.txt", verdict_b)
        self._close_lot()

    def test_two_clean_verdicts_file_clean(self):
        self._verdicts(FileStatus.FileClean, FileStatus.FileClean)
        self.assertEqual(self.orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)
        self.assertFalse(self.orch.is_copy_skipped("/disk/f.txt"))

    def test_any_infected_verdict_file_infected(self):
        self._verdicts(FileStatus.FileInfected, FileStatus.FileClean)
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileInfected
        )

    def test_both_infected_file_infected(self):
        self._verdicts(FileStatus.FileInfected, FileStatus.FileInfected)
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileInfected
        )

    def test_mixed_verdicts_file_analysis_error_and_skip_copy(self):
        self._verdicts(FileStatus.FileClean, FileStatus.FileAnalysisError)
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisError
        )
        self.assertTrue(self.orch.is_copy_skipped("/disk/f.txt"))

    def test_fewer_verdicts_than_needed_file_analysis_error(self):
        # Only component A reports before the lot completes: consensus is
        # unreachable, the file must fail analysis and be excluded from copy.
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self._close_lot()
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisError
        )
        self.assertTrue(self.orch.is_copy_skipped("/disk/f.txt"))

    def test_single_verdict_not_terminal_before_lot_done(self):
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self.assertNotIn(
            self.orch.get_file_status("/disk/f.txt"),
            {
                FileStatus.FileClean,
                FileStatus.FileInfected,
                FileStatus.FileAnalysisError,
            },
        )

    def test_verdict_from_unknown_component_ignored(self):
        self.orch.report_file_result(
            "saphir-unknown", "/disk/f.txt", FileStatus.FileInfected
        )
        self.orch.report_lot_done("saphir-unknown", self.lot.lot_id)
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self.orch.report_file_result(COMPONENT_B, "/disk/f.txt", FileStatus.FileClean)
        self._close_lot()
        self.assertEqual(self.orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)

    def test_invalid_verdict_ignored(self):
        self.orch.report_file_result(
            COMPONENT_A, "/disk/f.txt", FileStatus.FileAnalysing
        )
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self.orch.report_file_result(COMPONENT_B, "/disk/f.txt", FileStatus.FileClean)
        self._close_lot()
        self.assertEqual(self.orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)

    def test_verdict_after_resolution_ignored(self):
        self._verdicts(FileStatus.FileClean, FileStatus.FileClean)
        self.orch.report_file_result(
            COMPONENT_A, "/disk/f.txt", FileStatus.FileInfected
        )
        self.assertEqual(self.orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)

    def test_verdict_for_unknown_file_ignored(self):
        self.orch.report_file_result(
            COMPONENT_A, "/disk/other.txt", FileStatus.FileInfected
        )
        self.assertIsNone(self.orch.get_file_status("/disk/other.txt"))

    def test_run_complete_fires_once_with_summary(self):
        summaries = []
        dispatch = DispatchRecorder()
        orch = make_orchestrator(dispatch, on_run_complete=summaries.append)
        orch.start(DISK, [("/disk/a.txt", SMALL_SIZE), ("/disk/b.txt", SMALL_SIZE)])
        orch.pump()
        lot = dispatch.lots(COMPONENT_A)[0]
        for file in lot.files:
            for component in (COMPONENT_A, COMPONENT_B):
                orch.report_file_result(component, file.path, FileStatus.FileClean)
        for component in (COMPONENT_A, COMPONENT_B):
            orch.report_lot_done(component, lot.lot_id)
        self.assertEqual(len(summaries), 1)
        summary = summaries[0]
        self.assertEqual(summary.run_id, orch.run_id)
        self.assertEqual(summary.total, 2)
        self.assertEqual(summary.clean, 2)
        self.assertEqual(summary.infected, 0)
        self.assertEqual(summary.analysis_error, 0)
        self.assertEqual(summary.fingerprint_error, 0)
        self.assertEqual(summary.skipped_copy, 0)

    def test_run_complete_counts_mixed_outcomes(self):
        summaries = []
        dispatch = DispatchRecorder()
        fingerprint = FingerprintProvider(failing={"/disk/err.txt"})
        orch = make_orchestrator(
            dispatch, fingerprint, on_run_complete=summaries.append
        )
        orch.start(
            DISK,
            [
                ("/disk/clean.txt", SMALL_SIZE),
                ("/disk/infected.txt", SMALL_SIZE),
                ("/disk/err.txt", SMALL_SIZE),
            ],
        )
        orch.pump()
        # err.txt was excluded before dispatch; the other two share one lot.
        lot = dispatch.lots(COMPONENT_A)[0]
        self.assertEqual(
            {f.path for f in lot.files}, {"/disk/clean.txt", "/disk/infected.txt"}
        )
        for component in (COMPONENT_A, COMPONENT_B):
            orch.report_file_result(component, "/disk/clean.txt", FileStatus.FileClean)
            orch.report_file_result(
                component, "/disk/infected.txt", FileStatus.FileInfected
            )
        for component in (COMPONENT_A, COMPONENT_B):
            orch.report_lot_done(component, lot.lot_id)
        self.assertEqual(len(summaries), 1)
        summary = summaries[0]
        self.assertEqual(summary.total, 3)
        self.assertEqual(summary.clean, 1)
        self.assertEqual(summary.infected, 1)
        self.assertEqual(summary.fingerprint_error, 1)
        self.assertEqual(summary.analysis_error, 0)
        self.assertEqual(summary.skipped_copy, 1)

    def test_file_updated_callback_on_resolution(self):
        updates = []
        dispatch = DispatchRecorder()
        orch = make_orchestrator(
            dispatch, file_updated=lambda path, status: updates.append((path, status))
        )
        orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        orch.pump()
        lot = dispatch.lots(COMPONENT_A)[0]
        orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        orch.report_file_result(COMPONENT_B, "/disk/f.txt", FileStatus.FileInfected)
        orch.report_lot_done(COMPONENT_A, lot.lot_id)
        orch.report_lot_done(COMPONENT_B, lot.lot_id)
        self.assertIn(("/disk/f.txt", FileStatus.FileInfected), updates)


class TestStopResume(unittest.TestCase):
    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.fingerprint = FingerprintProvider()
        self.orch = make_orchestrator(self.dispatch, self.fingerprint)

    def _complete_lot(self, lot, components, verdict=FileStatus.FileClean):
        for file in lot.files:
            for component in components:
                self.orch.report_file_result(component, file.path, verdict)
        for component in components:
            self.orch.report_lot_done(component, lot.lot_id)

    def test_stop_requires_active_run(self):
        with self.assertRaises(RuntimeError):
            self.orch.stop()

    def test_resume_requires_active_run(self):
        with self.assertRaises(RuntimeError):
            self.orch.resume()

    def test_stop_blocks_new_dispatch(self):
        self.orch.start(DISK, make_small_files(OVER_WINDOW_FILES))
        for _ in range(MAX_IN_FLIGHT_LOTS_PER_COMPONENT + 1):
            self.orch.pump()
        self.assertEqual(
            len(self.dispatch.lots(COMPONENT_A)), MAX_IN_FLIGHT_LOTS_PER_COMPONENT
        )
        self.orch.stop()
        self.assertTrue(self.orch.stopped)
        # Resolve every in-flight lot; the pipeline must stay halted.
        for component in (COMPONENT_A, COMPONENT_B):
            for lot in self.dispatch.lots(component):
                self._complete_lot(lot, (component,))
        self.orch.pump()
        self.orch.pump()
        self.assertEqual(
            len(self.dispatch.lots(COMPONENT_A)), MAX_IN_FLIGHT_LOTS_PER_COMPONENT
        )

    def test_in_flight_lots_resolve_after_stop(self):
        self.orch.start(DISK, make_small_files(3))
        self.orch.pump()
        self.orch.stop()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self._complete_lot(lot, (COMPONENT_A, COMPONENT_B))
        self.assertEqual(
            self.orch.get_file_status("/disk/file_000.txt"), FileStatus.FileClean
        )

    def test_resume_keeps_run_id_and_issues_new_lot_ids(self):
        self.orch.start(DISK, make_small_files(10))
        self.orch.pump()
        run_id = self.orch.run_id
        lots_before = [lot.lot_id for lot in self.dispatch.lots(COMPONENT_A)]
        self.orch.stop()
        self.orch.resume()
        self.assertFalse(self.orch.stopped)
        self.assertEqual(self.orch.run_id, run_id)
        self.orch.pump()
        new_lots = [
            lot.lot_id
            for lot in self.dispatch.lots(COMPONENT_A)
            if lot.lot_id not in lots_before
        ]
        self.assertTrue(new_lots, "resume must issue new lot ids")
        for lot in self.dispatch.lots(COMPONENT_A):
            self.assertEqual(lot.run_id, run_id)

    def test_resume_skips_files_with_verdicts(self):
        self.orch.start(DISK, make_small_files(4))
        self.orch.pump()
        self.orch.report_file_result(
            COMPONENT_A, "/disk/file_000.txt", FileStatus.FileClean
        )
        self.orch.report_file_result(
            COMPONENT_B, "/disk/file_000.txt", FileStatus.FileClean
        )
        lots_before = len(self.dispatch.lots(COMPONENT_A))
        self.orch.stop()
        self.orch.resume()
        self.orch.pump()
        # The file with both verdicts is skipped; the rest is re-dispatched
        # under new lots (paths repeat, so lots — not paths — are compared).
        new_lots = self.dispatch.lots(COMPONENT_A)[lots_before:]
        self.assertTrue(new_lots, "remaining files must be re-dispatched")
        re_dispatched = {f.path for lot in new_lots for f in lot.files}
        self.assertNotIn("/disk/file_000.txt", re_dispatched)
        self.assertEqual(
            re_dispatched,
            {"/disk/file_001.txt", "/disk/file_002.txt", "/disk/file_003.txt"},
        )

    def test_resume_skips_terminal_fingerprint_error_files(self):
        fingerprint = FingerprintProvider(failing={"/disk/bad.txt"})
        orch = make_orchestrator(self.dispatch, fingerprint)
        orch.start(
            DISK, [("/disk/bad.txt", SMALL_SIZE), ("/disk/good.txt", SMALL_SIZE)]
        )
        orch.pump()
        self.assertEqual(
            orch.get_file_status("/disk/bad.txt"), FileStatus.FileFingerprintError
        )
        bad_calls_before = fingerprint.calls.count("/disk/bad.txt")
        orch.stop()
        orch.resume()
        orch.pump()
        # The terminal fingerprint-error file is never processed again.
        self.assertEqual(fingerprint.calls.count("/disk/bad.txt"), bad_calls_before)
        self.assertEqual(
            orch.get_file_status("/disk/bad.txt"), FileStatus.FileFingerprintError
        )
        # The healthy file was re-dispatched under a new lot.
        self.assertIn("/disk/good.txt", self.dispatch.dispatched_paths(COMPONENT_A))

    def test_resume_re_dispatches_only_to_missing_component(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        lots_b_before = len(self.dispatch.lots(COMPONENT_B))
        self.orch.stop()
        self.orch.resume()
        self.orch.pump()
        # Component A already holds a verdict: nothing new dispatched there.
        self.assertEqual(len(self.dispatch.lots(COMPONENT_A)), 1)
        # Component B lacks the verdict: the file was re-dispatched to it.
        new_b_lots = self.dispatch.lots(COMPONENT_B)[lots_b_before:]
        self.assertTrue(new_b_lots)
        for lot in new_b_lots:
            self.assertEqual([f.path for f in lot.files], ["/disk/f.txt"])


class TestLotError(unittest.TestCase):
    """``report_lot_error``: a failed lot leaves its files non-terminal."""

    def setUp(self):
        self.dispatch = DispatchRecorder()
        self.fingerprint = FingerprintProvider()
        self.orch = make_orchestrator(self.dispatch, self.fingerprint)

    def test_error_keeps_file_non_terminal_and_frees_slots(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        # No terminal verdict despite the recorded clean verdict.
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisRequested
        )
        # The lot is gone and both slots are freed (no leak).
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_A), 0)
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_B), 0)

    def test_late_done_after_error_is_ignored(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        # The other component's late done finds no active lot.
        self.orch.report_lot_done(COMPONENT_B, lot.lot_id)
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_B), 0)
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisRequested
        )

    def test_done_then_error_does_not_double_free_slot(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_lot_done(COMPONENT_B, lot.lot_id)
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        # B's slot was already freed by its done: it must not go negative.
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_B), 0)
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_A), 0)

    def test_unknown_and_duplicate_errors_are_ignored(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_lot_error(COMPONENT_A, "unknown-lot")
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_A), 1)
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        # A second error for the same lot is a no-op.
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        self.assertEqual(self.orch.in_flight_lot_count(COMPONENT_A), 0)

    def test_resume_after_error_redispatches_to_both_components(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        self.orch.stop()
        self.orch.resume()
        self.orch.pump()
        self.orch.pump()
        # No verdict was recorded: both components receive a new lot.
        for component in (COMPONENT_A, COMPONENT_B):
            lots = self.dispatch.lots(component)
            self.assertEqual(len(lots), 2)
            self.assertNotEqual(lots[1].lot_id, lot.lot_id)
            self.assertEqual([f.path for f in lots[1].files], ["/disk/f.txt"])

    def test_resume_resolves_file_fully_verdicted_before_the_error(self):
        self.orch.start(DISK, [("/disk/f.txt", SMALL_SIZE)])
        self.orch.pump()
        lot = self.dispatch.lots(COMPONENT_A)[0]
        self.orch.report_file_result(COMPONENT_A, "/disk/f.txt", FileStatus.FileClean)
        self.orch.report_file_result(COMPONENT_B, "/disk/f.txt", FileStatus.FileClean)
        self.orch.report_lot_error(COMPONENT_A, lot.lot_id)
        self.assertEqual(
            self.orch.get_file_status("/disk/f.txt"), FileStatus.FileAnalysisRequested
        )
        # Resume resolves the orphan by consensus instead of hanging the run.
        self.orch.stop()
        self.orch.resume()
        self.assertEqual(self.orch.get_file_status("/disk/f.txt"), FileStatus.FileClean)


class TestReset(unittest.TestCase):
    def test_reset_clears_everything(self):
        orch = make_orchestrator(DispatchRecorder())
        orch.start(DISK, make_small_files(5))
        orch.pump()
        orch.reset()
        self.assertIsNone(orch.run_id)
        self.assertFalse(orch.stopped)
        self.assertIsNone(orch.get_file_status("/disk/file_000.txt"))
        self.assertFalse(orch.is_copy_skipped("/disk/file_000.txt"))
        self.assertEqual(orch.in_flight_lot_count(COMPONENT_A), 0)
        self.assertEqual(orch.in_flight_lot_count(COMPONENT_B), 0)
        with self.assertRaises(RuntimeError):
            orch.stop()

    def test_reset_during_stop_allows_new_run(self):
        orch = make_orchestrator(DispatchRecorder())
        orch.start(DISK, make_small_files(2))
        orch.stop()
        orch.reset()
        run_id = orch.start(DISK, make_small_files(2))
        self.assertIsNotNone(run_id)


class TestDeterministicOrdering(unittest.TestCase):
    def test_first_lot_follows_plan_order(self):
        dispatch = DispatchRecorder()
        orch = make_orchestrator(dispatch)
        files = make_small_files(10)
        orch.start(DISK, files)
        orch.pump()
        lot = dispatch.lots(COMPONENT_A)[0]
        self.assertEqual([f.path for f in lot.files], [path for path, _ in files])

    def test_same_paths_dispatched_to_both_components(self):
        dispatch = DispatchRecorder()
        orch = make_orchestrator(dispatch)
        orch.start(DISK, make_small_files(OVER_WINDOW_FILES))
        for _ in range(MAX_IN_FLIGHT_LOTS_PER_COMPONENT):
            orch.pump()
        self.assertEqual(
            [[f.path for f in lot.files] for lot in dispatch.lots(COMPONENT_A)],
            [[f.path for f in lot.files] for lot in dispatch.lots(COMPONENT_B)],
        )

    def test_lot_order_matches_planner(self):
        # The small lot opens first in the plan, so it dispatches first.
        dispatch = DispatchRecorder()
        orch = make_orchestrator(dispatch)
        files = [
            ("/disk/small_a.txt", SMALL_SIZE),
            ("/disk/big.bin", LARGE_SIZE),
            ("/disk/small_b.txt", SMALL_SIZE),
        ]
        orch.start(DISK, files)
        orch.pump()
        orch.pump()
        lots = dispatch.lots(COMPONENT_A)
        self.assertEqual(len(lots), 2)
        self.assertEqual(
            [f.path for f in lots[0].files], ["/disk/small_a.txt", "/disk/small_b.txt"]
        )
        self.assertEqual([f.path for f in lots[1].files], ["/disk/big.bin"])


class TestConcurrentLifecycleGuards(unittest.TestCase):
    """Lifecycle changes landing while the fingerprint round trip blocks.

    The fingerprint provider blocks the caller inside :meth:`pump`, so a
    ``stop`` or a ``reset`` issued on another thread must take effect before
    the head lot is dispatched: the run identity is re-checked after
    fingerprinting and a stopped run never dispatches (MEDIUM-1).
    """

    def test_stop_during_fingerprint_blocks_dispatch(self):
        # MEDIUM-1: a stop landing while the round trip is in flight must
        # block the dispatch of the very lot being fingerprinted.
        dispatch = DispatchRecorder()
        holder = {}
        calls = []

        def provider(path):
            calls.append(path)
            holder["orch"].stop()
            return "fp:" + path

        orch = make_orchestrator(dispatch, provider)
        holder["orch"] = orch
        orch.start(DISK, make_small_files(1))
        orch.pump()
        # No dispatch for the stopped run, not even for the half-done lot.
        self.assertEqual(dispatch.lots(COMPONENT_A), [])
        self.assertEqual(dispatch.lots(COMPONENT_B), [])
        # Pumping further while stopped stays a no-op.
        orch.pump()
        self.assertEqual(dispatch.lots(COMPONENT_A), [])
        # Resume dispatches the already-fingerprinted lot: no second
        # fingerprint round trip happens.
        orch.resume()
        orch.pump()
        self.assertEqual(len(dispatch.lots(COMPONENT_A)), 1)
        self.assertEqual(calls, ["/disk/file_000.txt"])
        self.assertEqual(
            orch.get_file_status("/disk/file_000.txt"),
            FileStatus.FileAnalysisRequested,
        )

    def test_reset_during_fingerprint_discards_run(self):
        # FIX 2c: a reset landing while the round trip is in flight must not
        # dispatch the discarded lot, nor raise on the cleared registry.
        dispatch = DispatchRecorder()
        holder = {}

        def provider(path):
            holder["orch"].reset()
            return "fp:" + path

        orch = make_orchestrator(dispatch, provider)
        holder["orch"] = orch
        run_id = orch.start(DISK, make_small_files(1))
        orch.pump()  # returns cleanly: the run was discarded mid-fingerprint
        self.assertIsNone(orch.run_id)
        self.assertNotEqual(orch.run_id, run_id)
        self.assertEqual(dispatch.lots(COMPONENT_A), [])
        self.assertEqual(dispatch.lots(COMPONENT_B), [])
        # No state of the discarded run survives.
        self.assertIsNone(orch.get_file_status("/disk/file_000.txt"))
        # Later pumps are no-ops without an active run.
        orch.pump()
        self.assertEqual(dispatch.lots(COMPONENT_A), [])

    def test_new_run_during_fingerprint_does_not_dispatch_old_lot(self):
        # FIX 2c: a new run replacing the old one during the round trip must
        # not dispatch the old lot under the new run's identity.
        dispatch = DispatchRecorder()
        holder = {}
        calls = []

        def provider(path):
            calls.append(path)
            if len(calls) == 1:
                # First call only: reset + start a replacement run while the
                # round trip of the first run is still in flight.
                holder["orch"].reset()
                holder["orch"].start(DISK, make_small_files(1))
            return "fp:" + path

        orch = make_orchestrator(dispatch, provider)
        holder["orch"] = orch
        first_run = orch.start(DISK, make_small_files(1))
        orch.pump()
        self.assertNotEqual(orch.run_id, first_run)
        self.assertEqual(dispatch.lots(COMPONENT_A), [])
        # The replacement run fingerprints its own lot and dispatches it.
        orch.pump()
        self.assertEqual(len(dispatch.lots(COMPONENT_A)), 1)
        self.assertEqual(dispatch.lots(COMPONENT_A)[0].run_id, orch.run_id)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
