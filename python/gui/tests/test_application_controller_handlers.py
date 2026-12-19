import sys
import time
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from libsaphir import FileStatus
from PySide6.QtCore import QCoreApplication
from Saphir.batch_analysis_bridge import BatchAnalysisBridge
from Saphir.batch_orchestrator import RunSummary
from Saphir.enums import AnalysisMode, AnalysisState, SystemState

from Saphir import ApplicationController

# Ensure QCoreApplication exists (required for QObject)
if not hasattr(sys, "_app"):
    sys._app = QCoreApplication.instance() or QCoreApplication([])


def _make_mock_analysis_controller():
    """Create a mock AnalysisController with the required interface."""
    mock = MagicMock()
    mock.state = AnalysisState.AnalysisStopped
    mock.resultsChanged = MagicMock()
    mock.fileUpdated = MagicMock()
    mock.stateChanged = MagicMock()
    mock.systemUsed = MagicMock()
    mock.iterationDone = MagicMock()
    mock.get_analysis_state = MagicMock(return_value=AnalysisState.AnalysisStopped)
    mock.get_clean_files_count = MagicMock(return_value=0)
    mock.get_clean_files_size = MagicMock(return_value=0)
    mock.get_infected_files_count = MagicMock(return_value=0)
    mock.get_infected_files_size = MagicMock(return_value=0)
    mock.get_repository_size = MagicMock(return_value=0)
    mock.get_repository_capacity = MagicMock(return_value=0)
    mock.start_analysis = MagicMock()
    mock.stop_analysis = MagicMock()
    mock.reset = MagicMock()
    mock.set_source_disks = MagicMock()
    # The batch bridge's D3 predicate resolves this at call time; a bare
    # MagicMock attribute would be truthy and flip the guard on.
    mock.is_source_held = MagicMock(return_value=False)
    return mock


