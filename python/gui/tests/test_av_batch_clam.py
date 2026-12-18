"""Unit tests for the ClamAV batch-override of ``_analyse_batch`` (issue #179).

The ClamAV controller scans a whole lot with ONE ``clamdscan --no-summary``
invocation over the DomU (saphir-av-clamav) and attributes the per-file
verdicts from the stdout lines: ``<path>: OK`` for a clean file,
``<path>: <Signature> FOUND`` for a detection.  The return code only
distinguishes all-clean (0), detection (1) and error (2); a mixed lot is
fully scanned and every file reported even when a detection occurs.

The contract covered here is:

- NFR-1 integrity filter: a fingerprint mismatch excludes that file (a
  ``fingerprint_error`` result is published for it) and the lot continues
  with the remaining files; when every file is excluded the engine is not
  invoked at all;
- one ``clamdscan --no-summary`` call per lot carrying every remaining
  storage path as direct arguments (no ``--file-list`` staging);
- verdict attribution is path-qualified: a detection line marks the file
  infected (with the signature in the details), an OK line marks it clean,
  a file without a line in the output counts as ``not_scanned`` without any
  per-file result (the GUI reconciles it as ``FileAnalysisError`` at "done"
  time, exactly like the ESET override);
- an engine failure (rc=2 or unparsable output) counts the scannable files
  as ``not_scanned`` without per-file results;
- an epoch change observed during the scan (force-stop via
  ``killall -9 clamdscan``, issue #172) publishes NO verdict: only the
  terminal "done" event closes the lot;
- the per-file ``saphir/analysis/request`` path is unchanged: it still runs
  a single-path ``clamdscan <path>`` invocation.

``subprocess.run``, the Safecor ``Api`` and the fingerprint helper are
mocked: no appliance, broker or media is involved.
"""

import subprocess
import unittest
from unittest.mock import patch

from libsaphir import AnalysisLot, FileStatus, LotFile
from libsaphir._clam_antivirus_controller import ClamAntivirusController

CLAM_MODULE = "libsaphir._clam_antivirus_controller"


