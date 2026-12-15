"""Tests for the Safecor v2 analysis controller.

Migrated from Safecor v1 (9p repository staging) to v2 (fingerprint ->
direct analysis).  Files use composite ``(disk, filepath)`` keys.
"""

from __future__ import annotations

import time
import unittest
from copy import deepcopy
from threading import Event, Lock

from libsaphir import TOPIC_ANALYSIS, FileStatus
from PySide6.QtTest import QSignalSpy
from safecor import (
    Api,
    DiskState,
    MqttFactory,
    NotificationFactory,
    Topics,
)
from Saphir.analysis_controller import SIZE_LIMIT

from Saphir import AnalysisController, AnalysisHelper, AnalysisMode, AnalysisState

# ---------------------------------------------------------------------------
# Test data
# ---------------------------------------------------------------------------

ANALYSIS_COMPONENTS = [
    {
        "id": "av1",
        "domain_name": "Mac",
        "label": "Mock ESET antivirus",
        "type": "antivirus",
        "state": "ready",
        "version": "1.0.0-mock",
        "description": "Version mock",
    },
    {
        "id": "av2",
        "domain_name": "Mac",
        "label": "ClamAV Antivirus controller",
        "type": "antivirus",
        "state": "ready",
        "version": "ClamAV 1.4.2",
        "description": "",
    },
]

DISK_LABEL = "Archives"

FILES_LIST = [
    {"type": "file", "path": "/", "name": ".DS_Store", "size": 6148},
    {"type": "file", "path": "/", "name": "Test.pdf", "size": 2772992},
]

ARCHIVE_FILES = [
    {
        "type": "file",
        "path": "/1.3.0/atmosphere/contents/4200000000003103",
        "name": "exefs.nsp",
        "size": 572907,
    },
    {
        "type": "file",
        "path": "/1.3.0/atmosphere/contents/4200000000003103/flags",
        "name": "boot2.flag",
        "size": 0,
    },
    {
        "type": "file",
        "path": "/1.3.0/atmosphere/contents/4200000000003103",
        "name": "toolbox.json",
        "size": 113,
    },
    {
        "type": "file",
        "path": "/1.3.0/switch/.overlays",
        "name": "parental_control.ovl",
        "size": 1065016,
    },
]


def _make_file(name: str, size: int, disk: str = DISK_LABEL) -> dict:
    """Return a file dict with v2 fields (disk, filepath)."""
    return {
        "disk": disk,
        "filepath": name,
        "name": name,
        "path": "/",
        "size": size,
        "status": FileStatus.FileStatusUndefined,
        "locked": False,
        "progress": 0,
        "results": {},
        "selected": True,
        "inqueue": True,
    }


def _make_many_files(count: int) -> list[dict]:
    """Build a list of ``count`` distinct single-file entries.

    File names are zero-padded (``file_00.txt`` ...) so that the
    alphabetical selection order matches the insertion order.
    """
    return [
        {"type": "file", "path": "/", "name": f"file_{i:02d}.txt", "size": 100}
        for i in range(count)
    ]


# ---------------------------------------------------------------------------
# Test class
# ---------------------------------------------------------------------------


