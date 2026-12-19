"""Unit tests for the batch MQTT integration layer (batch_analysis_bridge).

Tests cover, with a mock ``Api`` (no broker, no MQTT client):

- the ``batch-request`` payload shape (protocol section 3.7: ``run_id``,
  ``lot_id``, ``disk``, ``files: [{path, fingerprint}]``, UUIDs as strings)
  and the one-publish-per-lot dedup covering both AV components;
- ``response`` correlation by ``run_id`` + ``lot_id``: verdict mapping
  (clean / infected / fingerprint error), consensus resolution and the
  mismatch tolerance (foreign ``run_id``, unknown ``lot_id``, legacy
  per-file messages without ``run_id`` are ignored — Q-A1);
- ``status`` correlation: ``scanning`` / ``log-parsing`` phases are ignored,
  ``done`` frees the dispatch slot and reconciles the lot, per-file progress
  messages (no ``phase``) stay with the per-file flow;
- ``error`` correlation (protocol section 3.5): lot-shaped errors fail the lot
  without terminal verdicts so ``resume`` re-dispatches; the legacy per-file
  shape (no ``run_id``) and empty errors stay ignored;
- the D3 stale-failure guard (``source_held``): failure verdicts and lot
  errors are dropped while the source is held, completed lots are failed
  instead of resolved, and resume re-dispatches (or resolves) the files;
- pump driving: MQTT events advance the pipeline and the in-flight window
  re-dispatches once a lot completes; stop/resume keeps the ``run_id``.
"""

import threading
import time
import unittest
import uuid

from libsaphir import TOPIC_ANALYSIS, FileStatus
from safecor import Topics
from Saphir.batch_analysis_bridge import BatchAnalysisBridge
from Saphir.batch_orchestrator import MAX_IN_FLIGHT_LOTS_PER_COMPONENT
from Saphir.lot_planner import SMALL_LOT_MAX_FILES

COMPONENT_A = "ClamAV"
COMPONENT_B = "ESET"
DISK = "MyUSB"
SMALL_SIZE = 1024
# At or above the lot planner's large-file threshold: a large file forms its
# own lot, giving tests a second lot to pipeline against.
LARGE_SIZE = 16 * 1024 * 1024

# One file more than the in-flight window allows: forces more planned lots
# than the window can hold at once (5 lots for 4*64 + 1 small files).
OVER_WINDOW_FILES = MAX_IN_FLIGHT_LOTS_PER_COMPONENT * SMALL_LOT_MAX_FILES + 1


class MockApi:
    """Records ``Api()`` calls; delivers messages without a broker."""

    def __init__(self):
        self.published = []
        self.subscriptions = []
        self.message_callbacks = []

    def publish(self, topic, payload, retain=False):
        self.published.append((topic, payload))

    def subscribe(self, topic):
        self.subscriptions.append(topic)
        return (True, None)

    def add_message_callback(self, callback_fn):
        self.message_callbacks.append(callback_fn)

    def deliver(self, topic, payload):
        for callback in self.message_callbacks:
            callback(topic, payload)

    def get_file_fingerprint(self, filepath, disk):
        self.published.append(
            (
                f"{Topics.FILE_FINGERPRINT}/request",
                {"filepath": filepath, "disk": disk},
            )
        )

    def deliver_fingerprint(self, filepath, disk, fp):
        self.deliver(
            f"{Topics.FILE_FINGERPRINT}/response",
            {"filepath": filepath, "disk": disk, "fingerprint": fp},
        )

    def fingerprint_requests(self):
        return [
            payload
            for topic, payload in self.published
            if topic == f"{Topics.FILE_FINGERPRINT}/request"
        ]

    def batch_requests(self):
        return [
            payload
            for topic, payload in self.published
            if topic == f"{TOPIC_ANALYSIS}/batch-request"
        ]

    @property
    def response_topic(self):
        return f"{TOPIC_ANALYSIS}/response"

    @property
    def status_topic(self):
        return f"{TOPIC_ANALYSIS}/status"

    @property
    def error_topic(self):
        return f"{TOPIC_ANALYSIS}/error"


def make_files(count):
    return [(f"/disk/file_{i:03d}.txt", SMALL_SIZE) for i in range(count)]


def fingerprint(path):
    return "fp:" + path


class BridgeTestCase(unittest.TestCase):
    """Builds a bridge over the mock API with recorders for callbacks."""

    def setUp(self):
        self.api = MockApi()
        self.updated = []
        self.completed = []
        # D3 hold flag: the bridge's ``source_held`` predicate reads it.
        self.held = False
        self.bridge = BatchAnalysisBridge(
            components=[COMPONENT_A, COMPONENT_B],
            fingerprint_provider=fingerprint,
            file_updated=lambda path, status: self.updated.append((path, status)),
            on_run_complete=lambda summary: self.completed.append(summary),
            api=self.api,
            source_held=lambda: self.held,
        )

    def start_run(self, count=1):
        return self.bridge.start(DISK, make_files(count))

    def drain_pump(self, calls=10):
        for _ in range(calls):
            self.bridge.pump()

    def first_lot(self):
        return self.api.batch_requests()[0]

    def deliver_response(self, run_id, lot_id, component, filepath, **extra):
        payload = {
            "component": component,
            "disk": DISK,
            "filepath": filepath,
            "success": True,
            "details": "Clean",
            "run_id": run_id,
            "lot_id": lot_id,
        }
        payload.update(extra)
        self.api.deliver(self.api.response_topic, payload)

    def deliver_status(self, run_id, lot_id, component, phase="done", **extra):
        payload = {
            "component": component,
            "disk": DISK,
            "run_id": run_id,
            "lot_id": lot_id,
            "phase": phase,
        }
        payload.update(extra)
        self.api.deliver(self.api.status_topic, payload)

    def deliver_error(self, run_id, lot_id, component, **extra):
        """Deliver a lot-shaped ``error`` message (protocol section 3.5)."""
        payload = {
            "component": component,
            "disk": DISK,
            "run_id": run_id,
            "lot_id": lot_id,
            "error": "scan failed: I/O error",
        }
        payload.update(extra)
        self.api.deliver(self.api.error_topic, payload)

    def complete_lot(self, lot, verdicts=None):
        """Deliver one response per component plus both ``done`` events."""
        verdicts = verdicts or {}
        for component in (COMPONENT_A, COMPONENT_B):
            success = verdicts.get(component, True)
            self.deliver_response(
                lot["run_id"],
                lot["lot_id"],
                component,
                lot["files"][0]["path"],
                success=success,
            )
        for component in (COMPONENT_A, COMPONENT_B):
            self.deliver_status(lot["run_id"], lot["lot_id"], component)


