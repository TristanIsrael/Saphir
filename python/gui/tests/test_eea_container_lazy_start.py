"""Unit tests for the lazy start of the ESET LXC container (issue #171).

The ESET LXC container (saphir-container-eset) is no longer started by the
package post-install script at boot time: that script used to block the boot
runlevel waiting for /media/usb and fail when the mount was not yet ready, so
the container never started.

Instead, the EEA antivirus controller subscribes to the Safecor USB mount
watcher when its API becomes ready (gated on DEVMODE, like the base class)
and starts the container lazily, once the USB mount point is available. A
bounded readiness ping loop then drives the component to READY once the
container is RUNNING. These tests verify the behaviour with the Safecor
``System`` API and ``subprocess`` fully mocked:

- the callback is subscribed at API ready (and not in DEVMODE);
- the container is started when it is not running (or its state is unknown);
- nothing happens when the container is already RUNNING or STARTING;
- a concurrent start race (lxc-start fails, container ends up RUNNING or
  STARTING) is tolerated;
- a failed start is re-attempted a bounded number of times (H1);
- a hung subprocess call times out instead of blocking its thread (M1);
- the readiness ping loop is bounded, guarded against concurrent loops, and
  marks the engine ready once the container is RUNNING;
- END-TO-END: after the lazy container start the component actually reaches
  ComponentState.READY (the C1 proof for issue #171);
- failures are logged without raising, and concurrent invocations are
  guarded by a lock so the container is started once.
"""

import subprocess
import threading
import time
import unittest
from unittest.mock import patch

from libsaphir._eea_antivirus_controller import EeaAntivirusController
from safecor import ComponentState

EEA_MODULE = "libsaphir._eea_antivirus_controller"
CONTAINER_START_CMD = ["/usr/lib/saphir/bin/container-start.sh"]
CONTAINER_STATE_CMD = "/usr/lib/saphir/bin/container-state.sh"


