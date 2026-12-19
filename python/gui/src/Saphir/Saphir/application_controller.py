"""Central mediator between the Safecor platform and the QML UI. Owns the system state machine."""

from __future__ import annotations

import os
import sys

from libsaphir import FileStatus
from PySide6.QtCore import Property, QCoreApplication, QObject, Signal, Slot
from safecor import (
    Api,
    ComponentsHelper,
    ComponentState,
    Constants,
    DiskState,
    MqttFactory,
    MqttHelper,
    Topics,
)

from . import (
    AnalysisController,
    AnalysisMode,
    AnalysisState,
    ApiLifecycle,
    ComponentsModel,
    DevModeHelper,
    EMAETAEstimator,
    EnergyMonitor,
    FileBrowser,
    FileQueue,
    LogListModel,
    MessagesListModel,
    QueueListModel,
    SafecorInputFilesListModel,
    SafecorInputFilesListProxyModel,
    StorageManager,
    SystemInformationModel,
    SystemState,
    TransferController,
    TranslationManager,
    WorkflowController,
)
from .batch_analysis_bridge import BatchAnalysisBridge

try:
    from . import ReportController
except Exception:  # noqa: BLE001, S110 - optional dependency, report feature disabled if missing
    pass
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from libsaphir import ANTIVIRUS_NEEDED, DEVMODE

# In DEVMODE the full analysis is started automatically. The grace period
# (re-armed at every source disk connection) lets the partitions of a
# multi-partition media group together before the scan starts.
# Set DEVMODE_AUTO_START=0 to require manual confirmation (validation).
DEVMODE_SCAN_START_GRACE = 1.0
DEVMODE_AUTO_START = os.environ.get("DEVMODE_AUTO_START", "1") != "0"

# Batch analysis counters (ADR-0020): while a batch bridge exists, the GUI
# result counters are derived from the shared files dict instead of the
# per-file AnalysisController counters (the batch path never feeds them, so
# there is no double-counting).  A clean file counts as clean through the
# whole copy phase, where the copy statuses replace ``FileClean``; error
# verdicts join the infected counter, mirroring the per-file convention.
_BATCH_CLEAN_STATUSES = (
    FileStatus.FileClean,
    FileStatus.FileCopySuccess,
    FileStatus.FileCopyError,
)
_BATCH_INFECTED_STATUSES = (
    FileStatus.FileInfected,
    FileStatus.FileAnalysisError,
    FileStatus.FileFingerprintError,
)
_BATCH_TERMINAL_STATUSES = (
    FileStatus.FileClean,
    FileStatus.FileInfected,
    FileStatus.FileAnalysisError,
    FileStatus.FileFingerprintError,
)


