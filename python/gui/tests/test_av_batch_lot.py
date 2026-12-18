"""Unit tests for the batch-lot support in the AV controller (issue #179).

The abstract controller listens on ``{TOPIC_ANALYSIS}/batch-request``
(protocol §3.7): a lot is a batch of files dispatched under a ``run_id`` /
``lot_id`` pair and handed to the overridable ``_analyse_batch`` hook.  The
contract covered here is:

- a valid ``batch-request`` is validated (``run_id``, ``lot_id``, ``disk``
  and a list of ``{path, fingerprint}`` entries) then dispatched to the hook
  on a dedicated thread, at most four lots in flight per component;
- the default hook scans every file sequentially through the per-file path
  (NFR-1 integrity check included): a fingerprint mismatch excludes that
  file with a ``fingerprint_error`` response and the lot continues;
- every result and status published on a lot thread carries the lot
  identity (``run_id`` / ``lot_id``) as ADDITIVE fields — the per-file
  payload shapes are unchanged and the per-file ``request`` path stays
  fully supported;
- lot lifecycle status events (``scanning`` / ``log-parsing`` / ``done``)
  are published, the ``done`` event carries the verdict counters
  (``scanned`` / ``detected`` / ``not_scanned``) and is never duplicated;
- stop keeps lots queued, resume dispatches them, reset discards pending
  lots and kills the in-flight ones.

``threading.Timer`` is replaced by a deterministic fake (the lot dispatch
reuses the issue-#176 retry chain) and the Safecor ``Api`` is mocked, so no
broker, engine or wall-clock delay is involved.
"""

import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from libsaphir import (
    TOPIC_ANALYSIS,
    AbstractAntivirusController,
    AnalysisLot,
    FileStatus,
    LotFile,
)
from safecor import ComponentState, FileHelper


class FakeTimer:
    """Deterministic stand-in for ``threading.Timer`` (issue #176 helper)."""

    def __init__(self, interval, function=None, args=(), kwargs=None):
        self.interval = interval
        self.function = function
        self.args = args
        self.kwargs = kwargs if kwargs is not None else {}
        self.daemon = False
        self.started = False
        self.fired = False

    def start(self):
        self.started = True

    def fire(self):
        """Simulate the timer expiry: invoke the callback once."""
        self.fired = True
        if self.function is not None:
            self.function(*self.args, **self.kwargs)


class _TimerRecorder:
    """Callable replacing ``threading.Timer`` that records every creation."""

    def __init__(self):
        self.timers = []

    def __call__(self, interval, function=None, args=(), kwargs=None):
        timer = FakeTimer(interval, function, args, kwargs)
        self.timers.append(timer)
        return timer


class _FakeAVBase(AbstractAntivirusController):
    """Shared abstract-method no-ops for the batch-lot test controllers."""

    def _on_api_ready(self) -> None:
        pass

    def _analyse_file(self, filepath: str, disk: str = "") -> None:
        pass

    def _stop_immediately(self) -> None:
        pass

    def _get_component_state(self):
        return ComponentState.READY

    def _get_component_version(self) -> str:
        return "1.0"

    def _get_component_description(self) -> str:
        return "test"

    def _restart(self, domain_name: str) -> None:
        pass


class ImmediateBatchAVController(_FakeAVBase):
    """Records the lots handed to the batch hook and returns immediately."""

    def __init__(self):
        super().__init__("BatchTestAV", "test antivirus", max_workers=1)
        self.lots = []
        self.stop_immediately_called = False

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        self.lots.append(lot.lot_id)

    def _stop_immediately(self) -> None:
        self.stop_immediately_called = True


class BlockingBatchAVController(_FakeAVBase):
    """Blocks inside the batch hook on a per-lot gate (dispatch/cap tests).

    The hook records the lot and waits on an event the test sets manually,
    so in-flight concurrency and the dispatch cap can be observed without
    any real engine.
    """

    def __init__(self):
        super().__init__("BatchCapAV", "test antivirus", max_workers=1)
        self.lots = []
        self.started = []
        self.gates = {}
        self.stop_immediately_called = False
        self._lock = threading.Lock()

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        gate = threading.Event()
        with self._lock:
            self.gates[lot.lot_id] = gate
            self.lots.append(lot)
            self.started.append(lot.lot_id)
        gate.wait(timeout=5)

    def _stop_immediately(self) -> None:
        self.stop_immediately_called = True


