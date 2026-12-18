"""Unit tests for the ESET batch-override of ``_analyse_batch`` (issue #179).

The EEA controller scans a whole lot with ONE ``odscan`` invocation and
attributes the per-file verdicts from a single ``lslog`` parse of the ods
log (ADR 0020).  odscan only prints the JSON session header on stdout
(finding T6), so the verdicts never come from the return code or stdout.

The contract covered here is:

- NFR-1 integrity filter: a fingerprint mismatch excludes that file (a
  ``fingerprint_error`` result is published for it) and the lot continues
  with the remaining files; when every file is excluded the engine is not
  invoked at all;
- one ``lxc-attach`` + ``odscan`` call per lot carrying every remaining
  storage path, with the ``@In-depth scan`` profile;
- an epoch change observed during the scan (container restart / USB remount,
  issue #172) publishes NO verdict: only the terminal "done" event closes
  the lot;
- an odscan failure (no parsable session header, e.g. rc=100) counts the
  scannable files as ``not_scanned`` without per-file results (the GUI
  reconciles them as ``FileAnalysisError`` at "done" time);
- verdict attribution from the lslog CSVs (findings T1/T6): a detection
  events row (the file itself or an object inside an archive stored in it)
  marks the file detected, a not-scanned row/event marks it not scanned
  (no per-file result), any remaining file is scanned clean;
- a failed events/not-scanned lslog query attributes no verdict at all
  (a missing events CSV would publish detected files as clean).

``subprocess.run``, the Safecor ``Api``, ``System`` and the fingerprint
helper are mocked: no container, broker or media is involved.
"""

import subprocess
import unittest
from unittest.mock import patch

from libsaphir import AnalysisLot, FileStatus, LotFile
from libsaphir._eea_antivirus_controller import (
    ESET_CONTAINER_NAME,
    LSLOG_BIN,
    ODSCAN_BIN,
    ODSCAN_PROFILE,
    EeaAntivirusController,
)

EEA_MODULE = "libsaphir._eea_antivirus_controller"
LOG_NAME = "ndlz5DJsG"
ODSCAN_STDOUT = b'{\n "type":0,\n "session_id":1803,\n "log_name":"ndlz5DJsG"\n}\n'
EVENTS_HEADER = "Time detected,Object URI,Detection,Detection Type,Action"
NOTSCANNED_HEADER = "Object URI,Reason"


