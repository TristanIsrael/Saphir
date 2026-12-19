"""Abstract antivirus controller for Safecor v2.

Operates on the direct USB mount at ``/media/usb``.  File identity is a
composite ``(disk, filepath)`` pair: every analysis request carries both
fields, the controller validates their presence and echoes ``disk`` back in
the status and result payloads.
"""

import os
import platform
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from queue import Queue

from safecor import (
    Api,
    ComponentState,
    Constants,
    FileHelper,
    MqttFactory,
    MqttHelper,
    System,
    Topics,
)

from . import DEVMODE, TOPIC_ANALYSIS, FileStatus


@dataclass
class LotFile:
    """One file of a batch lot: relative path + fingerprint recorded by
    ``sys-usb`` before the lot was dispatched (protocol §3.7)."""

    path: str
    fingerprint: str = ""


@dataclass
class AnalysisLot:
    """A batch lot as dispatched by ``{TOPIC_ANALYSIS}/batch-request``.

    One lot = one engine invocation per AV domain.  ``run_id`` identifies
    the analysis run (survives pause/resume, cleared at reset); ``lot_id``
    identifies one dispatch (a resumed run re-dispatches the remainder
    under new ``lot_id``s within the same ``run_id``).
    """

    run_id: str
    lot_id: str
    disk: str
    files: list[LotFile] = field(default_factory=list)


