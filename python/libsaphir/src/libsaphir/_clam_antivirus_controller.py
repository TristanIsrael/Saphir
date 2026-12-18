from __future__ import annotations

import os
import subprocess
import threading

from safecor import ComponentState, FileHelper

from libsaphir import FileStatus
from libsaphir._abstract_antivirus_controller import (
    AbstractAntivirusController,
    AnalysisLot,
    LotFile,
)


class ClamAntivirusController(AbstractAntivirusController):
    def __init__(self):
        super().__init__("ClamAV", "Clam Antivirus controller")
        self.__engine_ready = False
        # Scan abort epoch (issue #172, ClamAV analogue of the ESET one):
        # bumped by the force-stop path so an in-flight batch invocation
        # publishes no verdict when it is killed mid-lot.
        self.__scan_abort_epoch = 0

    def _on_api_ready(self) -> None:
        self.info("Clam antivirus controller is starting.")
        threading.Timer(0.5, self.__ping_clamd).start()

    def _engine_is_ready(self) -> bool:
        return self.__engine_ready

    def _analyse_file(self, filepath: str, disk: str) -> None:
        print("CLAMAV analyse file", disk, filepath)

        if self._get_component_state() != ComponentState.READY:
            self.error("The component is not ready.")
            return

        # Safecor v2: the file is read directly from the USB mount
        storage_filepath = f"{self._usb_mount_point}/{disk}{filepath}"

        if not os.path.exists(storage_filepath):
            errstr = f"The file {storage_filepath} does not exist or is not accessible."
            self.error(errstr)
            self.publish_result(filepath, False, errstr, disk=disk)
            self.analysis_finished(False)
            return

        self.update_status(filepath, FileStatus.FileAnalysing, 0, disk=disk)

        cmd = ["clamdscan", storage_filepath]
        proc = subprocess.run(cmd, check=False, capture_output=True)
        success = False
        details = ""
        if proc.returncode == 0:
            success = True
        elif proc.returncode == 1:
            success = False
            # Output example:
            #  /private/tmp/eicar.txt: Eicar-Signature FOUND\n\n----------- SCAN SUMMARY -----------\nInfected files: 1\nTime: 0.011 sec (0 m 0 s)\nStart Date: 2024:12:04 10:04:36\nEnd Date:   2024:12:04 10:04:36\n', stderr=b'
            if len(proc.stdout) == 0:
                self.error("Clamdscan command produced no output")
                return

            result = proc.stdout.decode().split("\n\n", 1)[0]
            details = result.split(":")[1].strip()
        elif proc.returncode == 2:
            success = False
            details = proc.stderr.decode()

        self.publish_result(filepath, success, details, disk=disk)
        self.analysis_finished(True)

    def _analyse_batch(self, lot: AnalysisLot) -> None:
        """ClamAV batch override: one clamdscan invocation per lot (issue #179).

        The base class dispatches the lot and publishes the "scanning"
        phase; this hook owns the engine call and the "log-parsing" and
        "done" phases.  clamd runs directly in the DomU saphir-av-clamav
        (no lxc-attach), so the batch invocation reuses the same machinery
        as the per-file path with N path arguments instead of one:
        ``clamdscan --no-summary <path1> ... <pathN>``.  A lot holds at
        most 64 files, about 7% of the DomU ARG_MAX, so direct arguments are
        used — no ``--file-list`` staging.

        Verdict attribution: with ``--no-summary`` the stdout carries one
        line per scanned path — ``<path>: OK`` for a clean file,
        ``<path>: <Signature> FOUND`` for a detection — so verdicts are
        path-qualified and the return code only distinguishes all-clean (0),
        detection (1) and error (2).  A mixed lot IS fully scanned and every
        file reported, even when a detection occurs.

        A fingerprint mismatch excludes that file from the engine call (a
        ``fingerprint_error`` result is published for it) and the lot
        continues with the remaining files (§3.7).  Files the engine leaves
        without a verdict (no line in the output) publish no per-file
        result: they are counted as ``not_scanned`` and the GUI reconciles
        them as ``FileAnalysisError`` at "done" time, exactly like the ESET
        override.

        As in the per-file path, a force-stop (``killall -9 clamdscan``
        through ``_stop_immediately``) bumps the scan abort epoch: a lot
        whose invocation observed the epoch change publishes NO verdict
        (issue #172); only the terminal "done" event closes the lot
        lifecycle.
        """
        abort_epoch = self.__scan_abort_epoch

        # NFR-1 integrity filter, mirroring the ESET override and the
        # base-class __scan_lot_file.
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

        # One clamdscan invocation over the remaining paths, reusing the
        # per-file DomU invocation machinery (direct subprocess, no
        # container attach) with N paths instead of one.
        proc = subprocess.run(
            [
                "clamdscan",
                "--no-summary",
                *[
                    f"{self._usb_mount_point}/{lot.disk}{lotfile.path}"
                    for lotfile in scannable
                ],
            ],
            check=False,
            capture_output=True,
        )

        if self.__scan_abort_epoch != abort_epoch:
            # The force-stop (killall -9 clamdscan through _stop_immediately)
            # killed the batch invocation mid-lot: publish NO verdict, a
            # partial verdict must never surface (issue #172).  The terminal
            # "done" event still closes the lot lifecycle; recovery relies on
            # the GUI hold/resume mechanism.
            self.debug(f"Lot {lot.lot_id} scan was force-stopped; no result published.")
            self._publish_lot_status(
                lot,
                "done",
                **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
            )
            return

        if proc.returncode not in (0, 1):
            # rc=2 (engine error) or a failed invocation (e.g. clamdscan
            # missing): no verdict can be attributed.  The files are counted
            # as not scanned without a per-file result; the GUI reconciles
            # them as FileAnalysisError at "done" time.
            self.error(
                f"Lot {lot.lot_id}: clamdscan failed (rc={proc.returncode}): "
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
        self.__publish_batch_verdicts(lot, scannable, proc.stdout)

    @staticmethod
    def __decode_output(output: bytes | None) -> str:
        """Decode subprocess output to a stripped string ("" when empty)."""
        if not output:
            return ""
        return output.decode(errors="replace").strip()

    def __add_lot_not_scanned(self, lot: AnalysisLot, count: int) -> None:
        """Accumulate verdict-less files in the lot counters.

        Files the engine could not scan (or that never appeared in the
        output) publish no per-file result — the GUI reconciles them as
        ``FileAnalysisError`` at "done" time — but protocol §3.4 counts them
        in the ``not_scanned`` counter, so they are added here exactly like
        the base-class fallback does for a raising file.
        """
        with self._AbstractAntivirusController__lot_counters_lock:
            counters = self._AbstractAntivirusController__lot_counters.setdefault(
                lot.lot_id, {"scanned": 0, "detected": 0, "not_scanned": 0}
            )
            counters["not_scanned"] += count

    def __publish_batch_verdicts(
        self, lot: AnalysisLot, scannable: list[LotFile], stdout: bytes | None
    ) -> None:
        """Publish the lot's per-file verdicts from the clamdscan output.

        With ``--no-summary`` the stdout carries one line per scanned path:
        ``<path>: OK`` for a clean file and ``<path>: <Signature> FOUND``
        for a detection.  Attribution is path-qualified: a file is only
        declared clean or infected when its own line is present.  A lot file
        without a line in the output publishes NO per-file result — it is
        counted as ``not_scanned`` and the GUI reconciles it as
        ``FileAnalysisError`` at "done" time, exactly like the ESET override.
        """
        lines = self.__decode_output(stdout).splitlines()
        not_scanned_count = 0
        for lotfile in scannable:
            storage_path = f"{self._usb_mount_point}/{lot.disk}{lotfile.path}"
            line = self.__find_result_line(lines, storage_path)
            if line is None:
                # The engine left this file without a verdict: no per-file
                # result, the GUI reconciles it as FileAnalysisError at
                # "done" time.
                not_scanned_count += 1
                continue
            # The line carries the "<path>: " prefix we matched on.
            result = line[len(storage_path) + 2 :]
            if result == "OK":
                self.update_status(
                    lotfile.path, FileStatus.FileClean, 100, disk=lot.disk
                )
                self.publish_result(
                    lotfile.path, True, "No threat detected", disk=lot.disk
                )
            elif result.endswith(" FOUND"):
                signature = result[: -len(" FOUND")].strip()
                details = f"ClamAV detection: {signature}"
                self.update_status(
                    lotfile.path, FileStatus.FileInfected, 100, disk=lot.disk
                )
                self.publish_result(lotfile.path, False, details, disk=lot.disk)
            else:
                # Unexpected line shape (e.g. an engine error line): the
                # file cannot be safely attributed, fall back to not-scanned
                # accounting.
                self.error(f"Lot {lot.lot_id}: unexpected clamdscan line: {line!r}")
                not_scanned_count += 1

        if not_scanned_count:
            self.__add_lot_not_scanned(lot, not_scanned_count)

        self._publish_lot_status(
            lot,
            "done",
            **self._AbstractAntivirusController__take_lot_counters(lot.lot_id),
        )

    @staticmethod
    def __find_result_line(lines: list[str], storage_path: str) -> str | None:
        """Return the clamdscan output line attributed to a path, if any.

        clamdscan echoes the path exactly as passed on the command line, so
        the line is matched by the exact ``"<path>: "`` prefix.  A path can
        never be confused with another one: ``/a.txt`` does not match the
        line of ``/a.txt.bak`` (the prefixes differ before the verdict).
        """
        prefix = f"{storage_path}: "
        for line in lines:
            if line.startswith(prefix):
                return line
        return None

    def _stop_immediately(self):
        # The force-stop kills the client process but clamd survives (PING
        # still OK).  Bump the abort epoch so an in-flight batch invocation
        # publishes no verdict (issue #172, ClamAV analogue of the ESET
        # restart epoch).
        self.__scan_abort_epoch += 1
        subprocess.run(["killall", "-9", "clamdscan"], check=False)

    def _get_component_version(self) -> str:
        proc = subprocess.run(
            ["clamscan", "--version"], check=False, capture_output=True
        )
        if proc.returncode == 0:
            return proc.stdout.decode().strip()
        else:
            return "#err"

    def _get_component_description(self) -> str:
        proc = subprocess.run(
            "clamconf | sed -n '/Software settings/,$p'",
            check=False,
            capture_output=True,
            shell=True,
        )
        if proc.returncode == 0:
            return proc.stdout.decode().strip()
        else:
            return "#err"

    def _restart(self, domain_name: str):
        if domain_name != "saphir-av-clamav":
            return

        self.component_state_changed(ComponentState.OFF)
        subprocess.run("reboot", check=False)

    #######################
    ## Private functions
    #
    def __ping_clamd(self):

        cmd = ["clamdscan", "--ping", "1"]
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if proc.returncode > 0:
            threading.Timer(0.5, self.__ping_clamd).start()
        else:
            self.__engine_ready = True
            self._notify_engine_ready()
