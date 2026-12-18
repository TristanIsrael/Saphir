from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import threading
import time

from safecor import ComponentState, FileHelper, System

from libsaphir import DEVMODE, FileStatus
from libsaphir._abstract_antivirus_controller import (
    AbstractAntivirusController,
    AnalysisLot,
    LotFile,
)

# Timeouts (seconds) for the subprocess calls made by the lazy-start logic.
# The callbacks run on threads owned by Safecor or by this controller, so a
# hung call must never block them indefinitely (issue #171).
CONTAINER_STATE_TIMEOUT = 10.0
LXC_START_TIMEOUT = 60.0
# Timeout (seconds) for the lxc-stop call of the restart-on-remount path
# (issue #172).
LXC_STOP_TIMEOUT = 30.0
# Bounded wait after lxc-stop so the container really leaves RUNNING before
# the start path runs again (issue #172).
CONTAINER_STOP_WAIT_TIMEOUT = 15.0
CONTAINER_STOP_POLL_INTERVAL = 0.2
# ESET container and engine binaries, mirroring the saphir-av-eset shell
# wrappers (scan-file.sh, get-scan-result.sh).  The batch flow invokes the
# engine binaries directly through lxc-attach because none of the wrappers
# accepts multiple target paths.
ESET_CONTAINER_NAME = "saphir-container-eset"
ODSCAN_BIN = "/opt/eset/eea/bin/odscan"
LSLOG_BIN = "/opt/eset/eea/sbin/lslog"
ODSCAN_PROFILE = "@In-depth scan"