class TestApplicationControllerHandlers(unittest.TestCase):
    """Integration tests for ApplicationController MQTT message handlers.

    Directly invokes private handler methods with crafted payloads to verify
    state transitions and signal emissions without a real MQTT broker.
    """

    def setUp(self):
        self.__patcher = patch("Saphir.application_controller.Api")
        self.__patcher_ac = patch("Saphir.analysis_controller.Api")
        self.__patcher_tc = patch("Saphir.transfer_controller.Api")
        self.__mock_api = self.__patcher.start()
        self.__mock_api_ac = self.__patcher_ac.start()
        self.__mock_api_tc = self.__patcher_tc.start()
        self.__mock_api_instance = MagicMock()
        self.__mock_api.return_value = self.__mock_api_instance
        self.__mock_api_ac.return_value = self.__mock_api_instance
        self.__mock_api_tc.return_value = self.__mock_api_instance

        self.controller = ApplicationController()

        self.__files_queue = {}
        self.controller._ApplicationController__analysis_controller = (
            _make_mock_analysis_controller()
        )
        self.__mock_api_instance.get_files_list = MagicMock()
        self.__mock_api_instance.copy_file = MagicMock()
        self.__mock_api_instance.restart_domain = MagicMock()
        self.__mock_api_instance.shutdown = MagicMock()
        self.__mock_api_instance.create_file = MagicMock()
        self.__mock_api_instance.notify_gui_ready = MagicMock()
        self.__mock_api_instance.discover_components = MagicMock()
        self.__mock_api_instance.request_system_info = MagicMock()
        self.__mock_api_instance.get_disks_list = MagicMock()
        self.__mock_api_instance.switch_gui = MagicMock()

    def tearDown(self):
        self.__patcher.stop()
        self.__patcher_ac.stop()
        self.__patcher_tc.stop()

    # --- __handle_disk_state ---

    def test_handle_disk_state_connected_sets_source(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "connected"}
        )
        self.assertEqual(self.controller.sourceName, "usb0")

    def test_handle_disk_state_connected_target(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.AnalysisCompleted
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__analysis_done = True
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "target0", "state": "connected"}
        )
        self.assertEqual(self.controller.targetName, "target0")

    def test_handle_disk_state_connected_before_scan_is_source(self):
        # F1: every disk connected before the scan starts is a source
        # (a partition of the media or an additional media)
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemWaitingForUserAction
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "source1", "state": "connected"}
        )
        self.assertEqual(
            self.controller._ApplicationController__storage_manager.get_source_disks(),
            ["source0", "source1"],
        )
        self.assertEqual(self.controller.targetName, "")

    def test_handle_disk_state_connected_during_scan_ignored(self):
        # F1: no new source disk is accepted once the scan has started
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemAnalysisRunning
        )
        self.controller._ApplicationController__scan_started = True
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "late0", "state": "connected"}
        )
        self.assertEqual(
            self.controller._ApplicationController__storage_manager.get_source_disks(),
            ["source0"],
        )
        self.assertEqual(self.controller.targetName, "")

    def test_handle_disk_state_connected_after_target_ignored(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.AnalysisCompleted
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__analysis_done = True
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "target0", "state": "connected"}
        )
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "other0", "state": "connected"}
        )
        self.assertEqual(self.controller.targetName, "target0")
        self.assertNotIn(
            "other0",
            self.controller._ApplicationController__storage_manager.get_source_disks(),
        )

    def test_handle_disk_state_disconnected_nothing_set(self):
        # Phase 11.8: a disk disconnected while nothing is set (no source,
        # the system has not been used) must not change the state
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "disconnected"}
        )
        self.assertEqual(self.controller.systemState, SystemState.SystemReady.value)
        self.assertEqual(self.controller.sourceName, "")
        self.assertEqual(self.controller.targetName, "")

    def test_handle_disk_state_disconnected_source_not_used(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemWaitingForUserAction
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "disconnected"}
        )
        self.assertEqual(self.controller.sourceName, "")

    def test_handle_disk_state_disconnected_source_used(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.AnalysisCompleted
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__system_used = True
        signals = []
        self.controller.systemMustBeReset.connect(lambda: signals.append(True))
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "disconnected"}
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )
        self.assertTrue(signals)

    def test_handle_disk_state_disconnected_source_analysis_running_holds(self):
        # Scenario 8.8: the source is unplugged during the analysis.
        # The analysis must be held, not reset.
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemAnalysisRunning
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__system_used = True
        self.controller._ApplicationController__analysis_controller.get_analysis_state.return_value = AnalysisState.AnalysisRunning
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "disconnected"}
        )
        # The source is kept and the analysis is not interrupted
        self.assertEqual(self.controller.sourceName, "usb0")
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )

    def test_on_source_hold_changed_sets_property(self):
        self.assertFalse(self.controller.sourceDisconnected)

        self.controller._ApplicationController__on_source_hold_changed(True)
        self.assertTrue(self.controller.sourceDisconnected)

        self.controller._ApplicationController__on_source_hold_changed(False)
        self.assertFalse(self.controller.sourceDisconnected)

    def test_on_source_hold_changed_adds_message(self):
        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        self.controller._ApplicationController__on_source_hold_changed(True)
        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertIn(
            "source storage",
            messages_model.data(messages_model.index(count_before, 0)),
        )

        self.controller._ApplicationController__on_source_hold_changed(False)
        self.assertEqual(messages_model.rowCount(), count_before + 2)
        self.assertIn(
            "source storage",
            messages_model.data(messages_model.index(count_before + 1, 0)),
        )

    def test_handle_disk_state_disconnected_target_during_copy(self):
        # The copy is over (no active copy): the target disconnection
        # requires a reset.
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.GeneratingReport
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__storage_manager.set_target("target0")
        signals = []
        self.controller.systemMustBeReset.connect(lambda: signals.append(True))
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "target0", "state": "disconnected"}
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )
        self.assertTrue(signals)

    def _set_transfer_copying(self, paused=False):
        tc = self.controller._ApplicationController__transfer_controller
        tc._copying = True
        tc._copy_paused = paused
        tc._source_disks = ["source0"]
        tc._target_name = "target0"
        return tc

    def test_handle_disk_state_disconnected_source_during_copying_holds(self):
        # Scenario 8.6: the source is unplugged during the copy. The copy
        # is held (TransferController), the system must not be reset.
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self.controller._ApplicationController__system_used = True
        self._set_transfer_copying()

        self.controller._ApplicationController__handle_disk_state(
            {"disk": "source0", "state": "disconnected"}
        )

        self.assertEqual(self.controller.systemState, SystemState.CopyCleanFiles.value)
        self.assertEqual(self.controller.sourceName, "source0")

    def test_handle_disk_state_disconnected_target_during_copying_holds(self):
        # Scenario 8.6: the target is unplugged during the copy. The copy
        # is held (TransferController), the system must not be reset and
        # the target name is kept for the coherence check.
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self.controller._ApplicationController__system_used = True
        self._set_transfer_copying()

        self.controller._ApplicationController__handle_disk_state(
            {"disk": "target0", "state": "disconnected"}
        )

        self.assertEqual(self.controller.systemState, SystemState.CopyCleanFiles.value)
        self.assertEqual(self.controller.targetName, "target0")

    def test_handle_disk_state_connected_target_while_copy_paused_ignored(self):
        # Scenario 8.6: while the copy is paused the reconnection is
        # handled by the TransferController, the app must not set a new
        # target or restart the transfer.
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        self.controller._ApplicationController__storage_manager.add_source("source0")
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self._set_transfer_copying(paused=True)

        self.controller._ApplicationController__handle_disk_state(
            {"disk": "target1", "state": "connected"}
        )

        self.assertEqual(self.controller.targetName, "target0")
        self.assertEqual(self.controller.systemState, SystemState.CopyCleanFiles.value)

    def test_on_copy_paused_changed_sets_property_and_messages(self):
        self.assertFalse(self.controller.copyPaused)
        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        self.controller._ApplicationController__on_copy_paused_changed(True)
        self.assertTrue(self.controller.copyPaused)
        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertIn(
            "copy is paused",
            messages_model.data(messages_model.index(count_before, 0)),
        )

        self.controller._ApplicationController__on_copy_paused_changed(False)
        self.assertFalse(self.controller.copyPaused)
        self.assertEqual(messages_model.rowCount(), count_before + 2)
        self.assertIn(
            "copy is resumed",
            messages_model.data(messages_model.index(count_before + 1, 0)),
        )

    def test_on_coherence_check_failed_sets_mustbereset(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        signals = []
        self.controller.systemMustBeReset.connect(lambda: signals.append(True))
        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        self.controller._ApplicationController__on_coherence_check_failed(
            "Coherence check failed"
        )

        self.assertEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )
        self.assertTrue(signals)
        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertIn(
            "could not be resumed",
            messages_model.data(messages_model.index(count_before, 0)),
        )

    def test_handle_disk_state_locked_ignores(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemMustBeReset
        )
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "usb0", "state": "connected"}
        )
        self.assertEqual(self.controller.sourceName, "")

    def test_handle_disk_state_missing_disk(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_disk_state(
            {"state": "connected"}
        )
        self.__mock_api_instance.error.assert_called()

    def test_handle_disk_state_missing_state(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_disk_state({"disk": "usb0"})
        self.__mock_api_instance.error.assert_called()

    def test_handle_disk_state_single_disk_becomes_source(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_disk_state(
            {"disk": "only_disk", "state": "connected"}
        )
        self.assertEqual(self.controller.sourceName, "only_disk")

    # --- __handle_list_disks ---

    def test_handle_list_disks_empty(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_list_disks({"disks": []})
        self.__mock_api_instance.info.assert_called()

    def test_handle_list_disks_non_empty(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_list_disks(
            {"disks": ["disk1", "disk2"]}
        )
        self.assertEqual(self.controller.sourceName, "disk1")
        self.assertEqual(self.controller.storagesCount, 2)

    def test_handle_list_disks_analysis_running_ignores(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemAnalysisRunning
        )
        with patch.object(
            self.controller._ApplicationController__analysis_controller,
            "get_analysis_state",
            return_value=AnalysisState.AnalysisRunning,
        ):
            self.controller._ApplicationController__handle_list_disks(
                {"disks": ["disk1"]}
            )
        self.assertEqual(self.controller.sourceName, "")

    def test_handle_list_disks_malformed(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_list_disks({})
        self.__mock_api_instance.error.assert_called()

    # --- __handle_list_files ---

    def test_handle_list_files_selection_mode(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemWaitingForUserAction
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__file_browser.folders_to_query = 1
        self.controller._ApplicationController__file_browser.is_enqueuing = False

        files = [
            {"type": "file", "path": "/", "name": "test.txt", "size": 100},
            {"type": "folder", "path": "/", "name": "subdir", "size": 0},
        ]
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": files}
        )

        self.assertIn(
            "/test.txt",
            self.controller._ApplicationController__file_browser.input_files_list,
        )
        self.assertFalse(self.controller.longProcessRunning)
        self.assertEqual(
            self.controller.systemState, SystemState.SystemWaitingForUserAction.value
        )

    def test_handle_list_files_enqueuing_mode(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemGettingFilesList
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__file_browser.folders_to_query = 1
        self.controller._ApplicationController__file_browser.is_enqueuing = True

        files = [
            {"type": "file", "path": "/", "name": "test.txt", "size": 100},
        ]
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": files}
        )

        self.assertIn(
            "/test.txt", self.controller._ApplicationController__file_queue.files
        )
        self.assertFalse(self.controller.longProcessRunning)
        self.assertFalse(
            self.controller._ApplicationController__file_browser.is_enqueuing
        )

    def test_handle_list_files_enqueuing_folder_triggers_subquery(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemGettingFilesList
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__file_browser.folders_to_query = 1
        self.controller._ApplicationController__file_browser.is_enqueuing = True

        files = [
            {"type": "folder", "path": "/", "name": "subdir", "size": 0},
        ]
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": files}
        )

        self.assertEqual(
            self.controller._ApplicationController__file_browser.folders_to_query, 1
        )
        self.__mock_api_instance.get_files_list.assert_called()

    def test_handle_list_files_folder_subquery_uses_response_disk(self):
        # F1: the folder sub-query must be issued on the disk that
        # provided the listing, not on the first source disk
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemGettingFilesList
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__storage_manager.add_source("usb1")
        self.controller._ApplicationController__file_browser.folders_to_query = 2
        self.controller._ApplicationController__file_browser.is_enqueuing = True

        files = [
            {"type": "folder", "path": "/", "name": "subdir", "size": 0},
        ]
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb1", "files": files}
        )

        # The thread pool call is asynchronous: wait for it
        deadline = time.time() + 5
        while (
            not self.__mock_api_instance.get_files_list.called
            and time.time() < deadline
        ):
            time.sleep(0.05)
        self.__mock_api_instance.get_files_list.assert_called_with(
            "usb1", False, "/subdir"
        )

    def test_handle_list_files_analysis_running_ignores(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemAnalysisRunning
        )
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": []}
        )
        self.__mock_api_instance.error.assert_not_called()

    def test_handle_list_files_missing_disk(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__handle_list_files({"files": []})
        self.__mock_api_instance.error.assert_called()

    def test_handle_list_files_missing_files(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller._ApplicationController__file_browser.folders_to_query = 1
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": None}
        )
        self.__mock_api_instance.error.assert_called()

    def test_handle_list_files_full_analysis_starts_analysis(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemGettingFilesList
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__analysis_mode = (
            AnalysisMode.AnalyseWholeSource
        )
        self.controller._ApplicationController__file_browser.folders_to_query = 1
        self.controller._ApplicationController__file_browser.is_enqueuing = True

        files = [
            {"type": "file", "path": "/", "name": "test.txt", "size": 100},
        ]
        self.controller._ApplicationController__handle_list_files(
            {"disk": "usb0", "files": files}
        )

        self.assertIn(
            "/test.txt", self.controller._ApplicationController__file_queue.files
        )
        self.assertFalse(
            self.controller._ApplicationController__file_browser.is_enqueuing
        )

    # --- __handle_discover_components ---

    def test_handle_discover_components(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__handle_discover_components(
            {"components": components}
        )
        self.assertTrue(self.controller.analysisReady)

    def test_handle_discover_components_malformed(self):
        self.controller._ApplicationController__handle_discover_components({})
        self.__mock_api_instance.error.assert_called()

    def test_handle_discover_components_empty(self):
        self.controller._ApplicationController__handle_discover_components(
            {"components": []}
        )
        self.assertFalse(self.controller.analysisReady)

    # --- __check_components_availability ---

    def test_check_components_availability_all_ready(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__check_components_availability()
        self.assertTrue(self.controller.analysisReady)
        self.assertEqual(self.controller.systemState, SystemState.SystemReady.value)

    def test_check_components_availability_partial(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "off",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__check_components_availability()
        self.assertFalse(self.controller.analysisReady)

    def test_check_components_availability_disk_controller_first_ready(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__check_components_availability()
        self.__mock_api_instance.get_disks_list.assert_called()

    def test_check_components_availability_av_removed(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__check_components_availability()
        self.assertTrue(self.controller.analysisReady)

        components[2]["state"] = "off"
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__check_components_availability()
        self.assertFalse(self.controller.analysisReady)

    def test_check_components_availability_no_backward_state_force(self):
        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__check_components_availability()
        self.assertEqual(self.controller.systemState, SystemState.SystemReady.value)

        # The workflow moves on to analysis
        self.controller._ApplicationController__set_system_state(
            SystemState.SystemAnalysisRunning
        )

        # A late all-ready component response arrives
        self.controller._ApplicationController__check_components_availability()

        # The state must not be pulled back to SystemReady
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )

    def test_check_components_availability_av_failure_during_analysis(self):
        # The components helper and the analysis components list are class
        # attributes shared by the tests: start from a clean state
        self.controller._ApplicationController__components_helper.clear()
        self.controller._ApplicationController__analysis_components.clear()

        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__check_components_availability()
        self.assertTrue(self.controller.analysisReady)

        # The analysis is running
        self.controller._ApplicationController__set_system_state(
            SystemState.SystemAnalysisRunning
        )
        ac = self.controller._ApplicationController__analysis_controller
        ac.handle_av_failure = MagicMock(return_value=True)

        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        # An engine fails while the analysis is running
        components[1]["state"] = "off"
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__check_components_availability()

        self.assertFalse(self.controller.analysisReady)
        # The AnalysisController is notified of the failure
        ac.handle_av_failure.assert_called_once_with("av1")
        # The failed engine is removed from the analysis components
        ids = [
            c.get("id")
            for c in self.controller._ApplicationController__analysis_components
        ]
        self.assertEqual(ids, ["av2"])

        # A message informs the user
        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertIn(
            "AV1",
            messages_model.data(messages_model.index(count_before, 0)),
        )

    def test_check_components_availability_av_failure_not_running(self):
        self.controller._ApplicationController__components_helper.clear()
        self.controller._ApplicationController__analysis_components.clear()

        components = [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__check_components_availability()
        self.assertTrue(self.controller.analysisReady)

        # No analysis is running: the failure only disables the analysis
        self.controller._ApplicationController__set_system_state(
            SystemState.SystemReady
        )
        ac = self.controller._ApplicationController__analysis_controller
        ac.handle_av_failure = MagicMock()

        components[1]["state"] = "off"
        self.controller._ApplicationController__components_helper.update(components)
        self.controller._ApplicationController__check_components_availability()

        self.assertFalse(self.controller.analysisReady)
        ac.handle_av_failure.assert_not_called()

    # --- __app_ready ---

    def test_app_ready_is_idempotent(self):
        energy = self.controller._ApplicationController__energy_monitor
        with (
            patch("Saphir.application_controller.AnalysisController") as mock_ac,
            patch.object(type(energy), "start_polling"),
            patch(
                "Saphir.translation_manager.Api", return_value=self.__mock_api_instance
            ),
            patch("Saphir.log_list_model.Api", return_value=self.__mock_api_instance),
        ):
            self.controller._ApplicationController__app_ready()
            self.controller._ApplicationController__app_ready()

        self.__mock_api_instance.notify_gui_ready.assert_called_once()
        self.__mock_api_instance.discover_components.assert_called_once()
        self.__mock_api_instance.request_system_info.assert_called_once()
        mock_ac.assert_called_once()
        self.assertTrue(self.controller._ApplicationController__ready)

    # --- __on_api_ready ---

    def test_on_api_ready_re_discovers_during_boot(self):
        with patch("Saphir.api_lifecycle.Api", return_value=self.__mock_api_instance):
            self.__mock_api_instance.subscribe.return_value = (0, 1)
            self.__mock_api_instance.discover_components.reset_mock()
            self.controller._ApplicationController__on_api_ready()
        self.__mock_api_instance.discover_components.assert_called_once()

    def test_on_api_ready_no_re_discover_after_boot(self):
        self.controller._ApplicationController__set_system_state(
            SystemState.SystemReady
        )
        with patch("Saphir.api_lifecycle.Api", return_value=self.__mock_api_instance):
            self.__mock_api_instance.subscribe.return_value = (0, 1)
            self.__mock_api_instance.discover_components.reset_mock()
            self.controller._ApplicationController__on_api_ready()
        self.__mock_api_instance.discover_components.assert_not_called()

    # --- __handle_copy_file ---

    def test_handle_copy_file(self):
        self.controller._ApplicationController__storage_manager.add_source("src")
        self.controller._ApplicationController__storage_manager.set_target("tgt")
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )

        updates = []
        self.controller.fileUpdated.connect(
            lambda path, fields: updates.append((path, fields))
        )

        self.controller._ApplicationController__handle_copy_file(
            {
                "filepath": "/clean.txt",
                "status": "ok",
                "fingerprint": "abc123",
            }
        )
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][0], "/clean.txt")

    def test_handle_copy_file_no_filepath(self):
        self.controller._ApplicationController__handle_copy_file(
            {"status": "ok", "fingerprint": "abc"}
        )
        self.__mock_api_instance.error.assert_called()

    # --- __handle_energy_state ---

    def test_handle_energy_state(self):
        self.controller._ApplicationController__handle_energy_state(
            {
                "battery_level": 85,
                "plugged": False,
            }
        )
        self.assertEqual(self.controller.batteryLevel, 85)
        self.assertFalse(self.controller.plugged)

    # --- __handle_system_info ---

    def test_handle_system_info(self):
        payload = {
            "core": {"version": "1.0"},
            "system": {
                "machine": {"cpu": 4},
                "uuid": "test-uuid",
                "safecor_version": "3.0",
            },
        }
        self.controller._ApplicationController__handle_system_info(payload)

    def test_handle_system_info_malformed(self):
        self.controller._ApplicationController__handle_system_info({})

    # --- __handle_create_file ---

    def test_handle_create_file_journal_log(self):
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self.controller._ApplicationController__handle_create_file(
            {
                "disk": "target0",
                "filepath": "/report/journal.log",
                "success": True,
            }
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )

    def test_handle_create_file_other_file(self):
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self.controller._ApplicationController__handle_create_file(
            {
                "disk": "target0",
                "filepath": "/report/Scan report.pdf",
                "success": True,
            }
        )
        self.assertNotEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )

    def test_handle_create_file_failure(self):
        self.controller._ApplicationController__storage_manager.set_target("target0")
        self.controller._ApplicationController__handle_create_file(
            {
                "disk": "target0",
                "filepath": "/report/Scan report.pdf",
                "success": False,
            }
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemMustBeReset.value
        )

    # --- __on_results_changed ---

    def test_on_results_changed_all_done(self):
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
        }
        self.__files_queue["/infected.txt"] = {
            "filepath": "/infected.txt",
            "name": "infected.txt",
            "size": 200,
            "status": FileStatus.FileInfected,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )
        self.controller._ApplicationController__file_queue.enqueue(
            "/infected.txt", self.__files_queue["/infected.txt"]
        )

        self.controller._ApplicationController__analysis_controller.get_clean_files_count = MagicMock(
            return_value=1
        )
        self.controller._ApplicationController__analysis_controller.get_infected_files_count = MagicMock(
            return_value=1
        )

        self.controller._ApplicationController__on_results_changed()
        self.assertEqual(
            self.controller.systemState, SystemState.AnalysisCompleted.value
        )

    def test_on_results_changed_partial(self):
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
        }
        self.__files_queue["/pending.txt"] = {
            "filepath": "/pending.txt",
            "name": "pending.txt",
            "size": 200,
            "status": FileStatus.FileStatusUndefined,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )
        self.controller._ApplicationController__file_queue.enqueue(
            "/pending.txt", self.__files_queue["/pending.txt"]
        )

        self.controller._ApplicationController__on_results_changed()
        self.assertNotEqual(
            self.controller.systemState, SystemState.AnalysisCompleted.value
        )

    # --- __on_analysis_state_changed ---

    def test_on_analysis_state_changed_running(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemWaitingForUserAction
        )
        self.controller._ApplicationController__on_analysis_state_changed(
            AnalysisState.AnalysisRunning
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )

    def test_on_analysis_state_changed_stopped(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemAnalysisRunning
        )
        self.controller._ApplicationController__on_analysis_state_changed(
            AnalysisState.AnalysisStopped
        )
        self.assertEqual(
            self.controller.systemState, SystemState.SystemWaitingForUserAction.value
        )

    # --- __on_system_used ---

    def test_on_system_used(self):
        signals = []
        self.controller.systemUsedChanged.connect(lambda: signals.append(True))
        self.controller._ApplicationController__on_system_used()
        self.assertTrue(self.controller.systemUsed)
        self.assertTrue(signals)

    # --- reset ---

    def test_reset(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemWaitingForUserAction
        )
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.__files_queue["/test.txt"] = {
            "filepath": "/test.txt",
            "name": "test.txt",
            "size": 100,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/test.txt", self.__files_queue["/test.txt"]
        )

        self.controller.reset()

        self.assertEqual(self.controller.systemState, SystemState.SystemResetting.value)
        self.assertEqual(self.controller.sourceName, "")
        self.assertEqual(self.controller.queueSize, 0)
        self.assertFalse(self.controller.analysisReady)

    # --- start_full_analysis ---

    def test_start_full_analysis(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller.start_full_analysis()

        self.assertEqual(
            self.controller._ApplicationController__analysis_mode,
            AnalysisMode.AnalyseWholeSource,
        )
        self.assertTrue(self.controller.longProcessRunning)
        self.__mock_api_instance.get_files_list.assert_called_with("usb0", False, "/")

    def test_start_full_analysis_all_partitions(self):
        # F1: the full analysis lists the root of every source disk
        # (every partition of the media and every additional media)
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__storage_manager.add_source("usb1")
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller.start_full_analysis()

        self.assertEqual(
            self.controller._ApplicationController__file_browser.folders_to_query, 2
        )
        roots = [c[0] for c in self.__mock_api_instance.get_files_list.call_args_list]
        # The root of every source disk is listed
        self.assertIn(("usb0", False, "/"), roots)
        self.assertIn(("usb1", False, "/"), roots)

    def test_start_full_analysis_no_source(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.SystemReady
        )
        self.controller.start_full_analysis()

        self.__mock_api_instance.get_files_list.assert_not_called()
        self.assertFalse(self.controller.longProcessRunning)

    # --- enqueue_file / dequeue_file ---

    def test_enqueue_file(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        file = {
            "filepath": "/test.txt",
            "name": "test.txt",
            "size": 100,
            "type": "file",
        }
        self.controller._ApplicationController__file_browser.input_files_list[
            "/test.txt"
        ] = file

        self.controller.enqueue_file("file", "/test.txt")
        self.assertIn(
            "/test.txt", self.controller._ApplicationController__file_queue.files
        )
        self.assertFalse(self.controller.longProcessRunning)

    def test_enqueue_folder(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        folder = {"filepath": "/subdir", "name": "subdir", "size": 0, "type": "folder"}
        self.controller._ApplicationController__file_browser.input_files_list[
            "/subdir"
        ] = folder

        self.controller.enqueue_file("folder", "/subdir")
        self.assertTrue(self.controller.longProcessRunning)
        self.__mock_api_instance.get_files_list.assert_called()

    def test_dequeue_file(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        file = {
            "filepath": "/test.txt",
            "name": "test.txt",
            "size": 100,
            "type": "file",
            "inqueue": True,
        }
        self.controller._ApplicationController__file_browser.input_files_list[
            "/test.txt"
        ] = file
        self.controller._ApplicationController__file_queue.enqueue("/test.txt", file)

        self.controller.dequeue_file("/test.txt")
        self.assertNotIn(
            "/test.txt", self.controller._ApplicationController__file_queue.files
        )
        self.assertFalse(self.controller.longProcessRunning)

    def test_dequeue_folder(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        folder = {
            "filepath": "/subdir",
            "name": "subdir",
            "size": 0,
            "type": "folder",
            "inqueue": True,
        }
        self.controller._ApplicationController__file_browser.input_files_list[
            "/subdir"
        ] = folder
        self.controller._ApplicationController__file_queue.enqueue(
            "/subdir/file.txt",
            {
                "filepath": "/subdir/file.txt",
                "name": "file.txt",
                "size": 50,
                "type": "file",
            },
        )

        self.controller.dequeue_file("/subdir")
        time.sleep(0.2)
        self.assertFalse(self.controller.longProcessRunning)
        self.assertNotIn(
            "/subdir/file.txt", self.controller._ApplicationController__file_queue.files
        )

    def test_dequeue_file_not_found(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller.dequeue_file("/nonexistent")
        self.__mock_api_instance.error.assert_not_called()

    # --- __on_transfer_complete ---

    def test_on_transfer_complete(self):
        self.controller._ApplicationController__storage_manager.add_source("src")
        self.controller._ApplicationController__storage_manager.set_target("tgt")
        self.controller._ApplicationController__analysis_end_time = datetime.now()
        with (
            patch.object(
                self.controller._ApplicationController__report_controller, "make_report"
            ),
            patch("builtins.open", MagicMock()),
        ):
            self.controller._ApplicationController__on_transfer_complete()
        self.assertEqual(
            self.controller.systemState, SystemState.GeneratingReport.value
        )

    # --- shutdown ---

    def test_shutdown(self):
        self.controller.shutdown()
        self.assertEqual(
            self.controller.systemState, SystemState.SystemShuttingDown.value
        )
        self.__mock_api_instance.shutdown.assert_called()

    # --- switch_to_viewer ---

    def test_switch_to_viewer(self):
        self.controller.switch_to_viewer()
        self.__mock_api_instance.switch_gui.assert_called_with("saphir-viewer")

    # --- go_to_folder / go_to_parent_folder ---

    def test_go_to_folder(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller.go_to_folder("/subdir")
        self.assertEqual(self.controller.currentFolder, "/subdir")
        self.__mock_api_instance.get_files_list.assert_called_with(
            "usb0", False, "/subdir"
        )

    def test_go_to_parent_folder(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__file_browser.current_folder = "/a/b/c"
        self.controller.go_to_parent_folder()
        self.assertEqual(self.controller.currentFolder, "/a/b")

    # --- select/deselect all clean files ---

    def test_select_all_clean_files_for_copy(self):
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
        }
        self.__files_queue["/infected.txt"] = {
            "filepath": "/infected.txt",
            "name": "infected.txt",
            "size": 200,
            "status": FileStatus.FileInfected,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )
        self.controller._ApplicationController__file_queue.enqueue(
            "/infected.txt", self.__files_queue["/infected.txt"]
        )

        self.controller.select_all_clean_files_for_copy()
        self.assertTrue(self.__files_queue["/clean.txt"]["select_for_copy"])
        self.assertFalse(
            self.__files_queue["/infected.txt"].get("select_for_copy", False)
        )

    def test_deselect_all_clean_files_for_copy(self):
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
            "select_for_copy": True,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )

        self.controller.deselect_all_clean_files_for_copy()
        self.assertFalse(self.__files_queue["/clean.txt"]["select_for_copy"])

    # --- start_stop_analysis ---

    def test_start_stop_analysis_start(self):
        with (
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "state",
                AnalysisState.AnalysisStopped,
            ),
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "start_analysis",
            ) as mock_start,
        ):
            self.controller.start_stop_analysis()
            mock_start.assert_called()

    def test_start_stop_analysis_stop(self):
        with (
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "state",
                AnalysisState.AnalysisRunning,
            ),
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "stop_analysis",
            ) as mock_stop,
        ):
            self.controller.start_stop_analysis()
            mock_stop.assert_called()

    # --- on_storage_selected ---

    def test_on_storage_selected(self):
        self.controller.on_storage_selected("new_disk")
        self.assertEqual(self.controller.sourceName, "new_disk")

    # --- debug/info/warn/error slots ---

    def test_debug_slot(self):
        self.controller.debug("test message")
        self.__mock_api_instance.debug.assert_called_with("test message", "Saphir")

    def test_info_slot(self):
        self.controller.info("test info")
        self.__mock_api_instance.info.assert_called_with("test info", "Saphir")

    def test_warn_slot(self):
        self.controller.warn("test warning")
        self.__mock_api_instance.warn.assert_called_with("test warning", "Saphir")

    def test_error_slot(self):
        self.controller.error("test error")
        self.__mock_api_instance.error.assert_called_with("test error", "Saphir")

    # --- __on_shutdown ---

    def test_on_shutdown_accepted(self):
        messages = []
        self.controller.showMessage.connect(
            lambda title, msg, alert, modal: messages.append((title, msg))
        )
        self.controller._ApplicationController__on_shutdown(True)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][0], "Shutdown")

    def test_on_shutdown_refused(self):
        messages = []
        self.controller.showMessage.connect(
            lambda title, msg, alert, modal: messages.append((title, msg, modal))
        )
        self.controller._ApplicationController__on_shutdown(False, "timeout")
        self.assertEqual(len(messages), 1)
        self.assertFalse(messages[0][2])

    # --- __on_iteration_done ---

    def test_on_iteration_done(self):
        with patch("builtins.open", MagicMock()):
            self.controller._ApplicationController__on_iteration_done(1.5, 1024)
        self.assertIsNotNone(self.controller.remainingTime)

    # --- __on_disk_controller_state_changed ---

    def test_on_disk_controller_state_changed_ready(self):
        self.controller._ApplicationController__on_disk_controller_state_changed(True)
        self.__mock_api_instance.get_disks_list.assert_called()

    def test_on_disk_controller_state_changed_not_ready(self):
        self.__mock_api_instance.get_disks_list.reset_mock()
        self.controller._ApplicationController__on_disk_controller_state_changed(False)
        self.__mock_api_instance.get_disks_list.assert_not_called()

    # --- start_transfer ---

    def test_start_transfer(self):
        self.controller._ApplicationController__storage_manager.add_source("src")
        self.controller._ApplicationController__storage_manager.set_target("tgt")
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.AnalysisCompleted
        )
        self.controller.start_transfer()
        self.assertEqual(self.controller.systemState, SystemState.CopyCleanFiles.value)

    # --- __make_analysis_report ---

    def test_make_analysis_report(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller._ApplicationController__analysis_end_time = datetime.now()
        self.__files_queue["/clean.txt"] = {
            "filepath": "/clean.txt",
            "name": "clean.txt",
            "size": 100,
            "status": FileStatus.FileClean,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/clean.txt", self.__files_queue["/clean.txt"]
        )
        self.controller._ApplicationController__analysis_controller.get_clean_files_count = MagicMock(
            return_value=1
        )
        self.controller._ApplicationController__analysis_controller.get_infected_files_count = MagicMock(
            return_value=0
        )

        components = [
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "version": "1.0",
                "description": "Test AV\nline2",
            },
        ]
        self.controller._ApplicationController__components_helper.update(components)

        with patch.object(
            self.controller._ApplicationController__report_controller, "make_report"
        ) as mock_report:
            self.controller._ApplicationController__make_analysis_report()
            mock_report.assert_called_once()
            call_kwargs = mock_report.call_args[1]
            self.assertEqual(call_kwargs["storage_name"], "usb0")
            self.assertEqual(call_kwargs["clean_files_count"], 1)

    # --- __on_report_generated ---

    def test_on_report_generated(self):
        self.controller._ApplicationController__on_report_generated()

    # --- update_source_files_list ---

    def test_update_source_files_list_no_source(self):
        self.controller.update_source_files_list()
        self.__mock_api_instance.get_files_list.assert_not_called()

    def test_update_source_files_list_with_source(self):
        self.controller._ApplicationController__storage_manager.add_source("usb0")
        self.controller.update_source_files_list()
        self.__mock_api_instance.get_files_list.assert_called_with("usb0", False)

    # --- start_analysis / stop_analysis ---

    def test_start_analysis(self):
        with patch.object(
            self.controller._ApplicationController__analysis_controller,
            "state",
            AnalysisState.AnalysisStopped,
        ):
            self.controller._ApplicationController__analysis_ready = True
            with patch.object(
                self.controller._ApplicationController__analysis_controller,
                "start_analysis",
            ) as mock_start:
                self.controller.start_analysis()
                mock_start.assert_called()

    def test_start_analysis_not_ready(self):
        with patch.object(
            self.controller._ApplicationController__analysis_controller,
            "state",
            AnalysisState.AnalysisStopped,
        ):
            self.controller._ApplicationController__analysis_ready = False
            with patch.object(
                self.controller._ApplicationController__analysis_controller,
                "start_analysis",
            ) as mock_start:
                self.controller.start_analysis()
                mock_start.assert_not_called()

    def test_stop_analysis(self):
        with (
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "state",
                AnalysisState.AnalysisRunning,
            ),
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "stop_analysis",
            ) as mock_stop,
        ):
            self.controller.stop_analysis()
            mock_stop.assert_called()

    def test_stop_analysis_not_running(self):
        with (
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "state",
                AnalysisState.AnalysisStopped,
            ),
            patch.object(
                self.controller._ApplicationController__analysis_controller,
                "stop_analysis",
            ) as mock_stop,
        ):
            self.controller.stop_analysis()
            mock_stop.assert_not_called()

    # --- __set_language ---

    def test_set_language(self):
        self.controller._ApplicationController__set_language("fr")
        self.assertEqual(self.controller.language, "fr")

    # --- __on_report_failed ---

    def test_report_failed_enters_report_failed_state(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.GeneratingReport
        )
        self.controller._ApplicationController__on_report_failed("render error")
        self.assertEqual(self.controller.systemState, SystemState.ReportFailed.value)

    def test_report_failed_adds_message(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.GeneratingReport
        )
        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        self.controller._ApplicationController__on_report_failed("render error")

        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertEqual(
            messages_model.data(messages_model.index(count_before, 0)),
            "The report generation failed. Please reset the system.",
        )

    def test_report_failed_logs_error(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.GeneratingReport
        )
        self.controller._ApplicationController__on_report_failed("render error")
        self.__mock_api_instance.error.assert_called()
        self.assertIn(
            "render error",
            self.__mock_api_instance.error.call_args[0][0],
        )

    # --- __on_transfer_complete with a failed report ---

    def test_transfer_complete_skips_copy_when_report_failed(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        self.controller._ApplicationController__analysis_end_time = datetime.now()
        report_controller = self.controller._ApplicationController__report_controller

        def failing_make_report(**kwargs):
            report_controller.reportFailed.emit("render error")

        with patch.object(
            report_controller, "make_report", side_effect=failing_make_report
        ):
            self.controller._ApplicationController__on_transfer_complete()

        self.assertEqual(self.controller.systemState, SystemState.ReportFailed.value)
        self.__mock_api_instance.create_file.assert_not_called()

    def test_transfer_complete_copies_report_when_succeeded(self):
        self.controller._ApplicationController__workflow_controller.force_state(
            SystemState.CopyCleanFiles
        )
        self.controller._ApplicationController__analysis_end_time = datetime.now()
        self.controller._ApplicationController__storage_manager.set_target("target0")
        report_controller = self.controller._ApplicationController__report_controller

        with (
            patch.object(report_controller, "make_report"),
            patch(
                "builtins.open", MagicMock(read_return_value=b"pdf-data")
            ) as mock_open,
            patch.object(
                type(self.controller._ApplicationController__api_lifecycle),
                "get_logfile",
                return_value="/tmp/log",
            ),
        ):
            self.controller._ApplicationController__on_transfer_complete()

        self.assertEqual(
            self.controller.systemState, SystemState.GeneratingReport.value
        )
        # The report and the journal are both copied to the target.
        self.assertEqual(mock_open.call_count, 2)
        self.assertEqual(self.__mock_api_instance.create_file.call_count, 2)

    # --- __dequeue_folder ---

    def test_dequeue_folder_internal(self):
        self.__files_queue["/sub/file.txt"] = {
            "filepath": "/sub/file.txt",
            "name": "file.txt",
            "size": 50,
        }
        self.controller._ApplicationController__file_queue.enqueue(
            "/sub/file.txt", self.__files_queue["/sub/file.txt"]
        )
        self.controller._ApplicationController__dequeue_folder("/sub")
        self.assertNotIn(
            "/sub/file.txt", self.controller._ApplicationController__file_queue.files
        )

    # --- __on_transfer_error (F4 final check) ---

    def test_on_transfer_error_adds_message_and_logs(self):
        messages_model = self.controller._ApplicationController__messages_model
        count_before = messages_model.rowCount()

        self.controller._ApplicationController__on_transfer_error(2)

        self.assertEqual(messages_model.rowCount(), count_before + 1)
        self.assertIn(
            "The copy finished with failures",
            messages_model.data(messages_model.index(count_before, 0)),
        )
        self.__mock_api_instance.error.assert_called_with(
            "Copy final check failed: 2 clean file(s) could not be copied"
        )

    # --- __handle_copy_error (F4 platform error notification) ---

    def test_handle_copy_error_delegates_to_transfer_controller(self):
        self.controller._ApplicationController__transfer_controller = MagicMock()
        self.controller._ApplicationController__transfer_controller.is_copying = True

        self.controller._ApplicationController__handle_copy_error(
            {"disk": "source", "filepath": "/a.txt", "error": "I/O error"}
        )

        self.controller._ApplicationController__transfer_controller.on_copy_error.assert_called_once_with(
            {"disk": "source", "filepath": "/a.txt", "error": "I/O error"}
        )
        # The error is handled by the transfer controller: no extra log
        self.__mock_api_instance.error.assert_not_called()

    def test_handle_copy_error_outside_copy_is_logged(self):
        self.controller._ApplicationController__transfer_controller = MagicMock()
        self.controller._ApplicationController__transfer_controller.is_copying = False

        self.controller._ApplicationController__handle_copy_error(
            {"disk": "source", "filepath": "/a.txt", "error": "read failure"}
        )

        self.controller._ApplicationController__transfer_controller.on_copy_error.assert_called_once()
        self.__mock_api_instance.error.assert_called_once()


class TestBatchAnalysisWiring(unittest.TestCase):
    """Batch analysis wiring (ADR-0020, B2b) on the ApplicationController.

    Covers the bridge lifecycle: construction after component discovery,
    the ``start_batch_analysis`` entry point (shared dict registration,
    run id, pump worker) and the reset/shutdown cleanup hooks.
    """

    def setUp(self):
        self.__patcher = patch("Saphir.application_controller.Api")
        self.__patcher_ac = patch("Saphir.analysis_controller.Api")
        self.__patcher_tc = patch("Saphir.transfer_controller.Api")
        api_mock = self.__patcher.start()
        api_mock_ac = self.__patcher_ac.start()
        api_mock_tc = self.__patcher_tc.start()
        self.mock_api = MagicMock()
        api_mock.return_value = self.mock_api
        api_mock_ac.return_value = self.mock_api
        api_mock_tc.return_value = self.mock_api

        self.controller = ApplicationController()
        self.controller._ApplicationController__analysis_controller = (
            _make_mock_analysis_controller()
        )
        # The components helper and the analysis components list are class
        # attributes shared by the tests: start from a clean state.
        self.controller._ApplicationController__components_helper.clear()
        self.controller._ApplicationController__analysis_components.clear()

    def tearDown(self):
        bridge = self.controller._ApplicationController__batch_bridge
        if bridge is not None:
            bridge.stop_pump_loop()
        self.__patcher.stop()
        self.__patcher_ac.stop()
        self.__patcher_tc.stop()

    @staticmethod
    def _ready_av_components():
        return [
            {"id": "safecor_disk_controller", "type": "disk", "state": "ready"},
            {
                "id": "av1",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d1",
                "label": "AV1",
                "version": "1.0",
            },
            {
                "id": "av2",
                "type": "antivirus",
                "state": "ready",
                "domain_name": "d2",
                "label": "AV2",
                "version": "2.0",
            },
        ]

    def _discover(self):
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__handle_discover_components(
            {"components": self._ready_av_components()}
        )
        return self.controller._ApplicationController__batch_bridge

    @staticmethod
    def _patch_fingerprint_provider():
        """Bind a non-blocking fingerprint provider in tests (no sys-usb).

        The orchestrator binds the provider at bridge construction time, so
        this patch must be active while ``_discover`` builds the bridge.
        """
        return patch.object(
            BatchAnalysisBridge,
            "_BatchAnalysisBridge__default_fingerprint_provider",
            lambda self, path: "fp:" + path,
        )

    def test_discover_components_builds_batch_bridge(self):
        self.assertIsNone(self.controller._ApplicationController__batch_bridge)
        bridge = self._discover()
        self.assertIsNotNone(bridge)
        self.assertEqual(bridge.orchestrator.components, ("av1", "av2"))
        # The bridge shares the queue files dict by reference (the queue
        # list model tracks the batch statuses through fileUpdated).
        self.assertIs(
            bridge._BatchAnalysisBridge__files,
            self.controller._ApplicationController__file_queue.files,
        )

    def test_discover_components_without_enough_av_builds_no_bridge(self):
        components = self._ready_av_components()
        components = [c for c in components if c.get("id") != "av2"]
        self.controller._ApplicationController__handle_discover_components(
            {"components": components}
        )
        self.assertIsNone(self.controller._ApplicationController__batch_bridge)

    def test_start_batch_analysis_registers_files_and_returns_run_id(self):
        with self._patch_fingerprint_provider():
            self._discover()
            run_id = self.controller.start_batch_analysis(
                "MyUSB", [("/disk/f1.txt", 1024), ("/disk/f2.txt", 2048)]
            )
        self.assertIsNotNone(run_id)
        files = self.controller._ApplicationController__file_queue.files
        self.assertEqual(sorted(files), ["/disk/f1.txt", "/disk/f2.txt"])
        entry = files["/disk/f1.txt"]
        self.assertEqual(entry["disk"], "MyUSB")
        self.assertEqual(entry["size"], 1024)
        self.assertTrue(entry["inqueue"])
        queue = self.controller._ApplicationController__file_queue
        self.assertEqual(queue.size(), 1024 + 2048)
        bridge = self.controller._ApplicationController__batch_bridge
        self.assertEqual(bridge.run_id, run_id)

    def test_start_batch_analysis_without_bridge_reports_error(self):
        run_id = self.controller.start_batch_analysis("MyUSB", [("/disk/f1.txt", 1)])
        self.assertIsNone(run_id)
        self.mock_api.error.assert_called()
        self.assertIsNone(self.controller._ApplicationController__batch_bridge)

    def test_batch_status_emitter_emits_file_updated(self):
        received = []
        self.controller.fileUpdated.connect(
            lambda path, fields: received.append((path, fields))
        )
        self.controller._ApplicationController__batch_status_emitter(
            "/disk/f1.txt", ["status", "progress"]
        )
        self.assertEqual(received, [("/disk/f1.txt", ["status", "progress"])])

    def test_batch_counters_derive_from_shared_dict(self):
        # B2d: while the batch bridge exists, the GUI counters count the
        # shared files dict.  The per-file AnalysisController counters are
        # never fed on the batch path, so no file is counted twice.
        # The pump worker is a no-op here: the statuses are set manually
        # below, so the test must not race the worker's dispatches.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self.controller.start_batch_analysis(
                "MyUSB",
                [
                    ("/disk/clean.txt", 100),
                    ("/disk/copied.txt", 400),
                    ("/disk/infected.txt", 200),
                    ("/disk/fp_error.txt", 300),
                ],
            )
        files = self.controller._ApplicationController__file_queue.files
        files["/disk/clean.txt"]["status"] = FileStatus.FileClean
        # A copied file stays counted clean through the copy phase.
        files["/disk/copied.txt"]["status"] = FileStatus.FileCopySuccess
        files["/disk/infected.txt"]["status"] = FileStatus.FileInfected
        # Error verdicts join the infected counter (per-file convention).
        files["/disk/fp_error.txt"]["status"] = FileStatus.FileFingerprintError

        self.assertEqual(self.controller.cleanFilesCount, 2)
        self.assertEqual(self.controller.cleanFilesSize, 500)
        self.assertEqual(self.controller.infectedFilesCount, 2)
        self.assertEqual(self.controller.globalProgress, 100)

        # The per-file counters stay ignored while the bridge is active.
        analysis = self.controller._ApplicationController__analysis_controller
        analysis.get_clean_files_count.return_value = 9
        analysis.get_infected_files_count.return_value = 9
        self.assertEqual(self.controller.cleanFilesCount, 2)
        self.assertEqual(self.controller.infectedFilesCount, 2)

        # Without the bridge the counters fall back to the AnalysisController.
        self.controller._ApplicationController__batch_bridge = None
        self.assertEqual(self.controller.cleanFilesCount, 9)
        self.assertEqual(self.controller.infectedFilesCount, 9)

    def test_batch_terminal_status_emits_counter_updates(self):
        # B2d: a terminal batch verdict refreshes the GUI counters through
        # the status emitter; in-progress and copy statuses do not.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self.controller.start_batch_analysis("MyUSB", [("/disk/f1.txt", 1024)])
        files = self.controller._ApplicationController__file_queue.files
        clean_emits = []
        infected_emits = []
        self.controller.cleanFilesCountChanged.connect(clean_emits.append)
        self.controller.infectedFilesCountChanged.connect(infected_emits.append)
        emitter = self.controller._ApplicationController__batch_status_emitter

        # In-progress status (set by the dispatch): no counter refresh.
        emitter("/disk/f1.txt", ["status", "progress"])
        self.assertEqual(clean_emits, [])
        self.assertEqual(infected_emits, [])

        # Terminal clean verdict: the clean counter is refreshed.
        files["/disk/f1.txt"]["status"] = FileStatus.FileClean
        emitter("/disk/f1.txt", ["status"])
        self.assertEqual(clean_emits, [1])
        self.assertEqual(infected_emits, [0])

        # Copy statuses are not terminal: the file was counted clean before
        # being copied, so no refresh happens.
        files["/disk/f1.txt"]["status"] = FileStatus.FileCopySuccess
        emitter("/disk/f1.txt", ["status"])
        self.assertEqual(clean_emits, [1])
        self.assertEqual(infected_emits, [0])
        # The copy status still counts as clean for the counters.
        self.assertEqual(self.controller.cleanFilesCount, 1)

        # Infected verdict: the infected counter is refreshed.
        files["/disk/f1.txt"]["status"] = FileStatus.FileInfected
        emitter("/disk/f1.txt", ["status"])
        self.assertEqual(clean_emits, [1, 0])
        self.assertEqual(infected_emits, [0, 1])

    def test_reset_states_stops_batch_pump_and_discards_run(self):
        with self._patch_fingerprint_provider():
            self._discover()
            self.controller.start_batch_analysis("MyUSB", [("/disk/f1.txt", 1024)])
        bridge = self.controller._ApplicationController__batch_bridge
        self.assertIsNotNone(bridge.run_id)

        self.controller._ApplicationController__reset_states()
        self.assertIsNone(bridge.run_id)

    # ------------------------------------------------------------------
    # B2e: batch analysis is the DEFAULT route (ADR-0020)
    # ------------------------------------------------------------------

    def _enqueue(self, path: str, disk: str, size: int = 1024) -> None:
        """Enqueue one file in the shared queue dict (inqueue, undefined)."""
        self.controller._ApplicationController__file_queue.enqueue(
            path,
            {
                "disk": disk,
                "filepath": path,
                "type": "file",
                "name": path.rsplit("/", 1)[-1],
                "size": size,
                "status": FileStatus.FileStatusUndefined,
                "selected": False,
                "inqueue": True,
            },
        )

    def _lot_payloads(self):
        """Batch-request payloads published through the mocked Api."""
        return [
            call.args[1]
            for call in self.mock_api.publish.call_args_list
            if "batch-request" in call.args[0]
        ]

    def _resolve_lot_clean(self, bridge, payload) -> None:
        """Resolve a dispatched lot as clean for every component.

        Mirrors the bridge test helper ``complete_lot`` at the orchestrator
        level: one verdict per file per component, then one ``done`` per
        component.  Once every file of the run is terminal the run-complete
        callback fires.
        """
        orchestrator = bridge.orchestrator
        for lot_file in payload["files"]:
            for component in orchestrator.components:
                orchestrator.report_file_result(
                    component, lot_file["path"], FileStatus.FileClean
                )
        for component in orchestrator.components:
            orchestrator.report_lot_done(component, payload["lot_id"])

    def test_start_stop_analysis_routes_to_batch_by_default(self):
        # B2e: with ANTIVIRUS_NEEDED components ready, the toggle starts the
        # batch route — the per-file controller is never involved.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self._enqueue("/disk/f2.txt", "MyUSB", 2048)
            self.controller.start_stop_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        self.assertIsNotNone(bridge.run_id)
        self.assertEqual(len(self._lot_payloads()), 1)
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )
        self.controller._ApplicationController__analysis_controller.start_analysis.assert_not_called()

    def test_start_stop_analysis_falls_back_to_per_file_without_enough_components(self):
        # Q-A1: the per-file path stays the defensive fallback when fewer
        # than ANTIVIRUS_NEEDED engines are ready (no bridge is built).
        components = [c for c in self._ready_av_components() if c.get("id") != "av2"]
        self.controller._ApplicationController__repository_path_received = True
        self.controller._ApplicationController__handle_discover_components(
            {"components": components}
        )
        self.assertIsNone(self.controller._ApplicationController__batch_bridge)
        self._enqueue("/disk/f1.txt", "MyUSB")

        self.controller.start_stop_analysis()

        self.assertIsNone(self.controller._ApplicationController__batch_bridge)
        self.controller._ApplicationController__analysis_controller.start_analysis.assert_called_once()

    def test_start_analysis_slot_routes_to_batch(self):
        # The non-toggle start slot (used by the resume command) follows the
        # same routing gate.
        self.controller._ApplicationController__analysis_ready = True
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self.controller.start_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        self.assertIsNotNone(bridge.run_id)
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )

    def test_batch_run_complete_completes_analysis_and_counters(self):
        # B2c: the run-complete callback drives the same state machine as
        # the per-file analysis: SystemAnalysisRunning -> AnalysisCompleted,
        # with the GUI counters refreshed from the shared dict.
        clean_emits = []
        infected_emits = []
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self._enqueue("/disk/f2.txt", "MyUSB", 2048)
            self.controller.cleanFilesCountChanged.connect(clean_emits.append)
            self.controller.infectedFilesCountChanged.connect(infected_emits.append)
            self.controller.start_stop_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        # The single lot was dispatched synchronously (no pump worker).
        payloads = self._lot_payloads()
        self.assertEqual(len(payloads), 1)
        self.assertEqual(len(payloads[0]["files"]), 2)
        self._resolve_lot_clean(bridge, payloads[0])
        self.assertEqual(
            self.controller.systemState, SystemState.AnalysisCompleted.value
        )
        self.assertEqual(self.controller.cleanFilesCount, 2)
        self.assertEqual(self.controller.infectedFilesCount, 0)
        # Each terminal verdict refreshes the counters through the status
        # emitter, then the run-complete callback refreshes them once more.
        self.assertEqual(clean_emits[-1], 2)
        self.assertEqual(infected_emits[-1], 0)

    def test_stop_analysis_pauses_batch_run(self):
        # F3: the stop slot pauses the batch run — no new lot is dispatched
        # and the system returns to the user-action state.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self.controller.start_stop_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        run_id = bridge.run_id

        self.controller.stop_analysis()

        self.assertTrue(bridge.orchestrator.stopped)
        self.assertEqual(run_id, bridge.run_id)
        self.assertEqual(
            self.controller.systemState, SystemState.SystemWaitingForUserAction.value
        )

    def test_start_analysis_resumes_paused_batch_run(self):
        # F3: resuming continues the SAME run (ADR-0020).  An in-flight lot
        # may still resolve after the pause: its verdict is kept and the
        # interrupted file is re-dispatched to the engine still missing its
        # verdict, under a new lot_id within the same run.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self.controller.start_stop_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        run_id = bridge.run_id
        first_lot = self._lot_payloads()[0]
        self.controller.stop_analysis()

        # One engine completes the in-flight lot after the pause: the verdict
        # is recorded, the file stays non-terminal (the other engine has not
        # reported done for this lot yet).
        orchestrator = bridge.orchestrator
        path = first_lot["files"][0]["path"]
        orchestrator.report_file_result("av1", path, FileStatus.FileClean)
        orchestrator.report_lot_done("av1", first_lot["lot_id"])
        self.mock_api.publish.reset_mock()

        self.controller.start_analysis()

        self.assertEqual(run_id, bridge.run_id)
        self.assertFalse(orchestrator.stopped)
        self.assertEqual(
            self.controller.systemState, SystemState.SystemAnalysisRunning.value
        )
        # The interrupted file is re-dispatched under a new lot_id.
        payloads = self._lot_payloads()
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["run_id"], run_id)
        self.assertNotEqual(payloads[0]["lot_id"], first_lot["lot_id"])

    def test_multi_disk_runs_sequentially(self):
        # The batch payload carries one disk per lot: a second source disk
        # waits in the pending list and starts when the first run completes.
        # The patches stay active for the whole test: completing run A
        # starts run B synchronously (no real pump worker).
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/diskA/f1.txt", "diskA")
            self._enqueue("/diskB/f2.txt", "diskB")
            self.controller.start_stop_analysis()
            bridge = self.controller._ApplicationController__batch_bridge
            pending = self.controller._ApplicationController__batch_pending_disks
            self.assertEqual([disk for disk, _ in pending], ["diskB"])
            # Only diskA was dispatched so far.
            payloads = self._lot_payloads()
            self.assertEqual(len(payloads), 1)
            self.assertEqual(payloads[0]["disk"], "diskA")
            run_id_a = bridge.run_id

            # Completing diskA's run starts diskB automatically.
            self._resolve_lot_clean(bridge, payloads[0])
            self.assertEqual(
                self.controller.systemState, SystemState.SystemAnalysisRunning.value
            )
            self.assertNotEqual(bridge.run_id, run_id_a)
            payloads = self._lot_payloads()
            self.assertEqual(len(payloads), 2)
            self.assertEqual(payloads[1]["disk"], "diskB")
            self.assertEqual(
                self.controller._ApplicationController__batch_pending_disks, []
            )

            # Completing diskB's run completes the analysis.
            self._resolve_lot_clean(bridge, payloads[1])
            self.assertEqual(
                self.controller.systemState, SystemState.AnalysisCompleted.value
            )

    def test_engine_loss_falls_back_to_per_file_after_pause(self):
        # NFR-3: a run paused after engines were lost is not resumable as a
        # batch run — the start falls back to the per-file controller and
        # discards the abandoned run (stale run_ids would otherwise suppress
        # the per-file completion check).
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/disk/f1.txt", "MyUSB")
            self.controller.start_stop_analysis()
        bridge = self.controller._ApplicationController__batch_bridge
        self.assertIsNotNone(bridge.run_id)
        self.controller.stop_analysis()

        # The second engine goes away while the run is paused.
        self.controller._ApplicationController__analysis_components.pop()

        self.controller.start_stop_analysis()

        self.controller._ApplicationController__analysis_controller.start_analysis.assert_called_once()
        # The abandoned batch run is discarded before the per-file start.
        self.assertIsNone(bridge.run_id)

    def test_stale_run_completion_is_ignored(self):
        # N-6: a completion callback from a run the bridge no longer owns
        # (discarded by a restart) must not complete the analysis nor
        # start the next pending disk.
        with (
            self._patch_fingerprint_provider(),
            patch.object(BatchAnalysisBridge, "start_pump_loop"),
        ):
            self._discover()
            self._enqueue("/diskA/f1.txt", "diskA")
            self._enqueue("/diskB/f2.txt", "diskB")
            self.controller.start_stop_analysis()
            bridge = self.controller._ApplicationController__batch_bridge
            payloads = self._lot_payloads()
            self.assertEqual(len(payloads), 1)
            run_id = bridge.run_id

            # A stale completion (foreign run_id) is dropped entirely.
            self.controller._ApplicationController__on_batch_run_complete(
                RunSummary(
                    run_id="stale-run",
                    total=1,
                    clean=1,
                    infected=0,
                    analysis_error=0,
                    fingerprint_error=0,
                    skipped_copy=0,
                )
            )
            self.assertFalse(self.controller._ApplicationController__analysis_done)
            self.assertEqual(
                self.controller.systemState, SystemState.SystemAnalysisRunning.value
            )
            pending = self.controller._ApplicationController__batch_pending_disks
            self.assertEqual([disk for disk, _ in pending], ["diskB"])
            # Nothing new was dispatched by the stale completion.
            self.assertEqual(len(self._lot_payloads()), 1)

            # The owned run still completes normally: the pending disk
            # starts and the analysis stays running.
            self._resolve_lot_clean(bridge, payloads[0])
            self.assertEqual(
                self.controller.systemState, SystemState.SystemAnalysisRunning.value
            )
            self.assertNotEqual(bridge.run_id, run_id)
            payloads = self._lot_payloads()
            self.assertEqual(len(payloads), 2)
            self.assertEqual(payloads[1]["disk"], "diskB")
            self.assertEqual(
                self.controller._ApplicationController__batch_pending_disks, []
            )


if __name__ == "__main__":
    unittest.main()