class FallbackAVController(_FakeAVBase):
    """Uses the DEFAULT per-file fallback hook; records scans and verdicts.

    ``_analyse_file`` publishes a verdict (clean by default, ``False`` for
    files listed in ``verdicts``) and closes the analysis, mirroring a real
    engine completing one file.
    """

    def __init__(self):
        super().__init__("FallbackTestAV", "test antivirus", max_workers=1)
        self.analysed = []
        self.verdicts = {}
        self.crash_on = set()

    def _analyse_file(self, filepath: str, disk: str = "") -> None:
        if filepath in self.crash_on:
            raise RuntimeError(f"simulated scan crash on {filepath}")
        self.analysed.append(filepath)
        success = self.verdicts.get(filepath, True)
        self.publish_result(filepath, success, "scan completed", disk=disk)
        self.analysis_finished(success)


class PhaseReportingAVController(_FakeAVBase):
    """Engine-style hook: publishes its own phases, then duplicates done."""

    def __init__(self):
        super().__init__("PhaseTestAV", "test antivirus", max_workers=1)

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        self._publish_lot_status(lot, "log-parsing")
        self._publish_lot_status(lot, "done", scanned=2, detected=1, not_scanned=0)
        # A second 'done' for the same lot must be ignored (no double event).
        self._publish_lot_status(lot, "done", scanned=99, detected=99, not_scanned=99)


class CrashingBatchAVController(_FakeAVBase):
    """Hook that publishes one result then raises (lot thread resilience)."""

    def __init__(self):
        super().__init__("CrashingBatchAV", "test antivirus", max_workers=1)

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        self.publish_result("/x.txt", True, "ok", disk=lot.disk)
        raise RuntimeError("engine crash")


class StatusTaggingAVController(_FakeAVBase):
    """Calls update_status from inside the hook (lot identity tagging)."""

    def __init__(self):
        super().__init__("StatusTestAV", "test antivirus", max_workers=1)

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        # Thread-local fallback: the lot identity is attached automatically.
        self.update_status("/x.txt", FileStatus.FileAnalysing, 0, disk=lot.disk)
        # Explicit arguments win over the thread-local context.
        self.update_status(
            "/y.txt",
            FileStatus.FileClean,
            100,
            disk=lot.disk,
            run_id="run-override",
            lot_id="lot-override",
        )