def _proc(returncode: int, stdout: bytes = b"", stderr: bytes = b""):
    """Build a binary-mode CompletedProcess for the fake runner."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


class _EeaBatchTestCase(unittest.TestCase):
    """Scaffolding: mocked Api/System/subprocess/fingerprint + fake engine.

    The batch hook runs synchronously through a helper that mirrors the
    base-class ``__run_lot`` thread lifecycle (thread-local lot context,
    "scanning" phase, terminal cleanup) without any real thread.
    """

    def setUp(self):
        self.system_patch = patch(f"{EEA_MODULE}.System")
        self.system_patch.start()
        self.run_patch = patch(f"{EEA_MODULE}.subprocess.run")
        self.mock_run = self.run_patch.start()
        self.fp_patch = patch(f"{EEA_MODULE}.FileHelper.calculate_fingerprint")
        self.mock_fp = self.fp_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.mock_api = self.api_patch.start()

        # Fake engine state consumed by _fake_run.
        self.odscan_calls = []
        self.lslog_calls = []
        self.odscan_rc = 0
        self.odscan_stdout = ODSCAN_STDOUT
        self.odscan_stderr = b""
        self.on_odscan = None
        self.file_fingerprints = {}
        self.lslog_results = {
            "summary": (0, b"Scanned: 2\x1b[0m\n", b""),
            "events": (0, EVENTS_HEADER.encode() + b"\n", b""),
            "notscanned": (0, NOTSCANNED_HEADER.encode() + b"\n", b""),
        }
        self.mock_run.side_effect = self._fake_run
        self.mock_fp.side_effect = lambda path: self.file_fingerprints.get(path, "")

        self.controller = EeaAntivirusController()
        self.controller._usb_mount_point = "/media/usb"

    def tearDown(self):
        self.api_patch.stop()
        self.fp_patch.stop()
        self.run_patch.stop()
        self.system_patch.stop()

    def _fake_run(self, args, **kwargs):
        cmd = [str(arg) for arg in args]
        if ODSCAN_BIN in cmd:
            self.odscan_calls.append(cmd)
            if self.on_odscan is not None:
                self.on_odscan()
            return _proc(self.odscan_rc, self.odscan_stdout, self.odscan_stderr)
        query = cmd[-1]
        self.lslog_calls.append(cmd)
        if "--ods-details" in query:
            kind = "summary"
        elif "--ods-events" in query:
            kind = "events"
        else:
            kind = "notscanned"
        return _proc(*self.lslog_results[kind])

    def _lot(self, paths, lot_id="lot-1", fingerprints=None) -> AnalysisLot:
        fingerprints = fingerprints or {}
        return AnalysisLot(
            run_id="run-1",
            lot_id=lot_id,
            disk="TestDisk",
            files=[
                LotFile(path=path, fingerprint=fingerprints.get(path, ""))
                for path in paths
            ],
        )

    def _run_lot(self, lot: AnalysisLot) -> None:
        """Run the hook the way the base-class lot thread does."""
        context = self.controller._AbstractAntivirusController__lot_context
        context.lot = lot
        try:
            self.controller._publish_lot_status(lot, "scanning")
            self.controller._analyse_batch(lot)
        finally:
            context.lot = None

    def _published(self, topic: str):
        return [
            call.args[1]
            for call in self.mock_api.return_value.publish.call_args_list
            if call.args[0] == topic
        ]

    def _responses(self):
        return self._published("saphir/analysis/response")

    def _statuses(self):
        return self._published("saphir/analysis/status")

    def _phases(self):
        return [p["phase"] for p in self._statuses() if "phase" in p]

    def _lslog_queries(self):
        return [" ".join(cmd) for cmd in self.lslog_calls]

    def _done(self):
        return next(p for p in self._statuses() if p.get("phase") == "done")


class TestEeaBatchIntegrity(_EeaBatchTestCase):
    """NFR-1 integrity filter: mismatch excludes the file, lot continues."""

    def test_mismatch_excludes_file_and_lot_continues(self):
        self.file_fingerprints["/media/usb/TestDisk/bad.txt"] = "actual-fp"
        lot = self._lot(
            ["/good.txt", "/bad.txt"],
            fingerprints={"/good.txt": "ok-fp", "/bad.txt": "expected-fp"},
        )
        self._run_lot(lot)

        # The mismatched file is excluded with a fingerprint_error result;
        # the continuing file is scanned and comes back clean.
        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(sorted(responses), ["/bad.txt", "/good.txt"])
        self.assertTrue(responses["/bad.txt"]["fingerprint_error"])
        self.assertTrue(responses["/good.txt"]["success"])
        self.assertTrue(self.mock_api.return_value.error.called)
        # The lot continues: odscan only carries the remaining path.
        self.assertEqual(len(self.odscan_calls), 1)
        self.assertEqual(self.odscan_calls[0][-1], "/media/usb/TestDisk/good.txt")
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (1, 0, 1)
        )

    def test_all_files_excluded_skips_odscan(self):
        self.file_fingerprints.update(
            {"/media/usb/TestDisk/a.txt": "fp-a", "/media/usb/TestDisk/b.txt": "fp-b"}
        )
        lot = self._lot(
            ["/a.txt", "/b.txt"],
            fingerprints={"/a.txt": "expected-a", "/b.txt": "expected-b"},
        )
        self._run_lot(lot)

        self.assertEqual(self.odscan_calls, [])
        self.assertEqual(self.lslog_calls, [])
        self.assertEqual(len(self._responses()), 2)
        self.assertTrue(all(p["fingerprint_error"] for p in self._responses()))
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 2)
        )


class TestEeaBatchOdscanInvocation(_EeaBatchTestCase):
    """One odscan call per lot; epoch and failure paths publish no verdict."""

    def test_single_odscan_call_with_all_paths(self):
        lot = self._lot(["/a.txt", "/sub/b.txt", "/c.txt"])
        self._run_lot(lot)

        self.assertEqual(len(self.odscan_calls), 1)
        self.assertEqual(
            self.odscan_calls[0],
            [
                "lxc-attach",
                "-n",
                ESET_CONTAINER_NAME,
                "--",
                ODSCAN_BIN,
                "-s",
                f"--profile={ODSCAN_PROFILE}",
                "--show-scan-info",
                "/media/usb/TestDisk/a.txt",
                "/media/usb/TestDisk/sub/b.txt",
                "/media/usb/TestDisk/c.txt",
            ],
        )
        # Verdicts come from the ods log, never from odscan's stdout: the
        # three lslog queries run inside the container against sbin/lslog.
        queries = self._lslog_queries()
        self.assertEqual(len(queries), 3)
        self.assertTrue(all(LSLOG_BIN in query for query in queries))
        self.assertTrue(all(ESET_CONTAINER_NAME in query for query in queries))
        joined = "\n".join(queries)
        self.assertIn(f"--ods-details={LOG_NAME}", joined)
        self.assertIn(f"--ods-events={LOG_NAME}", joined)
        self.assertIn(f"--ods-notscanned={LOG_NAME}", joined)
        # Every clean file gets a result carrying the lot identity.
        responses = self._responses()
        self.assertEqual(len(responses), 3)
        self.assertTrue(all(p["success"] for p in responses))
        self.assertTrue(all(p["run_id"] == "run-1" for p in responses))
        self.assertTrue(all(p["lot_id"] == "lot-1" for p in responses))
        self.assertEqual(self._phases(), ["scanning", "log-parsing", "done"])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (3, 0, 0)
        )

    def test_epoch_change_publishes_no_verdict(self):
        # The container restart (USB remount) force-stopped the scan: the
        # epoch observed after odscan changed, so no verdict may surface.
        self.on_odscan = lambda: setattr(
            self.controller,
            "_EeaAntivirusController__scan_abort_epoch",
            self.controller._EeaAntivirusController__scan_abort_epoch + 1,
        )
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertEqual(self.lslog_calls, [])
        self.assertEqual(self._phases(), ["scanning", "done"])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 0)
        )

    def test_odscan_failure_counts_not_scanned(self):
        # rc=100 with no session header on stdout: no log exists, so no
        # verdict can be attributed (finding T1).
        self.odscan_rc = 100
        self.odscan_stdout = b""
        self.odscan_stderr = b"ESET Endpoint Antivirus Error: engine failure\n"
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertEqual(self.lslog_calls, [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 2)
        )

    def test_unparsable_stdout_counts_not_scanned(self):
        self.odscan_stdout = b"not a json session header"
        self._run_lot(self._lot(["/a.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertEqual(self.lslog_calls, [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 1)
        )


class TestEeaBatchVerdicts(_EeaBatchTestCase):
    """Verdict attribution from the single lslog parse (findings T1/T6)."""

    def test_clean_detected_notscanned_mix(self):
        self.lslog_results["events"] = (
            0,
            (
                EVENTS_HEADER + "\n"
                "\n"  # blank line: skipped by the CSV parser
                "short,row\n"  # malformed row (< 5 columns): skipped
                "12/18/26 13:17:39,file:///media/usb/TestDisk/infected.txt,"
                "Eicar,Test file,Cleaned by deleting\n"
            ).encode(),
            b"",
        )
        self.lslog_results["notscanned"] = (
            0,
            (
                NOTSCANNED_HEADER + "\n"
                "file:///media/usb/TestDisk/damaged.txt,"
                "Archive damaged - the file could not be extracted.\n"
            ).encode(),
            b"",
        )
        self._run_lot(self._lot(["/clean.txt", "/infected.txt", "/damaged.txt"]))

        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(sorted(responses), ["/clean.txt", "/infected.txt"])
        self.assertTrue(responses["/clean.txt"]["success"])
        self.assertEqual(responses["/clean.txt"]["details"], "No threat detected")
        self.assertFalse(responses["/infected.txt"]["success"])
        self.assertIn("Eicar", responses["/infected.txt"]["details"])
        self.assertIn("Cleaned by deleting", responses["/infected.txt"]["details"])

        statuses = {p["filepath"]: p for p in self._statuses() if "status" in p}
        self.assertEqual(statuses["/clean.txt"]["status"], FileStatus.FileClean.value)
        self.assertEqual(
            statuses["/infected.txt"]["status"], FileStatus.FileInfected.value
        )
        self.assertNotIn("/damaged.txt", statuses)

        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (2, 1, 1)
        )

    def test_detection_inside_archive_attributes_to_container_file(self):
        self.lslog_results["events"] = (
            0,
            (
                EVENTS_HEADER + "\n"
                "12/18/26 13:17:39,eset.archive:file:///media/usb/TestDisk/"
                "archive.zip/member.exe,Eicar,Test file,Cleaned by deleting\n"
            ).encode(),
            b"",
        )
        self._run_lot(self._lot(["/archive.zip", "/plain.txt"]))

        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(sorted(responses), ["/archive.zip", "/plain.txt"])
        self.assertFalse(responses["/archive.zip"]["success"])
        self.assertTrue(responses["/plain.txt"]["success"])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (2, 1, 0)
        )

    def test_notscanned_event_row_in_events_csv(self):
        # A not-scanned event in the events CSV (empty Detection field,
        # reason in Action) counts as not scanned even without a
        # --ods-notscanned row.
        self.lslog_results["events"] = (
            0,
            (
                EVENTS_HEADER + "\n"
                "12/18/26 13:11:46,file:///media/usb/TestDisk/locked.txt,,,"
                "Unable to scan - damaged or encrypted content\n"
            ).encode(),
            b"",
        )
        self._run_lot(self._lot(["/locked.txt"]))

        self.assertEqual(self._responses(), [])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 1)
        )

    def test_lslog_query_failure_publishes_no_verdict(self):
        # The events query fails: attributing verdicts from the not-scanned
        # CSV alone would publish detected files as clean, so the whole lot
        # falls back to not-scanned accounting.
        self.lslog_results["events"] = (1, b"", b"lslog: log not found")
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 2)
        )


if __name__ == "__main__":
    unittest.main()