def _proc(returncode: int = 0, stdout: str = "", stderr: str = ""):
    """Build a text-mode subprocess.CompletedProcess for the fake runner."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


class TestEeaContainerLazyStart(unittest.TestCase):
    """The ESET LXC container must start lazily on USB mount readiness."""

    def setUp(self):
        # Mock the Safecor API surface touched by the controller: System
        # (mount watcher registration), subprocess.run (the container-*.sh
        # wrappers) and Api (logging helpers of the base class).
        self.system_patch = patch(f"{EEA_MODULE}.System")
        self.mock_system = self.system_patch.start()
        self.run_patch = patch(f"{EEA_MODULE}.subprocess.run")
        self.mock_run = self.run_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.mock_api = self.api_patch.start()

        self.controller = EeaAntivirusController()
        # Name-mangled access to the private watcher callback.
        self.callback = self.controller._EeaAntivirusController__on_usb_mountpoint_ready

        # Keep the deferred Timers (ping reschedule, start retry) from
        # firing during the session: the tests exercising those loops
        # override the delays explicitly. The Timers are daemons, so the
        # pending ones never block interpreter exit either.
        self.controller._EeaAntivirusController__ping_interval = 3600.0
        self.controller._EeaAntivirusController__start_retry_delay = 3600.0

    def tearDown(self):
        self.api_patch.stop()
        self.run_patch.stop()
        self.system_patch.stop()

    def _set_run_results(self, states, start_returncode: int = 0):
        """Configure the fake subprocess.run.

        Args:
            states: state-check results consumed in order by the
                container-state.sh wrapper; the last value repeats once the
                list is exhausted. An empty string simulates an unknown
                state (the lxc-info pipeline inside the wrapper fails).
            start_returncode: return code of the container-start.sh call.
        """
        state_values = list(states)

        def _run(args, **kwargs):
            command = args[0] if isinstance(args, (list, tuple)) else args
            if command.endswith("container-start.sh"):
                return _proc(start_returncode)
            value = state_values.pop(0) if len(state_values) > 1 else state_values[0]
            if value == "":
                return _proc(1, stderr="lxc-info: Failed to connect to LXC")
            return _proc(0, stdout=f"{value}\n")

        self.mock_run.side_effect = _run

    def _start_calls(self):
        """List the recorded container-start.sh calls."""
        return [
            call
            for call in self.mock_run.call_args_list
            if isinstance(call[0][0], (list, tuple))
            and call[0][0]
            and call[0][0][0].endswith("container-start.sh")
        ]

    def _state_calls(self):
        """List the recorded container-state.sh state-check calls."""
        return [
            call
            for call in self.mock_run.call_args_list
            if isinstance(call[0][0], (list, tuple))
            and call[0][0]
            and call[0][0][0].endswith("container-state.sh")
        ]

    @staticmethod
    def _wait_until(predicate, timeout: float = 5.0) -> bool:
        """Block until predicate() is true; return its value at the deadline."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return predicate()

    def _error_messages(self):
        """Collect the messages passed to Api().error so far."""
        messages = []
        for call in self.mock_api.return_value.error.call_args_list:
            messages.append(call.args[0] if call.args else str(call))
        return messages

    def _gave_up_starting(self) -> bool:
        """True once the bounded start-retry chain logged its give-up."""
        return any("iving up" in message for message in self._error_messages())

    # ------------------------------------------------------------------
    # Subscription (M2/SEC-001)
    # ------------------------------------------------------------------

    def test_callback_is_subscribed_on_api_ready(self):
        """The lazy-start callback is subscribed when the API becomes ready.

        The subscription does NOT happen at construction anymore: it is
        registered in _on_api_ready, gated on DEVMODE like the base class.
        """
        self.mock_system.return_value.on_usb_mountpoint_ready.assert_not_called()

        with patch(f"{EEA_MODULE}.threading.Timer"):
            self.controller._on_api_ready()

        self.mock_system.return_value.on_usb_mountpoint_ready.assert_called_once()
        registered = self.mock_system.return_value.on_usb_mountpoint_ready.call_args[0][
            0
        ]
        self.assertEqual(registered, self.callback)

    def test_callback_not_subscribed_in_devmode(self):
        """DEVMODE: no appliance, no lazy-start subscription (M2/SEC-001)."""
        with (
            patch(f"{EEA_MODULE}.DEVMODE", True),
            patch(f"{EEA_MODULE}.threading.Timer"),
        ):
            self.controller._on_api_ready()

        self.mock_system.return_value.on_usb_mountpoint_ready.assert_not_called()

    # ------------------------------------------------------------------
    # Lazy container start
    # ------------------------------------------------------------------

    def test_container_started_when_stopped(self):
        """A STOPPED container is started with lxc-start when the mount is ready."""
        self._set_run_results(["STOPPED"])

        self.callback()

        starts = self._start_calls()
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0][0][0], CONTAINER_START_CMD)
        self.mock_api.return_value.error.assert_not_called()

    def test_container_started_when_state_unknown(self):
        """An unknown state (lxc-info failure) still triggers the start."""
        self._set_run_results([""])

        self.callback()

        self.assertEqual(len(self._start_calls()), 1)
        self.mock_api.return_value.error.assert_not_called()

    def test_no_start_when_running(self):
        """A RUNNING container is left untouched (idempotent start)."""
        self._set_run_results(["RUNNING"])

        self.callback()

        self.assertEqual(self._start_calls(), [])
        self.mock_api.return_value.error.assert_not_called()

    def test_no_start_when_starting(self):
        """A STARTING container is left untouched (no duplicate start)."""
        self._set_run_results(["STARTING"])

        self.callback()

        self.assertEqual(self._start_calls(), [])
        self.mock_api.return_value.error.assert_not_called()

    def test_race_with_concurrent_start_is_tolerated(self):
        """lxc-start failing while the container ends up RUNNING/STARTING is
        not an error: the race check tolerates both states (L1)."""
        for race_state in ("RUNNING", "STARTING"):
            with self.subTest(race_state=race_state):
                self.mock_run.reset_mock()
                self.mock_api.return_value.reset_mock()
                # Fresh readiness state per subtest: the controller (and the
                # engine-ready flag) is shared across the loop.
                self.controller._EeaAntivirusController__engine_ready = False
                self.controller._EeaAntivirusController__ping_running = False
                self.controller._EeaAntivirusController__ping_attempts = 0
                self._set_run_results(["STOPPED", race_state], start_returncode=1)

                self.callback()

                self.assertEqual(len(self._start_calls()), 1)
                # Initial check + race check + readiness ping tick (the
                # state list repeats its last value).
                self.assertEqual(len(self._state_calls()), 3)
                self.mock_api.return_value.error.assert_not_called()

    def test_start_failure_is_logged_without_raising(self):
        """A genuine lxc-start failure is logged and does not propagate."""
        self._set_run_results([""], start_returncode=1)

        # Must not raise.
        self.callback()

        self.assertEqual(len(self._start_calls()), 1)
        self.mock_api.return_value.error.assert_called()

    def test_unexpected_exception_is_logged_without_raising(self):
        """Any unexpected error in the start sequence is logged, never raised."""
        self.mock_run.side_effect = FileNotFoundError("lxc-start")

        # Must not raise.
        self.callback()

        self.mock_api.return_value.error.assert_called()

    def test_callback_skipped_while_start_in_progress(self):
        """The lock guard skips a concurrent invocation instead of starting twice."""
        lock = self.controller._EeaAntivirusController__container_start_lock
        lock.acquire()
        try:
            self.callback()

            # Nothing was executed: the in-progress start owns the lock.
            self.mock_run.assert_not_called()
            self.mock_api.return_value.error.assert_not_called()
        finally:
            lock.release()

    def test_concurrent_callbacks_start_container_once(self):
        """Parallel invocations start the container exactly once."""
        started = threading.Event()
        release = threading.Event()
        started_once = []

        def _blocking_run(args, **kwargs):
            command = args[0] if isinstance(args, (list, tuple)) else args
            if command.endswith("container-start.sh"):
                # Hold the lock while the start is "in progress".
                started.set()
                release.wait(timeout=5)
                started_once.append(True)
                return _proc(0)
            # State check: STOPPED until the container has been started once,
            # RUNNING afterwards (late invocations then skip the start).
            if started_once:
                return _proc(0, stdout="RUNNING\n")
            return _proc(0, stdout="STOPPED\n")

        self.mock_run.side_effect = _blocking_run

        threads = [threading.Thread(target=self.callback) for _ in range(4)]
        for thread in threads:
            thread.start()
        self.assertTrue(started.wait(timeout=5), "lxc-start was never reached")
        release.set()
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())

        self.assertEqual(len(started_once), 1)
        self.assertEqual(len(self._start_calls()), 1)

    # ------------------------------------------------------------------
    # Bounded start retry (H1)
    # ------------------------------------------------------------------

    def test_start_failure_is_retried_with_bounded_backoff(self):
        """A transient lxc-start failure is re-attempted a bounded number of
        times (H1), then the chain gives up with an error."""
        controller = self.controller
        controller._EeaAntivirusController__start_retry_delay = 0.01
        controller._EeaAntivirusController__start_max_attempts = 2
        self._set_run_results([""], start_returncode=1)

        self.callback()

        self.assertTrue(
            self._wait_until(self._gave_up_starting),
            "the bounded start-retry chain never gave up",
        )
        # Initial attempt + 2 retries.
        self.assertEqual(len(self._start_calls()), 3)

    # ------------------------------------------------------------------
    # Timeouts (M1)
    # ------------------------------------------------------------------

    def test_state_read_timeout_is_treated_as_unknown_state(self):
        """A hung lxc-info times out (M1): the state is unknown, the start
        still proceeds, and no error is logged."""

        def _run(args, **kwargs):
            command = args[0] if isinstance(args, (list, tuple)) else args
            if command.endswith("container-start.sh"):
                return _proc(0)  # the wrapper succeeds
            raise subprocess.TimeoutExpired(cmd=CONTAINER_STATE_CMD, timeout=10.0)

        self.mock_run.side_effect = _run

        # Must not raise.
        self.callback()

        self.assertEqual(len(self._start_calls()), 1)
        self.mock_api.return_value.error.assert_not_called()

    def test_lxc_start_timeout_is_logged_and_retry_scheduled(self):
        """A hung lxc-start times out (M1): the failure is logged and the
        bounded retry chain takes over. The retry delay is kept long in
        setUp so the retry never fires within this test."""

        def _run(args, **kwargs):
            raise subprocess.TimeoutExpired(cmd="lxc-start", timeout=60.0)

        self.mock_run.side_effect = _run

        # Must not raise.
        self.callback()

        self.assertEqual(len(self._start_calls()), 1)
        self.mock_api.return_value.error.assert_called()

    # ------------------------------------------------------------------
    # Readiness ping loop (C1)
    # ------------------------------------------------------------------

    def test_component_reaches_ready_after_container_start(self):
        """END-TO-END readiness: the C1 proof for issue #171.

        Full chain: USB mount point ready (base controller gate) -> lazy
        container start (EEA callback) -> readiness ping sees RUNNING ->
        engine ready -> the component reaches ComponentState.READY. Before
        the fix, nothing re-checked the engine readiness after the lazy
        start, so the component never became READY.
        """
        self._set_run_results(["STOPPED", "RUNNING"])

        # Base-class gate: the USB mount point became ready.
        self.controller._AbstractAntivirusController__on_usb_mountpoint_ready()
        # EEA callback: the container is started lazily, then the ping loop
        # runs synchronously and sees RUNNING.
        self.callback()

        self.assertTrue(self.controller._engine_is_ready())
        self.assertEqual(self.controller._get_component_state(), ComponentState.READY)

        # Fire-once guard: a further ping after the engine is ready is a
        # no-op (no extra state check, no second notification).
        state_calls = len(self._state_calls())
        self.controller._EeaAntivirusController__ping_eea()
        self.assertEqual(len(self._state_calls()), state_calls)

    def test_readiness_ping_loops_until_running(self):
        """The ping loop keeps polling while the container is not RUNNING
        (STARTING), then marks the engine ready once it is RUNNING."""
        controller = self.controller
        controller._EeaAntivirusController__ping_interval = 0.01
        self._set_run_results(["STOPPED", "STARTING", "STARTING", "RUNNING"])

        controller._AbstractAntivirusController__on_usb_mountpoint_ready()
        self.callback()

        # The container is STARTING: the loop must still be active.
        self.assertTrue(controller._EeaAntivirusController__ping_running)

        self.assertTrue(
            self._wait_until(controller._engine_is_ready),
            "the readiness ping loop never reached RUNNING",
        )
        self.assertEqual(controller._get_component_state(), ComponentState.READY)

    def test_readiness_ping_gives_up_after_max_attempts(self):
        """The ping loop is bounded: it stops after __ping_max_attempts
        checks instead of spinning forever."""
        controller = self.controller
        controller._EeaAntivirusController__ping_interval = 0.0
        controller._EeaAntivirusController__ping_max_attempts = 3
        self._set_run_results(["STOPPED"])

        self.callback()

        self.assertTrue(
            self._wait_until(
                lambda: not controller._EeaAntivirusController__ping_running
            ),
            "the readiness ping loop never ended",
        )
        self.assertFalse(controller._engine_is_ready())
        self.mock_api.return_value.error.assert_called()
        # 1 start-path check + max_attempts checks + 1 give-up check.
        self.assertEqual(len(self._state_calls()), 5)

    def test_readiness_ping_does_not_start_concurrent_loop(self):
        """A second ping invocation while a loop is active is a no-op: two
        concurrent ping loops can never run."""
        self._set_run_results(["STOPPED"])  # never becomes RUNNING
        self.callback()
        calls_after_first = len(self._state_calls())

        ping = self.controller._EeaAntivirusController__ping_eea
        ping()
        ping()

        self.assertEqual(len(self._state_calls()), calls_after_first)
        self.assertFalse(self.controller._engine_is_ready())

    def test_readiness_ping_stops_on_unexpected_error(self):
        """An unexpected error inside the ping loop is logged and ends the
        loop: the ping thread must never crash or spin on a broken state."""
        self.mock_run.side_effect = RuntimeError("lxc-info exploded")

        # Must not raise.
        self.controller._EeaAntivirusController__ping_eea()

        self.assertFalse(self.controller._EeaAntivirusController__ping_running)
        self.assertFalse(self.controller._engine_is_ready())
        self.assertTrue(
            any("readiness ping" in message for message in self._error_messages())
        )


if __name__ == "__main__":
    unittest.main()