class EeaAntivirusController(AbstractAntivirusController):
    """This is the controller for ESET Endpoint Antivirus

    The analysis is made in two synchronous steps:
    1 - Start the scan (odscan)
    2 - Verify the log (lslog)

    See also: https://help.eset.com/essl/91/fr-FR/on_demand_scan_via_terminal.html
    """

    def __init__(self):
        super().__init__(
            component_name="ESET",
            component_description="ESET Endpoint Antivirus controller",
            max_workers=1,
        )
        self.__engine_ready = False
        # Guards the lazy container start against concurrent invocations.
        self.__container_start_lock = threading.Lock()
        # Guards the readiness ping loop against concurrent loops.
        self.__ping_lock = threading.Lock()
        self.__ping_running = False
        self.__ping_attempts = 0
        # Bounded readiness ping loop (issue #171): at most
        # __ping_max_attempts state checks, __ping_interval seconds apart.
        # The loop is re-armed after a successful container start, so a
        # boot-time give-up cannot wedge the component forever.
        self.__ping_interval = 0.5
        self.__ping_max_attempts = 120
        # Bounded retry budget for a failed container start (issue #171):
        # at most __start_max_attempts retries, __start_retry_delay seconds
        # apart, so a transient failure cannot wedge the component forever.
        self.__start_retry_delay = 5.0
        self.__start_max_attempts = 5
        self.__start_attempts = 0
        # Restart-on-remount state machine (issue #172): the container is
        # restarted when the USB mount generation changes, so its /media/usb
        # bind follows the host mount. The restart runs on guarded Timer
        # threads and never changes the published component state while the
        # container is merely restarting (only the flap-guard give-up does).
        # True while a restart is in flight: the analysis gate is closed and
        # the component stays READY across the transient window.
        self.__restart_in_flight = False
        # Mount generation the running container's bind corresponds to.
        # 0 means unknown (never mounted, or the generation was not
        # available at start): the first remount event then always triggers
        # a restart check.
        self.__bound_generation = 0
        # Latest remount generation seen but not bound yet (coalescing).
        self.__pending_generation = 0
        # Generation the in-flight restart targets: if __pending_generation
        # changes during the restart, one more restart is scheduled.
        self.__restart_target_generation = 0
        # True once a remount event has been seen since the last time the
        # container reached RUNNING (drives the insurance restart).
        self.__remount_event_seen = False
        # True once the API became ready at least once: the remount events
        # are only subscribed to from _on_api_ready on, so the insurance
        # restart must not run before that.
        self.__api_ready_seen = False
        # True once an insurance restart has been scheduled but not yet run.
        self.__insurance_restart_pending = False
        # Monotonic timestamps of the recent restarts (flap guard).
        self.__restart_timestamps = []
        # Flap guard (issue #172): at most __restart_burst_max restarts
        # within __restart_window seconds, then give up and publish
        # non-READY (honest NFR-3 failure, manual intervention required).
        self.__restart_burst_max = 3
        self.__restart_window = 60.0
        # True after the flap guard gave up (review P1): the degradation is
        # STICKY. The internal state reports ERROR (so no later republish can
        # mask the failure), the readiness machinery cannot flip the component
        # back to READY, the analysis gate stays closed and no restart path
        # re-arms. Only a full API (re)initialization lifts it: that is the
        # manual-intervention recovery cycle (domain restart / broker
        # reconnect), consistent with "manual intervention is required".
        self.__degraded = False
        # Delay between a remount event and its restart, and between
        # restart attempts when the lifecycle lock is busy.
        self.__restart_settle_delay = 0.5
        self.__restart_lock_retry_delay = 1.0
        # Delay before the insurance restart check after the API is ready.
        self.__insurance_delay = 2.0
        # Epoch bumped by every restart that force-stops in-flight scans:
        # a scan observing a changed epoch publishes NO result (no partial
        # verdicts, issue #172).
        self.__scan_abort_epoch = 0

    def _on_api_ready(self) -> None:
        self.info("ESET antivirus controller is starting.")
        self.__api_ready_seen = True
        if self.__degraded:
            # Full API (re)initialization: the manual-intervention recovery
            # cycle (domain restart / broker reconnect). The base class resets
            # the published state to STARTING and the bound generation is
            # re-initialized below, so the degradation is lifted here.
            self.debug(
                "API (re)ready: lifting the degraded state after the restart "
                "flap give-up."
            )
            self.__degraded = False
        if not DEVMODE:
            # Safecor v2: start the ESET LXC container lazily, once the USB
            # mount point is available. The package post-install script no
            # longer starts the container at boot time: it used to block the
            # boot runlevel waiting for /media/usb and fail when the mount was
            # not yet ready, so the container never started. The Safecor mount
            # watcher fires the callback as soon as the mount point is
            # available (immediately if it already is).  The subscription
            # happens here (API ready), gated on DEVMODE exactly like the
            # base class gate.
            System().on_usb_mountpoint_ready(self.__on_usb_mountpoint_ready)
            # Restart-on-remount (issue #172): subscribe to the USB remount
            # events published by the Safecor DirectMountManager. The
            # subscription is defensive: the Safecor wrapper may not be
            # available yet (older safecor-lib), in which case the insurance
            # restart below covers missed events.
            self.__subscribe_usb_remount()
            self.__init_bound_generation()
            # Insurance restart (issue #172): the remount events are not
            # retained, so one may have been missed across an API (re)ready.
            # Check once, shortly after the API is ready.
            self.__schedule(self.__insurance_delay, self.__maybe_insurance_restart)
        # Arm the bounded readiness ping loop: the component becomes READY
        # once the container is RUNNING, including when the container starts
        # lazily after the USB mount point becomes available (issue #171).
        self.__schedule(0.5, self.__ping_eea)

    def _engine_is_ready(self) -> bool:
        if self.__degraded:
            # Sticky degradation (review P1): block __check_component_ready
            # (mount watcher, engine-ready notification) from flipping the
            # component back to READY over the flap give-up.
            return False
        return self.__engine_ready

    def _get_component_state(self) -> ComponentState:
        """Report ERROR while degraded, whatever the base state is.

        The flap-guard give-up publishes ComponentState.ERROR but the base
        state may still be READY (the component stays READY across the
        transient restart window, Q1): without this override any later
        republish (DISCOVER_COMPONENTS/request, __check_component_ready)
        would silently mask the failure back to READY (review P1).
        """
        if self.__degraded:
            return ComponentState.ERROR
        return super()._get_component_state()

    def _analysis_gate_open(self) -> bool:
        """Close the analysis gate while a container restart is in flight.

        Restart-on-remount (issue #172): the component stays READY across
        the transient restart window, but new analysis requests are deferred
        until the container is RUNNING again. The gate also stays closed
        while the component is degraded (flap guard gave up): files must not
        be scanned against a failed container (review P1).
        """
        return not self.__restart_in_flight and not self.__degraded

    def _analyse_file(self, filepath: str, disk: str) -> None:
        # Epoch observed at dispatch: a container restart force-stops the
        # in-flight scans and bumps the epoch (issue #172).
        abort_epoch = self.__scan_abort_epoch

        if self._get_component_state() != ComponentState.READY:
            self.error("The component is not ready.")

            self.analysis_finished(False)
            return

        # Safecor v2: the file is read directly from the USB mount, which the
        # LXC container sees at the same path via the /media/usb bind mount.
        storage_filepath = f"{self._usb_mount_point}/{disk}{filepath}"

        if not os.path.exists(storage_filepath):
            self.error(
                f"The file {storage_filepath} does not exist or is not accessible."
            )

            self.analysis_finished(False)
            return

        self.update_status(filepath, FileStatus.FileAnalysing, 0, disk=disk)

        # The command will be executed in the container
        # Errors management:
        #   - if lxc-attach ends with a return code > 0 then the lxc-attach failed
        #   - if lxc-attach ends with a return code = 0 then the lxc-attach succeeded and the stdout contains information to retrieve the log.
        #
        # The command lslog gives more details about the scan
        # eset_cmd = ["/opt/eset/eea/bin/odscan", "-s", "--profile=@In-depth scan", "--show-scan-info", storage_filepath]
        # proc = subprocess.run(self.__lxc_cmd + eset_cmd, capture_output=True)
        proc = subprocess.run(
            ["/usr/lib/saphir/bin/scan-file.sh", storage_filepath],
            check=False,
            capture_output=True,
        )

        if self.__scan_abort_epoch != abort_epoch:
            # The container restart (USB remount) force-stopped this scan
            # mid-file: publish NO result, a partial verdict must never
            # surface (issue #172). Recovery relies on the GUI hold/resume
            # mechanism (D3 re-enqueues in-flight files on reconnect).
            self.debug(
                f"The scan of {filepath} was aborted by the container restart; "
                "no result published."
            )
            self.analysis_finished(False)
            return

        details = self.__get_log_details_from_stdout(filepath, proc.stdout, disk)

        # The file is clean if return code is 0
        # The file is infected if return code is 50
        # The file has not been fully analyzed if return code is 10
        if proc.returncode == 0:
            # File is clean
            self.update_status(filepath, FileStatus.FileClean, 100, disk=disk)
            self.publish_result(filepath, True, details, disk=disk)
            self.analysis_finished(True)
        elif proc.returncode == 10:
            # Incomplete scan
            self.update_status(filepath, FileStatus.FileClean, 100, disk=disk)
            self.publish_result(filepath, True, details, disk=disk)
            self.analysis_finished(True)
        elif proc.returncode == 50:
            # Threats detected
            self.update_status(filepath, FileStatus.FileInfected, 100, disk=disk)
            self.publish_result(filepath, False, details, disk=disk)
            self.analysis_finished(False)
        else:
            msg = f"An error occured: {self.__translate_odscan_return(proc.returncode)} ({proc.returncode})."
            self.update_status(filepath, FileStatus.FileAnalysisError, 100, disk=disk)
            self.publish_result(filepath, False, msg, disk=disk)
            self.analysis_finished(False)

    def __get_log_details_from_stdout(self, filepath, stdout: bytes, disk: str) -> str:
        if stdout != "" and stdout is not None:
            log_name = self.__extract_log_name(stdout.decode().strip())

            if log_name == "":
                msg = f"An error occured during the scan of {filepath}"
                self.error(
                    f"An error occured during the analysis of the result: {stdout} (log_name is empty)"
                )
                self.update_status(
                    filepath, FileStatus.FileAnalysisError, 100, disk=disk
                )
                self.publish_result(filepath, False, msg, disk=disk)

                self.analysis_finished(False)
                return "An error occured with the log"

            # Now we analyse the log for information only, the scan status is given by the result code
            return self.__analyse_log(filepath, log_name, disk)
        else:
            # We have no log?... but it is not blocking
            self.error(
                f"The scan of {filepath} misses log information: stdout={stdout}"
            )
            return "The scan has not log"

    def __extract_log_name(self, stdout: str) -> str:
        # Typical stdout:
        #        "
        #           {
        #               "type":0,
        #               "session_id":6,
        #               "log_name":"ndlnJ78oi"
        #           }
        #        "

        data = json.loads(stdout)
        log_name = data.get("log_name", "")
        return log_name

    def __analyse_log(self, filepath, log_name, disk: str) -> str:
        """Verifies the scan log

        When the Completed field in the returned tuple is True it means that the analysis
        is finished and should not be monitored again.

        Typical stdout (return code 0 or 50):
          Triggered by: root
          Time started: 04/02/25 20:24:12
          Time of completion: 04/02/25 20:24:12
          Duration: 00:00:00
          Scanned targets: /media/usb/<disk>/file
          Detections occurred: 0 -> or more if return code is 50
          Cleaned: 0
          Not scanned: 0
          Scanned: 1

        or (return code 10):
          Triggered by: root
          Time started: 04/02/25 20:24:12
          Time of completion: 04/02/25 20:24:12
          Duration: 00:00:00
          Scanned targets: /media/usb/<disk>/file
          Detections occurred: 0
          Cleaned: 0
          Not scanned: 10
          Scanned: 100

        @return a string containing the text details about the scan
        """

        # Get the log data
        print(f"Analyze the log of {log_name}")

        proc = subprocess.run(
            ["/usr/lib/saphir/bin/get-scan-result.sh", log_name],
            check=False,
            capture_output=True,
        )
        if proc.returncode > 0:
            self.debug(
                f"An internal error occured with lslog: {proc.stdout} {proc.stderr}."
            )
            self.update_status(filepath, FileStatus.FileAnalysisError, 100, disk=disk)
            self.publish_result(
                filepath, False, "Une erreur interne s'est produite", disk=disk
            )
            return "Internal error"

        if proc.stdout == "":
            self.debug(
                f"An internal error occured: missing log: {proc.stdout} {proc.stderr}."
            )
            self.update_status(filepath, FileStatus.FileAnalysisError, 100, disk=disk)
            self.publish_result(
                filepath, False, "Une erreur interne s'est produite.", disk=disk
            )
            return "Missing log file"

        log_data = proc.stdout.decode().strip()

        # We first verify whether the scan is completed
        # re_time_of_completion = re.search(r"Time of completion:\s*(\d+)", log_data)
        # if not re_time_of_completion:
        #    # not completed
        #    print("missing time of completion")
        #    return ""
        # else:
        # time_of_completion = re.search(r"Time of completion:\s*(\d+)", log_data)
        #    time_of_completion = re_time_of_completion.group(1).strip()
        #    if time_of_completion == "":
        #        # The analysis is not finished
        #        print("not finished")
        #        return False, False, ""

        re_detections_occurred = re.search(r"Detections occurred:\s*(\d+)", log_data)
        re_scanned = re.search(r"Scanned:\s*(\d+)", log_data)
        re_not_scanned = re.search(r"Not scanned:\s*(\d+)", log_data)

        if re_detections_occurred:
            detections_occurred = int(re_detections_occurred.group(1))
        else:
            detections_occurred = 0

        if re_scanned:
            scanned = int(re_scanned.group(1))
        else:
            scanned = 0

        if re_not_scanned:
            not_scanned = int(re_not_scanned.group(1))
        else:
            not_scanned = 0

        # A file can contain multiple files so scanned can be > 1
        # success = detections_occurred == 0
        # print(success)
        details = f"Scanned files: {scanned}, Not scanned: {not_scanned}, Detections: {detections_occurred}"
        print(details)
        return details
        # elif scanned == 0:
        #    print("error")
        #    self.debug(f"An internal error occured. No file analysed {proc.stdout} {proc.stderr}.")
        #    self.update_status(filepath, FileStatus.FileAnalysisError, 100, disk=disk)
        #    self.publish_result(filepath, False, "Une erreur interne s'est produite.", disk=disk)
        #    return True, False, "Internal error"

        # print("non handled")
        # return True, False, "Unhandled case"

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        """ESET batch override: one odscan invocation plus one lslog parse
        per lot (ADR 0020).

        The base class dispatches the lot and publishes the "scanning"
        phase; this hook owns the engine call and the "log-parsing" and
        "done" phases.  odscan only prints the JSON session header on
        stdout (finding T6): per-file verdicts are attributed from the ods
        log via lslog, never from odscan's return code or stdout.

        A fingerprint mismatch excludes that file from the engine call (a
        ``fingerprint_error`` result is published for it) and the lot
        continues with the remaining files (§3.7).  Files the engine leaves
        without a verdict (not scanned, absent from the log) publish no
        per-file result: they are counted as ``not_scanned`` and the GUI
        reconciles them as ``FileAnalysisError`` at "done" time (ADR 0020).

        As in the per-file path, a container restart (USB remount) bumps
        the scan abort epoch: a lot whose odscan observed the epoch change
        publishes NO verdict (issue #172); only the terminal "done" event
        closes the lot lifecycle.
        """
        abort_epoch = self.__scan_abort_epoch

        # NFR-1 integrity filter, mirroring the base-class __scan_lot_file.
        scannable: list[LotFile] = []
        for lotfile in lot.files:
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
                    continue
            scannable.append(lotfile)

        if not scannable:
            # Every file was excluded by the integrity check: the engine is
            # not invoked at all.
            self._publish_lot_status(
                lot,
                "done",
                **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
            )
            return

        # One odscan invocation over the remaining paths.  A lot holds at
        # most 64 files, well inside the ARG_MAX envelope (ADR 0020, T7).
        proc = subprocess.run(
            [
                "lxc-attach",
                "-n",
                ESET_CONTAINER_NAME,
                "--",
                ODSCAN_BIN,
                "-s",
                f"--profile={ODSCAN_PROFILE}",
                "--show-scan-info",
                *[
                    f"{self._usb_mount_point}/{lot.disk}{lotfile.path}"
                    for lotfile in scannable
                ],
            ],
            check=False,
            capture_output=True,
        )

        if self.__scan_abort_epoch != abort_epoch:
            # The container restart (USB remount) force-stopped the scan
            # mid-lot: publish NO verdict, a partial verdict must never
            # surface (issue #172).  The terminal "done" event still closes
            # the lot lifecycle; recovery relies on the GUI hold/resume
            # mechanism (D3 re-enqueues in-flight files on reconnect).
            self.debug(
                f"Lot {lot.lot_id} scan was aborted by the container "
                "restart; no result published."
            )
            self._publish_lot_status(
                lot,
                "done",
                **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
            )
            return

        log_name = self.__extract_batch_log_name(lot, proc)
        if log_name == "":
            # odscan failed before opening a session (engine error, rc 100,
            # ...): no log exists, so no verdict can be attributed.  The
            # files are counted as not scanned without a per-file result;
            # the GUI reconciles them as FileAnalysisError at "done" time.
            self.error(
                f"Lot {lot.lot_id}: odscan failed (rc={proc.returncode}): "
                f"{self.__decode_output(proc.stderr) or self.__decode_output(proc.stdout)}"
            )
            self.__add_lot_not_scanned(lot, len(scannable))
            self._publish_lot_status(
                lot,
                "done",
                **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
            )
            return

        self._publish_lot_status(lot, "log-parsing")
        self.__publish_batch_verdicts(lot, scannable, log_name)

    def __extract_batch_log_name(
        self, lot: AnalysisLot, proc: subprocess.CompletedProcess
    ) -> str:
        """Extract the ods log_name from the odscan JSON session header.

        ``odscan --show-scan-info`` prints a one-line JSON header
        (``{"type": 0, "session_id": N, "log_name": "X"}``) on stdout and
        the stdout stays header-only even after the scan ends (finding T6),
        so the per-file results exist only in the ods log.
        """
        stdout = self.__decode_output(proc.stdout)
        if stdout == "":
            return ""
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            self.error(f"Lot {lot.lot_id}: unparsable odscan stdout: {stdout!r}")
            return ""
        return data.get("log_name", "")

    @staticmethod
    def __decode_output(output: bytes | None) -> str:
        """Decode subprocess output to a stripped string ("" when empty)."""
        if not output:
            return ""
        return output.decode(errors="replace").strip()

    def __add_lot_not_scanned(self, lot: AnalysisLot, count: int) -> None:
        """Accumulate verdict-less files in the lot counters.

        Files the engine could not scan (or that never appeared in the log)
        publish no per-file result — the GUI reconciles them as
        ``FileAnalysisError`` at "done" time (ADR 0020) — but protocol §3.4
        counts them in the ``not_scanned`` counter, so they are added here
        exactly like the base-class fallback does for a raising file.
        """
        with self._AbstractAntivirusController__lot_counters_lock:
            counters = self._AbstractAntivirusController__lot_counters.setdefault(
                lot.lot_id, {"scanned": 0, "detected": 0, "not_scanned": 0}
            )
            counters["not_scanned"] += count

    def __publish_batch_verdicts(
        self, lot: AnalysisLot, scannable: list[LotFile], log_name: str
    ) -> None:
        """Parse the ods log once and publish the lot's per-file verdicts.

        Verdict attribution (findings T1/T6):
        - an ``--ods-events`` row carrying a detection for the file's URI
          (or for an object inside an archive stored in that file) marks
          the file detected;
        - an ``--ods-notscanned`` row (or an ``--ods-events`` not-scanned
          event) for the file's URI marks it not scanned;
        - any remaining file was scanned clean.

        If either per-file query fails, no verdict can be safely attributed
        (a missing events CSV would publish detected files as clean): the
        whole lot then falls back to not-scanned accounting without any
        per-file result.
        """
        summary = self.__lslog_output([f"--ods-details={log_name}"])
        events_output = self.__lslog_output(["-c", f"--ods-events={log_name}"])
        not_scanned_output = self.__lslog_output(["-c", f"--ods-notscanned={log_name}"])

        if events_output == "" or not_scanned_output == "":
            self.error(
                f"Lot {lot.lot_id}: lslog queries failed for log "
                f"{log_name}; no verdict attributed."
            )
            self.__add_lot_not_scanned(lot, len(scannable))
            self._publish_lot_status(
                lot,
                "done",
                **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
            )
            return

        events = self.__parse_lslog_csv(events_output, "Time detected")
        not_scanned_rows = self.__parse_lslog_csv(not_scanned_output, "Object URI")
        self.debug(
            f"Lot {lot.lot_id} lslog summary: "
            f"{' | '.join(summary.splitlines()) if summary else 'unavailable'}"
        )

        not_scanned_count = 0
        for lotfile in scannable:
            storage_path = f"{self._usb_mount_point}/{lot.disk}{lotfile.path}"
            uri = f"file://{storage_path}"
            archive_uri_prefix = f"eset.archive:file://{storage_path}"

            detection = self.__find_detection(events, uri, archive_uri_prefix)
            if detection is not None:
                details = self.__format_detection_details(detection)
                self.update_status(
                    lotfile.path, FileStatus.FileInfected, 100, disk=lot.disk
                )
                self.publish_result(lotfile.path, False, details, disk=lot.disk)
                continue

            if self.__is_not_scanned(not_scanned_rows, events, uri):
                # The engine could not scan the file (damaged archive, ...):
                # no per-file result; the GUI reconciles it as
                # FileAnalysisError at "done" time.
                not_scanned_count += 1
                continue

            self.update_status(lotfile.path, FileStatus.FileClean, 100, disk=lot.disk)
            self.publish_result(lotfile.path, True, "No threat detected", disk=lot.disk)

        if not_scanned_count:
            self.__add_lot_not_scanned(lot, not_scanned_count)

        self._publish_lot_status(
            lot,
            "done",
            **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
        )

    def __lslog_output(self, arguments: list[str]) -> str:
        """Run one lslog query inside the ESET container.

        Returns the ANSI-stripped stdout, or "" when the query failed
        (non-zero return code or empty output).  lslog lives in sbin/
        inside the container, not bin/ (finding T6).
        """
        proc = subprocess.run(
            [
                "lxc-attach",
                "-n",
                ESET_CONTAINER_NAME,
                "--",
                LSLOG_BIN,
                *arguments,
            ],
            check=False,
            capture_output=True,
        )
        if proc.returncode != 0:
            self.debug(
                f"lslog {' '.join(arguments)} failed (rc={proc.returncode}): "
                f"{self.__decode_output(proc.stderr)}"
            )
            return ""
        return self.__strip_ansi(self.__decode_output(proc.stdout))

    @staticmethod
    def __strip_ansi(text: str) -> str:
        """Strip ANSI colour sequences from an lslog/odscan output."""
        return re.sub(r"\x1b\[[0-9;]*m", "", text)

    @staticmethod
    def __parse_lslog_csv(text: str, header_marker: str) -> list[list[str]]:
        """Parse an lslog CSV output, dropping the header line.

        The csv module handles the quoting of URIs containing commas.  A
        row whose first field equals ``header_marker`` is the header and is
        skipped (``Time detected`` for the events CSV, ``Object URI`` for
        the not-scanned CSV).
        """
        rows: list[list[str]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            row = next(csv.reader([line]))
            if row[0] == header_marker:
                continue
            rows.append(row)
        return rows

    @staticmethod
    def __find_detection(
        events: list[list[str]], uri: str, archive_uri_prefix: str
    ) -> list[str] | None:
        """Return the first detection events row for a file, if any.

        A row attributes to the file when its Object URI is the file itself
        or an object inside an archive stored in that file
        (``eset.archive:file://<path>/...``).  A detection carries a
        non-empty Detection field; not-scanned events leave it empty.
        """
        for row in events:
            if len(row) < 5:
                continue
            object_uri = row[1]
            if object_uri != uri and not object_uri.startswith(archive_uri_prefix):
                continue
            if row[2] != "":
                return row
        return None

    @staticmethod
    def __format_detection_details(row: list[str]) -> str:
        """Human-readable details for a detection events row.

        Columns: Time detected, Object URI, Detection, Detection Type,
        Action.
        """
        details = f"ESET detection: {row[2]}"
        if row[3]:
            details += f" ({row[3]})"
        if row[4]:
            details += f" - {row[4]}"
        return details

    @staticmethod
    def __is_not_scanned(
        not_scanned_rows: list[list[str]], events: list[list[str]], uri: str
    ) -> bool:
        """True when the engine reports the file as not scanned.

        Both the --ods-notscanned CSV and the not-scanned events (empty
        Detection field, reason in the Action column) are considered.
        """
        if any(row and row[0] == uri for row in not_scanned_rows):
            return True
        return any(len(row) >= 5 and row[1] == uri and row[2] == "" for row in events)

    def _stop_immediately(self):
        subprocess.run(["/usr/lib/saphir/bin/stop-all-scans.sh"], check=False)
        # subprocess.run(self.__lxc_cmd + cmd)

    def _get_component_version(self) -> str:
        proc = subprocess.run(
            ["/usr/lib/saphir/bin/get-eea-version.sh"], check=False, capture_output=True
        )
        if proc.returncode == 0 and proc.stdout is not None:
            return proc.stdout.decode().strip()

        return "#err"

    def _get_component_description(self) -> str:
        description = "No information"
        licence = "No licence"

        # Get information about the binary
        proc = subprocess.run(
            ["/usr/lib/saphir/bin/get-eea-description.sh"],
            check=False,
            capture_output=True,
        )
        if proc.returncode == 0 and proc.stdout is not None:
            description = proc.stdout.decode().strip()
            # return proc.stdout.decode().strip()

        # Get information about the licence
        proc = subprocess.run(
            ["/usr/lib/saphir/bin/get-eea-licence.sh"], check=False, capture_output=True
        )
        if proc.returncode == 0 and proc.stdout is not None:
            licence = proc.stdout.decode().strip()

        return f"{description}\nLicence information:\n{licence}"

    def _restart(self, domain_name: str):
        if domain_name != "saphir-av-eset":
            return

        self.component_state_changed(ComponentState.OFF)
        subprocess.run("reboot", check=False)

    #######################
    ## Private functions
    #
    def __on_usb_mountpoint_ready(self) -> None:
        """Start the ESET LXC container when the USB mount point becomes ready.

        Callback registered with the Safecor mount watcher. It runs in the
        watcher thread (at most once per mount cycle), so it must be
        thread-safe and must never raise: any failure is logged and
        swallowed so the watcher is not impacted.

        Starting the container here instead of in the package post-install
        script avoids blocking the boot runlevel: the container is started
        as soon as the USB mount point is available, whenever that happens.
        """
        self.__start_container_guarded()

    #######################
    ## Restart on USB remount (issue #172)
    #
    # Safecor's DirectMountManager restarts sshfs on /media/usb on every
    # disk event, but the LXC container bind is established once at
    # lxc-start without propagation: after a remount the container sees a
    # stale mount. The controller therefore tracks the mount generation
    # (published by DirectMountManager and wrapped by the Safecor
    # System.on_usb_remount() API) and restarts the container when the
    # generation changes, so the bind follows the host mount.
    #######################

    def __subscribe_usb_remount(self) -> None:
        """Subscribe to the USB remount events, tolerating a missing wrapper.

        The Safecor ``System.on_usb_remount()`` wrapper may not be available
        (older safecor-lib): the subscription is then skipped and the
        insurance restart covers the stale-bind scenario instead. The
        callback runs on the Safecor watcher thread, so it must never raise
        (``__on_usb_remount`` guards itself).
        """
        on_remount = getattr(System(), "on_usb_remount", None)
        if callable(on_remount):
            on_remount(self.__on_usb_remount)
        else:
            self.debug(
                "Safecor USB remount API not available: relying on the "
                "insurance restart for the container bind refresh."
            )

    def __init_bound_generation(self) -> None:
        """Initialize the bound mount generation from the Safecor API.

        0 or a missing/failed query means unknown: the first remount event
        then always triggers a restart check (issue #172).
        """
        getter = getattr(System(), "get_usb_mount_generation", None)
        if not callable(getter):
            return
        try:
            generation = getter()
        except Exception as exc:  # noqa: BLE001 - must never raise into the API thread
            self.debug(f"Could not read the USB mount generation: {exc}")
            return
        if isinstance(generation, int) and generation > 0:
            self.__bound_generation = generation
            self.debug(f"Bound USB mount generation initialized to {generation}.")

    def __on_usb_remount(self, generation: int) -> None:
        """Restart the container when the USB mount is remounted (issue #172).

        Callback registered with the Safecor remount watcher. It runs in the
        watcher thread, so it must be thread-safe and must never raise. The
        restart itself runs on a guarded Timer thread; generations received
        while a restart is in flight are coalesced (only the latest one is
        bound, with at most one extra restart per burst).
        """
        try:
            if self.__degraded:
                # Sticky degradation (review P1): no restart is re-armed
                # after the flap give-up. The bound generation is
                # re-initialized on the next API (re)ready (manual
                # intervention recovery cycle), so the event is ignored.
                self.debug(
                    f"USB remount generation {generation} ignored: the "
                    "component is degraded (restart flap give-up); manual "
                    "intervention is required."
                )
                return

            if generation == self.__bound_generation:
                self.debug(
                    f"USB remount generation {generation} already bound; ignoring."
                )
                return

            self.__remount_event_seen = True
            self.__pending_generation = generation

            if self.__restart_in_flight:
                # A restart is in flight: it coalesces this generation (or a
                # newer one) when it completes, so no extra restart is
                # scheduled here.
                self.debug(
                    f"USB remount generation {generation} received during the "
                    "container restart; it will be coalesced."
                )
                return

            self.info(
                f"USB remounted (generation {generation}): restarting the ESET "
                "LXC container to refresh the /media/usb bind."
            )
            self.__schedule(
                self.__restart_settle_delay, self.__restart_container_guarded
            )
        except Exception as exc:  # noqa: BLE001 - callback must never raise into the watcher
            self.error(f"Unexpected error while handling the USB remount event: {exc}")

    def __restart_container_guarded(self) -> None:
        """Run the container restart under the lifecycle lock, never raising.

        The restart shares the container start lock with the lazy start so
        only one lifecycle operation runs at a time: a remount event
        arriving during a start is deferred (rescheduled) instead of being
        dropped. A restart already in flight is single-flight: concurrent
        invocations are skipped because the in-flight restart coalesces the
        pending generation when it completes.
        """
        if not self.__container_start_lock.acquire(blocking=False):
            # A lifecycle operation is in progress. A pending generation
            # must never be dropped: re-arm shortly so it is processed once
            # the lock is free. An insurance restart (no pending generation)
            # is simply dropped: the in-flight operation establishes a fresh
            # bind anyway.
            if self.__pending_generation:
                self.debug(
                    "Container lifecycle operation in progress; the pending "
                    "remount generation will be retried."
                )
                self.__schedule(
                    self.__restart_lock_retry_delay, self.__restart_container_guarded
                )
            return

        try:
            self.__restart_eea_container()
        except Exception as exc:  # noqa: BLE001 - Timer thread must never crash
            self.error(
                f"Unexpected error while restarting the ESET LXC container: {exc}"
            )
            self.__restart_in_flight = False
        finally:
            self.__container_start_lock.release()

    def __restart_eea_container(self) -> None:
        """Stop then start the container so its /media/usb bind is refreshed.

        Runs under the container start lock. The component stays READY
        across the transient restart window: no component state is published
        here, only the flap-guard give-up does (honest NFR-3 failure). The
        bounded start and readiness ping machinery (issue #171) is reused
        for the start; the bound generation is rebound when the container
        reaches RUNNING again.
        """
        # Sticky degradation (review P1): never re-arm a restart after the
        # flap give-up (also covers stale timers scheduled before the
        # give-up).
        if self.__degraded:
            self.debug(
                "Container restart skipped: the component is degraded "
                "(restart flap give-up); manual intervention is required."
            )
            return

        # Nothing to do: no remount generation pending and no insurance
        # restart scheduled (e.g. a redundant scheduled restart after
        # coalescing already settled the generation).
        if not self.__pending_generation and not self.__insurance_restart_pending:
            self.debug(
                "Container restart requested but no generation pending; skipping."
            )
            return

        # Flap guard (issue #172): bounded restart burst, then give up and
        # publish non-READY so the failure is visible (manual intervention).
        now = time.monotonic()
        self.__restart_timestamps = [
            stamp
            for stamp in self.__restart_timestamps
            if now - stamp < self.__restart_window
        ]
        if len(self.__restart_timestamps) >= self.__restart_burst_max:
            self.error(
                "Giving up restarting the ESET LXC container: "
                f"{len(self.__restart_timestamps)} restarts within "
                f"{self.__restart_window:.0f}s (USB remount flapping). "
                "Manual intervention is required."
            )
            # Sticky degradation (review P1): the INTERNAL state becomes
            # ERROR too, not just the published one — otherwise a later
            # republish (DISCOVER_COMPONENTS, mount-cycle readiness check)
            # would silently mask the failure back to READY. The flag also
            # keeps the analysis gate closed and blocks every restart path
            # until the next API (re)initialization.
            self.__degraded = True
            self.component_state_changed(ComponentState.ERROR)
            self.__insurance_restart_pending = False
            self.__restart_in_flight = False
            self.__pending_generation = 0
            return

        self.__restart_timestamps.append(now)
        self.__insurance_restart_pending = False
        self.__restart_target_generation = (
            self.__pending_generation or self.__bound_generation
        )

        # Close the analysis gate for the restart window and force-stop the
        # in-flight scans: no partial verdict is published (issue #172). The
        # engine flag is cleared so the readiness ping loop re-arms and the
        # gate reopens once the container is RUNNING again.
        self.__restart_in_flight = True
        self.__scan_abort_epoch += 1
        self.__engine_ready = False

        self._stop_immediately()
        self.__stop_eea_container()
        # Reuse the bounded start + readiness ping path (issue #171).
        self.__start_eea_container()

    def __stop_eea_container(self) -> None:
        """Stop the ESET LXC container, tolerating every failure mode.

        Used by the restart-on-remount path (issue #172): the container may
        already be STOPPED/STOPPING or missing, so any lxc-stop outcome is
        tolerated and only logged. The bounded start path takes over from
        here.

        The stop is deliberately forced (-k to kill, in the container-stop.sh
        wrapper) because the lxc-stop command otherwise hangs.
        """
        try:
            result = subprocess.run(
                ["/usr/lib/saphir/bin/container-stop.sh"],
                check=False,
                capture_output=True,
                text=True,
                timeout=LXC_STOP_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            self.warn("Timed out stopping the ESET LXC container for the restart.")
            return

        if result.returncode != 0:
            self.debug(
                f"lxc-stop returned rc={result.returncode} (container already "
                "stopped or missing); continuing with the restart."
            )
        else:
            self.info("ESET LXC container stopped for the remount restart.")

        # Bounded wait so the container really leaves RUNNING/STARTING before
        # the start path runs again: a stopping container must not be mistaken
        # for a running one (issue #172).
        deadline = time.monotonic() + CONTAINER_STOP_WAIT_TIMEOUT
        while time.monotonic() < deadline:
            state = self.__get_container_state()
            if state not in ("RUNNING", "STARTING"):
                return
            time.sleep(CONTAINER_STOP_POLL_INTERVAL)
        self.warn(
            "ESET LXC container is still running after the stop wait; the "
            "start path will handle the residual state."
        )

    def __on_container_running(self) -> None:
        """Rebind the mount generation when the container reaches RUNNING.

        Called from the readiness ping loop (issue #171 machinery), so it
        must never raise. While a restart is in flight, the fresh container
        sees the current /media/usb mount: if no newer generation arrived
        during the restart, the bound generation moves to the targeted one
        and the analysis gate reopens. If a newer generation did arrive, one
        more restart is scheduled so the coalesced generation is bound too
        (the flap guard bounds the worst case).
        """
        try:
            # The container reached RUNNING: from now on, remount events are
            # handled by the event-driven path (insurance reset).
            self.__remount_event_seen = False

            if not self.__restart_in_flight:
                return

            pending = self.__pending_generation
            target = self.__restart_target_generation
            self.__restart_in_flight = False  # reopen the analysis gate

            if pending and pending != target:
                # A newer generation arrived during the restart: schedule
                # exactly one more restart; it will bind the new generation.
                self.info(
                    f"USB mount generation {pending} arrived during the "
                    "container restart: scheduling one more restart."
                )
                self.__schedule(
                    self.__restart_settle_delay, self.__restart_container_guarded
                )
            else:
                # No newer generation: the container bind matches the
                # targeted generation, settle it.
                if pending:
                    self.__bound_generation = pending
                self.__pending_generation = 0
                self.debug(
                    f"ESET LXC container restarted; bound USB mount generation "
                    f"settled to {self.__bound_generation}."
                )
        except Exception as exc:  # noqa: BLE001 - the ping thread must never crash
            self.error(
                f"Unexpected error while rebinding the USB mount generation: {exc}"
            )

    def __maybe_insurance_restart(self) -> None:
        """Schedule ONE idempotent restart when a remount event may be missed.

        The remount events are not retained: if the controller missed one
        (e.g. across an API re-ready), the container bind may be stale. When
        the container is already RUNNING and no remount event has been seen
        since the last known start, schedule one idempotent restart
        (issue #172). Runs on a Timer thread, so it must never raise.
        """
        try:
            if not self.__api_ready_seen:
                # The remount events are only subscribed to once the API is
                # ready: until then there is nothing to reconcile against.
                return
            if self.__degraded:
                # Sticky degradation (review P1): no insurance restart after
                # the flap give-up (manual intervention required).
                return
            if self.__restart_in_flight or self.__pending_generation:
                return
            if self.__remount_event_seen:
                # The event-driven path already covers the latest remount.
                return
            if self.__get_container_state() != "RUNNING":
                # Nothing running to refresh (or the state is unknown).
                return
            if self.__insurance_restart_pending:
                return
            self.debug(
                "Insurance restart: the container is RUNNING and no remount "
                "event was seen since its last start; refreshing the bind."
            )
            self.__insurance_restart_pending = True
            self.__schedule(
                self.__restart_settle_delay, self.__restart_container_guarded
            )
        except Exception as exc:  # noqa: BLE001 - Timer thread must never crash
            self.error(f"Unexpected error in the insurance restart check: {exc}")

    def __start_container_guarded(self) -> None:
        """Run the container start under the start lock, never raising.

        The start runs on the Safecor mount watcher thread or on a retry
        Timer thread, so it must never propagate an exception and must not
        run twice concurrently.
        """
        if not self.__container_start_lock.acquire(blocking=False):
            # A container start is already in progress.
            self.debug("ESET LXC container start already in progress; skipping.")
            return

        try:
            self.__start_eea_container()
        except Exception as exc:  # noqa: BLE001 - callback must never raise into the watcher
            # Defensive: the callback must never propagate an exception.
            self.error(f"Unexpected error while starting the ESET LXC container: {exc}")
        finally:
            self.__container_start_lock.release()

    @staticmethod
    def __schedule(delay: float, target) -> threading.Timer:
        """Schedule a daemon Timer so the loops never block interpreter exit."""
        timer = threading.Timer(delay, target)
        timer.daemon = True
        timer.start()
        return timer

    def __start_eea_container(self) -> None:
        """Start the ESET LXC container if it is not already running.

        The container state is checked first so the start is idempotent: a
        container that is already RUNNING or STARTING is left untouched. A
        concurrent start (race) is tolerated: if lxc-start fails but the
        container ends up RUNNING or STARTING, this is not reported as an
        error. A failed start is re-attempted a bounded number of times so a
        transient failure cannot wedge the component (issue #171).

        Whenever the container is (or becomes) RUNNING/STARTING, the bounded
        readiness ping loop is armed so the component can reach READY even
        when the container starts lazily, after the USB mount point becomes
        available (issue #171).
        """
        state = self.__get_container_state()
        if state in ("RUNNING", "STARTING"):
            self.debug(f"ESET LXC container is {state}; nothing to start.")
            self.__start_attempts = 0
            # Make sure the readiness ping loop runs so the component can
            # become READY even when the container was started elsewhere.
            self.__ping_eea()
            # Insurance restart (issue #172): the container was already
            # running when the start path ran; a remount event may have been
            # missed since its last start.
            self.__maybe_insurance_restart()
            return

        self.info("USB mount point ready: starting the ESET LXC container.")
        try:
            result = subprocess.run(
                ["/usr/lib/saphir/bin/container-start.sh"],
                check=False,
                capture_output=True,
                text=True,
                timeout=LXC_START_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            # A hung start must not block the watcher thread nor hold the
            # start lock: give up this attempt and let the bounded retry
            # chain take over.
            self.error("Timed out starting the ESET LXC container.")
            self.__schedule_start_retry()
            return

        if result.returncode == 0:
            self.info("ESET LXC container started.")
            self.__start_attempts = 0
            # The container is starting: arm the readiness ping loop so the
            # component becomes READY once the container is RUNNING.
            self.__ping_eea()
            return

        # Tolerate the race where the container was started concurrently:
        # lxc-start fails, but the container is effectively running.
        race_state = self.__get_container_state()
        if race_state in ("RUNNING", "STARTING"):
            self.debug(
                f"lxc-start failed but the container is {race_state} (race tolerated)."
            )
            self.__start_attempts = 0
            self.__ping_eea()
            return

        self.error(
            "Failed to start the ESET LXC container: "
            f"rc={result.returncode}, "
            f"stdout={result.stdout.strip()}, stderr={result.stderr.strip()}"
        )
        self.__schedule_start_retry()

    def __schedule_start_retry(self) -> None:
        """Re-attempt the container start after a transient failure.

        The retry chain is bounded (at most ``__start_max_attempts`` retries,
        ``__start_retry_delay`` seconds apart): each retry runs through the
        same lock-guarded path as the mount-watcher callback. Once the
        budget is exhausted the component stays non-READY and the failure is
        logged; it will be retried on the next component restart.
        """
        if self.__start_attempts >= self.__start_max_attempts:
            self.error(
                "Giving up starting the ESET LXC container after "
                f"{self.__start_attempts + 1} attempts."
            )
            return

        self.__start_attempts += 1
        self.debug(
            f"Retrying the ESET LXC container start "
            f"(attempt {self.__start_attempts + 1}) in {self.__start_retry_delay}s."
        )
        self.__schedule(self.__start_retry_delay, self.__start_container_guarded)

    def __get_container_state(self) -> str:
        """Return the state of the ESET LXC container, or "" if unknown.

        The state is read via the container-state.sh wrapper (an lxc-info
        pipeline); the call is bounded by a timeout so a hung command cannot
        block the caller (the Safecor mount watcher thread or a ping Timer
        thread), which must stay responsive.
        """
        try:
            result = subprocess.run(
                ["/usr/lib/saphir/bin/container-state.sh"],
                check=False,
                capture_output=True,
                text=True,
                timeout=CONTAINER_STATE_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            self.debug("Timed out reading the ESET LXC container state.")
            return ""
        if result.returncode > 0:
            return ""
        return result.stdout.strip()

    def __ping_eea(self) -> None:
        """Arm the bounded readiness ping loop (entry point, guarded).

        The loop polls the container state and marks the engine ready once
        the container is RUNNING, so the component reaches READY even when
        the container starts lazily after the USB mount point becomes
        available (issue #171). The loop is bounded (at most
        ``__ping_max_attempts`` checks) and guarded so two concurrent loops
        can never run: a second invocation while a loop is active is a
        no-op.
        """
        if self.__engine_ready:
            return

        with self.__ping_lock:
            if self.__ping_running:
                # A readiness ping loop is already active.
                return
            self.__ping_running = True
            self.__ping_attempts = 0

        self.__ping_step()

    def __ping_step(self) -> None:
        """Run one iteration of the readiness ping loop.

        Driven by the observed container state (not by the exit status of
        the container-state.sh wrapper, which reflects the awk step and is
        meaningless here):
        while the container is not RUNNING, the loop reschedules itself
        within its bounded budget.
        """
        try:
            state = self.__get_container_state()

            if state == "RUNNING":
                self.__engine_ready = True
                self.debug("ESET LXC container is RUNNING: ESET engine is ready.")
                self._notify_engine_ready()
                self.__end_ping_loop()
                # Rebind the USB mount generation after a remount restart
                # (issue #172); a no-op for the ordinary lazy start.
                self.__on_container_running()
                return

            if self.__ping_attempts >= self.__ping_max_attempts:
                self.error(
                    "ESET engine not ready: the container is still "
                    f"'{state or 'unknown'}' after {self.__ping_attempts + 1} "
                    "checks; giving up (it will be retried on the next "
                    "component restart)."
                )
                if self.__restart_in_flight:
                    # The restart could not bring the container back: reopen
                    # the analysis gate so requests fail visibly instead of
                    # being deferred forever (issue #172).
                    self.__restart_in_flight = False
                self.__end_ping_loop()
                return

            self.__ping_attempts += 1
            self.__schedule(self.__ping_interval, self.__ping_step)
        except Exception as exc:  # noqa: BLE001 - the ping thread must never crash
            self.error(f"Unexpected error in the ESET readiness ping: {exc}")
            self.__end_ping_loop()

    def __end_ping_loop(self) -> None:
        """Mark the readiness ping loop as finished (ready, gave up, failed)."""
        with self.__ping_lock:
            self.__ping_running = False

    def __translate_odscan_return(self, returncode: int) -> str:
        if returncode == 0:
            return "no error"
        elif returncode == 1:
            return "malware found"
        elif returncode == 10:
            return "imcomplete analysis"
        elif returncode == 50:
            return "malware detected"
        elif returncode == 100:
            return "general error"

        return "unknown error"