class TestSubscriptionWiring(BridgeTestCase):
    def test_subscribes_to_response_status_and_error_topics(self):
        self.assertIn(self.api.response_topic, self.api.subscriptions)
        self.assertIn(self.api.status_topic, self.api.subscriptions)
        self.assertIn(self.api.error_topic, self.api.subscriptions)
        self.assertEqual(len(self.api.message_callbacks), 1)


class TestPublishing(BridgeTestCase):
    def test_payload_shape_with_uuid_strings(self):
        run_id = self.start_run(count=1)
        lot = self.first_lot()

        self.assertEqual(set(lot), {"run_id", "lot_id", "disk", "files"})
        self.assertEqual(lot["run_id"], run_id)
        self.assertEqual(lot["disk"], DISK)
        # UUIDs travel as plain strings and parse as UUIDs.
        self.assertIsInstance(lot["run_id"], str)
        self.assertIsInstance(lot["lot_id"], str)
        self.assertEqual(str(uuid.UUID(lot["run_id"])), lot["run_id"])
        self.assertEqual(str(uuid.UUID(lot["lot_id"])), lot["lot_id"])
        self.assertEqual(
            lot["files"],
            [{"path": "/disk/file_000.txt", "fingerprint": "fp:/disk/file_000.txt"}],
        )

    def test_one_publish_per_lot_covers_both_components(self):
        self.start_run(count=1)
        # The orchestrator dispatches the lot once per component, but the
        # broadcast topic needs a single publish (protocol section 3.7).
        self.assertEqual(len(self.api.batch_requests()), 1)
        # Both components hold an in-flight slot for the lot.
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_B), 1)

    def test_start_pumps_first_lot_immediately(self):
        self.start_run(count=1)
        self.assertEqual(len(self.api.batch_requests()), 1)


class TestResponseCorrelation(BridgeTestCase):
    def setUp(self):
        super().setUp()
        self.run_id = self.start_run(count=1)
        self.lot = self.first_lot()
        self.file_path = self.lot["files"][0]["path"]

    def test_clean_consensus_resolves_file(self):
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_A, self.file_path
        )
        # Verdicts alone do not finalize: the lot is still in flight.
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_B, self.file_path
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)

        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileClean,
        )
        self.assertIn((self.file_path, FileStatus.FileClean), self.updated)
        self.assertEqual(len(self.completed), 1)

    def test_any_infected_verdict_wins(self):
        self.deliver_response(
            self.run_id,
            self.lot["lot_id"],
            COMPONENT_A,
            self.file_path,
            success=False,
            details="Eicar-Signature",
        )
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_B, self.file_path
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)

        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileInfected,
        )
        self.assertFalse(self.bridge.orchestrator.is_copy_skipped(self.file_path))

    def test_fingerprint_error_maps_to_analysis_error(self):
        self.deliver_response(
            self.run_id,
            self.lot["lot_id"],
            COMPONENT_A,
            self.file_path,
            fingerprint_error=True,
            success=False,
            details="fingerprint mismatch",
        )
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_B, self.file_path
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)

        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisError,
        )
        self.assertTrue(self.bridge.orchestrator.is_copy_skipped(self.file_path))

    def test_foreign_run_id_ignored(self):
        self.deliver_response(
            str(uuid.uuid4()), self.lot["lot_id"], COMPONENT_A, self.file_path
        )
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )

    def test_unknown_lot_id_ignored(self):
        self.deliver_response(
            self.run_id, str(uuid.uuid4()), COMPONENT_A, self.file_path
        )
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )

    def test_legacy_response_without_run_id_ignored(self):
        # Per-file flow message (Q-A1): no run_id, must not reach the bridge.
        self.api.deliver(
            self.api.response_topic,
            {
                "component": COMPONENT_A,
                "disk": DISK,
                "filepath": self.file_path,
                "success": True,
                "details": "Clean",
            },
        )
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )


class TestStatusCorrelation(BridgeTestCase):
    def setUp(self):
        super().setUp()
        self.run_id = self.start_run(count=1)
        self.lot = self.first_lot()

    def test_scanning_and_log_parsing_phases_do_not_free_slot(self):
        for phase in ("scanning", "log-parsing"):
            self.deliver_status(
                self.run_id, self.lot["lot_id"], COMPONENT_A, phase=phase
            )
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)

    def test_done_frees_slot_and_reconciles_lot(self):
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 0)
        # Only one component finished: the file is not resolved yet.
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.lot["files"][0]["path"]),
            FileStatus.FileAnalysisRequested,
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.lot["files"][0]["path"]),
            FileStatus.FileAnalysisError,  # no verdicts: error + skip_copy
        )
        self.assertTrue(
            self.bridge.orchestrator.is_copy_skipped(self.lot["files"][0]["path"])
        )

    def test_done_with_foreign_run_id_ignored(self):
        self.deliver_status(str(uuid.uuid4()), self.lot["lot_id"], COMPONENT_A)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)

    def test_per_file_progress_status_ignored(self):
        # Existing per-file shape: no ``phase`` field (Q-A1).
        self.api.deliver(
            self.api.status_topic,
            {
                "component": COMPONENT_A,
                "disk": DISK,
                "filepath": "/disk/file_000.txt",
                "status": "FileAnalysing",
                "progress": 42,
            },
        )
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)


