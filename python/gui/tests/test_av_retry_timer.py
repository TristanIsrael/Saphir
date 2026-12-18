"""Unit tests for the dispatch retry timer in the AV controller (issue #176).

The base controller retries a blocked dispatch (workers saturated, run
stopped or analysis gate closed) with a ``threading.Timer``.  Before the
fix every missed call spawned an independent, never-cancelled retry chain,
which exploded into thousands of threads on the appliance.  The contract
now is:

- at most ONE pending retry timer per controller, race-free (the handle is
  set and cleared under ``__workers_lock``);
- the timer is a daemon and reschedules itself through a dedicated callback
  so the chain stays alive as long as files are queued;
- an empty queue needs no retry (every enqueue path dispatches directly),
  so the chain settles once the queue drains or the run is stopped.

``threading.Timer`` is replaced by a deterministic fake that records every
creation and can be fired manually: no real wall-clock delay is involved.
"""

import time
import unittest
from unittest.mock import patch

from libsaphir import TOPIC_ANALYSIS, AbstractAntivirusController
from safecor import ComponentState


class FakeTimer:
    """Deterministic stand-in for ``threading.Timer``.

    ``fire()`` simulates the expiry and invokes the callback synchronously,
    so the retry chain never depends on real delays.
    """

    def __init__(self, interval, function=None, args=(), kwargs=None):
        self.interval = interval
        self.function = function
        self.args = args
        self.kwargs = kwargs if kwargs is not None else {}
        self.daemon = False
        self.started = False
        self.fired = False

    def start(self):
        self.started = True

    def fire(self):
        """Simulate the timer expiry: invoke the callback once."""
        self.fired = True
        if self.function is not None:
            self.function(*self.args, **self.kwargs)


class _TimerRecorder:
    """Callable replacing ``threading.Timer`` that records every creation."""

    def __init__(self):
        self.timers = []

    def __call__(self, interval, function=None, args=(), kwargs=None):
        timer = FakeTimer(interval, function, args, kwargs)
        self.timers.append(timer)
        return timer


class FakeAVController(AbstractAntivirusController):
    """Minimal concrete AV controller that records analyzed files.

    ``_analyse_file`` finishes the analysis immediately (like a real engine
    once the scan completed), so dispatch chains can be observed without
    waiting on any engine.
    """

    def __init__(self):
        super().__init__("RetryTestAV", "test antivirus", max_workers=1)
        self.analysed = []

    def _on_api_ready(self) -> None:
        pass

    def _get_component_state(self):
        return ComponentState.READY

    def _analyse_file(self, filepath: str, disk: str = "") -> None:
        self.analysed.append(filepath)
        self.analysis_finished(True)

    def _stop_immediately(self):
        pass

    def _get_component_version(self) -> str:
        return "1.0"

    def _get_component_description(self) -> str:
        return "test"

    def _restart(self, domain_name: str):
        pass


