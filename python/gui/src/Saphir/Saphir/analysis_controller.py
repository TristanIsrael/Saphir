"""Orchestrates multi-AV file analysis on the Safecor v2 data path.

Saphir 4.0 no longer stages files in the shared repository. For each selected
file the controller asks ``sys-usb`` for the file's fingerprint
(``Api().get_file_fingerprint``) and, once the fingerprint is returned,
publishes ``saphir/analysis/request {disk, filepath, fingerprint}`` to the AV
domains, which scan the file in place on the direct USB mount
(``/media/usb/<disk><filepath>``).

The system is marked as used (dirty) as soon as a file's fingerprint is
returned successfully by ``sys-usb`` (decision D4): the file has been read,
so the system has been in contact with untrusted media. A fingerprint-read
failure keeps the system clean and the file is declared in error.

The number of files in flight (fingerprint requested but analysis not yet
finalized) is bounded by ``SIZE_LIMIT``: the controller keeps a sliding
analysis window over the pending files, refilled event-driven each time a
file reaches a terminal state.  Single files are selected alphabetically by
path before archives, and a single archive is only admitted when the window
is otherwise empty.
"""

from __future__ import annotations

import time
from threading import RLock

from libsaphir import ANTIVIRUS_NEEDED, TOPIC_ANALYSIS, FileStatus
from PySide6.QtCore import Property, QObject, Signal
from safecor import Api, DiskState, FileHelper, MqttHelper, Topics

from . import AnalysisHelper, AnalysisMode, AnalysisState

# Maximum number of files in flight in the analysis window (fingerprint
# requested but analysis not yet finalized).  Restored from the v1
# implementation where the repository capacity was fixed to ``cpu_count = 8``
# (workaround for bug #54, deliberately kept as a constant).  Sizing the
# window from the machine's sysinfo is deferred to backlog issue #16.
SIZE_LIMIT = 8