class TestErrorCorrelation(BridgeTestCase):
    """Lot-shaped ``error`` messages (protocol section 3.5)."""

    def setUp(self):
        super().setUp()
        self.run_id = self.start_run(count=1)
        self.lot = self.first_lot()
        self.file_path = self.lot["files"][0]["path"]

    def test_lot_error_keeps_file_non_terminal_and_frees_slot(self):
        self.deliver_error(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 0)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_B), 0)

    def test_foreign_run_and_unknown_lot_errors_are_ignored(self):
        self.deliver_error("foreign-run", self.lot["lot_id"], COMPONENT_A)
        self.deliver_error(self.run_id, "unknown-lot", COMPONENT_A)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )

    def test_legacy_per_file_error_without_run_id_is_ignored(self):
        # Protocol section 3.5 per-file shape (no run_id): it stays owned by
        # the per-file flow (Q-A1), the batch bridge must not correlate it.
        self.api.deliver(
            self.api.error_topic,
            {"disk": DISK, "filepath": self.file_path, "error": "boom"},
        )
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )

    def test_empty_error_is_ignored(self):
        # check_payload only rejects missing/None keys: an empty error string
        # is protocol garbage and must not fail the lot.
        self.deliver_error(self.run_id, self.lot["lot_id"], COMPONENT_A, error="")
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)

    def test_resume_after_error_redispatches_under_new_lot_id(self):
        self.deliver_error(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.bridge.stop()
        self.bridge.resume()
        requests = self.api.batch_requests()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1]["run_id"], self.run_id)
        self.assertNotEqual(requests[1]["lot_id"], self.lot["lot_id"])
        self.assertEqual(requests[1]["files"][0]["path"], self.file_path)


class TestHeldSourceGuard(BridgeTestCase):
    """D3 stale-failure guard while the source disk is held."""

    def setUp(self):
        super().setUp()
        self.run_id = self.start_run(count=1)
        self.lot = self.first_lot()
        self.file_path = self.lot["files"][0]["path"]
        self.held = True

    def test_failure_verdicts_are_dropped_while_held(self):
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_A, self.file_path
        )
        self.deliver_response(
            self.run_id,
            self.lot["lot_id"],
            COMPONENT_B,
            self.file_path,
            success=False,
        )
        self.deliver_response(
            self.run_id,
            self.lot["lot_id"],
            COMPONENT_A,
            self.file_path,
            fingerprint_error=True,
        )
        # No verdict recorded: the failure verdicts are stale (D3).
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        self.assertNotIn((self.file_path, FileStatus.FileInfected), self.updated)
        self.assertNotIn((self.file_path, FileStatus.FileAnalysisError), self.updated)

    def test_clean_verdicts_recorded_while_held_resolve_on_resume(self):
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_A, self.file_path
        )
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_B, self.file_path
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)
        # Held: the completion went through the error path, nothing terminal.
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        # Reconnect: the clean verdicts were recorded, so resume resolves the
        # file by consensus instead of re-dispatching it.
        self.held = False
        self.bridge.resume()
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileClean,
        )
        self.assertTrue(self.completed)
        self.assertEqual(self.completed[0].clean, 1)

    def test_done_while_held_fails_lot_instead_of_resolving(self):
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_A, self.file_path
        )
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_B, self.file_path
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)
        # No terminal verdict: the lot went through the error path.
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 0)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_B), 0)
        self.assertFalse(self.completed)

    def test_error_while_held_is_dropped(self):
        self.deliver_error(self.run_id, self.lot["lot_id"], COMPONENT_A)
        # The lot error is stale: the lot stays in flight, slots untouched.
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_A), 1)
        self.assertEqual(self.bridge.orchestrator.in_flight_lot_count(COMPONENT_B), 1)

    def test_release_and_resume_redispatch_non_terminal_files(self):
        self.deliver_response(
            self.run_id, self.lot["lot_id"], COMPONENT_A, self.file_path, success=False
        )
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_A)
        self.deliver_status(self.run_id, self.lot["lot_id"], COMPONENT_B)
        # Held: the done events routed through the error path, nothing terminal.
        self.assertEqual(
            self.bridge.orchestrator.get_file_status(self.file_path),
            FileStatus.FileAnalysisRequested,
        )
        # Reconnect: the guard lifts and resume re-dispatches the file.
        self.held = False
        self.bridge.resume()
        requests = self.api.batch_requests()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1]["run_id"], self.run_id)
        self.assertNotEqual(requests[1]["lot_id"], self.lot["lot_id"])
        self.assertEqual(requests[1]["files"][0]["path"], self.file_path)


class TestPumpDriving(BridgeTestCase):
    def test_window_reopens_after_lot_completion(self):
        self.start_run(count=OVER_WINDOW_FILES)
        self.drain_pump()
        # The window holds 4 lots per component; the 5th stays pending.
        self.assertEqual(len(self.api.batch_requests()), 4)
        first_lot_id = self.api.batch_requests()[0]["lot_id"]

        # Complete the first lot on both components: the status handler pumps
        # and the pending lot is dispatched under a new lot_id.
        self.complete_lot(
            self.api.batch_requests()[0],
            verdicts={COMPONENT_A: True, COMPONENT_B: True},
        )
        requests = self.api.batch_requests()
        self.assertEqual(len(requests), 5)
        self.assertNotEqual(requests[-1]["lot_id"], first_lot_id)
        self.assertEqual(requests[-1]["run_id"], self.bridge.run_id)

    def test_stop_halts_and_resume_keeps_run_id_with_new_lot_id(self):
        # 65 small files plan into 2 lots; start() pumps only the first.
        self.run_id = self.start_run(count=SMALL_LOT_MAX_FILES + 1)
        self.assertEqual(len(self.api.batch_requests()), 1)

        self.bridge.stop()
        self.bridge.pump()
        self.assertEqual(len(self.api.batch_requests()), 1)

        # Resolve the in-flight lot, then resume: the remainder is
        # re-dispatched under a new lot_id within the same run.
        self.complete_lot(self.first_lot())
        self.bridge.resume()
        requests = self.api.batch_requests()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1]["run_id"], self.run_id)
        self.assertNotEqual(requests[1]["lot_id"], requests[0]["lot_id"])