def _proc(returncode: int, stdout: bytes = b"", stderr: bytes = b""):
    """Build a binary-mode CompletedProcess for the fake runner."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _ok_output(paths):
    """Build the clamdscan --no-summary stdout for all-clean paths."""
    return "".join(f"{path}: OK\n" for path in paths).encode()


class _ClamBatchTestCase(unittest.TestCase):
    """Scaffolding: mocked Api/subprocess/fingerprint + fake engine.

    The batch hook runs synchronously through a helper that mirrors the
    base-class ``__run_lot`` thread lifecycle (thread-local lot context,
    "scanning" phase, terminal cleanup) without any real thread.
    """

    def setUp(self):
        self.run_patch = patch(f"{CLAM_MODULE}.subprocess.run")
        self.mock_run = self.run_patch.start()
        self.fp_patch = patch(f"{CLAM_MODULE}.FileHelper.calculate_fingerprint")
        self.mock_fp = self.fp_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.mock_api = self.api_patch.start()

        # Fake engine state consumed by _fake_run.
        self.clamd_calls = []
        self.killall_calls = []
        self.clam_rc = 0
        # None: the fake engine answers with an OK line per given path.
        self.clam_stdout = None
        self.clam_stderr = b""
        self.on_clamd = None
        self.file_fingerprints = {}
        self.mock_run.side_effect = self._fake_run
        self.mock_fp.side_effect = lambda path: self.file_fingerprints.get(path, "")

        self.controller = ClamAntivirusController()
        self.controller._usb_mount_point = "/media/usb"

    def tearDown(self):
        self.api_patch.stop()
        self.fp_patch.stop()
        self.run_patch.stop()

    def _fake_run(self, args, **kwargs):
        cmd = [str(arg) for arg in args]
        if cmd and cmd[0] == "clamdscan" and "--ping" not in cmd:
            self.clamd_calls.append(cmd)
            if self.on_clamd is not None:
                self.on_clamd()
            stdout = self.clam_stdout
            if stdout is None:
                stdout = _ok_output(cmd[2:])
            return _proc(self.clam_rc, stdout, self.clam_stderr)
        if cmd and cmd[0] == "killall":
            self.killall_calls.append(cmd)
            return _proc(0)
        return _proc(0)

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

    def _done(self):
        return next(p for p in self._statuses() if p.get("phase") == "done")


class TestClamBatchInvocation(_ClamBatchTestCase):
    """One clamdscan call per lot; verdicts and counters on the happy path."""

    def test_single_clamdscan_call_with_all_paths_and_additive_identity(self):
        lot = self._lot(["/a.txt", "/sub/b.txt", "/c.txt"])
        self._run_lot(lot)

        self.assertEqual(len(self.clamd_calls), 1)
        self.assertEqual(
            self.clamd_calls[0],
            [
                "clamdscan",
                "--no-summary",
                "/media/usb/TestDisk/a.txt",
                "/media/usb/TestDisk/sub/b.txt",
                "/media/usb/TestDisk/c.txt",
            ],
        )
        # Every clean file gets a result carrying the lot identity.
        responses = self._responses()
        self.assertEqual(len(responses), 3)
        self.assertTrue(all(p["success"] for p in responses))
        self.assertTrue(all(p["run_id"] == "run-1" for p in responses))
        self.assertTrue(all(p["lot_id"] == "lot-1" for p in responses))
        self.assertEqual(self._phases(), ["scanning", "log-parsing", "done"])
        done = self._done()
        # Additive counters on the terminal status event (protocol §3.4).
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (3, 0, 0)
        )
        # No FileAnalysing is emitted from the batch path (verdict-only).
        file_statuses = [p for p in self._statuses() if "status" in p]
        self.assertEqual(len(file_statuses), 3)
        self.assertTrue(
            all(p["status"] == FileStatus.FileClean.value for p in file_statuses)
        )


class TestClamBatchVerdicts(_ClamBatchTestCase):
    """Path-qualified verdict attribution from the clamdscan stdout."""

    def test_mixed_lot_detection_and_clean_attribution(self):
        # Probe T4: a mixed lot is fully scanned even with a detection:
        # rc=1 with 63 OK lines + exactly 1 FOUND line.
        self.clam_rc = 1
        self.clam_stdout = (
            _ok_output(["/media/usb/TestDisk/clean.txt"])
            + b"/media/usb/TestDisk/infected.txt: Eicar-Test-Signature FOUND\n"
            + _ok_output(["/media/usb/TestDisk/other.txt"])
        )
        self._run_lot(self._lot(["/clean.txt", "/infected.txt", "/other.txt"]))

        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(
            sorted(responses), ["/clean.txt", "/infected.txt", "/other.txt"]
        )
        self.assertTrue(responses["/clean.txt"]["success"])
        self.assertTrue(responses["/other.txt"]["success"])
        self.assertFalse(responses["/infected.txt"]["success"])
        self.assertIn("Eicar-Test-Signature", responses["/infected.txt"]["details"])

        statuses = {p["filepath"]: p for p in self._statuses() if "status" in p}
        self.assertEqual(statuses["/clean.txt"]["status"], FileStatus.FileClean.value)
        self.assertEqual(statuses["/other.txt"]["status"], FileStatus.FileClean.value)
        self.assertEqual(
            statuses["/infected.txt"]["status"], FileStatus.FileInfected.value
        )

        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (3, 1, 0)
        )

    def test_missing_line_counts_not_scanned_without_result(self):
        # One of the two files has no line in the output (engine glitch):
        # no per-file result, the file is reconciled by the GUI at "done".
        self.clam_rc = 1
        self.clam_stdout = _ok_output(["/media/usb/TestDisk/a.txt"])
        self._run_lot(self._lot(["/a.txt", "/ghost.txt"]))

        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(sorted(responses), ["/a.txt"])
        statuses = {p["filepath"] for p in self._statuses() if "status" in p}
        self.assertEqual(statuses, {"/a.txt"})
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (1, 0, 1)
        )

    def test_unexpected_line_shape_counts_not_scanned(self):
        self.clam_stdout = (
            _ok_output(["/media/usb/TestDisk/a.txt"])
            + b"/media/usb/TestDisk/b.txt: ERROR\n"
        )
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        responses = {p["filepath"]: p for p in self._responses()}
        self.assertEqual(sorted(responses), ["/a.txt"])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (1, 0, 1)
        )


class TestClamBatchFailures(_ClamBatchTestCase):
    """Engine failure paths: whole lot not_scanned, no per-file results."""

    def test_rc2_counts_whole_lot_not_scanned(self):
        self.clam_rc = 2
        self.clam_stderr = b"LibClamAV Error: can't open: Permission denied\n"
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 2)
        )

    def test_missing_binary_counts_whole_lot_not_scanned(self):
        # Failed invocation (e.g. rc=127, clamdscan not found): no verdict.
        self.clam_rc = 127
        self.clam_stderr = b"/bin/sh: clamdscan: command not found\n"
        self._run_lot(self._lot(["/a.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 1)
        )

    def test_failure_without_output_counts_not_scanned(self):
        # rc=2 with empty stdout/stderr: the error message degrades to ""
        # but the accounting is the same — whole lot not_scanned.
        self.clam_rc = 2
        self.clam_stdout = b""
        self.clam_stderr = b""
        self._run_lot(self._lot(["/a.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertTrue(self.mock_api.return_value.error.called)
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 1)
        )


class TestClamBatchIntegrity(_ClamBatchTestCase):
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
        # The lot continues: clamdscan only carries the remaining path.
        self.assertEqual(len(self.clamd_calls), 1)
        self.assertEqual(self.clamd_calls[0][-1], "/media/usb/TestDisk/good.txt")
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (1, 0, 1)
        )

    def test_all_files_excluded_skips_clamdscan(self):
        self.file_fingerprints.update(
            {"/media/usb/TestDisk/a.txt": "fp-a", "/media/usb/TestDisk/b.txt": "fp-b"}
        )
        lot = self._lot(
            ["/a.txt", "/b.txt"],
            fingerprints={"/a.txt": "expected-a", "/b.txt": "expected-b"},
        )
        self._run_lot(lot)

        self.assertEqual(self.clamd_calls, [])
        self.assertEqual(len(self._responses()), 2)
        self.assertTrue(all(p["fingerprint_error"] for p in self._responses()))
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 2)
        )


class TestClamBatchEpochAndStop(_ClamBatchTestCase):
    """Issue #172: a force-stopped lot publishes no verdict."""

    def test_epoch_change_publishes_no_verdict(self):
        # The force-stop (killall -9 clamdscan) bumped the epoch observed
        # after the invocation: no verdict may surface.
        self.on_clamd = lambda: setattr(
            self.controller,
            "_ClamAntivirusController__scan_abort_epoch",
            self.controller._ClamAntivirusController__scan_abort_epoch + 1,
        )
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self._responses(), [])
        self.assertEqual(self._phases(), ["scanning", "done"])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 0)
        )

    def test_stop_immediately_uses_killall_and_yields_no_verdict(self):
        # A stop during the lot scan goes through the existing killall
        # mechanism and bumps the abort epoch: the lot ends without verdicts.
        self.on_clamd = self.controller._stop_immediately
        self._run_lot(self._lot(["/a.txt", "/b.txt"]))

        self.assertEqual(self.killall_calls, [["killall", "-9", "clamdscan"]])
        self.assertEqual(self._responses(), [])
        self.assertEqual(self._phases(), ["scanning", "done"])
        done = self._done()
        self.assertEqual(
            (done["scanned"], done["detected"], done["not_scanned"]), (0, 0, 0)
        )


class TestClamPerFilePath(_ClamBatchTestCase):
    """The per-file request path (Q-A1) is unchanged by the batch override."""

    def test_per_file_scan_still_uses_single_path_invocation(self):
        from safecor import ComponentState

        self.controller._AbstractAntivirusController__state = ComponentState.READY
        with patch(f"{CLAM_MODULE}.os.path.exists", return_value=True):
            self.controller._analyse_file("/a.txt", "TestDisk")

        self.assertEqual(self.clamd_calls, [["clamdscan", "/media/usb/TestDisk/a.txt"]])
        responses = self._responses()
        self.assertEqual(len(responses), 1)
        self.assertTrue(responses[0]["success"])
        self.assertEqual(responses[0]["filepath"], "/a.txt")


if __name__ == "__main__":
    unittest.main()