class TestAnalysisController(unittest.TestCase):
    """Tests for ``AnalysisController`` under Safecor v2."""

    def setUp(self) -> None:
        """Prepare the MQTT mock API and a shared empty file dictionary."""
        # Initialize early so the ready callback (threaded) doesn't race.
        self._files_queue: dict[str, dict] = {}
        self._analysis_controller: AnalysisController | None = None
        self._ready = False
        self._ready_event = Event()
        self._message_event = Event()
        self._messages_recv: list[dict] = []
        self._nb_subscriptions = 0
        self._nb_expected_messages = 1
        self._message_lock = Lock()
        self._sysinfo_consumed = False

        try:
            Api().stop()
        except Exception:  # noqa: BLE001,S110
            pass

        # The Api singleton keeps class-level callback/subscription
        # registries that are never cleared by stop(): controllers created
        # by previous tests would otherwise stay alive and react to this
        # test's messages.  Reset the registries so each test starts from
        # a clean slate.
        api = Api()
        api._Api__message_callbacks.clear()
        api._Api__ready_callbacks.clear()
        api._Api__subscription_callbacks.clear()
        api._Api__subscriptions.clear()

        self._mqtt_client = MqttFactory.create_mqtt_network_dev(__class__.__name__)
        Api().add_message_callback(self._on_message)
        Api().add_ready_callback(self._on_api_ready)
        Api().add_subscription_callback(self._on_subscribed)
        Api().start(self._mqtt_client, "local")
        self._ready = self._ready_event.wait(0.5)

    def tearDown(self) -> None:
        if self._analysis_controller is not None:
            self._analysis_controller.stop_analysis()
        time.sleep(0.3)
        Api().stop()

    def _on_api_ready(self) -> None:
        """After the API is ready, subscribe to required topics."""
        Api().subscribe(f"{Topics.SYSTEM_INFO}/request")
        Api().subscribe(f"{TOPIC_ANALYSIS}/#")
        Api().subscribe(f"{Topics.DISKS}/+/request")
        self._ready_event.set()

    def _on_subscribed(self, mid: int) -> None:
        self._nb_subscriptions += 1

    def _on_message(self, topic: str, payload: dict) -> None:
        # Ignore our own messages
        if topic in (Topics.NEW_FILE, Topics.DELETED_FILE, Topics.DELETE_FILE):
            return
        if topic.endswith("/response"):
            return
        if topic == Topics.DISK_STATE:
            return
        if topic.startswith(Topics.SYSTEM_INFO) and self._sysinfo_consumed:
            return

        self._message_lock.acquire()
        if topic.startswith(Topics.SYSTEM_INFO):
            resp_payload = {"system": {"machine": {"cpu": 16}}}
            self._mqtt_client.publish(f"{Topics.SYSTEM_INFO}/response", resp_payload)
            self._sysinfo_consumed = True

        self._messages_recv.append({"topic": topic, "payload": payload})

        if len(self._messages_recv) >= self._nb_expected_messages:
            self._message_event.set()

        self._message_lock.release()

    def _populate_files(self, file_list: list[dict]) -> None:
        """Populate the file dict with bare filepath keys (v2 model).

        Each entry carries a ``"disk"`` field set to ``DISK_LABEL``.
        """
        for f in file_list:
            fp = f.get("path", "/") + f.get("name", "")
            self._files_queue[fp] = _make_file(fp, f["size"], DISK_LABEL)

    def _simulate_fingerprint_response(
        self, filepath: str, fingerprint: str = "abc123def456"
    ) -> None:
        """Publish a fingerprint response to simulate sys-usb returning a
        fingerprint.  In v2, ``AnalysisController`` calls
        ``Api().get_file_fingerprint(filepath, disk)`` which causes the
        emulator to publish ``Topics.FILE_FINGERPRINT/response``.
        """
        payload = {
            "disk": DISK_LABEL,
            "filepath": filepath,
            "fingerprint": fingerprint,
        }
        self._mqtt_client.publish(f"{Topics.FILE_FINGERPRINT}/response", payload)

    def _simulate_empty_fingerprint(self, filepath: str) -> None:
        """Publish an empty-fingerprint response to simulate a failed
        fingerprint computation."""
        payload = {
            "disk": DISK_LABEL,
            "filepath": filepath,
            "fingerprint": "",
        }
        self._mqtt_client.publish(f"{Topics.FILE_FINGERPRINT}/response", payload)

    def _simulate_av_response(
        self,
        component: str,
        filepath: str,
        success: bool,
        details: str = "",
        fingerprint_error: bool = False,
    ) -> None:
        """Publish an AV analysis response."""
        payload = {
            "component": component,
            "disk": DISK_LABEL,
            "filepath": filepath,
            "success": success,
            "details": details,
        }
        if fingerprint_error:
            payload["fingerprint_error"] = True
        self._mqtt_client.publish(f"{TOPIC_ANALYSIS}/response", payload)

    def _create_controller(
        self,
        source_disks: list[str] | None = None,
        analysis_mode: AnalysisMode | None = None,
    ) -> AnalysisController:
        """Create a fresh AnalysisController with a deep-copied AV list."""
        return AnalysisController(
            files=self._files_queue,
            analysis_components=deepcopy(ANALYSIS_COMPONENTS),
            source_disks=source_disks or [DISK_LABEL],
            analysis_mode_=analysis_mode or AnalysisMode.AnalyseSelection,
        )

    # ------------------------------------------------------------------ #
    # Tests
    # ------------------------------------------------------------------ #

    def test_init(self) -> None:
        """Verify initial state and subscriptions."""
        self._files_queue["/.DS_Store"] = _make_file("/.DS_Store", 6148)
        self._files_queue["/Test.pdf"] = _make_file("/Test.pdf", 2772992)

        self.assertTrue(self._ready)
        self._analysis_controller = self._create_controller()

        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisStopped,
        )

        time.sleep(0.2)

        self.assertEqual(self._analysis_controller.get_clean_files_count(), 0)
        self.assertEqual(self._analysis_controller.get_clean_files_size(), 0)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 0)
        self.assertEqual(self._analysis_controller.get_infected_files_size(), 0)

    def test_reset(self) -> None:
        """Verify reset clears counters."""
        self._analysis_controller = self._create_controller()
        self._analysis_controller.reset()
        self.assertEqual(self._analysis_controller.get_clean_files_count(), 0)
        self.assertEqual(self._analysis_controller.get_clean_files_size(), 0)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 0)
        self.assertEqual(self._analysis_controller.get_infected_files_size(), 0)

    def test_start_analysis_requests_fingerprints(self) -> None:
        """start_analysis should request fingerprints for pending files."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()

        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisRunning,
        )

        # Wait for the fingerprint queue to be enqueued.
        time.sleep(0.5)

        # Files should be locked and in FileAnalysing state (fingerprinting).
        any_analysing = any(
            f.get("status") == FileStatus.FileAnalysing
            for f in self._files_queue.values()
        )
        self.assertTrue(any_analysing)

        # Also verify the resume message was captured (if present).
        topics = [m["topic"] for m in self._messages_recv]
        if f"{TOPIC_ANALYSIS}/resume" in topics:
            # Resume was captured, verify fingerprints were enqueued.
            fingerprint_topics = [
                m["topic"]
                for m in self._messages_recv
                if m["topic"] == f"{Topics.FILE_FINGERPRINT}/request"
            ]
            self.assertGreaterEqual(len(fingerprint_topics), 1)

    def test_fingerprint_triggers_system_used(self) -> None:
        """A successful fingerprint response should emit systemUsed."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        spy = QSignalSpy(self._analysis_controller.systemUsed)
        self._analysis_controller.start_analysis()

        # Wait for the fingerprint request to be enqueued.
        time.sleep(0.5)

        # Simulate fingerprint response for the first file (v2 flow).
        self._simulate_fingerprint_response("/.DS_Store")

        # Wait for MQTT to process the response.
        time.sleep(0.3)

        # systemUsed should have been emitted.
        self.assertGreater(spy.count(), 0)

        # The file should be locked, fingerprint recorded, and in
        # FileAnalysing state (awaiting AV response).
        file = self._files_queue.get("/.DS_Store", {})
        self.assertEqual(file.get("locked"), True)
        self.assertEqual(file.get("status"), FileStatus.FileAnalysing)
        self.assertIn("fingerprint", file)

    def test_empty_fingerprint_declares_file_error(self) -> None:
        """An empty fingerprint response should declare the file in error."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()

        # Wait for the fingerprint request to be enqueued.
        time.sleep(0.5)

        # Simulate empty fingerprint for the first file.
        self._simulate_empty_fingerprint("/.DS_Store")

        # Wait for MQTT to process.
        time.sleep(0.3)

        file = self._files_queue.get("/.DS_Store", {})
        self.assertEqual(file.get("status"), FileStatus.FileAnalysisError)
        self.assertEqual(file.get("progress", 0), 100)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 1)

    def test_start_analysis_resume_reenqueues_interrupted_files(self) -> None:
        """Resumed analysis should restart interrupted files from Undefined."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        # Pre-mark one file as interrupted (Analysing).
        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileAnalysing
        self._files_queue["/.DS_Store"]["locked"] = True
        self._files_queue["/.DS_Store"]["results"] = {"av1": True}

        spy_file_updated = QSignalSpy(self._analysis_controller.fileUpdated)

        self._analysis_controller.start_analysis()

        # Wait for MQTT thread to process the published messages
        # (publish calls are asynchronous through the MQTT broker).
        time.sleep(0.3)

        # fileUpdated should have been emitted during the reset
        # (FileAnalysing -> FileStatusUndefined).
        self.assertGreater(spy_file_updated.count(), 0)

        # The resume message was published via MQTT.
        topics = [m["topic"] for m in self._messages_recv]
        self.assertIn(
            f"{TOPIC_ANALYSIS}/resume",
            topics,
            "start_analysis should publish a resume message",
        )

        # The interrupted file was re-enqueued (fingerprint request).
        fingerprint_topics = [
            m["topic"]
            for m in self._messages_recv
            if m["topic"] == f"{Topics.FILE_FINGERPRINT}/request"
        ]
        self.assertGreaterEqual(
            len(fingerprint_topics),
            1,
            "interrupted file should be re-enqueued for fingerprint",
        )

    def test_handle_result_simple_files(self) -> None:
        """Results should be aggregated and consensus computed."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        # Pre-mark files as being analyzed.
        for filepath in self._files_queue:
            self._files_queue[filepath]["status"] = FileStatus.FileAnalysing

        spy_file_updated = QSignalSpy(self._analysis_controller.fileUpdated)
        spy_iteration_done = QSignalSpy(self._analysis_controller.iterationDone)
        spy_results_changed = QSignalSpy(self._analysis_controller.resultsChanged)

        # First file: first AV says clean.
        self._analysis_controller._AnalysisController__handle_result(
            "av1", "/.DS_Store", DISK_LABEL, True, ""
        )

        self.assertEqual(spy_file_updated.count(), 1)
        self.assertEqual(spy_iteration_done.count(), 0)
        self.assertEqual(spy_results_changed.count(), 0)

        # First file: second AV says clean -> consensus clean.
        self._analysis_controller._AnalysisController__handle_result(
            "av2", "/.DS_Store", DISK_LABEL, True, ""
        )

        self.assertEqual(spy_file_updated.count(), 2)
        self.assertEqual(spy_iteration_done.count(), 1)
        self.assertEqual(spy_results_changed.count(), 1)
        self.assertEqual(self._analysis_controller.get_clean_files_count(), 1)
        self.assertEqual(
            self._files_queue["/.DS_Store"].get("status"), FileStatus.FileClean
        )

        # Second file: both AVs say infected.
        self._analysis_controller._AnalysisController__handle_result(
            "av1", "/Test.pdf", DISK_LABEL, False, "Virus found"
        )
        self._analysis_controller._AnalysisController__handle_result(
            "av2", "/Test.pdf", DISK_LABEL, False, "Virus found"
        )

        self.assertEqual(self._analysis_controller.get_clean_files_count(), 1)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 1)
        self.assertEqual(
            self._files_queue["/Test.pdf"].get("status"), FileStatus.FileInfected
        )

    def test_handle_result_ignored_for_file_in_final_state(self) -> None:
        """Stale results for a file in a final state should be ignored."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        # Pre-complete the first file.
        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileClean
        self._files_queue["/.DS_Store"]["progress"] = 100

        spy = QSignalSpy(self._analysis_controller.fileUpdated)
        self._analysis_controller._AnalysisController__handle_result(
            "av1", "/.DS_Store", DISK_LABEL, True, ""
        )
        # No update should have been emitted for the already-complete file.
        self.assertEqual(spy.count(), 0)

    def test_handle_error_ignored_for_file_in_final_state(self) -> None:
        """Errors for a file in a final state should be ignored."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileInfected
        self._files_queue["/.DS_Store"]["progress"] = 100

        spy = QSignalSpy(self._analysis_controller.fileUpdated)
        self._analysis_controller._AnalysisController__handle_error(
            {"disk": DISK_LABEL, "filepath": "/.DS_Store", "error": "Internal error"}
        )
        self.assertEqual(spy.count(), 0)

    def test_analysis_response_fingerprint_error(self) -> None:
        """A fingerprint-error response should declare the file in error."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileAnalysing

        self._simulate_av_response(
            "av1",
            "/.DS_Store",
            False,
            "Fingerprint mismatch",
            fingerprint_error=True,
        )

        deadline = time.time() + 2
        while (
            self._files_queue["/.DS_Store"].get("status")
            != FileStatus.FileAnalysisError
            and time.time() < deadline
        ):
            time.sleep(0.1)

        self.assertEqual(
            self._files_queue["/.DS_Store"].get("status"),
            FileStatus.FileAnalysisError,
        )
        self.assertEqual(self._files_queue["/.DS_Store"].get("progress", 0), 100)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 1)

    def test_analysis_response_without_fingerprint_error_is_normal(self) -> None:
        """A normal analysis response should not set the error status."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileAnalysing

        self._simulate_av_response("av1", "/.DS_Store", True, "Clean")

        deadline = time.time() + 2
        while (
            self._files_queue["/.DS_Store"].get("progress", 0) == 0
            and time.time() < deadline
        ):
            time.sleep(0.1)

        # Should still be Analysing (only one AV responded so far).
        self.assertEqual(
            self._files_queue["/.DS_Store"].get("status"),
            FileStatus.FileAnalysing,
        )

    def test_source_disconnection_holds_analysis(self) -> None:
        """Source disk disconnection during analysis should hold the queue."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        spy_hold = QSignalSpy(self._analysis_controller.sourceHoldChanged)

        # Simulate source disk disconnect.
        payload = NotificationFactory.create_notification_disk_state(
            DISK_LABEL, DiskState.DISCONNECTED
        )
        self._mqtt_client.publish(Topics.DISK_STATE, payload)

        # Poll for the signal.
        deadline = time.time() + 2
        while spy_hold.count() == 0 and time.time() < deadline:
            time.sleep(0.1)

        self.assertGreater(spy_hold.count(), 0)
        self.assertEqual(spy_hold.at(0)[0], True)

    def test_source_disconnection_ignored_when_not_running(self) -> None:
        """Source disk disconnection when not running should be ignored."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        spy_hold = QSignalSpy(self._analysis_controller.sourceHoldChanged)

        # Simulate source disk disconnect (analysis is stopped).
        payload = NotificationFactory.create_notification_disk_state(
            DISK_LABEL, DiskState.DISCONNECTED
        )
        self._mqtt_client.publish(Topics.DISK_STATE, payload)
        time.sleep(0.3)

        # No hold signal should be emitted.
        self.assertEqual(spy_hold.count(), 0)

    def test_av_failure_continues_when_enough_engines_remain(self) -> None:
        """An AV failure should not abort if enough engines remain."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        # Simulate one AV going offline during analysis.
        aborted = self._analysis_controller.handle_av_failure("av1")

        self.assertFalse(aborted)  # Not aborted; av2 still available.

    def test_av_failure_aborts_when_not_enough_engines(self) -> None:
        """An AV failure should abort if fewer than ANTIVIRUS_NEEDED remain."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)
        self._analysis_controller.start_analysis()
        time.sleep(0.3)

        # With ANTIVIRUS_NEEDED=2 and exactly 2 AVs, removing one
        # leaves 1 < 2 -> abort immediately.
        aborted = self._analysis_controller.handle_av_failure("av1")

        self.assertTrue(aborted)
        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisStopped,
        )

    def test_av_failure_marks_incomplete_files_error(self) -> None:
        """AV failure should mark incomplete files as error."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)
        self._analysis_controller.start_analysis()

        # Wait for fingerprint requests to be enqueued.
        time.sleep(0.3)

        # Simulate both AVs failing while files are in Analysing state.
        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileAnalysing

        self._analysis_controller.handle_av_failure("av1")
        self._analysis_controller.handle_av_failure("av2")

        # The file should be in error.
        self.assertEqual(
            self._files_queue["/.DS_Store"].get("status"),
            FileStatus.FileAnalysisError,
        )
        self.assertEqual(self._files_queue["/.DS_Store"].get("progress", 0), 100)

    def test_av_failure_ignored_when_not_running(self) -> None:
        """AV failure should be a no-op when analysis is not running."""
        self._analysis_controller = self._create_controller()
        aborted = self._analysis_controller.handle_av_failure("av1")
        self.assertFalse(aborted)

    def test_av_failure_unknown_component(self) -> None:
        """Failure for an unknown component should not affect analysis."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        aborted = self._analysis_controller.handle_av_failure("unknown_av")
        self.assertFalse(aborted)

    def test_non_source_disk_disconnection_ignored(self) -> None:
        """Disconnection of a non-source disk should be ignored."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)
        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        spy_hold = QSignalSpy(self._analysis_controller.sourceHoldChanged)

        # Disconnection of a different disk.
        payload = NotificationFactory.create_notification_disk_state(
            "OtherDisk", DiskState.DISCONNECTED
        )
        self._mqtt_client.publish(Topics.DISK_STATE, payload)
        time.sleep(0.3)

        # No hold signal should be emitted.
        self.assertEqual(spy_hold.count(), 0)

    def test_duplicate_new_file_ignored(self) -> None:
        """A duplicate fingerprint response for a completed file should be ignored."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        # Pre-complete the file.
        self._files_queue["/.DS_Store"]["status"] = FileStatus.FileClean
        self._files_queue["/.DS_Store"]["progress"] = 100

        spy = QSignalSpy(self._analysis_controller.fileUpdated)
        self._simulate_fingerprint_response("/.DS_Store")
        time.sleep(0.2)

        # No update should have been emitted.
        self.assertEqual(spy.count(), 0)

    def test_duplicate_fingerprint_response_requests_analysis_once(self) -> None:
        """A duplicate fingerprint response within the same run must not
        re-publish the analysis request.

        The file is still awaiting the AV consensus (``FileAnalysing``), so
        the status guard alone does not catch the duplicate: the
        request-issued marker (``analysis_requested``) does.
        """
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # First fingerprint response: the analysis request is published
        # exactly once.
        self._simulate_fingerprint_response("/.DS_Store")
        deadline = time.time() + 3
        while not self._analysis_requests_for("/.DS_Store") and (
            time.time() < deadline
        ):
            time.sleep(0.1)
        self.assertEqual(len(self._analysis_requests_for("/.DS_Store")), 1)

        # Duplicate fingerprint response (same file, same run): the
        # analysis request was already issued → ignored, still one request.
        self._simulate_fingerprint_response("/.DS_Store")
        time.sleep(0.5)
        self.assertEqual(len(self._analysis_requests_for("/.DS_Store")), 1)

    def test_multi_source_disk_disconnection_holds_analysis(self) -> None:
        """Disconnection of any source disk should hold the analysis."""
        self._files_queue = {}
        self._analysis_controller = self._create_controller(
            source_disks=[DISK_LABEL, "OtherDisk"]
        )
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        spy_hold = QSignalSpy(self._analysis_controller.sourceHoldChanged)

        # Disconnection of the second source disk.
        payload = NotificationFactory.create_notification_disk_state(
            "OtherDisk", DiskState.DISCONNECTED
        )
        self._mqtt_client.publish(Topics.DISK_STATE, payload)

        # Poll for the signal.
        deadline = time.time() + 2
        while spy_hold.count() == 0 and time.time() < deadline:
            time.sleep(0.1)

        self.assertGreater(spy_hold.count(), 0)
        self.assertEqual(spy_hold.at(0)[0], True)

    def test_same_disk_reconnect_resumes_analysis(self) -> None:
        """D3: reconnecting the same disk while held resets the in-flight
        files, clears their results and re-fingerprints them (auto-resume)."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # Make the file in-flight: fingerprint received, one of two AVs
        # already responded.
        self._simulate_fingerprint_response("/.DS_Store")
        time.sleep(0.3)
        self._simulate_av_response("av1", "/.DS_Store", True, "Clean")
        time.sleep(0.3)

        # Disconnect the source -> hold.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.DISCONNECTED
            ),
        )
        deadline = time.time() + 2
        while not self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertTrue(self._analysis_controller.is_source_held())

        # Reconnect the same disk -> auto-resume.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.CONNECTED
            ),
        )
        deadline = time.time() + 2
        while self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(self._analysis_controller.is_source_held())
        time.sleep(0.5)

        # The in-flight file was reset and re-fingerprinted.
        file = self._files_queue["/.DS_Store"]
        self.assertEqual(file.get("status"), FileStatus.FileAnalysing)
        self.assertEqual(file.get("results"), {})
        self.assertEqual(file.get("progress"), 0)
        self.assertEqual(file.get("locked"), True)

        # A second fingerprint request was issued for the file.
        fingerprint_requests = [
            m
            for m in self._messages_recv
            if m["topic"] == f"{Topics.FILE_FINGERPRINT}/request"
            and m["payload"].get("filepath") == "/.DS_Store"
        ]
        self.assertGreaterEqual(len(fingerprint_requests), 2)

    def test_different_disk_reconnect_emits_reset_required(self) -> None:
        """D3: reconnecting a different disk while held requires a reset
        (coherence check failure)."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # Disconnect the source -> hold.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.DISCONNECTED
            ),
        )
        deadline = time.time() + 2
        while not self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertTrue(self._analysis_controller.is_source_held())

        # Reconnect a different disk -> resetRequired.
        spy_reset = QSignalSpy(self._analysis_controller.resetRequired)
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                "OtherDisk", DiskState.CONNECTED
            ),
        )
        deadline = time.time() + 2
        while spy_reset.count() == 0 and time.time() < deadline:
            time.sleep(0.1)

        self.assertGreater(spy_reset.count(), 0)
        self.assertFalse(self._analysis_controller.is_source_held())

    def test_av_failure_ignored_while_held(self) -> None:
        """D3: an AV failure received while the source is held is stale
        (caused by the disconnection) and must not be recorded."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # Make the file in-flight: fingerprint received, awaiting the AVs.
        self._simulate_fingerprint_response("/.DS_Store")
        time.sleep(0.3)

        # Disconnect the source -> hold.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.DISCONNECTED
            ),
        )
        deadline = time.time() + 2
        while not self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertTrue(self._analysis_controller.is_source_held())

        # An AV failure during the hold must be ignored.
        self._simulate_av_response("av1", "/.DS_Store", False, "scan error")
        time.sleep(0.3)

        file = self._files_queue["/.DS_Store"]
        self.assertEqual(file.get("status"), FileStatus.FileAnalysing)
        self.assertEqual(file.get("results"), {})

    # ------------------------------------------------------------------ #
    # Analysis window (bounded in-flight pipeline, SIZE_LIMIT)
    # ------------------------------------------------------------------ #

    def _locked_filepaths(self) -> set[str]:
        """Return the filepaths currently locked (in the analysis window)."""
        return {
            f.get("filepath", "")
            for f in self._files_queue.values()
            if f.get("locked", False)
        }

    def _fingerprint_requests(self) -> set[str]:
        """Return the filepaths for which a fingerprint was requested."""
        return {
            m["payload"].get("filepath")
            for m in self._messages_recv
            if m["topic"] == f"{Topics.FILE_FINGERPRINT}/request"
        }

    def _analysis_requests_for(self, filepath: str) -> list[dict]:
        """Return the analysis-request messages published for a filepath."""
        return [
            m
            for m in self._messages_recv
            if m["topic"] == f"{TOPIC_ANALYSIS}/request"
            and m["payload"].get("filepath") == filepath
        ]

    def test_get_free_slots(self) -> None:
        """``__get_free_slots`` returns SIZE_LIMIT minus the locked files.

        Equivalent of the removed v1 ``test_repository_free_slots``,
        retargeted to the analysis-window counter derived from
        ``AnalysisHelper.get_repository_size``.
        """
        self._analysis_controller = self._create_controller()
        get_free_slots = self._analysis_controller._AnalysisController__get_free_slots

        # Empty window: all slots are free.
        self.assertEqual(get_free_slots(), SIZE_LIMIT)

        # Each locked (in-flight) file takes one slot.
        for i in range(3):
            fp = f"/file_{i}.txt"
            self._files_queue[fp] = _make_file(fp, 100)
            self._files_queue[fp]["locked"] = True
        self.assertEqual(get_free_slots(), SIZE_LIMIT - 3)

        # A fully occupied window has no free slot.
        for i in range(3, SIZE_LIMIT):
            fp = f"/file_{i}.txt"
            self._files_queue[fp] = _make_file(fp, 100)
            self._files_queue[fp]["locked"] = True
        self.assertEqual(get_free_slots(), 0)

    def test_window_invariant_never_exceeds_size_limit(self) -> None:
        """start_analysis keeps at most SIZE_LIMIT files in flight."""
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 4))

        self._analysis_controller.start_analysis()

        # The window is filled synchronously: exactly SIZE_LIMIT files are
        # locked, the remaining ones wait for a slot to be released.
        self.assertEqual(len(self._locked_filepaths()), SIZE_LIMIT)

        # Only the first SIZE_LIMIT files (alphabetical) are fingerprinted.
        deadline = time.time() + 3
        while len(self._fingerprint_requests()) < SIZE_LIMIT and time.time() < deadline:
            time.sleep(0.1)
        requested = self._fingerprint_requests()
        self.assertEqual(len(requested), SIZE_LIMIT)
        for i in range(SIZE_LIMIT):
            self.assertIn(f"/file_{i:02d}.txt", requested)
        self.assertNotIn(f"/file_{SIZE_LIMIT:02d}.txt", requested)

    def test_window_refill_matrix(self) -> None:
        """Releasing in-flight files refills the window (parameterized).

        For each pending-file count, releasing *r* slots admits *r* new
        candidates while candidates remain, and the window never exceeds
        ``SIZE_LIMIT``.
        """
        self._analysis_controller = self._create_controller()
        cases = (
            (1, 1),
            (5, 2),
            (SIZE_LIMIT, 3),
            (SIZE_LIMIT + 4, 5),
        )
        for n_pending, n_releases in cases:
            with self.subTest(n_pending=n_pending, n_releases=n_releases):
                self._files_queue.clear()
                self._populate_files(_make_many_files(n_pending))

                self._analysis_controller.start_analysis()
                self.assertEqual(
                    len(self._locked_filepaths()), min(n_pending, SIZE_LIMIT)
                )

                for released in range(1, n_releases + 1):
                    locked = sorted(self._locked_filepaths())
                    if not locked:
                        break
                    # Release the first in-flight file (window slot freed).
                    self._analysis_controller._AnalysisController__release_slot(
                        locked[0], DISK_LABEL
                    )
                    # The freed slot admits the next candidate: the window
                    # stays full while candidates remain.
                    expected = min(n_pending - released, SIZE_LIMIT)
                    self.assertEqual(len(self._locked_filepaths()), expected)

    def test_stop_during_fingerprint_ignores_stale_response(self) -> None:
        """stop_analysis releases all slots; a late fingerprint response
        of the stopped run is ignored (generation guard)."""
        self._analysis_controller = self._create_controller()
        self._populate_files(FILES_LIST)

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # Both files are in flight, fingerprints still outstanding.
        for fp in self._files_queue:
            self.assertTrue(self._files_queue[fp].get("locked", False))

        # Stop the analysis while the fingerprints are pending.
        self._analysis_controller.stop_analysis()
        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisStopped,
        )
        for fp in self._files_queue:
            self.assertFalse(self._files_queue[fp].get("locked", False))

        # A late fingerprint response belonging to the stopped run must be
        # ignored: no fingerprint recorded, no analysis requested.
        self._simulate_fingerprint_response("/.DS_Store")
        time.sleep(0.3)

        file = self._files_queue["/.DS_Store"]
        self.assertFalse(file.get("locked", False))
        self.assertNotIn("fingerprint", file)
        analysis_requests = [
            m
            for m in self._messages_recv
            if m["topic"] == f"{TOPIC_ANALYSIS}/request"
            and m["payload"].get("filepath") == "/.DS_Store"
        ]
        self.assertEqual(len(analysis_requests), 0)

    def test_restart_after_stop_refills_window(self) -> None:
        """A new run after stop resets interrupted files and refills the
        window to SIZE_LIMIT."""
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 2))

        self._analysis_controller.start_analysis()
        self.assertEqual(len(self._locked_filepaths()), SIZE_LIMIT)

        # Stop: every slot is released.
        self._analysis_controller.stop_analysis()
        self.assertEqual(len(self._locked_filepaths()), 0)

        # Restart: the interrupted (FileAnalysing) files are reset and the
        # window is refilled from scratch.
        self._analysis_controller.start_analysis()
        self.assertEqual(
            self._locked_filepaths(),
            {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)},
        )

    def test_auto_resume_refills_window_on_reconnect(self) -> None:
        """D3: the same-disk reconnect auto-resume refills the window."""
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 2))

        self._analysis_controller.start_analysis()
        self.assertEqual(len(self._locked_filepaths()), SIZE_LIMIT)

        # Disconnect the source -> hold.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.DISCONNECTED
            ),
        )
        deadline = time.time() + 2
        while not self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertTrue(self._analysis_controller.is_source_held())

        # Reconnect the same disk -> auto-resume resets the in-flight
        # files and refills the window.
        self._mqtt_client.publish(
            Topics.DISK_STATE,
            NotificationFactory.create_notification_disk_state(
                DISK_LABEL, DiskState.CONNECTED
            ),
        )
        deadline = time.time() + 2
        while self._analysis_controller.is_source_held() and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(self._analysis_controller.is_source_held())

        expected = {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)}
        deadline = time.time() + 3
        while self._locked_filepaths() != expected and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(self._locked_filepaths(), expected)

    def test_get_next_group_of_files_order(self) -> None:
        """Selection order: alphabetical, non-archives first, and a single
        archive only when the window would otherwise stay empty."""
        self._analysis_controller = self._create_controller()
        select = self._analysis_controller._AnalysisController__get_next_group_of_files

        names = (
            "/zeta.txt",
            "/alpha.txt",
            "/mid.txt",
            "/zz_archive.zip",
            "/aa_bundle.tar.gz",
        )
        for name in names:
            self._files_queue[name] = _make_file(name, 100)

        # Non-archives first, in alphabetical order; archives are excluded
        # while the window has non-archive candidates.
        group = select(SIZE_LIMIT)
        self.assertEqual(
            [f["filepath"] for f in group],
            ["/alpha.txt", "/mid.txt", "/zeta.txt"],
        )

        # The group never exceeds the requested size limit.
        self._files_queue.clear()
        self._populate_files(_make_many_files(SIZE_LIMIT + 3))
        group = select(3)
        self.assertEqual(
            [f["filepath"] for f in group],
            ["/file_00.txt", "/file_01.txt", "/file_02.txt"],
        )

        # Only archives available: a single archive is admitted.
        self._files_queue.clear()
        for name in ("/zz_archive.zip", "/aa_bundle.tar.gz"):
            self._files_queue[name] = _make_file(name, 100)
        group = select(SIZE_LIMIT)
        self.assertEqual([f["filepath"] for f in group], ["/aa_bundle.tar.gz"])

        # Archives are also excluded while files are in flight (locked),
        # even when no other candidate is pending.
        self._files_queue.clear()
        for name in ("/locked.txt", "/zz_archive.zip"):
            self._files_queue[name] = _make_file(name, 100)
        self._files_queue["/locked.txt"]["locked"] = True
        self._files_queue["/locked.txt"]["status"] = FileStatus.FileAnalysing
        group = select(SIZE_LIMIT)
        self.assertEqual(group, [])

    def test_archive_admitted_only_when_window_empty(self) -> None:
        """End-to-end: an archive is fingerprinted only when no file is
        in flight anymore."""
        self._analysis_controller = self._create_controller()
        self._populate_files(
            [
                {"type": "file", "path": "/", "name": "a.txt", "size": 100},
                {"type": "file", "path": "/", "name": "b.txt", "size": 100},
                {"type": "file", "path": "/", "name": "package.zip", "size": 200},
            ]
        )

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        # The two single files are in flight; the archive waits.
        self.assertEqual(self._fingerprint_requests(), {"/a.txt", "/b.txt"})

        # Complete a.txt (consensus of both AVs): the window is still not
        # empty (b.txt in flight), so the archive is still not admitted.
        self._simulate_fingerprint_response("/a.txt")
        time.sleep(0.3)
        self._simulate_av_response("av1", "/a.txt", True, "Clean")
        time.sleep(0.2)
        self._simulate_av_response("av2", "/a.txt", True, "Clean")
        time.sleep(0.3)

        self.assertEqual(
            self._files_queue["/a.txt"].get("status"), FileStatus.FileClean
        )
        self.assertNotIn("/package.zip", self._fingerprint_requests())

        # Complete b.txt: the window is empty, the archive is admitted.
        self._simulate_fingerprint_response("/b.txt")
        time.sleep(0.3)
        self._simulate_av_response("av1", "/b.txt", True, "Clean")
        time.sleep(0.2)
        self._simulate_av_response("av2", "/b.txt", True, "Clean")

        deadline = time.time() + 3
        while "/package.zip" not in self._fingerprint_requests() and (
            time.time() < deadline
        ):
            time.sleep(0.1)
        self.assertIn("/package.zip", self._fingerprint_requests())

    def test_fingerprint_failure_releases_slot_and_refills(self) -> None:
        """An empty fingerprint declares the file in error and the freed
        slot admits the next candidate (the pipeline keeps going)."""
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 3))

        spy_system_used = QSignalSpy(self._analysis_controller.systemUsed)
        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        self.assertEqual(
            self._locked_filepaths(),
            {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)},
        )

        # The first fingerprint fails: the file is declared in error and
        # the freed slot is refilled with the next candidate.
        self._simulate_empty_fingerprint("/file_00.txt")
        deadline = time.time() + 3
        while (
            self._files_queue["/file_00.txt"].get("status")
            != FileStatus.FileAnalysisError
            or "/file_08.txt" not in self._locked_filepaths()
        ) and time.time() < deadline:
            time.sleep(0.1)

        file = self._files_queue["/file_00.txt"]
        self.assertEqual(file.get("status"), FileStatus.FileAnalysisError)
        self.assertEqual(file.get("progress"), 100)
        self.assertFalse(file.get("locked", False))
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 1)

        # The window is still full: file_08 took the freed slot.
        locked = self._locked_filepaths()
        self.assertEqual(len(locked), SIZE_LIMIT)
        self.assertIn("/file_08.txt", locked)
        self.assertNotIn("/file_00.txt", locked)

        # A second failure refills again.
        self._simulate_empty_fingerprint("/file_01.txt")
        deadline = time.time() + 3
        while (
            self._files_queue["/file_01.txt"].get("status")
            != FileStatus.FileAnalysisError
            or "/file_09.txt" not in self._locked_filepaths()
        ) and time.time() < deadline:
            time.sleep(0.1)
        locked = self._locked_filepaths()
        self.assertEqual(len(locked), SIZE_LIMIT)
        self.assertIn("/file_09.txt", locked)
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 2)

        # D4: a failed fingerprint never read the file, so the system
        # stays clean (no systemUsed emission).
        self.assertEqual(spy_system_used.count(), 0)

    def test_reset_unlocks_in_flight_files(self) -> None:
        """reset() releases every in-flight file slot and a subsequent
        start_analysis rebuilds the full window.

        ``reset`` must not rely on its caller clearing the file queue
        first: like ``stop_analysis``, it unlocks all files so the
        repository size goes back to zero.
        """
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 2))

        self._analysis_controller.start_analysis()
        self.assertEqual(len(self._locked_filepaths()), SIZE_LIMIT)

        # reset() releases the slots held by the in-flight files.
        self._analysis_controller.reset()
        self.assertEqual(len(self._locked_filepaths()), 0)
        self.assertEqual(AnalysisHelper.get_repository_size(self._files_queue), 0)
        for file in self._files_queue.values():
            self.assertFalse(file.get("locked", False))

        # A subsequent start_analysis rebuilds the full window.
        self._analysis_controller.start_analysis()
        self.assertEqual(
            self._locked_filepaths(),
            {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)},
        )

    def test_analysis_error_releases_slot_and_refills(self) -> None:
        """The analysis-error path (``__handle_error``) frees exactly one
        window slot and triggers the next fingerprint request.

        Direct test of the ``TOPIC_ANALYSIS/error`` release site, in the
        style of the fingerprint-failure test.
        """
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 3))

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        self.assertEqual(
            self._locked_filepaths(),
            {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)},
        )

        # Publish an analysis error for the first in-flight file.
        self._mqtt_client.publish(
            f"{TOPIC_ANALYSIS}/error",
            {
                "disk": DISK_LABEL,
                "filepath": "/file_00.txt",
                "error": "Internal error",
            },
        )
        deadline = time.time() + 3
        while (
            self._files_queue["/file_00.txt"].get("status")
            != FileStatus.FileAnalysisError
            or "/file_08.txt" not in self._locked_filepaths()
        ) and time.time() < deadline:
            time.sleep(0.1)

        file = self._files_queue["/file_00.txt"]
        self.assertEqual(file.get("status"), FileStatus.FileAnalysisError)
        self.assertEqual(file.get("progress"), 100)
        self.assertFalse(file.get("locked", False))
        self.assertEqual(self._analysis_controller.get_infected_files_count(), 1)

        # Exactly one slot was freed and refilled: the window is still
        # full and file_08 took the freed slot.
        locked = self._locked_filepaths()
        self.assertEqual(len(locked), SIZE_LIMIT)
        self.assertIn("/file_08.txt", locked)
        self.assertNotIn("/file_00.txt", locked)

        # The freed slot triggered the next fingerprint request.
        deadline = time.time() + 3
        while "/file_08.txt" not in self._fingerprint_requests() and (
            time.time() < deadline
        ):
            time.sleep(0.1)
        self.assertIn("/file_08.txt", self._fingerprint_requests())

    def test_av_failure_releases_slots_of_errored_files(self) -> None:
        """handle_av_failure releases the window slots of the files it
        declares in error, and the freed slots admit the next candidates
        while the analysis continues with the remaining engines.

        Direct test of the ``handle_av_failure`` release site, in the
        style of the fingerprint-failure test.
        """
        # A third engine keeps ANTIVIRUS_NEEDED engines available after
        # the failure, so the analysis continues instead of aborting.
        components = deepcopy(ANALYSIS_COMPONENTS)
        components.append(
            {
                "id": "av3",
                "domain_name": "Mac",
                "label": "Third antivirus",
                "type": "antivirus",
                "state": "ready",
                "version": "1.0.0-mock",
                "description": "",
            }
        )
        self._analysis_controller = AnalysisController(
            files=self._files_queue,
            analysis_components=components,
            source_disks=[DISK_LABEL],
            analysis_mode_=AnalysisMode.AnalyseSelection,
        )
        self._populate_files(_make_many_files(SIZE_LIMIT + 3))

        self._analysis_controller.start_analysis()
        time.sleep(0.5)

        in_flight = {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)}
        self.assertEqual(self._locked_filepaths(), in_flight)

        # One engine fails but ANTIVIRUS_NEEDED engines remain: the
        # analysis continues instead of aborting.
        aborted = self._analysis_controller.handle_av_failure("av1")

        self.assertFalse(aborted)
        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisRunning,
        )

        # Every in-flight file that could not reach a consensus is
        # declared in error and its slot is released.
        for fp in in_flight:
            file = self._files_queue[fp]
            self.assertEqual(file.get("status"), FileStatus.FileAnalysisError)
            self.assertEqual(file.get("progress"), 100)
            self.assertFalse(file.get("locked", False))
        self.assertEqual(
            self._analysis_controller.get_infected_files_count(), SIZE_LIMIT
        )

        # The freed slots admit the remaining candidates: the window
        # keeps going with the next files.
        remaining = {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT, SIZE_LIMIT + 3)}
        self.assertEqual(self._locked_filepaths(), remaining)

        # The refilled files are fingerprinted.
        deadline = time.time() + 3
        while not remaining <= self._fingerprint_requests() and (
            time.time() < deadline
        ):
            time.sleep(0.1)
        self.assertTrue(remaining <= self._fingerprint_requests())

    def test_av_failure_abort_does_not_refill_window(self) -> None:
        """An AV failure that aborts the analysis must not admit new
        candidates into the window (explicit abort-refill guard).

        The abort is decided before the errored files are released; the
        ``__abort_in_progress`` guard ensures ``__process_next_file``
        admits nothing once the abort is decided, independently of the
        pre-marking of the in-flight files.
        """
        # Two engines only: losing one aborts the analysis
        # (ANTIVIRUS_NEEDED = 2).
        self._analysis_controller = self._create_controller()
        self._populate_files(_make_many_files(SIZE_LIMIT + 4))

        self._analysis_controller.start_analysis()
        time.sleep(0.5)
        self.assertEqual(
            self._locked_filepaths(),
            {f"/file_{i:02d}.txt" for i in range(SIZE_LIMIT)},
        )
        fingerprinted_before = set(self._fingerprint_requests())

        # The failing engine aborts the analysis.
        aborted = self._analysis_controller.handle_av_failure("av1")

        self.assertTrue(aborted)
        self.assertEqual(
            self._analysis_controller.get_analysis_state(),
            AnalysisState.AnalysisStopped,
        )

        # No new candidate is admitted: the window does not refill on
        # abort, so no fingerprint is requested beyond the initial window.
        time.sleep(0.5)
        self.assertEqual(self._fingerprint_requests(), fingerprinted_before)
        self.assertNotIn(f"/file_{SIZE_LIMIT:02d}.txt", self._fingerprint_requests())

        # Every file is declared in error and unlocked.
        for file in self._files_queue.values():
            self.assertEqual(file.get("status"), FileStatus.FileAnalysisError)
            self.assertEqual(file.get("progress"), 100)
            self.assertFalse(file.get("locked", False))
        self.assertEqual(
            self._analysis_controller.get_infected_files_count(), SIZE_LIMIT + 4
        )