class TestFingerprintIntegration(unittest.TestCase):
    """Default provider: sys-usb round-trip driven by the pump worker.

    The pump worker owns the orchestrator while it runs, so the blocking
    fingerprint round-trip happens off the main/test thread: the worker
    publishes the request and blocks, the test delivers the correlated
    response, and the lot dispatch follows.
    """

    def setUp(self):
        self.api = MockApi()
        self.files = {}
        self.emitted = []
        self.completed = []
        self.bridge = self.build_bridge(fingerprint_timeout_s=2.0)
        self.addCleanup(self.bridge.stop_pump_loop)

    def build_bridge(self, **kwargs):
        kwargs.setdefault("components", [COMPONENT_A, COMPONENT_B])
        kwargs.setdefault("api", self.api)
        kwargs.setdefault("files", self.files)
        kwargs.setdefault(
            "status_emitter", lambda path, fields: self.emitted.append((path, fields))
        )
        kwargs.setdefault(
            "on_run_complete", lambda summary: self.completed.append(summary)
        )
        kwargs.setdefault("fingerprint_timeout_s", 2.0)
        return BatchAnalysisBridge(**kwargs)

    @staticmethod
    def wait_for(predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def register(self, path):
        """Mirror the app controller: batch files live in the shared dict."""
        self.files[path] = {
            "status": FileStatus.FileStatusUndefined,
            "progress": 0,
        }

    def start_run(self, count=1):
        self.bridge.start_pump_loop()
        return self.bridge.start(DISK, make_files(count))

    def resolve_lot(self, lot):
        """Deliver one clean response + ``done`` per component."""
        for component in (COMPONENT_A, COMPONENT_B):
            self.api.deliver(
                self.api.response_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "filepath": lot["files"][0]["path"],
                    "success": True,
                    "details": "Clean",
                    "run_id": lot["run_id"],
                    "lot_id": lot["lot_id"],
                },
            )
        for component in (COMPONENT_A, COMPONENT_B):
            self.api.deliver(
                self.api.status_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "run_id": lot["run_id"],
                    "lot_id": lot["lot_id"],
                    "phase": "done",
                },
            )

    def test_round_trip_dispatches_lot_with_fingerprint(self):
        self.register("/disk/file_000.txt")
        run_id = self.start_run(count=1)
        path = "/disk/file_000.txt"

        # The worker publishes the request and blocks on the response.
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))
        self.assertEqual(
            self.api.fingerprint_requests()[0], {"filepath": path, "disk": DISK}
        )

        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        lot = self.api.batch_requests()[0]
        self.assertEqual(lot["run_id"], run_id)
        self.assertEqual(
            lot["files"], [{"path": path, "fingerprint": fingerprint(path)}]
        )

        # The shared dict is refreshed before the emitter fires.
        self.assertEqual(self.files[path]["status"], FileStatus.FileAnalysisRequested)
        self.assertEqual(self.files[path]["progress"], 0)
        self.assertIn((path, ["status", "progress"]), self.emitted)

        # Resolve the lot: the run completes with a clean verdict.
        self.resolve_lot(lot)
        self.assertTrue(self.wait_for(lambda: self.completed))
        summary = self.completed[0]
        self.assertEqual(summary.clean, 1)
        self.assertEqual(summary.fingerprint_error, 0)
        self.assertEqual(self.files[path]["status"], FileStatus.FileClean)
        self.assertEqual(self.files[path]["progress"], 100)
        # Clean verdict: the file enters the copy (no skip_copy flag).
        self.assertFalse(self.files[path]["skip_copy"])

    def test_empty_fingerprint_marks_file_fingerprint_error(self):
        self.register("/disk/file_000.txt")
        self.start_run(count=1)
        path = "/disk/file_000.txt"
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        # An empty fingerprint is not a valid result: the provider must
        # raise so the orchestrator stamps the terminal FileFingerprintError.
        self.api.deliver_fingerprint(path, DISK, "")
        self.assertTrue(self.wait_for(lambda: self.completed))
        summary = self.completed[0]
        self.assertEqual(summary.fingerprint_error, 1)
        self.assertEqual(summary.skipped_copy, 1)
        self.assertEqual(summary.total, 1)
        self.assertEqual(self.api.batch_requests(), [])
        self.assertEqual(self.files[path]["status"], FileStatus.FileFingerprintError)
        self.assertEqual(self.files[path]["progress"], 100)
        # Fingerprint error: the file must never enter the copy.
        self.assertTrue(self.files[path]["skip_copy"])

    def test_missing_response_times_out(self):
        self.register("/disk/file_000.txt")
        # A dedicated bridge with a tight timeout: sys-usb never answers.
        bridge = self.build_bridge(fingerprint_timeout_s=0.2)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))
        path = "/disk/file_000.txt"
        self.assertTrue(
            self.wait_for(lambda: self.api.fingerprint_requests(), timeout=1.0)
        )

        self.assertTrue(self.wait_for(lambda: self.completed, timeout=2.0))
        summary = self.completed[0]
        self.assertEqual(summary.fingerprint_error, 1)
        self.assertEqual(self.api.batch_requests(), [])
        self.assertEqual(self.files[path]["status"], FileStatus.FileFingerprintError)


def deliver_lot_resolution(api, run_id, lot):
    """Deliver one clean response + ``done`` per component for a lot."""
    for component in (COMPONENT_A, COMPONENT_B):
        for lot_file in lot["files"]:
            api.deliver(
                api.response_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "filepath": lot_file["path"],
                    "success": True,
                    "details": "Clean",
                    "run_id": run_id,
                    "lot_id": lot["lot_id"],
                },
            )
    for component in (COMPONENT_A, COMPONENT_B):
        api.deliver(
            api.status_topic,
            {
                "component": component,
                "disk": DISK,
                "run_id": run_id,
                "lot_id": lot["lot_id"],
                "phase": "done",
            },
        )


class _PathBlockingProvider:
    """Fingerprints every path; ``block_path`` blocks until the gate opens.

    The gate is bounded by a timeout so a test bug can never hang the suite:
    the provider then raises and the orchestrator maps it to a fingerprint
    error, failing the test deterministically instead of deadlocking.
    """

    def __init__(self, block_path):
        self.block_path = block_path
        self.gate = threading.Event()
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path == self.block_path and not self.gate.wait(timeout=5.0):
            raise RuntimeError("gate never opened")
        return "fp:" + path