class AbstractAntivirusController(ABC):
    """Manages antivirus analysis on each analysis domain.

    Listens on the messaging socket for analysis commands.  When a command
    arrives it queues the file for analysis.  When the scan completes it
    publishes a result back to the requester via MQTT.

    Safecor v2 replaced the 9p shared repository with a direct USB mount at
    ``Constants.USB_MOUNT_POINT`` (``/media/usb``).  A USB disk mounted at
    ``/media/usb/<label>`` on ``sys-usb`` appears at the same path in the
    client domain, so files are addressed as
    ``f"{Constants.USB_MOUNT_POINT}/{disk}{filepath}"``.
    """

    __component_name = "NoName"
    __component_description = ""
    __files_queue: Queue = Queue()
    __max_workers = 1
    # Batch lots (issue #179): at most this many lots run concurrently per
    # component, consistent with the bounded worker pool of the per-file path.
    __max_lots_in_flight = 4
    __workers = 0
    __can_run = True
    __mqtt_client = None
    __main_lock = threading.Event()
    __workers_lock = threading.Lock()
    # Dispatch-retry timer handle (issue #176), assigned per instance on ``self`` like ``__usb_ready``.
    __retry_timer = None
    __usb_ready = False

    def __init__(
        self,
        component_name: str,
        component_description: str,
        max_workers: int = -1,
        usb_mount: str | None = None,
    ):
        self.__component_name = component_name
        self.__component_description = component_description
        self.__state = ComponentState.UNKNOWN
        self.__usb_ready = False
        # Mount point used by the NFR-1 integrity check.  Defaults to the
        # Safecor v2 direct USB mount; tests may inject a local directory.
        self._usb_mount_point: str = usb_mount or Constants.USB_MOUNT_POINT

        # Batch-lot state (issue #179).  Unlike the legacy ``__files_queue``
        # class attribute, the lot queue is per instance so several
        # controllers in one process never share pending lots.  ``__lot_context``
        # is thread-local: the lot thread that runs ``_analyse_batch`` tags
        # every result/status published on its thread with the lot identity.
        self.__lots_queue: Queue = Queue()
        self.__lots_in_flight = 0
        self.__lot_counters: dict[str, dict[str, int]] = {}
        self.__lots_done: set[str] = set()
        self.__lot_context = threading.local()
        self.__lot_counters_lock = threading.Lock()

        if max_workers == -1:
            self.__max_workers = 1 if os.cpu_count() is None else os.cpu_count()
        else:
            self.__max_workers = max_workers

    def start(self):
        if not DEVMODE:
            self.__mqtt_client = MqttFactory.create_mqtt_client_domu(
                self.__component_name
            )
        else:
            self.__mqtt_client = MqttFactory.create_mqtt_network_dev(
                self.__component_name
            )

        Api().add_message_callback(self.__on_message_received)
        Api().add_ready_callback(self.__on_api_ready)
        Api().start(mqtt_client=self.__mqtt_client)

        if not DEVMODE:
            self.__main_lock.wait()

    def stop(self):
        Api().stop()

    def publish_result(
        self,
        filepath: str,
        success: bool,
        details: str,
        fingerprint_error: bool = False,
        disk: str = "",
        run_id: str = "",
        lot_id: str = "",
    ):
        """Publish the result of an analysis back to the GUI.

        Args:
            filepath: Relative path of the scanned file.
            success: ``True`` when the file is clean.
            details: Human-readable description of the result.
            fingerprint_error: ``True`` when a fingerprint mismatch occurred.
            disk: Disk label from the analysis request (echoed back).
            run_id: Originating batch ``run_id`` (optional, §3.3).  When
                empty, the lot tagged on the calling thread is used.
            lot_id: Originating batch ``lot_id`` (optional, §3.3).  Same
                thread-local fallback as ``run_id``.
        """
        lot = getattr(self.__lot_context, "lot", None)
        if lot is not None:
            # Verdicts published while a lot is being scanned on this thread
            # feed the lot counters reported in the "done" status event.
            self.__record_lot_verdict(lot, success, fingerprint_error)
            run_id = run_id or lot.run_id
            lot_id = lot_id or lot.lot_id

        payload = {
            "component": self.__component_name,
            "filepath": filepath,
            "disk": disk,
            "success": success,
            "details": details,
        }

        if fingerprint_error:
            payload["fingerprint_error"] = True

        if run_id:
            payload["run_id"] = run_id

        if lot_id:
            payload["lot_id"] = lot_id

        Api().publish(f"{TOPIC_ANALYSIS}/response", payload)

    def update_status(
        self,
        filepath: str,
        status: FileStatus,
        progress: int,
        disk: str = "",
        run_id: str = "",
        lot_id: str = "",
    ):
        lot = getattr(self.__lot_context, "lot", None)
        if lot is not None:
            run_id = run_id or lot.run_id
            lot_id = lot_id or lot.lot_id

        payload = {
            "component": self.__component_name,
            "filepath": filepath,
            "disk": disk,
            "status": status.value,
            "progress": progress,
        }

        if run_id:
            payload["run_id"] = run_id

        if lot_id:
            payload["lot_id"] = lot_id

        Api().publish(f"{TOPIC_ANALYSIS}/status", payload)

    def component_state_changed(
        self, force_state: ComponentState = ComponentState.UNKNOWN
    ):
        components = [
            {
                "id": self.__component_name,
                "domain_name": platform.node(),
                "label": self.__component_description,
                "type": "antivirus",
                "state": self._get_component_state().value
                if force_state == ComponentState.UNKNOWN
                else force_state.value,
                "version": self._get_component_version(),
                "description": self._get_component_description(),
            }
        ]

        Api().publish_components(components)

    def _perform_restart(self, delay: float = 10.0) -> None:
        """Simulate a domain restart: disconnect from broker, wait, reconnect.

        The component transitions to STARTING, goes offline for the given
        delay, then reconnects.  On reconnect the API ready callback
        re-subscribes and re-establishes the USB readiness gate.
        """
        self.__state = ComponentState.STARTING
        self.__usb_ready = False
        self.component_state_changed(ComponentState.STARTING)
        threading.Thread(target=self.__do_restart, args=(delay,), daemon=True).start()

    def __do_restart(self, delay: float) -> None:
        Api().stop()
        time.sleep(delay)
        Api().start(mqtt_client=Api().get_mqtt_client())

    def analysis_finished(self, success: bool):
        with self.__workers_lock:
            print(
                f"AV controller says that the analysis is finished {'without' if success else 'with'} error"
            )
            self.__workers -= 1

        self.__analyse_next_file()

    def _on_analysis_requested(
        self, filepath: str, fingerprint: str, disk: str
    ) -> None:
        """Hook called when an analysis request is received.

        Runs on the MQTT thread before the file is queued, so a subclass can
        observe or prepare the file (logging, metrics, dev-mode test
        fixtures) before the integrity check and the analysis start.

        Args:
            filepath: Relative path of the file to scan.
            fingerprint: Fingerprint previously computed by ``sys-usb``.
            disk: Disk label containing the file.
        """

    def __on_api_ready(self):
        self.debug(
            f"Current CPU count is {os.cpu_count()}. Using {self.__max_workers} workers."
        )
        self.__state = ComponentState.STARTING
        Api().subscribe(f"{Topics.DISCOVER_COMPONENTS}/request")
        Api().subscribe(f"{Topics.RESTART_DOMAIN}/request")
        Api().subscribe(f"{TOPIC_ANALYSIS}/request")
        Api().subscribe(f"{TOPIC_ANALYSIS}/batch-request")
        Api().subscribe(f"{TOPIC_ANALYSIS}/stop")
        Api().subscribe(f"{TOPIC_ANALYSIS}/resume")
        Api().subscribe(f"{TOPIC_ANALYSIS}/reset")

        if not DEVMODE:
            # Safecor v2: gate the component state on the USB mount point.
            # The watcher thread fires the callback whenever the mount
            # becomes available, including if it is already mounted.
            System().on_usb_mountpoint_ready(self.__on_usb_mountpoint_ready)
        else:
            # DEVMODE: no appliance, no real mount; bypass the gate and
            # complete the readiness check (engine readiness may already
            # be true or will arrive via _notify_engine_ready).
            self.__usb_ready = True
            self.debug("DEVMODE: USB mount point readiness gate bypassed.")
            self.__check_component_ready()

        self._on_api_ready()

    def __on_usb_mountpoint_ready(self) -> None:
        """Callback invoked when the USB mount point becomes available."""
        self.__usb_ready = True
        self.debug(f"USB mount point ready: {Constants.USB_MOUNT_POINT}")
        self.__check_component_ready()

    def __on_message_received(self, topic: str, payload: dict):
        if topic == f"{Topics.DISCOVER_COMPONENTS}/request":
            self.component_state_changed()

        elif topic == f"{TOPIC_ANALYSIS}/request":
            if not MqttHelper.check_payload(payload, ["disk", "filepath"]):
                self.error("Missing required arguments: disk and filepath")
                return

            filepath = payload.get("filepath")
            fingerprint = payload.get("fingerprint", "")
            disk = payload.get("disk", "")
            self._on_analysis_requested(filepath, fingerprint, disk)
            self.__files_queue.put((filepath, fingerprint, disk))
            self.__analyse_next_file()

        elif topic == f"{TOPIC_ANALYSIS}/batch-request":
            self.__handle_batch_request(payload)

        elif topic == f"{Topics.RESTART_DOMAIN}/request":
            if not MqttHelper.check_payload(payload, ["domain_name"]):
                self.error("Missing argument for restart")
                return

            domain_name = payload.get("domain_name", "")
            self._restart(domain_name)

        elif topic == f"{TOPIC_ANALYSIS}/stop":
            self.__can_run = False

        elif topic == f"{TOPIC_ANALYSIS}/resume":
            self.__can_run = True
            self.__analyse_next_file()
            self.__analyse_next_lot()

        elif topic == f"{TOPIC_ANALYSIS}/reset":
            self.__can_run = False

            time.sleep(0.2)
            # Clear the queue
            while not self.__files_queue.empty():
                self.__files_queue.get()

            # Clear the batch-lot queue (issue #179): pending lots are
            # discarded, the GUI re-dispatches the run remainder under new
            # lot ids.  In-flight lots are killed through ``_stop_immediately``
            # below and their bookkeeping settles when they finish.
            while not self.__lots_queue.empty():
                self.__lots_queue.get()
            with self.__lot_counters_lock:
                self.__lot_counters.clear()
                self.__lots_done.clear()

            # Stop immediately
            self.info("Stopping all running processes")
            self._stop_immediately()

            self.info("The files queue has been cleared")
            self.info("The lots queue has been cleared")
            self.__can_run = True

    def _analysis_gate_open(self) -> bool:
        """Return True when queued analysis requests may be dispatched.

        Subclasses may temporarily close the gate to defer the dispatch of
        new requests (for example while a container restart is in flight):
        the queued files are kept untouched and retried on the next cycle.
        The default is always open, so controllers that do not override it
        (ClamAV, mock) are unaffected.
        """
        return True

    def __analyse_next_file(self):
        with self.__workers_lock:
            self.__analyse_next_file_locked()

    def __analyse_next_file_locked(self):
        """Dispatch the next queued file for analysis.

        Must be called while holding ``__workers_lock`` (the lock is not
        reentrant).  It is kept separate from the public wrapper so the
        retry timer callback can dispatch while holding the lock it
        already acquired.
        """
        if (
            not self.__files_queue.empty()
            and self.__can_run
            and self._analysis_gate_open()
            and self.__workers < self.__max_workers
        ):
            # If there is a file to scan we start the analysis in a new thread
            item = self.__files_queue.get()
            if isinstance(item, tuple):
                filepath, fingerprint, disk = item
            else:
                # Backward compatibility with bare filepath entries
                filepath, fingerprint, disk = item, "", ""

            self.__workers += 1
            print("Antivirus start thread for file", filepath)
            threading.Thread(
                target=self.__analyse_with_integrity_check,
                args=(filepath, fingerprint, disk),
            ).start()
        else:
            # Nothing to dispatch (no file, workers saturated, run stopped
            # or the analysis gate closed): keep the queued files untouched
            # and retry through a single timer (issue #176).
            self.__schedule_retry_timer_locked()

    def __schedule_retry_timer_locked(self) -> None:
        """Schedule the single dispatch-retry timer (issue #176).

        Must be called while holding ``__workers_lock``.  No-op when a retry
        is already pending or nothing is queued: every enqueue path dispatches
        directly, so an empty queue settles the chain instead of rescheduling
        it forever.
        """
        if (
            not self.__files_queue.empty() or not self.__lots_queue.empty()
        ) and self.__retry_timer is None:
            timer = threading.Timer(0.5, self.__on_retry_timer)
            timer.daemon = True
            self.__retry_timer = timer
            timer.start()

    def __on_retry_timer(self) -> None:
        """Callback of the single dispatch-retry timer (issue #176).

        Clears the handle under ``__workers_lock`` and then retries the
        dispatch with the lock held.  If the dispatch still cannot proceed
        while files are queued, the retry helper schedules the next (and
        only) retry timer: the chain stays alive without ever growing beyond
        one pending timer per controller.
        """
        with self.__workers_lock:
            self.__retry_timer = None
            try:
                self.__analyse_next_file_locked()
                self.__analyse_next_lot_locked()
            except Exception as exc:  # noqa: BLE001 - Timer thread must never crash
                self.error(f"Unexpected error in the analysis retry: {exc}")
                # The handle was cleared above under the lock: rescheduling
                # while files are still queued is safe, so a transient
                # failure never kills the retry chain.
                self.__schedule_retry_timer_locked()

    def __handle_batch_request(self, payload: dict) -> None:
        """Validate a ``batch-request`` payload and enqueue the lot.

        Protocol §3.7: the payload carries ``run_id``, ``lot_id``, ``disk``
        and a ``files`` list of ``{path, fingerprint}`` entries.  The lot is
        only queued once every required field is present; an invalid payload
        is rejected with an error log (the per-file ``request`` path is
        unaffected and remains fully supported).
        """
        required = ["run_id", "lot_id", "disk", "files"]
        if not MqttHelper.check_payload(payload, required):
            self.error(
                "Missing required arguments for batch-request: " + ", ".join(required)
            )
            return

        raw_files = payload.get("files")
        if not isinstance(raw_files, list):
            self.error(f"batch-request {payload.get('lot_id')}: 'files' must be a list")
            return

        files: list[LotFile] = []
        for entry in raw_files:
            if not isinstance(entry, dict) or not MqttHelper.check_payload(
                entry, ["path", "fingerprint"]
            ):
                self.error(
                    f"batch-request {payload.get('lot_id')}: "
                    f"invalid file entry {entry!r}"
                )
                return
            files.append(LotFile(path=entry["path"], fingerprint=entry["fingerprint"]))

        lot = AnalysisLot(
            run_id=payload["run_id"],
            lot_id=payload["lot_id"],
            disk=payload["disk"],
            files=files,
        )
        self.debug(
            f"Batch-request received: run {lot.run_id}, lot {lot.lot_id}, "
            f"{len(lot.files)} file(s)"
        )
        with self.__workers_lock:
            self.__lots_queue.put(lot)
            self.__analyse_next_lot_locked()

    def __analyse_next_lot(self) -> None:
        """Public wrapper: dispatch the next queued lot under the lock."""
        with self.__workers_lock:
            self.__analyse_next_lot_locked()

    def __analyse_next_lot_locked(self) -> None:
        """Dispatch the next queued lot for analysis.

        Must be called while holding ``__workers_lock``.  At most
        ``__max_lots_in_flight`` lots run concurrently per component (issue
        #179, consistent with the bounded worker pool of the per-file path);
        pending lots stay queued and the single dispatch-retry timer
        re-attempts them when the gate reopens or the run resumes.
        """
        if (
            not self.__lots_queue.empty()
            and self.__can_run
            and self._analysis_gate_open()
            and self.__lots_in_flight < self.__max_lots_in_flight
        ):
            lot = self.__lots_queue.get()
            self.__lots_in_flight += 1
            print("Antivirus start thread for lot", lot.lot_id)
            threading.Thread(
                target=self.__run_lot,
                args=(lot,),
                daemon=True,
            ).start()
        elif not self.__lots_queue.empty():
            # Dispatch deferred (stopped run, closed gate or the in-flight
            # cap): keep the lots queued and retry through the timer.
            self.__schedule_retry_timer_locked()

    def __run_lot(self, lot: AnalysisLot) -> None:
        """Run one lot on its own thread: lifecycle events plus the hook.

        The thread-local lot context lets every result and per-file status
        published on this thread carry the lot identity (§3.3/§3.4).  The
        "scanning" phase is published here so engine overrides of
        ``_analyse_batch`` only report the phases they own ("log-parsing",
        "done").  A crashing hook still yields a terminal "done" event so
        the GUI can free its dispatch slot.
        """
        self.__lot_context.lot = lot
        try:
            self._publish_lot_status(lot, "scanning")
            self._analyse_batch(lot)
        except Exception as exc:  # noqa: BLE001 - a lot thread must never crash
            self.error(f"Lot {lot.lot_id} failed: {exc}")
            self._publish_lot_status(
                lot, "done", **self.__take_lot_counters(lot.lot_id)
            )
        finally:
            self.__lot_context.lot = None
            with self.__workers_lock:
                self.__lots_in_flight -= 1
                self.__analyse_next_lot_locked()

    def _publish_lot_status(
        self,
        lot: AnalysisLot,
        phase: str,
        scanned: int = 0,
        detected: int = 0,
        not_scanned: int = 0,
    ) -> None:
        """Publish a lot lifecycle status event (protocol §3.4).

        ``phase`` is one of ``scanning``, ``log-parsing`` or ``done``; only
        the ``done`` event carries the counters.  The event carries no
        ``filepath``.  Duplicate ``done`` events for the same ``lot_id`` are
        ignored so a failing hook cannot double-publish.
        """
        if phase == "done":
            with self.__lot_counters_lock:
                if lot.lot_id in self.__lots_done:
                    self.warn(f"Lot {lot.lot_id}: duplicate 'done' status ignored")
                    return
                self.__lots_done.add(lot.lot_id)

        payload = {
            "component": self.__component_name,
            "disk": lot.disk,
            "run_id": lot.run_id,
            "lot_id": lot.lot_id,
            "phase": phase,
        }
        if phase == "done":
            payload["scanned"] = scanned
            payload["detected"] = detected
            payload["not_scanned"] = not_scanned

        Api().publish(f"{TOPIC_ANALYSIS}/status", payload)

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        """Analyse a lot of files.  Default: sequential per-file fallback.

        Defensive default used by the mock/DEVMODE controllers and by any
        subclass that does not override it: each file goes through the same
        per-file scan path (NFR-1 integrity check, then ``_analyse_file``).
        A fingerprint mismatch excludes that file — an error response with
        ``fingerprint_error`` is published for it — and the lot continues
        with the remaining files (§3.7).

        Engine-specific controllers override this hook to run one engine
        invocation per lot and parse the engine log, publishing the
        ``log-parsing`` and ``done`` phases with the engine counters.

        Args:
            lot: The lot dispatched by ``{TOPIC_ANALYSIS}/batch-request``.
        """
        for lotfile in lot.files:
            try:
                self.__scan_lot_file(lot, lotfile)
            except Exception as exc:  # noqa: BLE001 - one bad file must not kill the lot
                self.error(
                    f"Lot {lot.lot_id}: unexpected error on {lotfile.path}: {exc}"
                )
                with self.__lot_counters_lock:
                    counters = self.__lot_counters.setdefault(
                        lot.lot_id, {"scanned": 0, "detected": 0, "not_scanned": 0}
                    )
                    counters["not_scanned"] += 1

        self._publish_lot_status(lot, "done", **self.__take_lot_counters(lot.lot_id))

    def __scan_lot_file(self, lot: AnalysisLot, lotfile: LotFile) -> None:
        """Run the per-file scan path for one file of a lot (NFR-1 included).

        Mirrors ``__analyse_with_integrity_check``: the fingerprint recorded
        by the GUI is compared with the fingerprint of the file on the USB
        media before the scan starts.  On mismatch the file is declared in
        error (with the lot identity attached) and excluded; when no
        fingerprint is recorded or the file cannot be read the check is
        skipped and the analysis proceeds.

        ``_on_analysis_requested`` runs first, matching the per-file path
        and its contract (observe/prepare the file before the integrity
        check and the analysis start).
        """
        self._on_analysis_requested(lotfile.path, lotfile.fingerprint, lot.disk)

        if lotfile.fingerprint:
            storage_filepath = f"{self._usb_mount_point}/{lot.disk}{lotfile.path}"
            actual = FileHelper.calculate_fingerprint(storage_filepath)
            if actual and actual != lotfile.fingerprint:
                self.error(
                    f"Fingerprint mismatch for {lot.disk}{lotfile.path}: "
                    f"expected {lotfile.fingerprint}, got {actual}"
                )
                self.publish_result(
                    lotfile.path,
                    False,
                    "Fingerprint mismatch (file on the media does not "
                    "match the recorded fingerprint)",
                    fingerprint_error=True,
                    disk=lot.disk,
                )
                return

        # Mirror the per-file dispatch worker accounting so the subclass's
        # ``analysis_finished`` call balances it.  A scan that raises before
        # completing rolls the increment back: the lot-level catch then
        # counts the file as not_scanned without leaking a worker slot.
        with self.__workers_lock:
            self.__workers += 1
        try:
            self._analyse_file(lotfile.path, lot.disk)
        except Exception:
            with self.__workers_lock:
                self.__workers -= 1
            raise

    def __record_lot_verdict(
        self, lot: AnalysisLot, success: bool, fingerprint_error: bool
    ) -> None:
        """Accumulate a lot's verdict counters from a published result.

        Called by ``publish_result`` for every result published on the lot's
        thread: excluded files count as ``not_scanned``, scanned files that
        come back ``success: False`` count as ``detected`` (the GUI reads a
        non-fingerprint-error failure the same way, §3.3).
        """
        with self.__lot_counters_lock:
            counters = self.__lot_counters.setdefault(
                lot.lot_id, {"scanned": 0, "detected": 0, "not_scanned": 0}
            )
            if fingerprint_error:
                counters["not_scanned"] += 1
            else:
                counters["scanned"] += 1
                if not success:
                    counters["detected"] += 1

    def __take_lot_counters(self, lot_id: str) -> dict:
        """Pop the accumulated counters of a finished lot (defaults to zero)."""
        with self.__lot_counters_lock:
            return self.__lot_counters.pop(
                lot_id, {"scanned": 0, "detected": 0, "not_scanned": 0}
            )

    def __analyse_with_integrity_check(
        self, filepath: str, fingerprint: str, disk: str
    ) -> None:
        """Verify the source file integrity before the analysis (NFR-1).

        The fingerprint recorded by the GUI (computed by ``sys-usb``) is
        compared with the fingerprint of the file on the USB media.  On
        mismatch the file is declared in error and the analysis is not
        started.  When no fingerprint is recorded or the file cannot be
        read the check is skipped and the analysis proceeds as before.
        """
        if fingerprint:
            storage_filepath = f"{self._usb_mount_point}/{disk}{filepath}"
            actual = FileHelper.calculate_fingerprint(storage_filepath)
            if actual and actual != fingerprint:
                self.error(
                    f"Fingerprint mismatch for {disk}{filepath}: "
                    f"expected {fingerprint}, got {actual}"
                )
                self.publish_result(
                    filepath,
                    False,
                    "Fingerprint mismatch (file on the media does not "
                    "match the recorded fingerprint)",
                    fingerprint_error=True,
                    disk=disk,
                )
                self.analysis_finished(False)
                return

        self._analyse_file(filepath, disk)

    def debug(self, message: str):
        Api().debug(message, self.__component_name)

    def info(self, message: str):
        Api().info(message, self.__component_name)

    def warn(self, message: str):
        Api().warn(message, self.__component_name)

    def error(self, message: str):
        Api().error(message, self.__component_name)

    def _get_component_state(self) -> ComponentState:
        return self.__state

    def _engine_is_ready(self) -> bool:
        """Return True when the engine-specific initialisation is complete."""
        return True

    def _notify_engine_ready(self) -> None:
        """Called by the subclass when its engine is ready."""
        self.__check_component_ready()

    def _on_component_ready(self) -> None:
        """Hook called when the component transitions to READY."""

    def __check_component_ready(self) -> None:
        if self.__usb_ready and self._engine_is_ready():
            self.__state = ComponentState.READY
            self.debug("All context received. Component is ready.")
            self.component_state_changed()
            self._on_component_ready()

    @abstractmethod
    def _on_api_ready(self) -> None:
        pass

    @abstractmethod
    def _analyse_file(self, filepath: str, disk: str) -> None:
        """This function starts the analysis.

        The state of the scan is returned with the function publish_result.
        The next file is scanned when the result has been sent.

        Args:
            filepath: Relative path of the file to scan.
            disk: Disk label containing the file.
        """

    @abstractmethod
    def _stop_immediately(self):
        pass

    @abstractmethod
    def _get_component_version(self) -> str:
        pass

    @abstractmethod
    def _get_component_description(self) -> str:
        pass

    @abstractmethod
    def _restart(self, domain_name: str):
        pass
