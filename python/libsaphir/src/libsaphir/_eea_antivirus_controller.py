import json
import os
import re
import subprocess
import threading

from safecor import ComponentState, System

from libsaphir import DEVMODE, FileStatus
from libsaphir._abstract_antivirus_controller import AbstractAntivirusController

# Timeouts (seconds) for the subprocess calls made by the lazy-start logic.
# The callbacks run on threads owned by Safecor or by this controller, so a
# hung call must never block them indefinitely (issue #171).
CONTAINER_STATE_TIMEOUT = 10.0
LXC_START_TIMEOUT = 60.0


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

    def _on_api_ready(self) -> None:
        self.info("ESET antivirus controller is starting.")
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
        # Arm the bounded readiness ping loop: the component becomes READY
        # once the container is RUNNING, including when the container starts
        # lazily after the USB mount point becomes available (issue #171).
        self.__schedule(0.5, self.__ping_eea)

    def _engine_is_ready(self) -> bool:
        return self.__engine_ready

    def _analyse_file(self, filepath: str, disk: str) -> None:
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
            return

        self.info("USB mount point ready: starting the ESET LXC container.")
        try:
            result = subprocess.run(
                ["lxc-start", "-n", "saphir-container-eset"],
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

        The state is read via lxc-info; the call is bounded by a timeout so
        a hung command cannot block the caller (the Safecor mount watcher
        thread or a ping Timer thread), which must stay responsive.
        """
        cmd = "lxc-info -n saphir-container-eset | grep '^State' | awk '{print $2}'"
        try:
            result = subprocess.run(
                cmd,
                check=False,
                shell=True,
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

        Driven by the observed container state (not by the shell pipeline
        exit status, which always reflects awk and is meaningless here):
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
                return

            if self.__ping_attempts >= self.__ping_max_attempts:
                self.error(
                    "ESET engine not ready: the container is still "
                    f"'{state or 'unknown'}' after {self.__ping_attempts + 1} "
                    "checks; giving up (it will be retried on the next "
                    "component restart)."
                )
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