class TestWorkerOwnershipAndReset(unittest.TestCase):
    """Thread-safety (HIGH-1) and reset-during-fingerprint (HIGH-2) regressions.

    HIGH-1: the MQTT handlers only enqueue correlated events — the pump
    worker owns the orchestrator.  Mutations must never happen on the
    delivering (paho) thread, and events delivered while the worker is busy
    must be queued and applied later without loss.  HIGH-2: ``reset()``
    clears the fingerprint registries, so a late response from the discarded
    run is ignored and the next ``start`` on the same ``(filepath, disk)``
    re-requests fresh, without an "already in flight" conflict.
    """

    def setUp(self):
        self.api = MockApi()
        self.files = {}
        self.emitted = []
        self.completed = []

    @staticmethod
    def wait_for(predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def build_bridge(self, **kwargs):
        kwargs.setdefault("components", [COMPONENT_A, COMPONENT_B])
        kwargs.setdefault("api", self.api)
        kwargs.setdefault("files", self.files)
        kwargs.setdefault(
            "status_emitter", lambda path, fields: self.emitted.append((path, fields))
        )
        kwargs.setdefault(
            "on_run_complete", lambda summary: self.completed.append(summary)
        )
        kwargs.setdefault("fingerprint_timeout_s", 2.0)
        return BatchAnalysisBridge(**kwargs)

    def register(self, path):
        """Mirror the app controller: batch files live in the shared dict."""
        self.files[path] = {
            "status": FileStatus.FileStatusUndefined,
            "progress": 0,
        }

    @staticmethod
    def pump_thread(bridge):
        """The worker thread object (name-mangled private, test-only access)."""
        return bridge._BatchAnalysisBridge__pump_thread

    def test_verdicts_applied_on_worker_thread_not_on_delivering_thread(self):
        # HIGH-1: delivering a response/done from the test thread (standing
        # in for the paho network thread) must not mutate the orchestrator
        # there: the worker applies the queued events instead.
        path = "/disk/file_000.txt"
        self.register(path)
        bridge = self.build_bridge()
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        run_id = bridge.start(DISK, make_files(1))

        orch = bridge.orchestrator
        mutator_idents = []

        def tracked(name):
            original = getattr(orch, name)

            def wrapper(*args, **kwargs):
                mutator_idents.append(threading.get_ident())
                return original(*args, **kwargs)

            return wrapper

        orch.report_file_result = tracked("report_file_result")
        orch.report_lot_done = tracked("report_lot_done")

        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        lot = self.api.batch_requests()[0]
        self.assertEqual(lot["run_id"], run_id)

        deliver_thread = threading.get_ident()
        for component in (COMPONENT_A, COMPONENT_B):
            self.api.deliver(
                self.api.response_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "filepath": path,
                    "success": True,
                    "details": "Clean",
                    "run_id": run_id,
                    "lot_id": lot["lot_id"],
                },
            )
        for component in (COMPONENT_A, COMPONENT_B):
            self.api.deliver(
                self.api.status_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "run_id": run_id,
                    "lot_id": lot["lot_id"],
                    "phase": "done",
                },
            )

        # The events were queued, not applied inline: the worker applies them.
        self.assertTrue(self.wait_for(lambda: mutator_idents))
        self.assertEqual(set(mutator_idents), {self.pump_thread(bridge).ident})
        self.assertNotIn(deliver_thread, mutator_idents)
        # And no event was lost: the run completes with a clean verdict.
        self.assertTrue(self.wait_for(lambda: self.completed))
        self.assertEqual(self.completed[0].clean, 1)
        self.assertEqual(self.files[path]["status"], FileStatus.FileClean)

    def test_events_delivered_while_worker_blocked_are_applied_without_loss(self):
        # HIGH-1: while the worker is blocked inside a fingerprint round trip
        # it cannot drain the queue.  Events delivered in that window must be
        # queued and applied afterwards — never lost, never applied inline.
        provider = _PathBlockingProvider("/disk/big.bin")
        bridge = self.build_bridge(fingerprint_provider=provider)
        self.addCleanup(bridge.stop_pump_loop)
        self.register("/disk/small.txt")
        self.register("/disk/big.bin")
        bridge.start_pump_loop()
        run_id = bridge.start(
            DISK,
            [("/disk/small.txt", SMALL_SIZE), ("/disk/big.bin", LARGE_SIZE)],
        )

        # Lot 0 (small file) fingerprints without blocking and dispatches.
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        lot0 = self.api.batch_requests()[0]
        self.assertEqual([f["path"] for f in lot0["files"]], ["/disk/small.txt"])
        self.assertEqual(lot0["run_id"], run_id)

        # A lifecycle-noise event wakes the worker: it starts fingerprinting
        # lot 1 and blocks inside the provider (gate still closed).
        self.api.deliver(
            self.api.status_topic,
            {
                "component": COMPONENT_A,
                "disk": DISK,
                "run_id": run_id,
                "lot_id": lot0["lot_id"],
                "phase": "scanning",
            },
        )
        self.assertTrue(self.wait_for(lambda: len(provider.calls) == 2))
        orch = bridge.orchestrator

        # Deliver lot 0's resolution while the worker is blocked.
        deliver_lot_resolution(self.api, run_id, lot0)

        # Nothing was applied while the worker was blocked.
        self.assertEqual(
            self.files["/disk/small.txt"]["status"],
            FileStatus.FileAnalysisRequested,
        )
        self.assertEqual(orch.in_flight_lot_count(COMPONENT_A), 1)

        # Release the provider: lot 1 dispatches, then the worker drains the
        # queue and applies the four queued events.
        provider.gate.set()
        self.assertTrue(self.wait_for(lambda: len(self.api.batch_requests()) == 2))
        self.assertTrue(
            self.wait_for(
                lambda: self.files["/disk/small.txt"]["status"] == FileStatus.FileClean
            )
        )
        self.assertEqual(self.files["/disk/small.txt"]["progress"], 100)

        # Resolve lot 1: the run completes with both files clean — every event
        # delivered along the way was applied exactly once.
        lot1 = self.api.batch_requests()[1]
        deliver_lot_resolution(self.api, run_id, lot1)
        self.assertTrue(self.wait_for(lambda: self.completed))
        summary = self.completed[0]
        self.assertEqual(summary.total, 2)
        self.assertEqual(summary.clean, 2)

    def test_worker_survives_pump_exception_and_keeps_serving(self):
        # A raising file_updated callback makes the first pump raise inside
        # the worker: the exception is logged and swallowed, the worker keeps
        # serving — the next wake-up completes the round trip and the run.
        path = "/disk/file_000.txt"
        self.register(path)
        state = {"fail": True}

        def flaky_file_updated(file_path, status):
            if state["fail"]:
                state["fail"] = False
                raise RuntimeError("boom")

        bridge = self.build_bridge(file_updated=flaky_file_updated)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))

        # The first status change (FileFingerprinting) raised inside the
        # worker's pump; no fingerprint request was published yet.
        self.assertTrue(self.wait_for(lambda: not state["fail"]))
        self.assertFalse(self.pump_thread(bridge).is_alive() is False)
        self.assertEqual(self.api.fingerprint_requests(), [])

        # A later wake-up re-runs the pump cleanly: the worker is alive.
        self.api.deliver(
            self.api.status_topic,
            {
                "component": COMPONENT_A,
                "disk": DISK,
                "run_id": bridge.run_id,
                "lot_id": "unknown-lot",
                "phase": "scanning",
            },
        )
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))

        lot = self.api.batch_requests()[0]
        deliver_lot_resolution(self.api, bridge.run_id, lot)
        self.assertTrue(self.wait_for(lambda: self.completed))
        self.assertEqual(self.completed[0].clean, 1)

    def test_reset_during_inflight_fingerprint_then_fresh_start(self):
        # HIGH-2: reset() clears the fingerprint registries: the late
        # response of the discarded run is ignored (no exception, no
        # misattribution) and the next start() on the same (filepath, disk)
        # re-requests fresh — no "already in flight" conflict.
        path = "/disk/file_000.txt"
        self.register(path)
        bridge = self.build_bridge(fingerprint_timeout_s=0.5)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        # Reset while the round trip is in flight, then deliver the late
        # response: no pending entry, ignored without raising.
        bridge.reset()
        try:
            self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        except Exception as exc:  # noqa: BLE001 - the point is: it must not raise
            self.fail(f"late fingerprint response raised: {exc!r}")

        # Start again on the same (filepath, disk).  The woken waiter (N-2)
        # raises promptly and the discarded run completes with a fingerprint
        # error before the queued reset is applied; the worker then picks the
        # reset and start commands and re-requests the fingerprint.
        run_id = bridge.start(DISK, make_files(1))
        self.assertTrue(
            self.wait_for(lambda: len(self.api.fingerprint_requests()) == 2)
        )
        self.assertEqual(
            self.api.fingerprint_requests()[1], {"filepath": path, "disk": DISK}
        )

        # The fresh round trip completes: the lot dispatches under the new run.
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        lot = self.api.batch_requests()[0]
        self.assertEqual(lot["run_id"], run_id)
        self.assertEqual(self.files[path]["status"], FileStatus.FileAnalysisRequested)

        # The worker survived the whole sequence and still serves events.
        self.assertTrue(self.pump_thread(bridge).is_alive())
        deliver_lot_resolution(self.api, run_id, lot)
        # N6-R1: the reset latch dropped the discarded run's fingerprint-error
        # summary while the restart sequence was queued: only the fresh run's
        # clean completion is forwarded.  The woken waiter's error was still
        # absorbed by the discarded run (N-2) — the fresh start above
        # re-requested the same (path, disk) without an "already in flight"
        # conflict.
        self.assertTrue(
            self.wait_for(lambda: any(s.clean == 1 for s in self.completed))
        )
        self.assertEqual(len(self.completed), 1)
        self.assertEqual(self.completed[0].fingerprint_error, 0)

    def test_lifecycle_mutations_run_on_worker_thread(self):
        # N-1: with a worker running, stop()/reset() must not mutate the
        # orchestrator on the caller thread — the commands are queued and the
        # worker applies them.  A start() from the same thread returns only
        # after the worker applied the whole FIFO sequence (stop, reset,
        # start), which also proves no half-built run state was pumped.
        path = "/disk/file_000.txt"
        self.register(path)
        bridge = self.build_bridge()
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        orch = bridge.orchestrator
        mutator_idents = []

        def tracked(name):
            original = getattr(orch, name)

            def wrapper(*args, **kwargs):
                mutator_idents.append(threading.get_ident())
                return original(*args, **kwargs)

            return wrapper

        orch.stop = tracked("stop")
        orch.reset = tracked("reset")

        run_id = bridge.start(DISK, make_files(1))
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        caller = threading.get_ident()
        bridge.stop()
        bridge.reset()
        # start() blocks on the handshake: it returns once the worker applied
        # the queued stop, reset and start commands in FIFO order.
        run_id_2 = bridge.start(DISK, make_files(1))

        worker_ident = self.pump_thread(bridge).ident
        self.assertEqual(mutator_idents, [worker_ident, worker_ident])
        self.assertNotIn(caller, mutator_idents)
        # A fresh run was minted after the reset, under the new run_id.
        self.assertNotEqual(run_id_2, run_id)
        self.assertEqual(orch.run_id, run_id_2)

    def test_worker_thread_caller_mutates_inline_without_deadlock(self):
        # N-1: the on_run_complete chain (__check_run_complete → controller →
        # reset()/start()) runs on the worker thread.  It must mutate inline
        # (thread identity), never queue a start behind its own pump and wait
        # for it — that would deadlock until START_APPLY_TIMEOUT_S.
        path = "/disk/file_000.txt"
        self.register(path)
        outcomes = []
        results = {}

        def on_complete(summary):
            outcomes.append(summary)
            try:
                bridge.reset()
                results["run_id"] = bridge.start(DISK, make_files(1))
                results["thread"] = threading.get_ident()
            except Exception as exc:  # noqa: BLE001 - reported by the test
                results["error"] = exc

        bridge = self.build_bridge(on_run_complete=on_complete)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        run_id = bridge.start(DISK, make_files(1))

        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        deliver_lot_resolution(self.api, run_id, self.api.batch_requests()[0])

        self.assertTrue(
            self.wait_for(lambda: "run_id" in results or "error" in results),
            "the worker-thread reset/start chain never completed (deadlock?)",
        )
        self.assertNotIn("error", results)
        self.assertEqual(results["thread"], self.pump_thread(bridge).ident)
        self.assertEqual(bridge.run_id, results["run_id"])
        self.assertNotEqual(results["run_id"], run_id)
        self.assertEqual(len(outcomes), 1)

        # The fresh run is live: it fingerprints and dispatches on its own.
        self.assertTrue(
            self.wait_for(lambda: len(self.api.fingerprint_requests()) == 2)
        )
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: len(self.api.batch_requests()) == 2))
        self.assertEqual(self.api.batch_requests()[1]["run_id"], results["run_id"])

    def test_reset_wakes_inflight_fingerprint_waiter_promptly(self):
        # N-2: with the production timeout (600s — no test masking), reset()
        # must wake the blocked waiter: it finds no result, raises promptly
        # and the discarded run completes with a fingerprint error, all well
        # within a second; a following start() is not delayed behind the
        # round trip.  Without the wake the waiter would block for 600s and
        # the 1s wait below would fail deterministically.
        path = "/disk/file_000.txt"
        self.register(path)
        bridge = self.build_bridge(fingerprint_timeout_s=600.0)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        started = time.monotonic()
        bridge.reset()
        # N6-R1: the discarded run's completion summary is dropped by the
        # reset latch while the restart is queued, so the prompt wake is
        # observed through the file status the woken waiter records instead.
        self.assertTrue(
            self.wait_for(
                lambda: self.files[path]["status"] == FileStatus.FileFingerprintError,
                timeout=1.0,
            ),
            "the woken waiter did not raise within 1s",
        )
        self.assertLess(time.monotonic() - started, 1.0)

        # The registry was purged: a late response is ignored without raising,
        # and a fresh start re-requests the same (filepath, disk) without an
        # "already in flight" conflict.
        try:
            self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        except Exception as exc:  # noqa: BLE001 - the point is: it must not raise
            self.fail(f"late fingerprint response raised: {exc!r}")
        run_id = bridge.start(DISK, make_files(1))
        self.assertTrue(
            self.wait_for(lambda: len(self.api.fingerprint_requests()) == 2)
        )
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        self.assertEqual(self.api.batch_requests()[0]["run_id"], run_id)

    def test_reset_during_inflight_fingerprint_drops_stale_run_completion(self):
        # N6-R1: stop()/reset() are fire-and-forget queue puts applied later
        # by the worker: the discarded run's completion can still fire from
        # inside the worker's in-progress pump() — while the restart sequence
        # (stop/reset/start) sits queued and run_id/stopped still look valid
        # to the controller's guards.  reset() sets the discard latch
        # synchronously on the caller thread, so the stale summary is dropped
        # at the forwarding gate; a successful start re-arms forwarding.
        path = "/disk/file_000.txt"
        self.register(path)
        # A long provider timeout stands in for production: only the reset
        # wake can release the waiter, so the stale completion always fires
        # after the latch is set (no timeout masking).
        bridge = self.build_bridge(fingerprint_timeout_s=600.0)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        # Restart sequence, as the controller issues it for a fresh disk: the
        # worker is blocked inside pump() on the fingerprint waiter, so the
        # three commands queue up while the reset wake drains the old run.
        bridge.stop()
        bridge.reset()
        run_id = bridge.start(DISK, make_files(1))

        # The handshake returned: the worker applied stop/reset/start, which
        # means the old pump() — and with it the stale completion — already
        # ran.  The latch dropped it: nothing was forwarded.
        self.assertEqual(self.completed, [])

        # The successful start cleared the latch: the new run's completion is
        # delivered normally under the new run_id.
        self.assertTrue(
            self.wait_for(lambda: len(self.api.fingerprint_requests()) == 2)
        )
        self.api.deliver_fingerprint(path, DISK, fingerprint(path))
        self.assertTrue(self.wait_for(lambda: self.api.batch_requests()))
        self.assertEqual(self.api.batch_requests()[0]["run_id"], run_id)
        deliver_lot_resolution(self.api, run_id, self.api.batch_requests()[0])
        self.assertTrue(
            self.wait_for(lambda: any(s.clean == 1 for s in self.completed))
        )
        self.assertEqual(len(self.completed), 1)
        self.assertEqual(self.completed[0].run_id, run_id)

    def test_start_with_empty_files_after_reset_delivers_run_completion(self):
        # N6-R1-B: a zero-lot run (empty file list) completes SYNCHRONOUSLY
        # inside orchestrator.start — __check_run_complete passes vacuously
        # when there are no files — while the discard latch is still armed by
        # the preceding reset().  If the latch were cleared only after the
        # start command was applied, the gate would drop the new run's own
        # legitimate completion: a permanent stall via the public API.  The
        # latch must be cleared BEFORE the run is applied.
        path = "/disk/file_000.txt"
        self.register(path)
        # A long provider timeout stands in for production: only the reset
        # wake can release the waiter, so the discarded run's stale
        # completion always fires after the latch is set (no timeout masking).
        bridge = self.build_bridge(fingerprint_timeout_s=600.0)
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        bridge.start(DISK, make_files(1))
        self.assertTrue(self.wait_for(lambda: self.api.fingerprint_requests()))

        # Arm the latch and let the discarded run absorb the woken fingerprint
        # error: its stale completion fires from the in-progress pump and is
        # dropped by the gate, as in the N6-R1 regression above.
        bridge.stop()
        bridge.reset()
        self.assertTrue(
            self.wait_for(
                lambda: self.files[path]["status"] == FileStatus.FileFingerprintError
            ),
            "the discarded run did not absorb the fingerprint error",
        )

        # Start a zero-lot run: its completion fires synchronously while the
        # worker applies the start command.  The handshake (done event)
        # guarantees the command — and with it the completion — ran by the
        # time start() returns, so no waiting is needed here.
        run_id = bridge.start(DISK, [])
        self.assertEqual(len(self.completed), 1)
        self.assertEqual(self.completed[0].run_id, run_id)
        self.assertEqual(self.completed[0].total, 0)

    def test_start_clears_disk_before_apply_and_sets_it_once_applied(self):
        # N-6: start() must clear the tracked disk up-front (on the caller
        # thread) and re-set it only once the worker has applied the command,
        # so the abandoned lot of a previous run never leaves the window with
        # a stale disk tracked.
        bridge = self.build_bridge()
        self.addCleanup(bridge.stop_pump_loop)
        bridge.start_pump_loop()
        orchestrator = bridge.orchestrator
        applied = threading.Event()
        release = threading.Event()

        def gated_start(disk, files):
            applied.set()
            self.assertTrue(release.wait(timeout=5.0))
            return "run-gated"

        orchestrator.start = gated_start
        started = threading.Event()
        result = []

        def caller():
            result.append(bridge.start(DISK, make_files(2)))
            started.set()

        thread = threading.Thread(target=caller, daemon=True)
        thread.start()
        self.assertTrue(applied.wait(timeout=2.0))
        # The command is enqueued but not yet applied: no disk may be tracked.
        self.assertEqual(bridge._BatchAnalysisBridge__disk, "")
        self.assertTrue(self.pump_thread(bridge).is_alive())
        release.set()
        self.assertTrue(started.wait(timeout=2.0))
        thread.join(timeout=2.0)
        self.assertEqual(result, ["run-gated"])
        # Applied: the disk is tracked again for the new run.
        self.assertEqual(bridge._BatchAnalysisBridge__disk, DISK)

    def test_untracked_disk_drains_lot_without_fingerprint_round_trip(self):
        # N-6 drain guarantee: while no disk is tracked (restart window), the
        # fingerprint provider raises immediately, the head lot is dropped file
        # by file with terminal FileFingerprintError + skip_copy, and the whole
        # lot drains in a single pump() — no fingerprint round-trip.
        bridge = self.build_bridge()
        files = make_files(2)
        for path, _size in files:
            self.register(path)
        # Start the run WITHOUT going through bridge.start(): __disk stays
        # untracked, reproducing the restart window.
        bridge.orchestrator.start(DISK, files)
        # No worker, no pump thread: drive the orchestrator synchronously.
        bridge.pump()
        # The provider guard raised before any event wait: no round-trip.
        self.assertEqual(self.api.fingerprint_requests(), [])
        self.assertEqual(self.api.batch_requests(), [])
        self.assertEqual(len(self.completed), 1)
        summary = self.completed[0]
        self.assertEqual(summary.total, 2)
        self.assertEqual(summary.fingerprint_error, 2)
        self.assertEqual(summary.skipped_copy, 2)
        for path, _size in files:
            self.assertEqual(
                self.files[path]["status"], FileStatus.FileFingerprintError
            )
            self.assertTrue(self.files[path]["skip_copy"])