class TestAnalysisRetryTimer(unittest.TestCase):
    """Issue #176: the dispatch retry must stay a single, settling chain."""

    def setUp(self):
        self.recorder = _TimerRecorder()
        self.timer_patch = patch("threading.Timer", self.recorder)
        self.timer_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.api_patch.start()

        self.controller = FakeAVController()
        # The files queue is a class attribute shared by every controller.
        self.queue = self.controller._AbstractAntivirusController__files_queue
        self._reset_shared_state()

    def tearDown(self):
        self._reset_shared_state()
        self.api_patch.stop()
        self.timer_patch.stop()

    def _reset_shared_state(self):
        """Drain the shared queue and restore the class-level dispatch state."""
        while not self.queue.empty():
            self.queue.get_nowait()
        AbstractAntivirusController._AbstractAntivirusController__workers = 0
        AbstractAntivirusController._AbstractAntivirusController__can_run = True

    @staticmethod
    def _wait_until(predicate, timeout: float = 5.0) -> bool:
        """Block until predicate() is true; return its value at the deadline."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return predicate()

    def _request(self, filepath: str) -> None:
        """Deliver an analysis request through the MQTT message handler."""
        self.controller._AbstractAntivirusController__on_message_received(
            f"{TOPIC_ANALYSIS}/request",
            {"disk": "TestDisk", "filepath": filepath, "fingerprint": ""},
        )

    @property
    def retry_timer(self):
        """The single pending retry timer handle (name-mangled private)."""
        return self.controller._AbstractAntivirusController__retry_timer

    def test_saturated_workers_schedule_at_most_one_retry_timer(self):
        """Ten requests while the single worker is busy must not spawn a
        timer per request: exactly one pending retry timer (issue #176)."""
        # Saturate the single worker: every dispatch attempt is blocked.
        self.controller._AbstractAntivirusController__workers = 1

        for index in range(10):
            self._request(f"/file{index}.txt")

        self.assertEqual(self.queue.qsize(), 10)
        self.assertEqual(len(self.recorder.timers), 1)
        timer = self.recorder.timers[0]
        self.assertTrue(timer.started)
        self.assertTrue(timer.daemon)
        self.assertEqual(timer.interval, 0.5)
        self.assertIs(self.retry_timer, timer)

    def test_retry_chain_settles_after_stop_with_empty_queue(self):
        """A pending retry timer expires and spawns no new timer once the
        queue is empty and the run is stopped: the chain settles."""
        self.controller._AbstractAntivirusController__workers = 1
        self.queue.put(("/file.txt", "", "TestDisk"))
        self.controller._AbstractAntivirusController__analyse_next_file()

        # First expiry: still blocked, the callback cleared the handle and
        # rescheduled itself — the chain is still a single pending timer.
        self.recorder.timers[0].fire()
        self.assertTrue(self.recorder.timers[0].fired)
        self.assertEqual(len(self.recorder.timers), 2)
        self.assertIs(self.retry_timer, self.recorder.timers[1])

        # Stop is handled and the queue drains: the next expiry must not
        # spawn any further timer and the handle stays cleared.
        self.controller._AbstractAntivirusController__on_message_received(
            f"{TOPIC_ANALYSIS}/stop", {}
        )
        self.assertFalse(self.controller._AbstractAntivirusController__can_run)
        self.queue.get_nowait()

        self.recorder.timers[1].fire()
        self.assertEqual(len(self.recorder.timers), 2)
        self.assertIsNone(self.retry_timer)

    def test_pending_timer_dispatches_after_block_is_released(self):
        """The retry timer is the ONLY recovery path when the block clears
        without going through ``analysis_finished`` (the EEA gate reopens by
        flipping ``__restart_in_flight`` only, never dispatching directly):
        firing the pending timer must dispatch the queued file and settle
        without spawning another timer."""
        self.controller._AbstractAntivirusController__workers = 1
        self._request("/deferred.txt")

        self.assertEqual(self.controller.analysed, [])
        self.assertFalse(self.queue.empty())
        self.assertEqual(len(self.recorder.timers), 1)

        # Release the block WITHOUT calling analysis_finished.
        self.controller._AbstractAntivirusController__workers = 0

        self.recorder.timers[0].fire()

        self.assertTrue(
            self._wait_until(lambda: self.controller.analysed == ["/deferred.txt"])
        )
        self.assertTrue(self.queue.empty())
        # The chain settled: no new timer was spawned.
        self.assertEqual(len(self.recorder.timers), 1)
        self.assertIsNone(self.retry_timer)

    def test_free_worker_dispatches_request_immediately(self):
        """Regression: a request with a free worker dispatches at once —
        the file is scanned by a worker thread and no retry timer is needed."""
        self._request("/first.txt")

        self.assertTrue(
            self._wait_until(lambda: self.controller.analysed == ["/first.txt"])
        )
        # The analysis finished: the worker count settled back to zero.
        self.assertTrue(
            self._wait_until(
                lambda: self.controller._AbstractAntivirusController__workers == 0
            )
        )
        self.assertEqual(len(self.recorder.timers), 0)
        self.assertIsNone(self.retry_timer)

    def test_analysis_finished_dispatches_next_queued_file(self):
        """Regression: while a worker is busy the request waits in the queue
        with a single retry pending; ``analysis_finished`` then dispatches
        the queued file and no further timer is spawned."""
        self.controller._AbstractAntivirusController__workers = 1
        self._request("/queued.txt")

        self.assertEqual(self.controller.analysed, [])
        self.assertFalse(self.queue.empty())
        self.assertEqual(len(self.recorder.timers), 1)

        # The running analysis finishes: the queued file is dispatched and
        # scanned to completion.
        self.controller.analysis_finished(True)

        self.assertTrue(
            self._wait_until(lambda: self.controller.analysed == ["/queued.txt"])
        )
        self.assertTrue(self.queue.empty())
        # The chain settled: no extra timer was spawned after completion.
        self.assertEqual(len(self.recorder.timers), 1)


if __name__ == "__main__":
    unittest.main()