def _make_file(directory: str, name: str, content: bytes) -> str:
    path = os.path.join(directory, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


def _fingerprint(path: str) -> str:
    return FileHelper.calculate_fingerprint(path)


class _BatchLotTestCase(unittest.TestCase):
    """Common scaffolding: mocked Api, fake Timer, shared-state reset."""

    def setUp(self):
        self.timer_recorder = _TimerRecorder()
        self.timer_patch = patch("threading.Timer", self.timer_recorder)
        self.timer_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.mock_api = self.api_patch.start()
        self._reset_shared_state()

    def tearDown(self):
        self._reset_shared_state()
        self.api_patch.stop()
        self.timer_patch.stop()

    def _reset_shared_state(self):
        """Drain the shared files queue and restore class-level state."""
        queue = AbstractAntivirusController._AbstractAntivirusController__files_queue
        while not queue.empty():
            queue.get_nowait()
        AbstractAntivirusController._AbstractAntivirusController__workers = 0
        AbstractAntivirusController._AbstractAntivirusController__can_run = True

    @staticmethod
    def _wait_until(predicate, timeout: float = 5.0) -> bool:
        """Block until predicate() is true; return its value at the deadline."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return predicate()

    def _deliver(self, topic: str, payload: dict) -> None:
        """Deliver an MQTT message through the name-mangled handler."""
        self.controller._AbstractAntivirusController__on_message_received(
            topic, payload
        )

    def _batch(self, lot_id: str = "lot-1", files=None, **overrides) -> dict:
        """Deliver a batch-request and return its payload."""
        payload = {
            "run_id": "run-1",
            "lot_id": lot_id,
            "disk": "TestDisk",
            "files": [] if files is None else files,
        }
        payload.update(overrides)
        self._deliver(f"{TOPIC_ANALYSIS}/batch-request", payload)
        return payload

    def _published(self):
        """Every (topic, payload) pair published through the mocked Api."""
        return [
            (call.args[0], call.args[1])
            for call in self.mock_api.return_value.publish.call_args_list
        ]

    def _status_payloads(self):
        return [p for t, p in self._published() if t == f"{TOPIC_ANALYSIS}/status"]

    def _response_payloads(self):
        return [p for t, p in self._published() if t == f"{TOPIC_ANALYSIS}/response"]


class TestLotDataclasses(unittest.TestCase):
    """The lot dataclasses are part of the public libsaphir API."""

    def test_lot_defaults_to_an_empty_file_list(self):
        lot = AnalysisLot(run_id="run-1", lot_id="lot-1", disk="TestDisk")
        self.assertEqual(lot.files, [])
        self.assertEqual(
            (lot.run_id, lot.lot_id, lot.disk), ("run-1", "lot-1", "TestDisk")
        )

    def test_lot_file_fingerprint_defaults_to_empty(self):
        lotfile = LotFile(path="/a.txt")
        self.assertEqual(lotfile.fingerprint, "")
        self.assertEqual(LotFile(path="/a.txt", fingerprint="abc").fingerprint, "abc")


class TestBatchLotValidation(_BatchLotTestCase):
    """An invalid batch-request is rejected with an error log, nothing queued."""

    def setUp(self):
        super().setUp()
        self.controller = ImmediateBatchAVController()

    def _assert_rejected(self):
        self.assertTrue(self.mock_api.return_value.error.called)
        self.mock_api.return_value.publish.assert_not_called()
        self.assertEqual(
            self.controller._AbstractAntivirusController__lots_queue.qsize(), 0
        )
        self.assertEqual(self.controller.lots, [])

    def test_missing_lot_id_rejects_the_lot(self):
        self._deliver(
            f"{TOPIC_ANALYSIS}/batch-request",
            {"run_id": "run-1", "disk": "TestDisk", "files": []},
        )
        self._assert_rejected()

    def test_missing_files_rejects_the_lot(self):
        self._deliver(
            f"{TOPIC_ANALYSIS}/batch-request",
            {"run_id": "run-1", "lot_id": "lot-1", "disk": "TestDisk"},
        )
        self._assert_rejected()

    def test_files_must_be_a_list(self):
        self._batch(lot_id="lot-1", files="not-a-list")
        self._assert_rejected()

    def test_entry_without_fingerprint_rejects_the_lot(self):
        self._batch(lot_id="lot-1", files=[{"path": "/a.txt"}])
        self._assert_rejected()

    def test_non_dict_entry_rejects_the_lot(self):
        self._batch(lot_id="lot-1", files=["/a.txt"])
        self._assert_rejected()

    def test_valid_lot_is_queued_and_dispatched(self):
        self._batch(
            lot_id="lot-1",
            files=[{"path": "/a.txt", "fingerprint": "fp-a"}],
        )
        self.assertTrue(self._wait_until(lambda: self.controller.lots == ["lot-1"]))
        self.assertEqual(
            self.controller._AbstractAntivirusController__lots_queue.qsize(), 0
        )
        self.assertFalse(self.mock_api.return_value.error.called)


class TestBatchLotDispatch(_BatchLotTestCase):
    """Lot dispatch: hook handoff, K=4 cap, FIFO order, reset bookkeeping."""

    def setUp(self):
        super().setUp()
        self.controller = BlockingBatchAVController()

    def tearDown(self):
        # Release every blocked lot thread before tearing the mocks down.
        # A lot may register its gate just after dispatch, so keep re-setting
        # the gates until the in-flight count settles.
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            for gate in list(self.controller.gates.values()):
                gate.set()
            if self.controller._AbstractAntivirusController__lots_in_flight == 0:
                break
            time.sleep(0.01)
        super().tearDown()

    def _in_flight(self):
        return self.controller._AbstractAntivirusController__lots_in_flight

    def _lots_queue(self):
        return self.controller._AbstractAntivirusController__lots_queue

    def test_hook_receives_the_parsed_lot(self):
        self._batch(
            lot_id="lot-1",
            files=[
                {"path": "/a.txt", "fingerprint": "fp-a"},
                {"path": "/b.txt", "fingerprint": ""},
            ],
        )
        self.assertTrue(self._wait_until(lambda: self.controller.started == ["lot-1"]))
        lot = self.controller.lots[0]
        self.assertEqual(lot.run_id, "run-1")
        self.assertEqual(lot.lot_id, "lot-1")
        self.assertEqual(lot.disk, "TestDisk")
        self.assertEqual(lot.files, [LotFile("/a.txt", "fp-a"), LotFile("/b.txt", "")])

    def test_at_most_four_lots_run_concurrently(self):
        for index in range(6):
            self._batch(lot_id=f"lot-{index}")

        # Four lots take the dispatch slots; the rest stay queued.
        self.assertTrue(self._wait_until(lambda: len(self.controller.started) == 4))
        self.assertEqual(
            sorted(self.controller.started), ["lot-0", "lot-1", "lot-2", "lot-3"]
        )
        self.assertEqual(self._in_flight(), 4)
        self.assertEqual(self._lots_queue().qsize(), 2)

        # Releasing one in-flight lot frees exactly one dispatch slot.
        self.controller.gates["lot-0"].set()
        self.assertTrue(self._wait_until(lambda: len(self.controller.started) == 5))
        self.assertIn("lot-4", self.controller.started)
        self.assertEqual(self._in_flight(), 4)
        self.assertEqual(self._lots_queue().qsize(), 1)

        # Release every lot as it starts until all six have run.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            for gate in list(self.controller.gates.values()):
                gate.set()
            if len(self.controller.started) == 6 and self._in_flight() == 0:
                break
            time.sleep(0.01)

        self.assertEqual(len(self.controller.started), 6)
        self.assertEqual(self._lots_queue().qsize(), 0)
        self.assertEqual(self._in_flight(), 0)

    def test_reset_drains_queue_and_kills_in_flight_lot(self):
        self._batch(lot_id="lot-running")
        self.assertTrue(
            self._wait_until(lambda: self.controller.started == ["lot-running"])
        )

        # Stop the run so the next lot stays queued, then reset.
        self._deliver(f"{TOPIC_ANALYSIS}/stop", {})
        self._batch(lot_id="lot-pending")
        self.assertEqual(self._lots_queue().qsize(), 1)

        self._deliver(f"{TOPIC_ANALYSIS}/reset", {})

        self.assertEqual(self._lots_queue().qsize(), 0)
        self.assertTrue(self.controller.stop_immediately_called)
        # The pending lot never ran; the in-flight one is still gated.
        self.assertEqual(self.controller.started, ["lot-running"])

        # The in-flight lot's bookkeeping settles when it finishes.
        self.controller.gates["lot-running"].set()
        self.assertTrue(self._wait_until(lambda: self._in_flight() == 0))


class TestBatchLotRunControl(_BatchLotTestCase):
    """stop / resume / reset handling of queued lots."""

    def setUp(self):
        super().setUp()
        self.controller = ImmediateBatchAVController()

    def _lots_queue(self):
        return self.controller._AbstractAntivirusController__lots_queue

    def test_stop_keeps_lots_queued_until_resume(self):
        self._deliver(f"{TOPIC_ANALYSIS}/stop", {})
        self._batch(lot_id="lot-1")

        # The run is stopped: the lot stays queued, nothing is dispatched.
        self.assertEqual(self._lots_queue().qsize(), 1)
        self.assertEqual(self.controller.lots, [])
        self.assertEqual(
            self.controller._AbstractAntivirusController__lots_in_flight, 0
        )

        # Resume dispatches the queued lot.
        self._deliver(f"{TOPIC_ANALYSIS}/resume", {})
        self.assertTrue(self._wait_until(lambda: self.controller.lots == ["lot-1"]))
        self.assertEqual(self._lots_queue().qsize(), 0)
        self.assertTrue(
            self._wait_until(
                lambda: (
                    self.controller._AbstractAntivirusController__lots_in_flight == 0
                )
            )
        )

    def test_reset_discards_pending_lots(self):
        self._deliver(f"{TOPIC_ANALYSIS}/stop", {})
        self._batch(lot_id="lot-pending")
        self.assertEqual(self._lots_queue().qsize(), 1)

        self._deliver(f"{TOPIC_ANALYSIS}/reset", {})

        self.assertEqual(self._lots_queue().qsize(), 0)
        self.assertEqual(self.controller.lots, [])
        self.assertTrue(self.controller.stop_immediately_called)


class TestBatchLotFallback(_BatchLotTestCase):
    """Default per-file fallback: NFR-1 exclusion, counters, wire compat."""

    def setUp(self):
        super().setUp()
        self.controller = FallbackAVController()
        self.tmpdir = tempfile.mkdtemp()
        disk_root = os.path.join(self.tmpdir, "TestDisk")
        os.makedirs(disk_root, exist_ok=True)
        self.path_a = _make_file(disk_root, "a.txt", b"clean file")
        _make_file(disk_root, "b.txt", b"tampered file")
        self.path_c = _make_file(disk_root, "c.txt", b"another clean file")
        self.path_d = _make_file(disk_root, "d.txt", b"infected file")
        self.fp_a = _fingerprint(self.path_a)
        self.fp_d = _fingerprint(self.path_d)
        # Production code appends ``/{disk}{filepath}`` after the mount point.
        self.controller._usb_mount_point = self.tmpdir

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    def _done_payload(self):
        for payload in self._status_payloads():
            if payload.get("phase") == "done":
                return payload
        return None

    def test_default_fallback_scans_every_file_and_excludes_mismatch(self):
        self.controller.verdicts = {"/a.txt": True, "/c.txt": True, "/d.txt": False}
        self._batch(
            lot_id="lot-1",
            files=[
                {"path": "/a.txt", "fingerprint": self.fp_a},
                # Recorded fingerprint does not match the file on the media.
                {"path": "/b.txt", "fingerprint": "wrong-fingerprint"},
                # No fingerprint recorded: the integrity check is skipped.
                {"path": "/c.txt", "fingerprint": ""},
                {"path": "/d.txt", "fingerprint": self.fp_d},
            ],
        )

        self.assertTrue(self._wait_until(lambda: self._done_payload() is not None))

        # The mismatched file is excluded, the lot continues with the rest.
        self.assertEqual(self.controller.analysed, ["/a.txt", "/c.txt", "/d.txt"])

        # Lifecycle: one "scanning" event then the terminal "done" event.
        self.assertEqual(
            [p["phase"] for p in self._status_payloads()], ["scanning", "done"]
        )
        done = self._done_payload()
        self.assertEqual(done["run_id"], "run-1")
        self.assertEqual(done["lot_id"], "lot-1")
        self.assertEqual(done["disk"], "TestDisk")
        self.assertEqual(done["scanned"], 3)
        self.assertEqual(done["detected"], 1)
        self.assertEqual(done["not_scanned"], 1)

        # One response per file, all carrying the lot identity (§3.3).
        responses = self._response_payloads()
        self.assertEqual(len(responses), 4)
        by_path = {p["filepath"]: p for p in responses}
        for filepath in ("/a.txt", "/b.txt", "/c.txt", "/d.txt"):
            self.assertEqual(by_path[filepath]["run_id"], "run-1")
            self.assertEqual(by_path[filepath]["lot_id"], "lot-1")
        mismatch = by_path["/b.txt"]
        self.assertTrue(mismatch["fingerprint_error"])
        self.assertFalse(mismatch["success"])
        self.assertNotIn("fingerprint_error", by_path["/a.txt"])
        self.assertFalse(by_path["/d.txt"]["success"])
        self.assertTrue(by_path["/a.txt"]["success"])
        self.assertTrue(by_path["/c.txt"]["success"])

    def test_empty_lot_completes_with_zero_counters(self):
        self._batch(lot_id="lot-empty", files=[])

        self.assertTrue(self._wait_until(lambda: self._done_payload() is not None))
        done = self._done_payload()
        self.assertEqual(done["scanned"], 0)
        self.assertEqual(done["detected"], 0)
        self.assertEqual(done["not_scanned"], 0)
        self.assertEqual(self._response_payloads(), [])
        self.assertEqual(self.controller.analysed, [])

    def test_scan_crash_excludes_the_file_and_the_lot_continues(self):
        """A file whose scan raises is excluded (not_scanned) and the
        remaining files of the lot still run."""
        self.controller.verdicts = {"/d.txt": False}
        self.controller.crash_on = {"/a.txt"}
        self._batch(
            lot_id="lot-crash",
            files=[
                {"path": "/a.txt", "fingerprint": ""},
                {"path": "/c.txt", "fingerprint": ""},
                {"path": "/d.txt", "fingerprint": self.fp_d},
            ],
        )

        self.assertTrue(self._wait_until(lambda: self._done_payload() is not None))

        # The crashed file is skipped, the lot continues with the rest.
        self.assertEqual(self.controller.analysed, ["/c.txt", "/d.txt"])
        done = self._done_payload()
        self.assertEqual(done["scanned"], 2)
        self.assertEqual(done["detected"], 1)
        self.assertEqual(done["not_scanned"], 1)
        # The crashed file publishes no result: the error is logged only.
        self.assertNotIn("/a.txt", [p["filepath"] for p in self._response_payloads()])
        # The worker counter stays balanced: the crashed file's increment
        # was rolled back and the two completed scans decremented theirs.
        self.assertEqual(
            AbstractAntivirusController._AbstractAntivirusController__workers, 0
        )

    def test_per_file_request_payload_is_unchanged(self):
        """Wire compatibility: the legacy per-file request path is untouched
        and its response carries no lot fields (§3.3 additive-only rule)."""
        self._deliver(
            f"{TOPIC_ANALYSIS}/request",
            {"disk": "TestDisk", "filepath": "/a.txt", "fingerprint": ""},
        )
        self.assertTrue(self._wait_until(lambda: len(self._response_payloads()) == 1))

        responses = self._response_payloads()
        self.assertEqual(len(responses), 1)
        payload = responses[0]
        self.assertEqual(
            set(payload), {"component", "filepath", "disk", "success", "details"}
        )
        self.assertNotIn("run_id", payload)
        self.assertNotIn("lot_id", payload)


class TestBatchLotPhases(_BatchLotTestCase):
    """Lot lifecycle events: engine phases, done dedup, crash resilience."""

    def test_engine_hook_reports_phases_and_done_is_not_duplicated(self):
        self.controller = PhaseReportingAVController()
        self._batch(lot_id="lot-1")

        self.assertTrue(
            self._wait_until(
                lambda: any(p.get("phase") == "done" for p in self._status_payloads())
            )
        )

        payloads = self._status_payloads()
        self.assertEqual(
            [p["phase"] for p in payloads], ["scanning", "log-parsing", "done"]
        )
        done = [p for p in payloads if p["phase"] == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["scanned"], 2)
        self.assertEqual(done[0]["detected"], 1)
        self.assertEqual(done[0]["not_scanned"], 0)
        # The duplicate 'done' was ignored through a warning.
        self.assertTrue(self.mock_api.return_value.warn.called)

    def test_crashing_hook_still_publishes_terminal_done(self):
        self.controller = CrashingBatchAVController()
        self._batch(lot_id="lot-boom")

        self.assertTrue(
            self._wait_until(
                lambda: any(p.get("phase") == "done" for p in self._status_payloads())
            )
        )
        # The result published before the crash fed the lot counters.
        done = next(p for p in self._status_payloads() if p["phase"] == "done")
        self.assertEqual(done["scanned"], 1)
        self.assertEqual(done["detected"], 0)
        self.assertEqual(done["not_scanned"], 0)
        self.assertTrue(self.mock_api.return_value.error.called)
        self.assertTrue(
            self._wait_until(
                lambda: (
                    self.controller._AbstractAntivirusController__lots_in_flight == 0
                )
            )
        )

    def test_update_status_on_lot_thread_carries_lot_identity(self):
        self.controller = StatusTaggingAVController()
        self._batch(lot_id="lot-1")

        self.assertTrue(
            self._wait_until(
                lambda: (
                    len(
                        [
                            p
                            for p in self._status_payloads()
                            if p.get("filepath") == "/y.txt"
                        ]
                    )
                    == 1
                )
            )
        )
        by_path = {
            p["filepath"]: p for p in self._status_payloads() if p.get("filepath")
        }
        threaded = by_path["/x.txt"]
        self.assertEqual(threaded["run_id"], "run-1")
        self.assertEqual(threaded["lot_id"], "lot-1")
        self.assertEqual(threaded["status"], FileStatus.FileAnalysing.value)
        overridden = by_path["/y.txt"]
        self.assertEqual(overridden["run_id"], "run-override")
        self.assertEqual(overridden["lot_id"], "lot-override")


if __name__ == "__main__":
    unittest.main()