class ApplicationController(QObject):
    "Cette classe gère l'interface entre le socle et la GUI"

    ###
    # Member variables

    __ready = False
    __source_disconnected = False
    __copy_paused = False
    __file_queue: FileQueue
    __file_browser: FileBrowser
    __storage_manager: StorageManager
    __input_files_listmodel: SafecorInputFilesListModel
    __input_files_listproxymodel: SafecorInputFilesListProxyModel
    __queue_listmodel: QueueListModel
    __components_helper = ComponentsHelper()
    __analysis_ready = False
    # Per-instance list (mutated in place by __check_components_availability):
    # a class-level default would leak components across instances (tests).
    __analysis_components: list
    __analysis_controller: AnalysisController
    __batch_bridge: BatchAnalysisBridge | None = None
    # Per-instance batch analysis state (ADR-0020), initialised in __init__:
    # pending source disks of the run in progress (the batch payload carries
    # one ``disk`` per lot, so disks are analysed sequentially) and the disk
    # a held run waits for (D3: only its re-insertion resumes the run).
    __batch_pending_disks: list[tuple[str, list[tuple[str, object]]]]
    __batch_held_disk: str
    __files_to_enqueue = []
    __log_listmodel: LogListModel
    __analysis_mode = AnalysisMode.AnalyseSelection
    __analysis_start_time = datetime.now()
    # True once the analysis has completed at least once: the disks
    # connected after that are targets, not sources (F1).
    __analysis_done = False
    # True once the scan of the sources has started (file listing in
    # progress or analysis running): no new source disk is accepted.
    __scan_started = False
    __disk_controller_ready = False
    __long_process_running = False
    __system_used = False
    # __system_information = dict()
    __messages_model = MessagesListModel()
    __handheld = True
    __eta_estimator = EMAETAEstimator()
    __system_loading_progress = 0.0

    # Signaux
    readyChanged = Signal(bool)
    infectedChanged = Signal(int)
    cleanChanged = Signal(int)
    sourceNameChanged = Signal(str)
    sourceReadyChanged = Signal(bool)
    targetNameChanged = Signal(str)
    targetReadyChanged = Signal(bool)
    # sourceFilesListReceived = Signal(list)
    systemStateChanged = Signal(int)
    queueSizeChanged = Signal(int)
    analysisReadyChanged = Signal(bool)
    # fileAdded = Signal(str)
    # fileQueued = Signal(str)
    # fileUnqueued = Signal(str)
    fileUpdated = Signal(str, list)
    allFilesUpdated = Signal()
    queueUpdated = Signal()
    # fileCopied = Signal(str, bool)
    totalFilesCountChanged = Signal(int)
    infectedFilesCountChanged = Signal(int)
    cleanFilesCountChanged = Signal(int)
    globalProgressChanged = Signal(int)
    analysingCountChanged = Signal(int)
    taskRunningChanged = Signal(bool)
    showMessage = Signal(str, str, bool, bool)  # Title, Message, alert, modal
    currentFolderChanged = Signal()
    idCurrentFolderChanged = Signal()
    transferProgressChanged = Signal()
    batteryLevelChanged = Signal()
    pluggedChanged = Signal()
    analysisModeChanged = Signal()
    remainingTimeChanged = Signal()
    longProcessRunningChanged = Signal()
    systemUsedChanged = Signal()
    systemMustBeReset = Signal()
    sourceDisconnectedChanged = Signal()
    copyPausedChanged = Signal()
    doResetSystem = Signal()
    # systemInformationChanged = Signal()
    transferStartedChanged = Signal()
    storagesChanged = Signal()
    storagesCountChanged = Signal()
    cleanFilesSizeChanged = Signal()
    targetAvailableSizeChanged = Signal()
    copiedFilesCountChanged = Signal()
    languageChanged = Signal()
    translationInstalled = Signal()
    systemLoadingProgressChanged = Signal()

    # Fonctions publiques
    def __init__(self, parent=None):
        QObject.__init__(self, parent)

        self.__energy_monitor = EnergyMonitor(self)
        self.__energy_monitor.batteryLevelChanged.connect(self.batteryLevelChanged)
        self.__energy_monitor.pluggedChanged.connect(self.pluggedChanged)

        self.__translation_manager = TranslationManager(self)
        self.__translation_manager.languageChanged.connect(self.languageChanged)
        self.__translation_manager.translationInstalled.connect(
            self.translationInstalled
        )

        self.__api_lifecycle = ApiLifecycle(self)
        self.__api_lifecycle.set_all_ready_callback(self.__on_all_subscriptions_ready)
        self.__app_ready_done = False
        self.__ready_callback = None

        self.__workflow_controller = WorkflowController(self)
        self.__workflow_controller.systemStateChanged.connect(self.systemStateChanged)

        self.__file_queue = FileQueue()
        # Per-instance component list (see the class annotation above).
        self.__analysis_components = []
        # Instance state of the batch analysis (ADR-0020): pending disks and
        # the disk a held run waits for (D3).
        self.__batch_pending_disks = []
        self.__batch_held_disk = ""
        self.__file_browser = FileBrowser(self)
        self.__file_browser.currentFolderChanged.connect(self.currentFolderChanged)
        self.__storage_manager = StorageManager(self)
        self.__storage_manager.sourceNameChanged.connect(self.sourceNameChanged)
        self.__storage_manager.sourceReadyChanged.connect(self.sourceReadyChanged)
        self.__storage_manager.targetNameChanged.connect(self.targetNameChanged)
        self.__storage_manager.targetReadyChanged.connect(self.targetReadyChanged)
        self.__storage_manager.storagesChanged.connect(self.storagesChanged)
        self.__storage_manager.storagesCountChanged.connect(self.storagesCountChanged)

        self.__transfer_controller = TransferController(self.__file_queue, self)
        self.__transfer_controller.transferProgressChanged.connect(
            self.transferProgressChanged
        )
        self.__transfer_controller.copiedFilesCountChanged.connect(
            self.copiedFilesCountChanged
        )
        self.__transfer_controller.transferComplete.connect(self.__on_transfer_complete)
        self.__transfer_controller.transferError.connect(self.__on_transfer_error)
        self.__transfer_controller.copyPausedChanged.connect(
            self.__on_copy_paused_changed
        )
        self.__transfer_controller.coherenceCheckFailed.connect(
            self.__on_coherence_check_failed
        )

        self.__components_model = ComponentsModel(self.__components_helper, self)

        self.__input_files_listmodel = SafecorInputFilesListModel(
            self.__file_browser.input_files_list, self.__file_queue.files, self
        )
        self.__input_files_listmodel.updateFilesList.connect(
            self.update_source_files_list
        )
        self.fileUpdated.connect(self.__input_files_listmodel.on_file_updated)
        self.sourceNameChanged.connect(self.__input_files_listmodel.onSourceChanged)

        self.__input_files_listproxymodel = SafecorInputFilesListProxyModel(
            self.__input_files_listmodel, self
        )
        self.__queue_listmodel = QueueListModel(self.__file_queue.files, self)
        self.fileUpdated.connect(self.__queue_listmodel.on_file_updated)
        self.queueUpdated.connect(self.__queue_listmodel.reset)
        self.queueUpdated.connect(self.__input_files_listmodel.reset)
        self.allFilesUpdated.connect(self.__input_files_listmodel.reset)

        self.__log_listmodel = LogListModel(self)
        self.__thread_pool = ThreadPoolExecutor(max_workers=1)

        self.__report_controller = ReportController(self)
        self.__report_controller.reportGenerated.connect(self.__on_report_generated)
        self.__report_controller.reportFailed.connect(self.__on_report_failed)
        self.__system_information_model = SystemInformationModel(self.__handheld)

        self.__devmode_auto_start_timer = None

    def start(self, ready_callback):
        """Start the Safecor API connection with the platform or the debug broker."""
        self.__ready_callback = ready_callback

        if DEVMODE:
            self.__mqtt_client = DevModeHelper.create_mqtt_client("GUI")
        else:
            self.__mqtt_client = MqttFactory.create_mqtt_client_domu("GUI")

        self.__logfile = self.__api_lifecycle.get_logfile()
        # Reset the journal at application startup so it is not cumulative
        try:
            with open(self.__logfile, "w"):
                pass
        except OSError:
            pass
        Api().add_ready_callback(self.__on_api_ready)
        Api().start(
            mqtt_client=self.__mqtt_client,
            domain_identifier="GUI",
            recording=True,
            logfile=self.__logfile,
        )

    @Slot()
    def update_source_files_list(self):
        """Refresh the file list of the selected folder on the source disk."""
        # First we verify that there is a source
        if self.__storage_manager.source_name == "":
            return

        # Ask for the list of files
        if self.__analysis_mode == AnalysisMode.AnalyseSelection:
            self.__file_browser.folders_to_query = 1
            self.set_long_process_running(True)
            Api().get_files_list(self.__storage_manager.source_name, False)

    @Slot(str)
    def go_to_folder(self, folder: str):
        """Navigate the file browser to the given folder."""
        self.__file_browser.input_files_list.clear()
        self.__input_files_listmodel.reset()
        self.__input_files_listproxymodel.set_current_folder(folder)
        self.__file_browser.current_folder = folder
        self.currentFolderChanged.emit()
        self.idCurrentFolderChanged.emit()
        self.__file_browser.folders_to_query = 1
        self.set_long_process_running(True)
        Api().get_files_list(self.__storage_manager.source_name, False, folder)

    @Slot()
    def go_to_parent_folder(self):
        """Navigate the file browser to the parent of the current folder."""
        path = Path(self.__file_browser.current_folder)
        self.go_to_folder(path.parent.absolute().as_posix())

    @Slot()
    def start_full_analysis(self):
        """Start the analysis of every source disk, file list included."""
        source_disks = self.__storage_manager.get_source_disks()
        if not source_disks:
            Api().error("No source disk to analyze")
            return

        # The scan has started: no new source disk will be accepted
        self.__scan_started = True
        Api().info(f"Starting full analysis of {len(source_disks)} disk(s)")
        self.__analysis_mode = AnalysisMode.AnalyseWholeSource
        self.__analysis_start_time = datetime.now()
        self.__file_browser.folders_to_query = len(source_disks)

        # We must retrieve the file list iteratively across each source
        # disk. For this, we enqueue all files from the root directory of
        # each disk, then request the file list of the first subdirectory,
        # and on each response we proceed with the next directory.
        self.__file_browser.is_enqueuing = True
        self.__set_system_state(SystemState.SystemGettingFilesList)
        self.set_long_process_running(True)

        for disk in source_disks:
            Api().get_files_list(disk, False, "/")

    @Slot(str, str)
    def enqueue_file(self, filetype: str, filepath: str):
        """Add a file or a folder selected by the user to the analysis queue."""
        if filetype == "file":
            file = self.__file_browser.input_files_list[filepath]
            file["inqueue"] = True
            self.__file_queue.enqueue(filepath, file)
            self.fileUpdated.emit(filepath, ["inqueue"])
            self.queueSizeChanged.emit(self.__get_queue_size())
            self.set_long_process_running(False)
        else:
            self.__file_browser.is_enqueuing = True

            self.set_long_process_running(True)

            # Enqueue the folder at first to make it disappear
            self.__file_browser.folders_to_query = 1
            file = self.__file_browser.input_files_list[filepath]
            file["inqueue"] = True

            self.fileUpdated.emit(filepath, ["inqueue"])

            # Get the file tree from the disk and enqueue it
            self.__set_system_state(SystemState.SystemGettingFilesList)
            Api().get_files_list(self.__storage_manager.source_name, False, filepath)

    @Slot(str)
    def dequeue_file(self, filepath: str):
        """Remove a file or a folder selected by the user from the analysis queue."""
        # Most of the time the user will deselect a folder,
        # so we need to find all files in that folder
        file = self.__file_browser.input_files_list.get(filepath)
        if file is None:
            return

        if file["type"] == "file":
            # It is a single file, so we only remove it from the queue
            self.__file_queue.dequeue(filepath)

            file["inqueue"] = False
            self.fileUpdated.emit(filepath, ["inqueue"])

            self.queueSizeChanged.emit(len(self.__file_queue.files))
            self.queueUpdated.emit()
            self.set_long_process_running(False)
        else:
            self.set_long_process_running(True)

            # It's a folder
            # ... we need to walk through all list entries and remove each file
            threading.Thread(target=self.__dequeue_folder, args=(filepath,)).start()

    @Slot()
    def start_stop_analysis(self):
        """Toggle the analysis: start it if stopped, stop it if running."""
        if self.__batch_run_active():
            # A batch run is in progress: the per-file controller stays
            # AnalysisStopped during a batch run, so this check must come
            # first for the toggle to pause the analysis (F3).
            Api().debug("User asked to stop the batch analysis")
            self.__stop_batch_analysis()
        elif self.__batch_run_paused():
            # A batch run is paused (F3): resume it under the same run_id
            # (ADR-0020) instead of discarding it for a fresh one.
            Api().debug("User asked to resume the batch analysis")
            self.__resume_batch_analysis()
        elif self.__analysis_controller.state == AnalysisState.AnalysisStopped:
            Api().debug("User asked to start the analysis")
            self.__analysis_start_time = datetime.now()
            self.__eta_estimator.setup(self.__file_queue.size())
            if self.__use_batch_analysis():
                # Default route (ADR-0020): lot-based batch analysis.
                self.__start_batch_from_queue()
            else:
                # Defensive fallback: discard any abandoned batch run so the
                # per-file flow owns the analysis again (stale run_ids would
                # otherwise suppress the per-file completion check).
                if (
                    self.__batch_bridge is not None
                    and self.__batch_bridge.run_id is not None
                ):
                    self.__batch_bridge.reset()
                self.__analysis_controller.start_analysis()
        elif self.__analysis_controller.state == AnalysisState.AnalysisRunning:
            Api().debug("User asked to stop the analysis")
            self.__analysis_controller.stop_analysis()

    @Slot()
    def start_analysis(self):
        """Start the analysis if it is stopped and ready to run."""
        if (
            self.__analysis_controller.state == AnalysisState.AnalysisStopped
            and self.__analysis_ready
        ):
            Api().debug("User asked to start the analysis")
            if self.__batch_run_paused():
                # A batch run is paused (F3): resume it under the same
                # run_id (ADR-0020) instead of discarding it for a fresh
                # one — files with a terminal verdict keep it.
                self.__resume_batch_analysis()
                return
            # The scan has started: no new source disk will be accepted
            self.__scan_started = True
            self.__analysis_start_time = datetime.now()
            self.__eta_estimator.setup(self.__file_queue.size())
            if self.__use_batch_analysis():
                # Default route (ADR-0020): lot-based batch analysis.
                self.__start_batch_from_queue()
            else:
                # Defensive fallback: discard any abandoned batch run so the
                # per-file flow owns the analysis again (stale run_ids would
                # otherwise suppress the per-file completion check).
                if (
                    self.__batch_bridge is not None
                    and self.__batch_bridge.run_id is not None
                ):
                    self.__batch_bridge.reset()
                self.__analysis_controller.start_analysis()

    @Slot()
    def stop_analysis(self):
        """Stop the analysis if it is currently running."""
        if self.__analysis_controller.state == AnalysisState.AnalysisRunning:
            Api().debug("User asked to stop the analysis")
            self.__analysis_controller.stop_analysis()
        elif self.__batch_run_active():
            Api().debug("User asked to stop the batch analysis")
            self.__stop_batch_analysis()

    # ------------------------------------------------------------------
    # Batch analysis wiring (ADR-0020, B2b)
    # ------------------------------------------------------------------

    def __ensure_batch_bridge(self) -> None:
        """Create the batch analysis bridge once enough AV components exist.

        Built lazily and only once: the bridge registers an MQTT message
        callback and its subscriptions at construction, so recreating it on
        every discovery message would leak them.  The batch analysis is the
        default route (ADR-0020): ``__use_batch_analysis`` gates the start
        paths on the bridge availability.
        """
        if self.__batch_bridge is not None:
            return
        if len(self.__analysis_components) < ANTIVIRUS_NEEDED:
            return
        self.__batch_bridge = BatchAnalysisBridge(
            components=[component["id"] for component in self.__analysis_components],
            api=Api(),
            files=self.__file_queue.files,
            status_emitter=self.__batch_status_emitter,
            on_run_complete=self.__on_batch_run_complete,
            # D3 stale-failure guard: the predicate resolves the analysis
            # controller at call time (the bridge is created after it).
            # The per-file hold lives in the AnalysisController; the batch
            # hold is tracked by __source_disconnected/__batch_held_disk.
            source_held=lambda: (
                self.__analysis_controller.is_source_held()
                or self.__source_disconnected
            ),
        )

    def __batch_status_emitter(self, filepath: str, fields: list) -> None:
        """Announce batch per-file status changes through ``fileUpdated``.

        The bridge refreshes the shared files dict before calling this, so
        sinks reading the dict from the signal (the queue list model) observe
        the new status — the same convention as ``AnalysisController``.
        Terminal statuses also refresh the GUI result counters: the batch
        getters count the shared dict (the per-file AnalysisController
        counters stay unused), so each file is counted exactly once.
        """
        self.fileUpdated.emit(filepath, fields)
        if "status" in fields and self.__is_batch_terminal_status(filepath):
            self.cleanFilesCountChanged.emit(self.__get_clean_files_count())
            self.cleanFilesSizeChanged.emit()
            self.infectedFilesCountChanged.emit(self.__get_infected_files_count())
            self.globalProgressChanged.emit(self.__get_global_progress())

    def start_batch_analysis(
        self, disk: str, files: list[tuple[str, object]]
    ) -> str | None:
        """Start a batch analysis run over ``(path, size)`` pairs on ``disk``.

        Every file is registered in the shared queue dict first (the queue
        list model tracks the statuses through ``fileUpdated``), then the
        bridge run starts and its pump worker drives fingerprinting and
        dispatch.  Returns the ``run_id``, or None when no bridge is
        available (fewer than ``ANTIVIRUS_NEEDED`` ready components).  An
        already active run is stopped and discarded first.  A successful
        start drives the analysis state machine (ADR-0020, B2c): the system
        enters ``SystemAnalysisRunning`` and ``__on_batch_run_complete``
        completes the analysis when every file reached a terminal status.
        """
        self.__ensure_batch_bridge()
        if self.__batch_bridge is None:
            Api().error("Batch analysis requested but no batch bridge is available")
            return None
        if self.__batch_bridge.run_id is not None:
            # A previous run is still around: discard it before starting a
            # fresh one (the orchestrator refuses to start on an active run).
            self.__batch_bridge.stop()
            self.__batch_bridge.reset()
        for path, size in files:
            if self.__file_queue.contains(path):
                continue
            self.__file_queue.add_size(size)
            self.__file_queue.enqueue(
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
        # The pump worker must be running before start(): start() delegates
        # the first pump to it, so the caller never blocks on the first
        # (blocking) fingerprint round-trip.
        self.__batch_bridge.start_pump_loop()
        run_id = self.__batch_bridge.start(disk, files)
        self.queueSizeChanged.emit(self.__file_queue.count())
        if run_id is not None:
            # B2c: the batch run drives the same state machine as the
            # per-file analysis (SystemAnalysisRunning now; the run-complete
            # callback moves to AnalysisCompleted).
            self.__set_system_state(SystemState.SystemAnalysisRunning)
            self.set_long_process_running(True)
        return run_id

    # ------------------------------------------------------------------
    # Batch analysis default routing (ADR-0020, B2c)
    # ------------------------------------------------------------------

    def __use_batch_analysis(self) -> bool:
        """True when the batch path (ADR-0020) is the analysis default.

        Batch analysis is the default route for every engine once
        ``ANTIVIRUS_NEEDED`` components are ready (the bridge exists).  The
        per-file AnalysisController remains the defensive fallback when
        fewer engines are available (including engines lost mid-session:
        the component count is re-checked on every start).
        """
        self.__ensure_batch_bridge()
        return (
            self.__batch_bridge is not None
            and len(self.__analysis_components) >= ANTIVIRUS_NEEDED
        )

    def __batch_run_active(self) -> bool:
        """True while a batch run is in progress (not stopped, not done)."""
        return (
            self.__batch_bridge is not None
            and self.__batch_bridge.run_id is not None
            and not self.__batch_bridge.orchestrator.stopped
            and not self.__analysis_done
        )

    def __batch_run_paused(self) -> bool:
        """True while a batch run exists but is stopped (user pause, F3).

        The batch route is re-checked (NFR-3): a run paused after engines
        were lost is not resumable as a batch run — the start paths then
        fall back to the per-file controller instead.
        """
        return (
            self.__batch_bridge is not None
            and self.__batch_bridge.run_id is not None
            and self.__batch_bridge.orchestrator.stopped
            and not self.__analysis_done
            and self.__use_batch_analysis()
        )

    def __resume_batch_analysis(self) -> None:
        """Resume the paused batch run under the same ``run_id`` (F3).

        The resume re-dispatches only the files without a terminal verdict
        (ADR-0020): the verdicts recorded by the in-flight lots that
        resolved after the stop are kept, and the files still pending are
        re-lotified under new ``lot_id``s.

        ``SystemAnalysisRunning`` is set **before** ``bridge.resume()``:
        when every file already reached a terminal verdict during the pause,
        ``resume()`` completes the run synchronously and the run-complete
        callback emits ``AnalysisCompleted`` — the GUI observes both states
        in order either way.
        """
        self.__analysis_start_time = datetime.now()
        self.__eta_estimator.setup(self.__file_queue.size())
        self.__set_system_state(SystemState.SystemAnalysisRunning)
        self.set_long_process_running(True)
        if self.__batch_bridge is not None:
            self.__batch_bridge.resume()

    def __start_batch_from_queue(self) -> None:
        """Start the batch run(s) covering every enqueued file.

        Files are grouped per source disk: the batch payload carries one
        ``disk`` per lot, so the disks are analysed sequentially — the next
        run starts from the run-complete callback (``__start_next_batch_run``).

        F3 resume semantics (mirroring the per-file AnalysisController):
        files that already reached a terminal verdict are never re-analyzed,
        and files left in flight by a stopped run are reset to the undefined
        state so the new run picks them up again.
        """
        # The scan has started: no new source disk will be accepted
        self.__scan_started = True
        disks_order: list[str] = []
        files_by_disk: dict[str, list[tuple[str, object]]] = {}
        for info in self.__file_queue.files.values():
            if not info.get("inqueue"):
                continue
            status = info.get("status")
            if status in _BATCH_TERMINAL_STATUSES:
                # F3: completed files keep their verdict and are not
                # re-analyzed by a resumed run.
                continue
            if status not in (FileStatus.FileStatusUndefined,):
                # Interrupted file (in flight when the run was stopped):
                # reset it so the new run analyzes it from the beginning.
                info["status"] = FileStatus.FileStatusUndefined
                self.fileUpdated.emit(info["filepath"], ["status"])
            disk = info.get("disk", "")
            if disk not in files_by_disk:
                files_by_disk[disk] = []
                disks_order.append(disk)
            files_by_disk[disk].append((info["filepath"], info.get("size", 0)))
        self.__batch_pending_disks = [
            (disk, files_by_disk[disk]) for disk in disks_order
        ]
        self.__start_next_batch_run()

    def __start_next_batch_run(self) -> None:
        """Start the next pending disk run, or nothing when none is left."""
        if not self.__batch_pending_disks:
            return
        disk, files = self.__batch_pending_disks.pop(0)
        self.start_batch_analysis(disk, files)

    def __stop_batch_analysis(self) -> None:
        """Stop the running batch analysis on user request.

        In-flight lots may still resolve (the bridge semantics), but no new
        lot is dispatched and no pending disk starts: the system returns to
        the user-action state, like the per-file stop.  The pending disks
        are kept so the resume continues the multi-disk sequence.
        """
        if self.__analysis_done or self.__batch_bridge is None:
            return
        self.__batch_bridge.stop()
        self.__set_system_state(SystemState.SystemWaitingForUserAction)

    def __on_batch_run_complete(self, summary) -> None:
        """Every file of the batch run reached a terminal status.

        Mirrors the per-file results handler: when no pending disk remains,
        the analysis completes through the same state machine
        (SystemAnalysisRunning → AnalysisCompleted).  Pending disks (other
        source partitions) keep the analysis running.

        A completion is honoured only while it belongs to the run the bridge
        currently owns (N-6): a stale callback from a run already discarded
        by a restart must not complete the analysis nor start the next
        pending disk.
        """
        if self.__batch_bridge is None or summary.run_id != self.__batch_bridge.run_id:
            return
        Api().info(
            f"Batch run {summary.run_id} complete: {summary.clean} clean, "
            f"{summary.infected} infected"
        )
        if self.__batch_bridge is not None and self.__batch_bridge.orchestrator.stopped:
            # The user stopped the run: late completions do not complete the
            # analysis (the system stays in the user-action state).
            return
        if self.__batch_pending_disks:
            # Another source disk is pending: keep analysing.
            self.__start_next_batch_run()
            return
        self.cleanFilesCountChanged.emit(self.__get_clean_files_count())
        self.cleanFilesSizeChanged.emit()
        self.infectedFilesCountChanged.emit(self.__get_infected_files_count())
        self.globalProgressChanged.emit(self.__get_global_progress())
        self.__analysis_end_time = datetime.now()
        self.__analysis_done = True
        self.set_long_process_running(False)
        self.__set_system_state(SystemState.AnalysisCompleted)

    @Slot()
    def start_transfer(self):
        """Start copying the clean files to the target disk."""
        Api().info("Start transfer of clean files to target disk")

        self.__set_system_state(SystemState.CopyCleanFiles)
        self.__transfer_controller.start(
            self.__storage_manager.get_source_disks(),
            self.__storage_manager.target_name,
        )

    @Slot()
    def enter_copy_phase(self):
        """Enter the copy phase: show the FilesCopyPanel.

        If a target is already connected, start the transfer immediately.
        Otherwise the panel prompts the user to connect a target storage.
        """
        self.__set_system_state(SystemState.CopyCleanFiles)
        if self.__storage_manager.target_name != "":
            self.start_transfer()

    @Slot()
    def select_all_clean_files_for_copy(self):
        """Select every clean file for the copy to the target disk."""
        for filepath_, file_ in self.__file_queue.files.items():
            if file_["status"] == FileStatus.FileClean:
                file_["select_for_copy"] = True
                self.fileUpdated.emit(filepath_, ["select_for_copy"])

    @Slot()
    def deselect_all_clean_files_for_copy(self):
        """Deselect every clean file from the copy to the target disk."""
        for filepath_, file_ in self.__file_queue.files.items():
            if file_["status"] == FileStatus.FileClean:
                file_["select_for_copy"] = False
                self.fileUpdated.emit(filepath_, ["select_for_copy"])

    @Slot()
    def reset(self):
        """Reset the whole system: restart the dirty domains and clear the models."""
        self.stop_analysis()
        self.__set_system_state(SystemState.SystemResetting)

        # Reset the environment means destroying and re-creating dirty VMs:
        # - sys-usb
        # - all analysis VM
        Api().restart_domain("sys-usb")

        ids = self.__components_helper.get_ids_by_type("antivirus")
        for id in ids:
            component = self.__components_helper.get_by_id(id)
            domain_name = component.get("domain_name", "")
            if domain_name != "":
                Api().restart_domain(domain_name)

        self.__reset_states()
        self.__messages_model.addMessage(
            self.tr("The system is resetting, please wait...")
        )

        self.__analysis_ready = False
        self.analysisReadyChanged.emit(self.__analysis_ready)

        self.__system_loading_progress = 0.0
        self.systemLoadingProgressChanged.emit()

    def __reset_states(self):
        # Reset all models
        self.__system_used = False
        self.__analysis_done = False
        self.__scan_started = False
        self.__file_browser.current_folder = "/"
        self.__file_browser.input_files_list.clear()
        self.__input_files_listmodel.reset()
        self.__file_queue.clear()
        self.__queue_listmodel.reset()
        self.__file_browser.folders_to_query = 0
        self.currentFolderChanged.emit()
        self.__analysis_controller.reset()
        if self.__batch_bridge is not None:
            self.__batch_bridge.stop_pump_loop()
            self.__batch_bridge.reset()
        self.__batch_pending_disks = []
        self.__batch_held_disk = ""
        self.__storage_manager.clear_source()
        self.__analysis_controller.set_source_disks([])
        self.__storage_manager.clear_target()
        self.totalFilesCountChanged.emit(0)
        self.cleanFilesCountChanged.emit(0)
        self.infectedFilesCountChanged.emit(0)
        self.analysingCountChanged.emit(0)
        self.queueSizeChanged.emit(0)
        self.globalProgressChanged.emit(0)
        self.remainingTimeChanged.emit()
        self.__long_process_running = False
        self.longProcessRunningChanged.emit()
        self.__source_disconnected = False
        self.sourceDisconnectedChanged.emit()
        self.__copy_paused = False
        self.copyPausedChanged.emit()
        self.__transfer_controller.reset()
        self.copiedFilesCountChanged.emit()

        # The storages come from a single disk so we clean all of them
        self.__reset_storages()

    @Slot()
    def set_long_process_running(self, running: bool):
        """Set the long-process state shown by the GUI progress indicator."""
        self.__long_process_running = running
        self.longProcessRunningChanged.emit()

    @Slot(str)
    def debug(self, message: str):
        """Log a debug message from QML through the Safecor API."""
        Api().debug(message, "Saphir")

    @Slot(str)
    def info(self, message: str):
        """Log an info message from QML through the Safecor API."""
        Api().info(message, "Saphir")

    @Slot(str)
    def warn(self, message: str):
        """Log a warning message from QML through the Safecor API."""
        Api().warn(message, "Saphir")

    @Slot(str)
    def error(self, message: str):
        """Log an error message from QML through the Safecor API."""
        Api().error(message, "Saphir")

    def __on_api_ready(self):
        Api().add_message_callback(self.__on_message_received)
        Api().add_shutdown_callback(self.__on_shutdown)
        self.__api_lifecycle.setup_subscriptions()

        # The boot-time discover_components request is one-shot; on a
        # (re)connection that happens before the components are up it may
        # go unanswered. Ask again until the system has left the boot phase.
        if self.__workflow_controller.state in (
            SystemState.SystemStarting,
            SystemState.SafecorReady,
        ):
            Api().discover_components()

    def __on_all_subscriptions_ready(self):
        self.__app_ready()

    def __app_ready(self):
        if self.__app_ready_done:
            return
        self.__app_ready_done = True

        Api().info("Saphir is ready")

        Api().notify_gui_ready()
        self.__translation_manager.request_default_language()

        if self.__ready_callback is not None:
            self.__ready_callback()

        Api().discover_components()
        self.__set_system_loading_progress(0.15)
        Api().request_system_info()

        # Energy management
        self.__energy_monitor.start_polling()

        self.__analysis_controller = AnalysisController(
            files=self.__file_queue.files,
            analysis_components=self.__analysis_components,
            source_disks=self.__storage_manager.get_source_disks(),
            analysis_mode_=self.__analysis_mode,
            parent=self,
        )
        self.__analysis_controller.resultsChanged.connect(self.__on_results_changed)
        self.__analysis_controller.fileUpdated.connect(
            self.__queue_listmodel.on_file_updated
        )
        self.__analysis_controller.stateChanged.connect(
            self.__on_analysis_state_changed
        )
        self.__analysis_controller.systemUsed.connect(self.__on_system_used)
        self.__analysis_controller.iterationDone.connect(self.__on_iteration_done)
        self.__analysis_controller.sourceHoldChanged.connect(
            self.__on_source_hold_changed
        )
        self.__analysis_controller.resetRequired.connect(self.__on_reset_required)
        self.__transfer_controller.init()

        self.__log_listmodel.listen_to_logs()

        self.__ready = True
        self.readyChanged.emit(self.__ready)

        self.__messages_model.addMessage(
            self.tr("Saphir has started... Waiting for the components to be ready.")
        )

    def __on_message_received(self, topic: str, payload: dict):
        # WARNING: this function is called from another thread.
        # Use signals to communicate with other system objects.

        if topic == Topics.DISK_STATE:
            self.__handle_disk_state(payload)
        elif topic == f"{Topics.LIST_DISKS}/response":
            self.__handle_list_disks(payload)
        elif topic == f"{Topics.LIST_FILES}/response":
            self.__handle_list_files(payload)
        elif topic == f"{Topics.DISCOVER_COMPONENTS}/response":
            self.__handle_discover_components(payload)
        elif topic == f"{Topics.COPY_FILE}/response":
            self.__handle_copy_file(payload)
        elif topic == Topics.ERROR:
            self.__handle_copy_error(payload)
        elif topic == f"{Topics.ENERGY_STATE}/response":
            self.__handle_energy_state(payload)
        elif topic == f"{Topics.SYSTEM_INFO}/response":
            self.__handle_system_info(payload)
        elif topic == f"{Topics.CREATE_FILE}/response":
            self.__handle_create_file(payload)
        elif topic == f"{Topics.DEFAULT_LANGUAGE}/response":
            self.__translation_manager.on_default_language_response(payload)

    def __is_file_in_folder(self, filepath: str, folder: str) -> bool:
        return filepath.startswith(folder)  # type: ignore

    def __on_iteration_done(self, duration: float, filesize: int):
        """Called when a file has been treated

        @param duration The duration of the step in minutes

        During this step the ETA is updated.
        """
        self.__eta_estimator.update(duration, filesize)

        with open("/tmp/data.txt", "a") as f:
            f.write(
                f"{duration}, {filesize}, {self.__eta_estimator.remaining_time()}\n"
            )

        self.remainingTimeChanged.emit()

    @Slot(str)
    def __set_language(self, lang: str):
        self.__translation_manager.set_language(lang)

    @Slot()
    def shutdown(self):
        """Ask the Safecor platform to shut the system down."""
        if self.__batch_bridge is not None:
            self.__batch_bridge.stop_pump_loop()
        self.__set_system_state(SystemState.SystemShuttingDown)
        self.__messages_model.addMessage(self.tr("The system is shutting down..."))
        Api().shutdown()

    @Slot()
    def switch_to_viewer(self):
        """Switch the screen from the Saphir GUI to the read-only viewer."""
        Api().switch_gui("saphir-viewer")

    def __check_components_availability(self):
        states = self.__components_helper.get_states()

        ready = True

        # Verify Safecor availability
        if states.get(Constants.SAFECOR_DISK_CONTROLLER):
            ready &= (
                states.get(Constants.SAFECOR_DISK_CONTROLLER, ComponentState.UNKNOWN)
                == ComponentState.READY
            )
            if ready and not self.__disk_controller_ready:
                self.__disk_controller_ready = True
                self.__on_disk_controller_state_changed(ready)
                self.__set_system_state(SystemState.SafecorReady)

        # Verify antiviruses availability
        ids = self.__components_helper.get_ids_by_type("antivirus")
        for comp_id in ids:
            av = self.__components_helper.get_by_id(comp_id)
            av_state = av.get("state", ComponentState.UNKNOWN)
            ready &= av_state == ComponentState.READY
            if av_state == ComponentState.READY:
                if av not in self.__analysis_components:
                    self.__analysis_components.append(av)
            elif av in self.__analysis_components:
                # The engine was ready, it is not anymore (NFR-3). If the
                # analysis is running the AnalysisController declares the
                # incomplete files in error and aborts when the number of
                # available engines drops below ANTIVIRUS_NEEDED.
                self.__analysis_components.remove(av)
                if (
                    self.__workflow_controller.state
                    == SystemState.SystemAnalysisRunning
                ):
                    label = av.get("label", comp_id)
                    message = f"{label}: " + self.tr(
                        "The antivirus engine failed during the analysis: "
                        "the files that could not be analyzed by all the engines "
                        "are declared in error."
                    )
                    if self.__batch_run_active():
                        # NFR-3 batch counterpart (minimal): the lost engine
                        # can never report its lots, so the run can never
                        # complete.  Stop it; the non-terminal files stay in
                        # the queue and a new analysis re-scans them with the
                        # remaining engines.
                        self.__stop_batch_analysis()
                        if len(self.__analysis_components) < ANTIVIRUS_NEEDED:
                            message += " " + self.tr(
                                "The analysis was stopped: please reset the system."
                            )
                        self.__messages_model.addMessage(message)
                        continue
                    aborted = self.__analysis_controller.handle_av_failure(comp_id)
                    if aborted:
                        message += " " + self.tr(
                            "The analysis was stopped: please reset the system."
                        )
                    self.__messages_model.addMessage(message)

        # Now we check again the antiviruses
        ready &= len(self.__analysis_components) >= ANTIVIRUS_NEEDED

        # The system is ready when all necessary components are ready
        # and the number of antiviruses needed is reached
        self.__analysis_ready = ready
        self.analysisReadyChanged.emit(self.__analysis_ready)

        # Update the loading progress
        progress = 0.0

        if ready:
            # Never force the state backwards: a late component response
            # must not pull the workflow back to SystemReady once analysis
            # (or any later phase) has started.
            if self.__workflow_controller.state in (
                SystemState.SystemStarting,
                SystemState.SafecorReady,
                SystemState.SystemReady,
            ):
                self.__set_system_state(SystemState.SystemReady)
            progress = 1.0
        elif len(self.__analysis_components) == 2:
            progress = 0.66
        elif len(self.__analysis_components) == 1:
            progress = 0.5
        elif (
            self.__components_helper.is_ready(Constants.SAFECOR_DISK_CONTROLLER)
            and self.__components_helper.is_ready(Constants.SAFECOR_INPUT_CONTROLLER)
            and self.__components_helper.is_ready(Constants.SAFECOR_SYSTEM_CONTROLLER)
        ):
            progress = 0.33

        self.__set_system_loading_progress(progress)

        if ready:
            self.__messages_model.addMessage(self.tr("The antiviruses are ready"))

    def __handle_disk_state(self, payload: dict):
        # Ignore disk state changes when the system is locked (reset required or in progress)
        locked_states = {
            SystemState.SystemMustBeReset,
            SystemState.ReportFailed,
            SystemState.SystemResetting,
            SystemState.SystemShuttingDown,
        }
        if self.__workflow_controller.state in locked_states:
            return

        # A media is made of one or more partitions: Safecor emits one disk
        # entry per partition. Every disk connected before the analysis
        # completes is a source disk (a partition of the source media or an
        # additional media to scan at the same time). The first disk
        # connected after the analysis completes is the target.
        disk = payload.get("disk")
        if disk is None:
            Api().error("The disk value is missing")
            return

        state = payload.get("state")
        if state is None:
            Api().error("The state value is missing")
            return

        # We put all the storages in the list
        if state == DiskState.CONNECTED.value:
            self.__on_storage_added(disk)
        else:
            self.__on_storage_removed(disk)

        if state == DiskState.CONNECTED.value:
            self.__on_disk_connected(disk)
        else:
            self.__on_disk_disconnected(disk)

    def __on_disk_connected(self, disk: str) -> None:
        """Assign a newly connected disk to the sources or to the target.

        Before the analysis completes every connected disk is a source
        disk (a partition of the source media or an additional media).
        After the analysis completes, the first connected disk is the
        target.
        """
        if self.__storage_manager.target_name == "":
            if self.__analysis_done:
                # The analysis is over: this disk is the target
                if self.__transfer_controller.is_copy_paused:
                    # Scenario 8.6: a reconnection while the copy is paused
                    # is handled by the TransferController (coherence check,
                    # auto-resume or SystemMustBeReset).
                    return

                self.__storage_manager.set_target(disk)

                # TODO: Verify whether the disk has enough space
                self.start_transfer()
            elif self.__scan_started:
                if (
                    self.__source_disconnected
                    and disk == self.__batch_held_disk
                    and self.__batch_run_active()
                ):
                    # D3: the held source is back: resume the batch run
                    # (the per-file flow resumes through the
                    # AnalysisController's sourceHoldChanged handling).
                    self.__source_disconnected = False
                    self.__batch_held_disk = ""
                    self.sourceDisconnectedChanged.emit()
                    self.__messages_model.addMessage(
                        self.tr("The source storage is back: the analysis is resumed.")
                    )
                    self.__batch_bridge.resume()
                    return
                if (
                    self.__source_disconnected
                    and self.__batch_run_active()
                    and disk != self.__batch_held_disk
                ):
                    # NFR-4 / I6: a different disk re-inserted while the
                    # batch source is held fails the coherence check: the
                    # held run is stopped and the system requires a reset
                    # (mirrors the per-file resetRequired handling).
                    self.__batch_pending_disks.clear()
                    if self.__batch_bridge is not None:
                        self.__batch_bridge.stop()
                    self.__on_reset_required()
                    return
                # The scan of the sources has already started: no new
                # source disk is accepted
                Api().warn(
                    f"The disk {disk} was connected while the scan is in "
                    "progress: it is ignored (remove it and re-insert it "
                    "after the scan, or reset the system)"
                )
            else:
                # The analysis has not started yet: this disk is a source
                # (a partition of the source media or an additional media)
                self.__storage_manager.add_source(disk)
                self.__analysis_controller.set_source_disks(
                    self.__storage_manager.get_source_disks()
                )

                if DEVMODE and DEVMODE_AUTO_START:
                    if self.__devmode_auto_start_timer is not None:
                        self.__devmode_auto_start_timer.cancel()
                    self.__devmode_auto_start_timer = threading.Timer(
                        DEVMODE_SCAN_START_GRACE,
                        self.__on_devmode_auto_start_timeout,
                    )
                    self.__devmode_auto_start_timer.start()
        else:
            Api().warn(f"The disk {disk} was connected after the target: ignored")

    def __on_disk_disconnected(self, disk: str) -> None:
        """Handle the disconnection of a source or of the target disk."""
        if self.__storage_manager.target_name == disk:
            # The target has been disconnected
            if self.__transfer_controller.is_copying:
                # Scenario 8.6: the copy is held by the TransferController
                # (which monitors the disk states), do not reset. The target
                # name is kept for the coherence check on reconnection.
                return

            self.__storage_manager.clear_target()
            if self.__workflow_controller.state in (
                SystemState.CopyCleanFiles,
                SystemState.GeneratingReport,
            ):
                self.__set_system_state(SystemState.SystemMustBeReset)
                self.systemMustBeReset.emit()
            return

        if disk not in self.__storage_manager.get_source_disks():
            return

        # A source disk has been disconnected
        if self.__transfer_controller.is_copying:
            # Scenario 8.6: the copy is held by the TransferController
            # (which monitors the disk states), do not reset. The source
            # registration is kept for the coherence check on reconnection.
            return

        if self.__batch_run_active():
            # D3 (ADR-0020): a source disk was removed while the batch
            # analysis is in progress: the run is held until the same disk
            # is re-inserted (the bridge's source_held guard drops the
            # verdicts caused by the disconnection).  Do not reset, keep
            # the registration.
            self.__source_disconnected = True
            self.__batch_held_disk = disk
            self.sourceDisconnectedChanged.emit()
            self.__messages_model.addMessage(
                self.tr(
                    "The source storage was disconnected. The batch analysis "
                    "is paused: please reconnect the same source storage to "
                    "resume it."
                )
            )
            return

        if (
            self.__analysis_controller.get_analysis_state()
            == AnalysisState.AnalysisRunning
        ):
            # Scenario 8.8: the analysis continues on the repository
            # files, the copy loop is held (AnalysisController) until
            # the source is re-inserted. Do not reset, keep the
            # registration.
            return

        self.__storage_manager.remove_source(disk)
        self.__analysis_controller.set_source_disks(
            self.__storage_manager.get_source_disks()
        )

        if self.__storage_manager.source_ready and not self.__scan_started:
            self.sourceReadyChanged.emit(True)
            return

        if (
            self.__storage_manager.target_ready
            and not self.__storage_manager.source_ready
        ):
            # If there is only one disk connected it becomes the source
            self.__storage_manager.set_sources([self.__storage_manager.target_name])
            self.__analysis_controller.set_source_disks(
                self.__storage_manager.get_source_disks()
            )
            self.__storage_manager.clear_target()
            self.__file_browser.input_files_list.clear()
            self.__input_files_listmodel.reset()
            return

        # If the system has been used the user must reset it
        # Otherwise we let go
        if self.__system_used:
            self.__set_system_state(SystemState.SystemMustBeReset)
            self.systemMustBeReset.emit()
            return

        self.__reset_states()

    def __on_devmode_auto_start_timeout(self):
        """DEVMODE: start the full analysis automatically after the grace period."""
        if (
            self.__storage_manager.source_name == ""
            or self.__storage_manager.target_name != ""
            or self.__analysis_controller.get_analysis_state()
            != AnalysisState.AnalysisStopped
        ):
            return

        self.start_full_analysis()

    def __handle_list_disks(self, payload: dict):
        # If an analysis is running, we let the AnalysisController handle this message
        if (
            self.__analysis_controller.get_analysis_state()
            == AnalysisState.AnalysisRunning
        ):
            return

        if not MqttHelper.check_payload(payload, ["disks"]):
            Api().error("Message is malformed")
            return

        disks = payload.get("disks", [])

        if len(disks) == 0:
            Api().info("The list of disks is empty.")
            return

        for disk in disks:
            self.__on_storage_added(disk)

        Api().debug(f"Disks list received : {disks}")
        if len(disks) > 0:
            # Every disk listed before the scan starts is a source disk
            # (a partition of a media or an additional media)
            if self.__storage_manager.target_name == "" and not self.__scan_started:
                sources = self.__storage_manager.get_source_disks()
                for disk in disks:
                    if disk not in sources:
                        sources.append(disk)
                self.__storage_manager.set_sources(sources)
                self.__analysis_controller.set_source_disks(
                    self.__storage_manager.get_source_disks()
                )
            Api().info(
                f"The source disks are {self.__storage_manager.get_source_disks()}"
            )

    def __handle_list_files(self, payload: dict) -> None:
        # If the analysis is running we don't care about this message
        # because the AnalysisController will do. If the copy is in
        # progress the only file listings are the TransferController
        # coherence checks (8.6).
        if self.__workflow_controller.state in (
            SystemState.SystemAnalysisRunning,
            SystemState.CopyCleanFiles,
        ):
            return

        disk = payload.get("disk")
        files = payload.get("files", [])

        if disk is None:
            Api().error("The disk argument is missing")
            return

        if files is None:
            Api().error("The files argument is missing")
            return

        self.__file_browser.folders_to_query -= 1

        for file in files:
            file["disk"] = disk
            filepath = f"{file.get('path')}{'/' if file.get('path') != '/' else ''}{file.get('name')}"
            file["filepath"] = filepath
            file["status"] = FileStatus.FileStatusUndefined
            file["selected"] = False

            if self.__file_browser.is_enqueuing:
                # We are in the process of selecting files
                # We are in single-selection mode
                if file["type"] == "file":
                    file["inqueue"] = True
                    self.__file_queue.add_size(file["size"])
                    self.__file_queue.enqueue(filepath, file)
                elif file["type"] == "folder":
                    # It is a folder, so we fetch the files it contains
                    # on the disk that provided the listing
                    self.__file_browser.folders_to_query += 1
                    self.__thread_pool.submit(
                        Api().get_files_list,
                        disk,
                        False,
                        filepath,
                    )
            else:
                # Otherwise we are populating the browser
                if self.__analysis_mode == AnalysisMode.AnalyseSelection:
                    # If we are in file selection mode
                    file["inqueue"] = False
                    if not self.__file_browser.is_enqueuing:
                        self.__file_browser.add_file(filepath, file)

        # Update the counter since this operation is lightweight
        # and lets the user see that something is happening
        if self.__file_browser.is_enqueuing:
            self.queueSizeChanged.emit(self.__file_queue.count())

        if self.__file_browser.folders_to_query == 0:
            self.set_long_process_running(False)

            # After retrieving the full file list, update the models
            if (
                self.__analysis_mode == AnalysisMode.AnalyseSelection
                and not self.__file_browser.is_enqueuing
            ):
                self.__input_files_listmodel.reset()

            # If we were enqueing (one or more folders)
            if self.__file_browser.is_enqueuing:
                self.queueSizeChanged.emit(self.__file_queue.count())
                self.queueUpdated.emit()

                if self.__analysis_mode == AnalysisMode.AnalyseWholeSource:
                    # If we are analyzing the whole storage and we have no
                    # more folder to query we start the analysis
                    self.start_analysis()

            if self.__analysis_mode == AnalysisMode.AnalyseSelection:
                self.__set_system_state(SystemState.SystemWaitingForUserAction)

            # Finally we leave the enqueuing mode
            self.__file_browser.is_enqueuing = False

    def __handle_discover_components(self, payload: dict):
        if not MqttHelper.check_payload(payload, ["components"]):
            Api().error("The response is malformed")
            return

        components = payload.get("components", [])

        if len(components) > 0:
            self.__components_helper.update(components)
            self.__check_components_availability()
            self.__ensure_batch_bridge()
            self.__components_model.components_updated()

    def __handle_copy_file(self, payload: dict):
        self.__transfer_controller.on_copy_file(payload)
        filepath = payload.get("filepath")
        if filepath:
            self.fileUpdated.emit(filepath, ["status"])

    def __handle_copy_error(self, payload: dict):
        # The events/error topic also carries the Safecor log broadcast
        # (component/module/datetime/description payloads): ignore them,
        # logging here would be re-published on the same topic and loop.
        if not MqttHelper.check_payload(payload, ["disk", "filepath", "error"]):
            return

        # Platform error notification (F4): a copy (or a read) failed with
        # an I/O error. The TransferController only acts during the copy
        # phase; an error outside of it (e.g. a read failure during the
        # analysis) is only logged.
        during_copy = self.__transfer_controller.is_copying
        self.__transfer_controller.on_copy_error(payload)
        if not during_copy:
            Api().error(
                f"Copy error notification: {payload.get('error', 'unknown')} "
                f"for {payload.get('filepath', 'unknown file')}"
            )
        filepath = payload.get("filepath")
        if filepath:
            self.fileUpdated.emit(filepath, ["status"])

    def __on_transfer_error(self, failures: int):
        # F4 final check: the copy finished but some clean files could not
        # be copied. The discrepancy is reported to the user and in the
        # scan report; the cycle continues (the report lists the failures).
        Api().error(
            f"Copy final check failed: {failures} clean file(s) could not be copied"
        )
        self.__messages_model.addMessage(
            self.tr(
                "The copy finished with failures: the files that could not "
                "be copied are listed in the scan report."
            )
        )

    def __on_transfer_complete(self):
        self.__set_system_state(SystemState.GeneratingReport)

        # Generate the report
        self.__make_analysis_report()

        # If the report generation failed, __on_report_failed has moved the
        # system to ReportFailed (permanent error state, reset required):
        # there is no report nor journal to copy.
        if self.__workflow_controller.state != SystemState.GeneratingReport:
            return

        # Then copy it on the disk
        report_filepath = self.__report_controller.get_report_filepath()
        with open(report_filepath, "rb") as f:
            report_data = f.read()
            Api().create_file(
                self.__report_controller.get_report_filename(),
                self.__storage_manager.target_name,
                report_data,
                True,
            )

        # So the log file
        with open(self.__api_lifecycle.get_logfile(), "rb") as f:
            log_data = f.read()
            Api().create_file(
                "journal.log", self.__storage_manager.target_name, log_data, True
            )

    def __handle_energy_state(self, payload: dict):
        self.__energy_monitor.on_energy_state_response(payload)
        self.__system_information_model.set_battery_level(
            self.__energy_monitor.get_battery_level()
        )
        self.__system_information_model.set_power_plugged(
            self.__energy_monitor.is_plugged()
        )

    def __handle_system_info(self, payload: dict):
        if not MqttHelper.check_payload(payload, ["core", "system"]):
            return

        self.__system_information_model.information_updated(payload)

    def __handle_create_file(self, payload: dict):
        disk = payload.get("disk", "")
        filepath = str(payload.get("filepath", ""))
        success = payload.get("success", False)

        if disk != self.__storage_manager.target_name:
            return

        if not success:
            self.__set_system_state(SystemState.SystemMustBeReset)
            self.systemMustBeReset.emit()
            self.__messages_model.clear()
            self.__messages_model.addMessage(
                self.tr(
                    "The report and log could not be copied to the destination storage."
                )
            )
            self.__messages_model.addMessage(self.tr("Please reset the system."))
            return

        if filepath.endswith("journal.log"):
            self.__set_system_state(SystemState.SystemMustBeReset)
            self.__messages_model.clear()
            self.__messages_model.addMessage(
                self.tr(
                    "The report and log have been copied to the destination storage."
                )
            )
            self.__messages_model.addMessage(self.tr("You can now remove it."))
            self.__messages_model.addMessage(
                self.tr(
                    "If you want to analyze another storage you will have to reset the system from the menu."
                )
            )

    def __on_results_changed(self):
        self.cleanFilesCountChanged.emit(self.__get_clean_files_count())
        self.cleanFilesSizeChanged.emit()
        self.infectedFilesCountChanged.emit(self.__get_infected_files_count())
        self.globalProgressChanged.emit(self.__get_global_progress())

        if self.__batch_bridge is not None and self.__batch_bridge.run_id is not None:
            # The batch bridge owns the analysis lifecycle (ADR-0020):
            # completion is driven by __on_batch_run_complete, never by the
            # per-file counter check (which would fire on stale per-file
            # processing of late batch responses).
            return

        if (
            self.__get_infected_files_count() + self.__get_clean_files_count()
            == self.__get_queue_size()
        ):
            print(
                "results changed. queue_size=",
                self.__get_queue_size(),
                ", infected=",
                self.__get_infected_files_count(),
                ", clean=",
                self.__get_clean_files_count(),
            )
            self.__analysis_controller.stop_analysis()
            self.__analysis_end_time = datetime.now()
            self.__analysis_done = True
            self.__set_system_state(SystemState.AnalysisCompleted)

    def __on_disk_controller_state_changed(self, ready: bool):
        Api().debug(f"Safecor disk controller is {'ready' if ready else 'not ready'}")
        if ready:
            Api().get_disks_list()

    def __dequeue_folder(self, filepath: str):
        self.__file_queue.dequeue_folder(filepath)
        self.queueSizeChanged.emit(self.__file_queue.count())
        self.queueUpdated.emit()
        self.set_long_process_running(False)

    @Slot(AnalysisState)
    def __on_analysis_state_changed(self, state: AnalysisState):
        if state == AnalysisState.AnalysisRunning:
            Api().info("Analysis is running")
            self.__set_system_state(SystemState.SystemAnalysisRunning)
        elif state == AnalysisState.AnalysisStopped:
            Api().info("Analysis is stopped")
            # The stop at the end of the analysis is handled by the
            # results handler (AnalysisCompleted): the state change
            # signal is processed on the main thread after the results
            # handler ran, do not overwrite the AnalysisCompleted state.
            if self.__workflow_controller.state == SystemState.AnalysisCompleted:
                return
            self.__set_system_state(SystemState.SystemWaitingForUserAction)
        else:
            Api().info("Analysis state is unknown")
            # TODO

    def __on_storage_added(self, disk):
        self.__storage_manager.on_storage_added(disk)

    def __on_storage_removed(self, disk):
        self.__storage_manager.on_storage_removed(disk)

    def __reset_storages(self):
        self.__storage_manager.reset()

    def __get_storages(self):
        return self.__storage_manager.get_storages()

    def __get_storages_count(self):
        return self.__storage_manager.get_storages_count()

    def __get_remaining_time(self):
        """Returns the time remaining for the complete scan, in minutes"""

        if self.__eta_estimator is not None:
            return self.__eta_estimator.remaining_time()

        return 0

    def __on_shutdown(self, accepted: bool, reason: str = ""):
        if accepted:
            self.showMessage.emit("Shutdown", "The system is shutting down", True, True)
        else:
            self.showMessage.emit(
                "Shutdown", "The system refuses to shut down", True, False
            )

    def __on_system_used(self):
        self.__system_used = True
        self.__file_browser.input_files_list.clear()
        self.__input_files_listmodel.reset()
        self.systemUsedChanged.emit()

    @Slot(bool)
    def __on_source_hold_changed(self, held: bool):
        # The source was disconnected (or re-inserted) during the analysis:
        # the AVs keep scanning the repository, the copy loop is held.
        self.__source_disconnected = held
        self.sourceDisconnectedChanged.emit()
        if held:
            self.__messages_model.addMessage(
                self.tr(
                    "The source storage was disconnected. The analysis of the "
                    "copied files continues: please reconnect the source "
                    "storage to analyze the remaining files."
                )
            )
        else:
            self.__messages_model.addMessage(
                self.tr("The source storage is back: the analysis is resumed.")
            )

    def __on_reset_required(self):
        """A different disk was re-inserted while the source was held:
        the coherence check fails → SystemMustBeReset (NFR-4 / I6)."""
        self.__set_system_state(SystemState.SystemMustBeReset)
        self.systemMustBeReset.emit()

    def __is_source_disconnected(self) -> bool:
        return self.__source_disconnected

    @Slot(bool)
    def __on_copy_paused_changed(self, paused: bool):
        # The source or the target was disconnected (or re-inserted)
        # during the copy: the copy is held, the already-copied files
        # are kept (scenario 8.6).
        self.__copy_paused = paused
        self.copyPausedChanged.emit()
        if paused:
            self.__messages_model.addMessage(
                self.tr(
                    "A storage was disconnected: the copy is paused. "
                    "Please reconnect the storage to continue."
                )
            )
        else:
            self.__messages_model.addMessage(
                self.tr("The storage is back: the copy is resumed.")
            )

    @Slot(str)
    def __on_coherence_check_failed(self, reason: str):
        # A different disk was re-inserted or the coherence check failed
        # after a disconnection: reset required (NFR-4, I6).
        Api().error(f"Copy coherence check failed: {reason}")
        self.__set_system_state(SystemState.SystemMustBeReset)
        self.systemMustBeReset.emit()
        self.__messages_model.addMessage(
            self.tr(
                "The copy could not be resumed: the reconnected storage does not "
                "match. Please reset the system."
            )
        )

    def __is_copy_paused(self) -> bool:
        return self.__copy_paused

    def __make_analysis_report(self):
        Api().info("Generate the analysis report")

        # Prepare the structure for antivirus details
        antiviruses = {}

        for component in self.__components_helper.get_components():
            if component.get("type") == "antivirus":
                av_id = component.get("id", "unknown")
                av = antiviruses.get(av_id, {})
                av["version"] = component.get("version")
                description = component.get("description", "")
                av["description"] = description.replace("\n", "<br/>")
                antiviruses[av_id] = av

        # Execute report generation in a separate thread
        self.__report_controller.make_report(
            files=self.__file_queue.files,
            clean_files_count=self.__get_clean_files_count(),
            infected_files_count=self.__get_infected_files_count(),
            analyzed_files_count=len(self.__file_queue.files),
            copied_files_count=self.__transfer_controller.copied_files_count,
            copy_failures_count=self.__transfer_controller.failed_files_count,
            start_datetime=self.__analysis_start_time,
            end_datetime=self.__analysis_end_time,
            equipement_id=self.__system_information_model.get_uuid(),
            storage_name=self.__storage_manager.source_name,
            safecor_version=self.__system_information_model.get_safecor_version(),
            saphir_version=QCoreApplication.applicationVersion(),
            antiviruses=antiviruses,
        )

    def __on_report_generated(self):
        # Placeholder: the report file copy is done in __on_transfer_complete.
        pass

    @Slot(str)
    def __on_report_failed(self, reason: str):
        # Permanent error state: a reset is required, no automatic retry.
        Api().error(f"Report generation failed: {reason}")
        self.__set_system_state(SystemState.ReportFailed)
        self.__messages_model.addMessage(
            self.tr("The report generation failed. Please reset the system.")
        )

    @Slot(str)
    def on_storage_selected(self, disk: str):
        """Set the selected disk as the analysis source and reset the file browser."""
        Api().info(f"Storage changed to: {disk}")

        self.__storage_manager.set_sources([disk])
        self.__analysis_controller.set_source_disks([disk])
        self.__file_browser.input_files_list.clear()
        self.__input_files_listmodel.reset()

    ###
    # Getters and setters
    #
    def __is_ready(self):
        """
        @brief Indicates whether the app is ready

        The app is ready when the messaging connection is opened and its internal
        modules are started, and the antiviruses are started
        """
        return self.__ready

    def __get_current_folder(self):
        return self.__file_browser.current_folder

    def __set_ready(self, pret: bool):
        if self.__ready == pret:
            return

        self.__ready = pret
        self.readyChanged.emit(self.__ready)

    def __get_source_name(self):
        return self.__storage_manager.source_name

    def __is_source_ready(self):
        return self.__storage_manager.source_ready

    def __get_target_name(self):
        return self.__storage_manager.target_name

    def __id_target_ready(self):
        return self.__storage_manager.target_ready

    def __get_input_files_listmodel(self):
        return self.__input_files_listmodel

    def __get_input_files_listproxymodel(self):
        return self.__input_files_listproxymodel

    def __get_queue_listmodel(self):
        return self.__queue_listmodel

    def __get_log_listmodel(self):
        return self.__log_listmodel

    def __get_system_state(self):
        return self.__workflow_controller.state.value

    def __set_system_state(self, state: SystemState):
        # A single write (line + newline) so the state line cannot be
        # interleaved with prints from other threads (e.g. the test harness
        # reads these lines from stdout).
        sys.stdout.write(f"System state: {SystemState(state)}\n")
        sys.stdout.flush()
        self.__workflow_controller.force_state(state)

    def __get_queue_size(self):
        return self.__file_queue.count()

    def __is_analysis_ready(self):
        return self.__analysis_ready

    def __get_analysis_controller(self):
        return self.__analysis_controller

    def __get_clean_files_count(self):
        if self.__batch_bridge is not None:
            return self.__count_batch_files(_BATCH_CLEAN_STATUSES)
        return (
            self.__analysis_controller.get_clean_files_count()
            if self.__analysis_controller is not None
            else 0
        )

    def __get_clean_files_size(self):
        if self.__batch_bridge is not None:
            return self.__sum_batch_files(_BATCH_CLEAN_STATUSES)
        return (
            self.__analysis_controller.get_clean_files_size()
            if self.__analysis_controller is not None
            else 0
        )

    def __get_infected_files_count(self):
        if self.__batch_bridge is not None:
            return self.__count_batch_files(_BATCH_INFECTED_STATUSES)
        return (
            self.__analysis_controller.get_infected_files_count()
            if self.__analysis_controller is not None
            else 0
        )

    def __get_infected_files_size(self):
        if self.__batch_bridge is not None:
            return self.__sum_batch_files(_BATCH_INFECTED_STATUSES)
        return (
            self.__analysis_controller.get_infected_files_size()
            if self.__analysis_controller is not None
            else 0
        )

    def __count_batch_files(self, statuses) -> int:
        """Count the shared-dict entries whose status is in ``statuses``."""
        return sum(
            1
            for file in self.__file_queue.files.values()
            if file.get("status", FileStatus.FileStatusUndefined) in statuses
        )

    def __sum_batch_files(self, statuses) -> int:
        """Sum the ``size`` field of the shared-dict entries in ``statuses``."""
        return sum(
            file.get("size", 0)
            for file in self.__file_queue.files.values()
            if file.get("status", FileStatus.FileStatusUndefined) in statuses
        )

    def __is_batch_terminal_status(self, filepath: str) -> bool:
        """True when the file reached a terminal batch verdict.

        Terminal statuses are the ones the counters account for: a clean
        verdict, an infected verdict or a scan/fingerprint error.  Copy
        statuses are not terminal here (the file was already counted clean
        before being copied).
        """
        file = self.__file_queue.files.get(filepath)
        if file is None:
            return False
        return file.get("status") in _BATCH_TERMINAL_STATUSES

    def __get_global_progress(self):
        if self.__get_queue_size() == 0:
            return 0

        return (
            (self.__get_clean_files_count() + self.__get_infected_files_count())
            * 100
            / self.__get_queue_size()
        )

    def __get_total_files_size(self):
        return self.__file_queue.size()

    def __get_transferred_ratio(self):
        return self.__transfer_controller.progress

    def __is_task_running(self):
        return True

    def __get_battery_level(self):
        return self.__energy_monitor.get_battery_level()

    def __is_plugged(self):
        return self.__energy_monitor.is_plugged()

    def __get_analysis_mode(self):
        return self.__analysis_mode.value

    def __set_analysis_mode(self, analysis_mode: int):
        try:
            self.__analysis_mode = AnalysisMode(analysis_mode)
            self.analysisModeChanged.emit()
        except ValueError:
            print(f"Valeur invalide pour AnalysisMode: {analysis_mode}")

    def __is_long_process_running(self):
        return self.__long_process_running

    def __is_system_used(self):
        return self.__system_used

    def __get_components_model(self):
        return self.__components_model

    def __get_handheld(self):
        return self.__handheld

    def __is_transfer_started(self):
        return self.__workflow_controller.state == SystemState.CopyCleanFiles

    def __get_messages_model(self):
        return self.__messages_model

    def __get_system_information_model(self):
        return self.__system_information_model

    def __get_target_available_size(self):
        return 0

    def __get_copied_files_count(self):
        return self.__transfer_controller.copied_files_count

    @Slot(str)
    def is_file_in_queue(self, filepath: str) -> bool:
        """Return whether the file is in the analysis queue (QML query)."""
        return filepath in self.__file_queue.files

    @Slot(str, result=bool)
    def is_folder_in_queue(self, filepath: str) -> bool:
        """Return whether any file of the folder is in the analysis queue (QML query)."""
        return any(filepath in key for key in self.__file_queue.files)

    def __get_language(self):
        return self.__translation_manager.get_language()

    def __set_system_loading_progress(self, val: float):
        if self.__system_loading_progress == val:
            return

        self.__system_loading_progress = val
        self.systemLoadingProgressChanged.emit()

    def __get_system_loading_progress(self):
        return self.__system_loading_progress

    ready = Property(bool, __is_ready, __set_ready, notify=readyChanged)
    currentFolder = Property(str, __get_current_folder, notify=currentFolderChanged)
    idCurrentFolder = Property(str, __get_current_folder, notify=idCurrentFolderChanged)
    sourceName = Property(str, __get_source_name, notify=sourceNameChanged)
    sourceReady = Property(bool, __is_source_ready, notify=sourceReadyChanged)
    targetName = Property(str, __get_target_name, notify=targetNameChanged)
    targetReady = Property(bool, __id_target_ready, notify=targetReadyChanged)
    # status = Property(int, __status, notify= statusChanged)
    inputFilesListModel = Property(QObject, __get_input_files_listmodel, constant=True)
    inputFilesListProxyModel = Property(
        QObject, __get_input_files_listproxymodel, constant=True
    )
    # outputFilesListProxyModel = Property(QObject, __outputFilesListProxyModel, constant= True)
    queueListModel = Property(QObject, __get_queue_listmodel, constant=True)

    logListModel = Property(QObject, __get_log_listmodel, constant=True)
    systemState = Property(int, __get_system_state, notify=systemStateChanged)
    queueSize = Property(int, __get_queue_size, notify=queueSizeChanged)
    analysisReady = Property(bool, __is_analysis_ready, notify=analysisReadyChanged)
    analysisController = Property(
        AnalysisController, __get_analysis_controller, constant=True
    )
    taskRunning = Property(bool, __is_task_running, notify=taskRunningChanged)
    targetAvailableSize = Property(
        bool, __get_target_available_size, notify=targetAvailableSizeChanged
    )

    # totalFilesCount = Property(int, __total_files_count, notify= totalFilesCountChanged)
    infectedFilesCount = Property(
        int, __get_infected_files_count, notify=infectedFilesCountChanged
    )
    cleanFilesCount = Property(
        int, __get_clean_files_count, notify=cleanFilesCountChanged
    )
    cleanFilesSize = Property(int, __get_clean_files_size, notify=cleanFilesSizeChanged)
    globalProgress = Property(int, __get_global_progress, notify=globalProgressChanged)
    remainingTime = Property(int, __get_remaining_time, notify=remainingTimeChanged)
    transferProgress = Property(
        int, __get_transferred_ratio, notify=transferProgressChanged
    )
    transferStarted = Property(
        bool, __is_transfer_started, notify=transferStartedChanged
    )
    copiedFilesCount = Property(
        int, __get_copied_files_count, notify=copiedFilesCountChanged
    )

    batteryLevel = Property(int, __get_battery_level, notify=batteryLevelChanged)
    plugged = Property(bool, __is_plugged, notify=pluggedChanged)
    analysisMode = Property(
        int,
        fget=__get_analysis_mode,
        fset=__set_analysis_mode,
        notify=analysisModeChanged,
    )
    longProcessRunning = Property(
        bool, __is_long_process_running, notify=longProcessRunningChanged
    )
    systemUsed = Property(bool, __is_system_used, notify=systemUsedChanged)
    sourceDisconnected = Property(
        bool, __is_source_disconnected, notify=sourceDisconnectedChanged
    )
    copyPaused = Property(bool, __is_copy_paused, notify=copyPausedChanged)
    componentsModel = Property(QObject, __get_components_model, constant=True)
    # systemInformation = Property(dict, __get_system_information, notify=systemInformationChanged)
    messagesListModel = Property(QObject, __get_messages_model, constant=True)
    systemInformationModel = Property(
        QObject, __get_system_information_model, constant=True
    )
    handheld = Property(bool, __get_handheld, constant=True)
    storages = Property(list, __get_storages, notify=storagesChanged)
    storagesCount = Property(int, __get_storages_count, notify=storagesCountChanged)
    systemLoadingProgress = Property(
        float, __get_system_loading_progress, notify=systemLoadingProgressChanged
    )

    language = Property(str, __get_language, __set_language, notify=languageChanged)