class TestSharedFilesPropagation(unittest.TestCase):
    """``skip_copy`` propagation into the shared files dict (B2d).

    The default ``file_updated`` handler stamps every dict entry with the
    orchestrator's copy-exclusion flag, so the copy step (``FileQueue.
    get_clean_files``) can skip the flagged files without re-deriving the
    verdicts.  The fingerprint provider fails inline for ``b.txt``: the
    error must reach the dict as ``FileFingerprintError`` + ``skip_copy``.
    """

    def setUp(self):
        self.api = MockApi()
        self.files = {}
        self.bridge = BatchAnalysisBridge(
            components=[COMPONENT_A, COMPONENT_B],
            fingerprint_provider=self.flaky_fingerprint,
            api=self.api,
            files=self.files,
        )

    @staticmethod
    def flaky_fingerprint(path):
        # Any provider failure is terminal for the file: the orchestrator
        # stamps FileFingerprintError + skip_copy and never dispatches it.
        if path.endswith("b.txt"):
            raise OSError("fingerprint provider failure")
        return fingerprint(path)

    def register(self, path):
        """Mirror the app controller: batch files live in the shared dict."""
        self.files[path] = {
            "status": FileStatus.FileStatusUndefined,
            "progress": 0,
        }

    def resolve_lot_clean(self, lot):
        """Deliver clean responses + ``done`` for every file in the lot."""
        for component in (COMPONENT_A, COMPONENT_B):
            for lot_file in lot["files"]:
                self.api.deliver(
                    self.api.response_topic,
                    {
                        "component": component,
                        "disk": DISK,
                        "filepath": lot_file["path"],
                        "success": True,
                        "details": "Clean",
                        "run_id": lot["run_id"],
                        "lot_id": lot["lot_id"],
                    },
                )
        for component in (COMPONENT_A, COMPONENT_B):
            self.api.deliver(
                self.api.status_topic,
                {
                    "component": component,
                    "disk": DISK,
                    "run_id": lot["run_id"],
                    "lot_id": lot["lot_id"],
                    "phase": "done",
                },
            )

    def test_skip_copy_flags_land_in_shared_dict(self):
        for name in ("a", "b", "c"):
            self.register(f"/disk/{name}.txt")
        self.bridge.start(
            DISK,
            [
                ("/disk/a.txt", SMALL_SIZE),
                ("/disk/b.txt", SMALL_SIZE),
                ("/disk/c.txt", SMALL_SIZE),
            ],
        )

        # b.txt failed fingerprinting: terminal error, excluded from the
        # copy, never dispatched.
        self.assertEqual(
            self.files["/disk/b.txt"]["status"], FileStatus.FileFingerprintError
        )
        self.assertTrue(self.files["/disk/b.txt"]["skip_copy"])
        lot = self.api.batch_requests()[0]
        dispatched = [lot_file["path"] for lot_file in lot["files"]]
        self.assertEqual(dispatched, ["/disk/a.txt", "/disk/c.txt"])

        # a.txt and c.txt are in flight: the copy is not decided yet.
        self.assertEqual(
            self.files["/disk/a.txt"]["status"], FileStatus.FileAnalysisRequested
        )
        self.assertFalse(self.files["/disk/a.txt"]["skip_copy"])

        # Clean consensus: both dispatched files become copyable.
        self.resolve_lot_clean(lot)
        self.assertEqual(self.files["/disk/a.txt"]["status"], FileStatus.FileClean)
        self.assertFalse(self.files["/disk/a.txt"]["skip_copy"])
        self.assertEqual(self.files["/disk/c.txt"]["status"], FileStatus.FileClean)
        self.assertFalse(self.files["/disk/c.txt"]["skip_copy"])
        # The failed file keeps its exclusion flag through the whole run.
        self.assertTrue(self.files["/disk/b.txt"]["skip_copy"])


if __name__ == "__main__":
    unittest.main()