class AnalysisController(QObject):
    """Cette classe contrôle la façon dont se déroule l'analyse des fichiers
    sélectionnés par l'utilisateur.

    En fonction des capacité de la machine, l'analyse peut être parallélisée ou
    séquentielle et utiliser plus ou moins en ressources.

    En Safecor v2 il n'y a plus de staging dans le repository partagé : les
    domaines antivirus analysent les fichiers en place sur le montage USB
    direct. Les entrées du dictionnaire partagé (``FileQueue.files``) sont
    indexées par le ``filepath`` brut et portent un champ ``"disk"`` ; tous
    les appariements sont faits sur la paire ``(disk, filepath)`` afin que
    deux disques sources exposant le même chemin relatif ne entrent pas en
    collision.
    """

    __analysis_state = AnalysisState.AnalysisStopped
    __files: dict
    __analysis_components = []
    __source_disks = []
    __start_times = {}
    __clean_files_count = 0
    __clean_files_size = 0
    __infected_files_count = 0
    __infected_files_size = 0
    # Reentrant: terminal handlers release the analysis-window slot and
    # refill it (``__release_slot`` -> ``__process_next_file``) while still
    # holding the lock.
    __queue_lock = RLock()
    __source_held = False
    __held_disk = None
    # Epoch of the current analysis run.  Incremented on stop/reset so
    # late responses (fingerprints, AV results) of a previous run are
    # ignored; each in-flight file is stamped with its run's epoch.
    __generation = 0
    # Set as soon as ``handle_av_failure`` decides to abort the analysis,
    # so the window refill (``__process_next_file``) admits no new
    # candidate while the errored files are being released.  Cleared on
    # start/reset so it cannot leak across runs.
    __abort_in_progress = False

    # Signals
    stateChanged = Signal(AnalysisState)
    resultsChanged = Signal()
    fileUpdated = Signal(str, list)
    systemUsed = Signal()
    iterationDone = Signal(float, int)  # duration in minutes, file size
    sourceHoldChanged = Signal(bool)
    resetRequired = Signal()

    def __init__(
        self,
        files: dict,
        analysis_components: list,
        source_disks: list,
        analysis_mode_: AnalysisMode,
        parent: QObject | None = None,
    ) -> None:
        """Instantiate a new AnalysisController.

        Parameters
        ----------
        files : dict
            Shared file dictionary (``FileQueue.files``) keyed by bare
            filepath. Each entry carries a ``"disk"`` field.
        analysis_components : list
            List of ``{"id": ..., "state": ...}`` dictionaries from Safecor.
        source_disks : list[str]
            Disk labels that are being analyzed.
        analysis_mode_ : AnalysisMode
            Whether the user selected individual files or the whole source.
        """
        QObject.__init__(self, parent)

        self.__files = files
        self.__source_disks = list(source_disks)
        self.__analysis_components = analysis_components
        self.__analysis_mode = analysis_mode_
        self.__start_times = {}
        self.__source_held = False
        self.__held_disk = None

        Api().add_message_callback(self.__on_api_message)
        Api().subscribe(f"{TOPIC_ANALYSIS}/response")
        Api().subscribe(f"{TOPIC_ANALYSIS}/status")
        Api().subscribe(f"{TOPIC_ANALYSIS}/error")
        Api().subscribe(f"{Topics.SYSTEM_INFO}/response")
        Api().subscribe(Topics.DISK_STATE)
        Api().subscribe(f"{Topics.LIST_FILES}/response")
        Api().subscribe(f"{Topics.FILE_FINGERPRINT}/response")

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def set_source_disks(self, source_disks: list):
        """Replace the list of source disk labels."""
        self.__source_disks = list(source_disks)

    def start_analysis(self) -> None:
        """Begin the analysis pipeline for all pending files.

        Interrupted files are reset to the undefined state, then the
        analysis window is filled: at most ``SIZE_LIMIT`` files are in
        flight, the remaining ones wait for a slot to be released.
        """
        Api().info("Starting the analysis", "AnalysisController")
        self.__set_analysis_state(AnalysisState.AnalysisRunning)
        # New run: files stamped with a previous generation (interrupted
        # runs) must not be accepted by the stale-response guards anymore.
        self.__generation += 1
        # A new run lifts the abort-refill guard of a previous run.
        self.__abort_in_progress = False

        with self.__queue_lock:
            for file in self.__files.values():
                status = file.get("status")
                if status in (
                    FileStatus.FileStatusUndefined,
                    FileStatus.FileClean,
                    FileStatus.FileInfected,
                    FileStatus.FileAnalysisError,
                ):
                    continue

                # Restart interrupted files from the beginning (F3 resume).
                file["status"] = FileStatus.FileStatusUndefined
                file["locked"] = False
                file["progress"] = 0
                file["results"] = {}
                self.fileUpdated.emit(file.get("filepath", ""), ["status", "progress"])

        Api().publish(f"{TOPIC_ANALYSIS}/resume", {})

        # Fill the analysis window (bounded in-flight pipeline).
        self.__process_next_file()

    def stop_analysis(self) -> None:
        """Ask the AVs to stop and release resources.

        All files in flight are released (unlocked) and the analysis
        generation is incremented so that late responses (fingerprints, AV
        results) belonging to the stopped run are ignored.
        """
        Api().info("Stopping the analysis", "AnalysisController")
        Api().publish(f"{TOPIC_ANALYSIS}/stop", {})
        Api().clear_sys_usb_queues()
        self.__generation += 1
        with self.__queue_lock:
            for file in self.__files.values():
                file["locked"] = False
        self.__held_disk = None
        self.__set_source_held(False)
        self.__set_analysis_state(AnalysisState.AnalysisStopped)

    def handle_av_failure(self, av_component_id: str) -> bool:
        """Handle an antivirus engine failure during the analysis (NFR-3).

        Files that could not reach a full consensus are declared in error.
        If fewer than *ANTIVIRUS_NEEDED* engines remain, the analysis is
        aborted.

        Returns
        -------
        bool
            ``True`` when the analysis was aborted.
        """
        if self.__analysis_state != AnalysisState.AnalysisRunning:
            return False

        with self.__queue_lock:
            for c in list(self.__analysis_components):
                if c.get("id") == av_component_id:
                    self.__analysis_components.remove(c)
            aborted = len(self.__analysis_components) < ANTIVIRUS_NEEDED
            # Explicit abort-refill guard: once the abort is decided, no
            # new candidate may be admitted into the window while the
            # errored files below are released (``__process_next_file``
            # checks this flag before refilling).
            self.__abort_in_progress = aborted

            errored = []
            for file in self.__files.values():
                status = file.get("status")
                if status in (
                    FileStatus.FileClean,
                    FileStatus.FileInfected,
                    FileStatus.FileAnalysisError,
                ):
                    continue
                if aborted or status in (FileStatus.FileAnalysing,):
                    file["status"] = FileStatus.FileAnalysisError
                    file["progress"] = 100
                    errored.append(file)

            for file in errored:
                self.__infected_files_count += 1
                self.__infected_files_size += file.get("size", 0)
                self.fileUpdated.emit(file.get("filepath", ""), ["status", "progress"])
                # Terminal path: release the window slot.  The freed slot
                # refills the window when the analysis continues with the
                # remaining engines; on abort the ``__abort_in_progress``
                # guard blocks the refill.
                self.__release_slot(file.get("filepath", ""), file.get("disk", ""))

        if aborted:
            Api().error(
                f"Antivirus engine {av_component_id} failed and "
                f"fewer than {ANTIVIRUS_NEEDED} engines remain: "
                "the analysis is aborted"
            )
            self.stop_analysis()
            return True

        if errored:
            self.resultsChanged.emit()
        return False

    def reset(self):
        """Reset analysis counters and internal state.

        The analysis generation is also incremented so any late response
        of a previous run is ignored, and every file locked by a previous
        run is released (mirroring ``stop_analysis``): ``reset`` is safe
        to call even when the caller did not clear the file queue first.
        """
        self.__clean_files_count = 0
        self.__clean_files_size = 0
        self.__infected_files_count = 0
        self.__infected_files_size = 0
        self.__start_times = {}
        self.__source_held = False
        self.__held_disk = None
        # A reset lifts the abort-refill guard of a previous run.
        self.__abort_in_progress = False
        self.__generation += 1
        with self.__queue_lock:
            for file in self.__files.values():
                file["locked"] = False

    def is_source_held(self) -> bool:
        """Return True when the analysis is held on a source disconnection."""
        return self.__source_held

    # ------------------------------------------------------------------ #
    # MQTT message handler
    # ------------------------------------------------------------------ #

    def __on_api_message(self, topic: str, payload: dict) -> None:
        if topic == f"{TOPIC_ANALYSIS}/response":
            self.__on_analysis_response(payload)
        elif topic == f"{TOPIC_ANALYSIS}/status":
            pass
        elif topic == f"{TOPIC_ANALYSIS}/error":
            if not MqttHelper.check_payload(payload, ["disk", "filepath", "error"]):
                return
            self.__handle_error(payload)
        elif topic == f"{Topics.SYSTEM_INFO}/response":
            if not MqttHelper.check_payload(payload, ["system"]):
                return
            self.__handle_sysinfo(payload)
        elif topic == Topics.DISK_STATE:
            self.__on_disk_state(payload)
        elif topic == f"{Topics.LIST_FILES}/response":
            self.__on_list_files_received(payload)
        elif topic == f"{Topics.FILE_FINGERPRINT}/response":
            self.__on_fingerprint(payload)

    # ---------- fingerprint response (per-file dirty point) ---------- #

    def __on_fingerprint(self, payload: dict) -> None:
        """Handle fingerprint responses from ``sys-usb``.

        Success → emit ``systemUsed`` (D4), record the fingerprint and
        request the analysis.  Failure (empty fingerprint) → the file was
        not read, so the system stays clean; the file is declared in error
        and the analysis continues with the next one.  Responses stamped
        with a previous analysis generation (stopped run) are ignored, and
        a duplicate response for a file whose analysis request was already
        issued in the current window admission is ignored as well (no
        re-publishing of the analysis request).
        """
        if not MqttHelper.check_payload(payload, ["disk", "filepath", "fingerprint"]):
            Api().error(f"Malformed fingerprint response: {payload}")
            return

        disk = payload.get("disk", "")
        filepath = payload.get("filepath", "")
        fingerprint = payload.get("fingerprint", "")

        with self.__queue_lock:
            file = self._find_file(filepath, disk)
            if file is None:
                Api().warn(f"Fingerprint response for unknown file {disk}{filepath}")
                return

            if file.get("analysis_generation", self.__generation) != self.__generation:
                # Stale fingerprint of a previous (stopped) analysis run.
                Api().debug(f"Ignoring stale fingerprint response for {disk}{filepath}")
                return

            if not fingerprint:
                # Failed to compute the fingerprint: the system stays clean
                # for this file; declare the file in error and continue.
                Api().warn(
                    f"Could not compute the fingerprint of {disk}{filepath}: "
                    "the file is declared in error"
                )
                file["status"] = FileStatus.FileAnalysisError
                file["progress"] = 100
                self.__infected_files_count += 1
                self.__infected_files_size += file.get("size", 0)
                self.fileUpdated.emit(filepath, ["status", "progress"])
                self.resultsChanged.emit()
                # Terminal path: release the window slot and refill it.
                self.__release_slot(filepath, disk)
                return

            if file.get("status") not in (
                FileStatus.FileStatusUndefined,
                FileStatus.FileAnalysing,
            ):
                # Already processed or final state → stale response.
                return

            if file.get("analysis_requested"):
                # Duplicate fingerprint response within the same window
                # admission: the analysis request was already issued for
                # this file.  Re-publishing it would only waste AV work.
                Api().debug(
                    f"Ignoring duplicate fingerprint response for "
                    f"{disk}{filepath}: the analysis request was already "
                    "issued"
                )
                return

            # Now request analysis with the fingerprint.
            file["fingerprint"] = fingerprint
            file["disk"] = disk

            Api().publish(
                f"{TOPIC_ANALYSIS}/request",
                {"disk": disk, "filepath": filepath, "fingerprint": fingerprint},
            )
            # Mark the request as issued so a duplicate fingerprint
            # response in the same window admission does not re-publish
            # it.  The marker is cleared when the file is admitted to the
            # window again (``__process_next_file``).
            file["analysis_requested"] = True

        # D4: dirty point — the system becomes dirty only after a
        # successful fingerprint is returned by sys-usb.
        self.systemUsed.emit()

    # ---------- analysis result ---------- #

    def __on_analysis_response(self, payload: dict) -> None:
        if payload.get("run_id") is not None:
            # Batch lot verdict (protocol section 3.6): the batch analysis
            # bridge owns it and reconciles the consensus itself.  Per-file
            # responses carry no run_id (Q-A1), so the per-file flow keeps
            # consuming every legacy message untouched.
            return
        if not MqttHelper.check_payload(
            payload, ["component", "disk", "filepath", "success", "details"]
        ):
            Api().error(f"Malformed analysis response: {payload}")
            return

        disk = payload.get("disk", "")
        filepath = payload.get("filepath", "")
        success = payload.get("success", False)
        fingerprint_error = payload.get("fingerprint_error", False)

        # D3 stale-failure guard: while the source is held (disconnected),
        # scan failures are caused by the disconnection, not by the file:
        # ignore them. The in-flight files are re-analysed on resume.
        if self.__source_held and (not success or fingerprint_error):
            Api().debug(
                f"Ignoring AV failure for {disk}{filepath}: the source is "
                "held (stale failure, D3)"
            )
            return

        # NFR-1: fingerprint mismatch reported by the AV domain.
        if fingerprint_error:
            self.__handle_error(
                {
                    "filepath": filepath,
                    "disk": disk,
                    "error": "Fingerprint mismatch: file on the media does "
                    "not match the recorded fingerprint",
                }
            )
            return

        self.__handle_result(
            payload.get("component", ""),
            filepath,
            disk,
            success,
            payload.get("details", ""),
        )

    # ---------- disk state (hold / resume, D3) ---------- #

    def __on_disk_state(self, payload: dict) -> None:
        if not MqttHelper.check_payload(payload, ["disk", "state"]):
            return

        disk = payload.get("disk", "")
        state = payload.get("state", "")

        if state == DiskState.DISCONNECTED.value:
            # Source disconnection during analysis (scenario 8.8 / D3):
            if (
                disk in self.__source_disks
                and self.__analysis_state == AnalysisState.AnalysisRunning
            ):
                self.__held_disk = disk
                self.__set_source_held(True)
        elif state == DiskState.CONNECTED.value and self.__source_held:
            if disk == self.__held_disk:
                # D3: same-disk reconnect → auto-resume. Reset the
                # in-flight files so they are re-fingerprinted and
                # re-analysed (their stale AV failures were ignored).
                with self.__queue_lock:
                    for file in self.__files.values():
                        if file.get("status") == FileStatus.FileAnalysing:
                            file["status"] = FileStatus.FileStatusUndefined
                            file["locked"] = False
                            file["progress"] = 0
                            file["results"] = {}
                            self.fileUpdated.emit(
                                file.get("filepath", ""), ["status", "progress"]
                            )
                self.__held_disk = None
                self.__set_source_held(False)
                # Refill the analysis window with the re-fingerprinted files.
                self.__process_next_file()
            else:
                # A different disk was re-inserted while the source was
                # held → the coherence check fails, a reset is required.
                self.__held_disk = None
                self.__set_source_held(False)
                self.resetRequired.emit()

    # ---------- list-files response ---------- #

    def __on_list_files_received(self, payload: dict) -> None:
        """Handle list-files response — currently a no-op for v2."""

    # ---------- internal helpers ---------- #

    def __handle_sysinfo(self, payload: dict):
        """Handle system-info response — no-op in v2 (no repository)."""

    def _find_file(self, filepath: str, disk: str):
        """Return the file entry matching ``(filepath, disk)``, or None.

        The shared dict is keyed by bare filepath; the per-entry ``"disk"``
        field disambiguates when two source disks expose the same relative
        path. When no entry matches the disk exactly, a single unambiguous
        filepath candidate (e.g. DEVMODE single disk) is returned.
        """
        candidates = [
            f for f in self.__files.values() if f.get("filepath", "") == filepath
        ]
        if not candidates:
            return None
        for f in candidates:
            if f.get("disk") == disk:
                return f
        if len(candidates) == 1:
            return candidates[0]
        return None

    def __handle_result(
        self, component: str, filepath: str, disk: str, success: bool, details: str
    ) -> None:
        with self.__queue_lock:
            file = self._find_file(filepath, disk)
            if file is None:
                Api().warn(f"Analysis result for unknown file {disk}{filepath}")
                return

            if file.get("status") in (
                FileStatus.FileClean,
                FileStatus.FileInfected,
                FileStatus.FileAnalysisError,
            ):
                return

            if file.get("analysis_generation", self.__generation) != self.__generation:
                # Stale result of a previous (stopped) analysis run.
                Api().debug(f"Ignoring stale analysis result for {disk}{filepath}")
                return

            # The shared dict is keyed by the bare filepath.
            clean, file_size = AnalysisHelper.update_file_result(
                self.__files,
                filepath,
                success,
                component,
                details,
                self.__analysis_components,
            )
            self.fileUpdated.emit(filepath, ["status", "progress"])

            if AnalysisHelper.is_analysis_finished(self.__files, filepath):
                if clean:
                    self.__clean_files_count += 1
                    self.__clean_files_size += file_size
                else:
                    self.__infected_files_count += 1
                    self.__infected_files_size += file_size

                start_time = self.__start_times.get(filepath, time.time())
                duration_in_secs = time.time() - start_time
                filesize = self.__files[filepath].get("size", 0)
                self.iterationDone.emit(duration_in_secs / 60, filesize)

                self.resultsChanged.emit()

                # Terminal path: release the window slot and refill it.
                self.__release_slot(filepath, disk)

    def __handle_error(self, payload: dict) -> None:
        filepath = payload.get("filepath", "")
        disk = payload.get("disk", "")
        error = payload.get("error", "unknown")
        Api().warn(f"Analysis error for file {disk}{filepath}: {error}")

        with self.__queue_lock:
            file = self._find_file(filepath, disk)
            if file is None:
                return

            if file.get("status") in (
                FileStatus.FileClean,
                FileStatus.FileInfected,
                FileStatus.FileAnalysisError,
            ):
                return

            if file.get("analysis_generation", self.__generation) != self.__generation:
                # Stale error of a previous (stopped) analysis run.
                return

            file["status"] = FileStatus.FileAnalysisError
            file["progress"] = 100
            self.__infected_files_count += 1
            self.__infected_files_size += file.get("size", 0)
            self.fileUpdated.emit(filepath, ["status", "progress"])
            self.resultsChanged.emit()

            # Terminal path: release the window slot and refill it.
            self.__release_slot(filepath, disk)

    def __set_source_held(self, held: bool) -> None:
        if held == self.__source_held:
            return
        self.__source_held = held
        self.sourceHoldChanged.emit(held)

    # ---------- analysis window (bounded in-flight pipeline) ---------- #

    def __get_free_slots(self) -> int:
        """Return the number of free slots in the analysis window.

        Restored from the v1 ``__get_repository_free_slots``: the window
        holds at most ``SIZE_LIMIT`` files in flight.  The number of files
        currently locked is read from ``AnalysisHelper.get_repository_size``
        (which counts locked files), so there is no separate counter to
        keep in sync.
        """
        return SIZE_LIMIT - AnalysisHelper.get_repository_size(self.__files)

    def __get_next_group_of_files(self, size_limit: int) -> list[dict]:
        """Return up to *size_limit* candidate files for the analysis window.

        Restored from the v1 implementation.  Only files that are not
        locked and still ``FileStatusUndefined`` are candidates; they are
        ordered alphabetically by path and single files are provided before
        archives.  An archive is only admitted when the window is otherwise
        empty (no file in flight) and only one archive at a time.

        The v1 archive-mounting mechanism (``MOUNT_ARCHIVES`` /
        ``BIG_FILE_SIZE_IN_MB``) was removed in Saphir 4.x (ADR 0018):
        archives are regular files scanned in place on the USB mount,
        like any other file.  The archives-last rule above is therefore
        live: real archive entries are deferred (admitted after the
        single files, one at a time when the window is empty), not
        excluded.
        """
        group: list[dict] = []

        # Candidates: not yet in the window, still undefined, carrying the
        # fields required to request a fingerprint, ordered alphabetically.
        filtered = sorted(
            (
                f
                for f in self.__files.values()
                if not f.get("locked", False)
                and f.get("status", FileStatus.FileStatusUndefined)
                == FileStatus.FileStatusUndefined
                and f.get("filepath")
                and f.get("disk")
            ),
            key=lambda f: f.get("filepath", ""),
        )

        # Single files are provided first, in alphabetical order.
        for file in filtered:
            if not FileHelper.is_archive_file(file.get("name", "")):
                group.append(file)
            if len(group) >= size_limit:
                # We stop adding files when the window is full.
                break

        # Archives are only admitted when the window is otherwise empty,
        # and only one archive at a time.
        if not group and AnalysisHelper.get_repository_size(self.__files) == 0:
            for file in filtered:
                if FileHelper.is_archive_file(file.get("name", "")):
                    group.append(file)
                    break  # We return only one archive

        return group

    def __process_next_file(self) -> None:
        """Refill the analysis window with the next candidate files.

        Event-driven replacement of the v1 copy loop: called when the
        analysis starts and every time a file reaches a terminal state (via
        ``__release_slot``).  At most ``SIZE_LIMIT`` files are in flight;
        each candidate is locked, stamped with the current analysis
        generation and its fingerprint is requested from ``sys-usb``.
        Nothing is requested when the window is full, when no candidate
        remains, or while an analysis abort is in progress
        (``__abort_in_progress``).
        """
        with self.__queue_lock:
            while (
                self.__analysis_state == AnalysisState.AnalysisRunning
                and not self.__abort_in_progress
                and self.__get_free_slots() > 0
            ):
                group = self.__get_next_group_of_files(self.__get_free_slots())
                if not group:
                    break

                for file in group:
                    filepath = file.get("filepath", "")
                    disk = file.get("disk", "")

                    file["locked"] = True
                    file["status"] = FileStatus.FileAnalysing  # "fingerprinting"
                    file["analysis_generation"] = self.__generation
                    # Clear the duplicate-response guard of a previous
                    # admission of this file (if any).
                    file["analysis_requested"] = False

                    self.__start_times[filepath] = time.time()

                    # Request the fingerprint from sys-usb; the response is
                    # delivered asynchronously and triggers the analysis
                    # request (see __on_fingerprint).
                    Api().get_file_fingerprint(filepath, disk)

    def __release_slot(self, filepath: str, disk: str = "") -> None:
        """Release the analysis-window slot occupied by a finalized file.

        Every terminal path (fingerprint failure, consensus reached,
        analysis error, AV failure) must call this so the freed slot
        admits the next candidate file (event-driven refill).  Unlocking
        is idempotent; ``stop_analysis`` releases all slots without
        refilling.
        """
        with self.__queue_lock:
            file = self._find_file(filepath, disk)
            if file is None:
                return
            file["locked"] = False
            # Event-driven refill: the freed slot admits the next candidate.
            self.__process_next_file()

    # ------------------------------------------------------------------ #
    # Getters and setters
    # ------------------------------------------------------------------ #

    def get_analysis_state(self) -> AnalysisState:
        """Return the current analysis state."""
        return self.__analysis_state

    def get_clean_files_count(self) -> int:
        """Return the number of files declared clean."""
        return self.__clean_files_count

    def get_clean_files_size(self) -> int:
        """Return the total size in bytes of the files declared clean."""
        return self.__clean_files_size

    def get_infected_files_count(self) -> int:
        """Return the number of files declared infected or errored."""
        return self.__infected_files_count

    def get_infected_files_size(self) -> int:
        """Return the total size in bytes of the files declared infected or errored."""
        return self.__infected_files_size

    def __set_analysis_state(self, state: AnalysisState):
        self.__analysis_state = state
        self.stateChanged.emit(state)

    state = Property(int, get_analysis_state, notify=stateChanged)
