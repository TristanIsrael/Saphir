"""Unit tests for the ESET container restart on USB remount (issue #172).

Safecor's DirectMountManager restarts sshfs at /media/usb on every disk
event, but the saphir-container-eset LXC bind is established once at
lxc-start without propagation: after a remount the container sees a stale
mount. The EEA controller therefore tracks the mount generation (published
by DirectMountManager and wrapped by the Safecor System.on_usb_remount()
API) and restarts the container when the generation changes.

These tests verify the behaviour with the Safecor ``System`` API and
``subprocess`` fully mocked (the Safecor remount wrapper does not exist yet
in the local Safecor source: it is mocked here against its contract):

- the remount callback is subscribed at API ready (tolerating a missing
  wrapper) and the bound generation is initialized from the API;
- a remount event with a different generation restarts the container
  (lxc-stop then the existing bounded lxc-start + ping path); an event with
  the bound generation is a no-op;
- generations received during a restart are coalesced into exactly one
  extra restart;
- the flap guard (>= 3 restarts in 60 s) gives up and publishes non-READY;
- the analysis gate is closed during the restart window and reopens once
  the container is RUNNING again; the ClamAV controller is unaffected;
- a remount event concurrent with a lazy start never runs two lifecycle
  operations at once and is never dropped;
- the insurance restart fires on API re-ready when no remount event was
  seen, and stays out of the way when one was;
- an in-flight scan force-stopped by the restart publishes NO result (no
  partial verdicts);
- the remount callback never propagates an exception;
- the stop / rebind / insurance error paths are tolerated and logged, and a
  ping give-up while a restart is in flight reopens the analysis gate;
- the flap give-up is sticky (review P1): the internal state becomes ERROR,
  no discover / mount-readiness / remount / insurance path masks it back to
  READY and the gate stays closed until a full API (re)initialization.
"""

import subprocess
import threading
import time
import unittest
from unittest.mock import patch

from libsaphir import TOPIC_ANALYSIS
from libsaphir._eea_antivirus_controller import EeaAntivirusController
from safecor import ComponentState

EEA_MODULE = "libsaphir._eea_antivirus_controller"


def _proc(returncode: int = 0, stdout="", stderr=""):
    """Build a subprocess.CompletedProcess for the fake runner."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


class FakeLxc:
    """Stateful fake for ``subprocess.run`` covering the EEA commands.

    - the container-state.sh wrapper (the lxc-info state pipeline) reports
      the simulated container state;
    - container-start.sh / container-stop.sh mutate the state and are
      tracked (optionally gated by events to hold a lifecycle operation in
      flight, and counted for a single-lifecycle-operation assertion);
    - scan-file.sh, stop-all-scans.sh and the get-eea-*.sh scripts return
      canned results.
    """

    def __init__(self):
        self.state = "STOPPED"
        self.starts = 0
        self.stops = 0
        self.scans = 0
        self.stop_all_calls = 0
        self.start_rc = 0
        self.stop_rc = 0
        self.scan_rc = 0
        self.scan_stdout = b""
        # Events used to hold a lifecycle operation in flight.
        self.start_gate = None
        self.scan_gate = None
        self.started = None
        # Lifecycle concurrency tracking (lxc-start / lxc-stop only).
        self.active_lifecycle = 0
        self.max_active_lifecycle = 0
        self._lock = threading.Lock()

    def __call__(self, args, **kwargs):
        cmd = args[0] if args else ""

        if cmd.endswith("container-state.sh"):
            # lxc-info state pipeline inside the wrapper.
            if self.state == "":
                return _proc(1, stderr="lxc-info: Failed to connect to LXC")
            return _proc(0, stdout=f"{self.state}\n")

        if cmd.endswith("container-start.sh"):
            with self._lock:
                self.starts += 1
                self.active_lifecycle += 1
                self.max_active_lifecycle = max(
                    self.max_active_lifecycle, self.active_lifecycle
                )
            try:
                if self.started is not None:
                    self.started.set()
                if self.start_gate is not None:
                    self.start_gate.wait(timeout=5)
                if self.start_rc == 0:
                    self.state = "RUNNING"
                return _proc(self.start_rc)
            finally:
                with self._lock:
                    self.active_lifecycle -= 1

        if cmd.endswith("container-stop.sh"):
            with self._lock:
                self.stops += 1
                self.active_lifecycle += 1
                self.max_active_lifecycle = max(
                    self.max_active_lifecycle, self.active_lifecycle
                )
            try:
                if self.stop_rc == 0 and self.state in ("RUNNING", "STARTING"):
                    self.state = "STOPPED"
                return _proc(self.stop_rc)
            finally:
                with self._lock:
                    self.active_lifecycle -= 1

        if "scan-file.sh" in cmd:
            self.scans += 1
            if self.scan_gate is not None:
                self.scan_gate.wait(timeout=5)
            return _proc(self.scan_rc, stdout=self.scan_stdout)

        if "stop-all-scans.sh" in cmd:
            self.stop_all_calls += 1
            return _proc(0)

        if "get-eea" in cmd:
            return _proc(0, stdout=b"9.0\n")

        return _proc(0)


class _DaemonTimer(threading.Timer):
    """Timer variant that never blocks interpreter exit.

    The base controller's dispatch retry is now a single daemon one-shot
    timer that settles on an empty queue (issue #176); this class remains
    useful for the EEA controller's own guarded Timers (ping, start retry,
    restart and insurance loops).
    """

    def __init__(self, interval, function=None, args=(), kwargs=None):
        super().__init__(interval, function, args, kwargs)
        self.daemon = True


class TestEeaRestartOnRemount(unittest.TestCase):
    """The ESET container must be restarted when the USB mount is remounted."""

    def setUp(self):
        # Mock the Safecor API surface touched by the controller: System
        # (mount watcher + remount watcher), subprocess.run (the container-*.sh
        # wrappers) and Api (logging/publishing helpers of the base class).
        self.system_patch = patch(f"{EEA_MODULE}.System")
        self.mock_system = self.system_patch.start()
        self.run_patch = patch(f"{EEA_MODULE}.subprocess.run")
        self.mock_run = self.run_patch.start()
        self.api_patch = patch("libsaphir._abstract_antivirus_controller.Api")
        self.mock_api = self.api_patch.start()
        self.timer_patch = patch("threading.Timer", _DaemonTimer)
        self.timer_patch.start()

        self.fake = FakeLxc()
        self.mock_run.side_effect = self.fake

        self.controller = EeaAntivirusController()
        # Name-mangled access to the private restart machinery.
        self.remount_callback = self.controller._EeaAntivirusController__on_usb_remount
        self.restart_guarded = (
            self.controller._EeaAntivirusController__restart_container_guarded
        )
        self.insurance_check = (
            self.controller._EeaAntivirusController__maybe_insurance_restart
        )
        self.gate_open = self.controller._analysis_gate_open

        # Fast, deterministic timers for the tests: the ping reschedule and
        # the start retry stay far away; the restart timers fire immediately.
        self.controller._EeaAntivirusController__ping_interval = 3600.0
        self.controller._EeaAntivirusController__start_retry_delay = 3600.0
        self.controller._EeaAntivirusController__restart_settle_delay = 0.0
        self.controller._EeaAntivirusController__restart_lock_retry_delay = 0.01
        self.controller._EeaAntivirusController__insurance_delay = 0.0

        # The files queue is a class attribute shared by every controller.
        self.queue = self.controller._AbstractAntivirusController__files_queue
        self._drain_queue()

    def tearDown(self):
        self._drain_queue()
        self.timer_patch.stop()
        self.api_patch.stop()
        self.run_patch.stop()
        self.system_patch.stop()

    def _drain_queue(self):
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
            except Exception:  # noqa: BLE001 - defensive teardown
                break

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

    def _published_states(self):
        """Collect the component states published via publish_components."""
        states = []
        for call in self.mock_api.return_value.publish_components.call_args_list:
            for component in call.args[0]:
                states.append(component.get("state"))
        return states

    # ------------------------------------------------------------------
    # Subscription and generation initialization
    # ------------------------------------------------------------------

    def test_remount_callback_subscribed_on_api_ready(self):
        """The remount callback is subscribed and the generation queried at
        API ready (the wrapper contract is mocked here)."""
        self.mock_system.return_value.get_usb_mount_generation.return_value = 0

        with patch(f"{EEA_MODULE}.threading.Timer"):
            self.controller._on_api_ready()

        system = self.mock_system.return_value
        system.on_usb_mountpoint_ready.assert_called_once()
        system.on_usb_remount.assert_called_once()
        registered = system.on_usb_remount.call_args[0][0]
        self.assertEqual(registered, self.remount_callback)
        system.get_usb_mount_generation.assert_called_once()

    def test_remount_callback_not_subscribed_in_devmode(self):
        """DEVMODE: no appliance, no remount subscription."""
        with (
            patch(f"{EEA_MODULE}.DEVMODE", True),
            patch(f"{EEA_MODULE}.threading.Timer"),
        ):
            self.controller._on_api_ready()

        self.mock_system.return_value.on_usb_remount.assert_not_called()

    def test_missing_safecor_wrapper_is_tolerated(self):
        """An older Safecor without the remount wrapper must not break the
        controller: the subscription is skipped, the insurance restart
        covers the stale-bind scenario instead."""

        class LegacySystem:
            def __init__(self):
                self.mountpoint_callbacks = []

            def on_usb_mountpoint_ready(self, callback):
                self.mountpoint_callbacks.append(callback)

        legacy = LegacySystem()
        with (
            patch(f"{EEA_MODULE}.System", return_value=legacy),
            patch(f"{EEA_MODULE}.threading.Timer"),
        ):
            # Must not raise.
            self.controller._on_api_ready()

        self.assertEqual(len(legacy.mountpoint_callbacks), 1)
        # The bound generation stays unknown (0): the first event triggers
        # a restart check.
        self.assertEqual(self.controller._EeaAntivirusController__bound_generation, 0)

    def test_bound_generation_initialized_from_api(self):
        """The bound generation is initialized from the Safecor API: an event
        with the bound generation is a no-op, a different one restarts."""
        self.mock_system.return_value.get_usb_mount_generation.return_value = 7

        with patch(f"{EEA_MODULE}.threading.Timer"):
            self.controller._on_api_ready()

        self.assertEqual(self.controller._EeaAntivirusController__bound_generation, 7)

        # Same generation as bound: no-op.
        self.remount_callback(7)
        time.sleep(0.2)
        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)

        # Different generation: the container is restarted.
        self.remount_callback(8)
        self.assertTrue(self._wait_until(lambda: self.fake.stops == 1))
        self.assertTrue(self._wait_until(lambda: self.fake.starts == 1))
        self.assertTrue(
            self._wait_until(
                lambda: self.controller._EeaAntivirusController__bound_generation == 8
            )
        )

    def test_bound_generation_init_failure_tolerated(self):
        """A failing generation query must not break the controller: the
        bound generation stays unknown (0) and the first remount event then
        triggers a restart check."""
        self.mock_system.return_value.get_usb_mount_generation.side_effect = (
            RuntimeError("boom")
        )

        # Must not raise.
        self.controller._EeaAntivirusController__init_bound_generation()

        self.assertEqual(self.controller._EeaAntivirusController__bound_generation, 0)
        self.mock_api.return_value.error.assert_not_called()

    # ------------------------------------------------------------------
    # Restart on generation mismatch
    # ------------------------------------------------------------------

    def test_restart_on_generation_mismatch(self):
        """A remount event with a different generation restarts the
        container: force-stop of the scans, lxc-stop, then the existing
        bounded lxc-start path; the generation is rebound and the gate
        reopens once the container is RUNNING."""
        self.fake.state = "STOPPED"

        self.remount_callback(5)

        self.assertTrue(self._wait_until(lambda: self.fake.starts == 1))
        self.assertEqual(self.fake.stops, 1)
        # In-flight scans are force-stopped through the existing mechanism.
        self.assertEqual(self.fake.stop_all_calls, 1)
        # Generation rebound once RUNNING, gate reopened, no error.
        self.assertTrue(
            self._wait_until(
                lambda: self.controller._EeaAntivirusController__bound_generation == 5
            )
        )
        self.assertTrue(self.gate_open())
        self.assertFalse(self.controller._EeaAntivirusController__restart_in_flight)
        self.mock_api.return_value.error.assert_not_called()

    def test_no_restart_when_generation_equal(self):
        """An event with the bound generation is a no-op."""
        self.controller._EeaAntivirusController__bound_generation = 5

        self.remount_callback(5)
        time.sleep(0.2)

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)
        self.assertEqual(self.controller._EeaAntivirusController__pending_generation, 0)

    def test_component_stays_ready_across_restart_window(self):
        """Q1: no component state change is published during the transient
        restart window; the internal state stays READY and any state
        published across the window is READY (never a drop)."""
        self.fake.state = "STOPPED"
        self.fake.start_gate = threading.Event()
        self.fake.started = threading.Event()
        self.controller._AbstractAntivirusController__state = ComponentState.READY
        self.controller._AbstractAntivirusController__usb_ready = True

        self.remount_callback(1)
        self.assertTrue(self.fake.started.wait(timeout=5))

        # Mid-window: the gate is closed, the internal state is still READY
        # and nothing was published (no state churn during stop/start).
        self.assertFalse(self.gate_open())
        self.assertEqual(self.controller._get_component_state(), ComponentState.READY)
        self.mock_api.return_value.publish_components.assert_not_called()

        self.fake.start_gate.set()
        self.assertTrue(
            self._wait_until(
                lambda: self.controller._EeaAntivirusController__bound_generation == 1
            )
        )
        time.sleep(0.2)
        # After the restart: still READY, the gate reopened, and every state
        # published across the window was READY.
        self.assertEqual(self.controller._get_component_state(), ComponentState.READY)
        self.assertTrue(self.gate_open())
        states = self._published_states()
        self.assertTrue(all(state == ComponentState.READY.value for state in states))

    # ------------------------------------------------------------------
    # Coalescing
    # ------------------------------------------------------------------

    def test_generations_during_restart_coalesced_into_one_extra_restart(self):
        """Events received while a restart is in flight update the pending
        generation; after the restart completes, exactly ONE more restart
        binds the coalesced generation."""
        self.fake.state = "STOPPED"
        self.fake.start_gate = threading.Event()
        self.fake.started = threading.Event()

        # First restart, held in flight inside lxc-start.
        self.remount_callback(1)
        self.assertTrue(self.fake.started.wait(timeout=5))

        # A newer generation arrives during the restart: coalesced, no extra
        # lifecycle operation started while the first one is in flight.
        self.remount_callback(2)
        self.assertFalse(self.gate_open())
        self.assertEqual(self.fake.starts, 1)

        # Release: the first restart completes, then exactly one more restart
        # binds the coalesced generation.
        self.fake.start_gate.set()

        self.assertTrue(
            self._wait_until(
                lambda: self.controller._EeaAntivirusController__bound_generation == 2,
                timeout=10,
            )
        )
        time.sleep(0.2)
        # One initial + exactly one extra restart.
        self.assertEqual(self.fake.starts, 2)
        self.assertEqual(self.fake.stops, 2)
        self.assertTrue(self.gate_open())
        self.mock_api.return_value.error.assert_not_called()

    # ------------------------------------------------------------------
    # Flap guard
    # ------------------------------------------------------------------

    def test_flap_cap_publishes_non_ready_and_stops_restarting(self):
        """At most __restart_burst_max restarts within the window: beyond the
        cap the controller gives up, publishes non-READY (honest NFR-3
        failure), the degradation is sticky (internal state ERROR, gate
        closed) and performs no further restarts."""
        controller = self.controller
        controller._EeaAntivirusController__restart_burst_max = 2
        controller._EeaAntivirusController__restart_window = 60.0
        self.fake.state = "STOPPED"

        # Three restart attempts within the window: the third gives up.
        for generation in (1, 2, 3):
            controller._EeaAntivirusController__pending_generation = generation
            self.restart_guarded()

        # Only the first two attempts ran the lifecycle.
        self.assertEqual(self.fake.stops, 2)
        self.assertEqual(self.fake.starts, 2)
        self.assertTrue(
            any("Giving up restarting" in message for message in self._error_messages())
        )
        self.assertIn(ComponentState.ERROR.value, self._published_states())
        # P1: the give-up is sticky: the internal state is ERROR too, the
        # analysis gate stays closed and the pending generation is cleared.
        self.assertEqual(controller._get_component_state(), ComponentState.ERROR)
        self.assertFalse(self.gate_open())
        self.assertEqual(controller._EeaAntivirusController__pending_generation, 0)
        # A later republish (DISCOVER_COMPONENTS path) reports ERROR: it does
        # not mask the failure back to READY.
        controller.component_state_changed()
        self.assertEqual(self._published_states()[-1], ComponentState.ERROR.value)

        # Further attempts stay capped within the window.
        controller._EeaAntivirusController__pending_generation = 4
        self.restart_guarded()
        self.assertEqual(self.fake.stops, 2)
        self.assertEqual(self.fake.starts, 2)

    def test_flap_give_up_is_sticky_until_api_reinit(self):
        """P1: after the flap give-up the component stays degraded until a
        full API (re)initialization: the mount-watcher readiness path and the
        DISCOVER republish cannot mask ERROR back to READY, no remount event
        or insurance restart re-arms the restart, the gate stays closed and a
        file reaching the analysis is not scanned against the failed
        container."""
        controller = self.controller
        controller._EeaAntivirusController__restart_burst_max = 1
        self.fake.state = "STOPPED"
        # The component was READY before the give-up (Q1 window): the base
        # state must not be what the degradation relies on.
        controller._AbstractAntivirusController__state = ComponentState.READY

        # Two attempts within the window: the second gives up.
        controller._EeaAntivirusController__pending_generation = 1
        self.restart_guarded()
        controller._EeaAntivirusController__pending_generation = 2
        self.restart_guarded()
        self.assertEqual(self.fake.stops, 1)

        # (i) The internal state is ERROR and the gate stays closed.
        self.assertEqual(controller._get_component_state(), ComponentState.ERROR)
        self.assertFalse(self.gate_open())
        self.assertFalse(controller._engine_is_ready())

        # (ii) The DISCOVER republish reports ERROR and the mount-watcher
        # readiness path cannot flip the component back to READY.
        published_before = len(self._published_states())
        controller.component_state_changed()
        controller._AbstractAntivirusController__usb_ready = True
        controller._AbstractAntivirusController__check_component_ready()
        later_states = self._published_states()[published_before:]
        self.assertIn(ComponentState.ERROR.value, later_states)
        self.assertNotIn(ComponentState.READY.value, later_states)

        # (iii) Remount events and the insurance restart re-arm nothing.
        self.remount_callback(3)
        controller._EeaAntivirusController__api_ready_seen = True
        self.insurance_check()
        time.sleep(0.3)
        self.assertEqual(self.fake.stops, 1)
        self.assertEqual(self.fake.starts, 1)
        self.assertEqual(controller._get_component_state(), ComponentState.ERROR)
        self.assertFalse(self.gate_open())

        # A file reaching the analysis directly fails visibly: it is NOT
        # scanned against the failed container.
        controller._analyse_file("/file.txt", "DISK")
        self.assertEqual(self.fake.scans, 0)

        # A full API (re)initialization lifts the degradation (the
        # manual-intervention recovery cycle): the state falls back to the
        # underlying base state and the gate reopens.
        with patch(f"{EEA_MODULE}.threading.Timer"):
            controller._on_api_ready()
        self.assertEqual(controller._get_component_state(), ComponentState.READY)
        self.assertTrue(self.gate_open())

    # ------------------------------------------------------------------
    # Analysis gate (base class hook)
    # ------------------------------------------------------------------

    def test_gate_open_by_default_and_for_clamav(self):
        """The base hook defaults to open: the ClamAV controller is
        unaffected by the restart gate."""
        from libsaphir import ClamAntivirusController

        self.assertTrue(ClamAntivirusController()._analysis_gate_open())
        self.assertTrue(self.gate_open())

    def test_queued_requests_deferred_while_gate_closed(self):
        """With the gate closed, queued requests are NOT dispatched and stay
        queued; once the gate reopens they are dispatched on the next cycle
        (no consume/requeue-loss)."""
        controller = self.controller
        controller._AbstractAntivirusController__state = ComponentState.READY
        dispatched = []
        controller._analyse_file = lambda filepath, disk: dispatched.append(
            (filepath, disk)
        )

        self.queue.put(("/file.txt", "", "DISK"))

        # Gate closed (restart in flight): nothing is dispatched.
        controller._EeaAntivirusController__restart_in_flight = True
        controller._AbstractAntivirusController__analyse_next_file()
        self.assertEqual(dispatched, [])
        self.assertFalse(self.queue.empty())

        # Gate reopened: the deferred file is dispatched on the next cycle.
        controller._EeaAntivirusController__restart_in_flight = False
        controller._AbstractAntivirusController__analyse_next_file()
        self.assertTrue(self._wait_until(lambda: len(dispatched) == 1))
        self.assertEqual(dispatched[0], ("/file.txt", "DISK"))

        # Cancel the pending retry timer (issue #176): the controller shares
        # the class-level dispatch state with every other test, so a leaked
        # timer could fire into a later test.
        retry_timer = controller._AbstractAntivirusController__retry_timer
        if retry_timer is not None:
            retry_timer.cancel()

    # ------------------------------------------------------------------
    # Concurrency: remount event + lazy start
    # ------------------------------------------------------------------

    def test_concurrent_remount_and_start_single_lifecycle(self):
        """A remount event arriving while a lazy start holds the lifecycle
        lock never runs two lifecycle operations at once and is never
        dropped: the start completes, then the restart runs."""
        self.fake.state = "STOPPED"
        self.fake.start_gate = threading.Event()
        self.fake.started = threading.Event()

        # A lazy start holds the lifecycle lock inside lxc-start.
        start_thread = threading.Thread(
            target=self.controller._EeaAntivirusController__on_usb_mountpoint_ready
        )
        start_thread.start()
        self.assertTrue(self.fake.started.wait(timeout=5))

        # A remount event arrives during the start.
        self.remount_callback(3)
        time.sleep(0.3)  # let the deferred restart retry the busy lock
        self.assertEqual(self.fake.stops, 0)  # deferred, not run concurrently

        self.fake.start_gate.set()
        start_thread.join(timeout=10)

        self.assertTrue(
            self._wait_until(
                lambda: self.controller._EeaAntivirusController__bound_generation == 3,
                timeout=10,
            )
        )
        # Serialized: never two lifecycle operations at once.
        self.assertEqual(self.fake.max_active_lifecycle, 1)
        # One lazy start + one restart, never dropped.
        self.assertEqual(self.fake.starts, 2)
        self.assertEqual(self.fake.stops, 1)
        self.mock_api.return_value.error.assert_not_called()

    # ------------------------------------------------------------------
    # Insurance restart
    # ------------------------------------------------------------------

    def test_insurance_restart_when_no_event_seen(self):
        """API re-ready with the container already RUNNING and no remount
        event seen since its last start: ONE idempotent restart refreshes
        the bind."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.fake.state = "RUNNING"

        self.insurance_check()

        self.assertTrue(self._wait_until(lambda: self.fake.stops == 1))
        self.assertTrue(self._wait_until(lambda: self.fake.starts == 1))
        self.assertFalse(
            self.controller._EeaAntivirusController__insurance_restart_pending
        )
        self.assertFalse(self.controller._EeaAntivirusController__restart_in_flight)
        self.mock_api.return_value.error.assert_not_called()

    def test_no_insurance_restart_when_event_seen(self):
        """A remount event seen since the last start: the event-driven path
        already covers it, no insurance restart."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.controller._EeaAntivirusController__remount_event_seen = True
        self.fake.state = "RUNNING"

        self.insurance_check()
        time.sleep(0.3)

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)

    def test_no_insurance_restart_when_not_running(self):
        """Nothing running to refresh (or the state is unknown): no insurance
        restart."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.fake.state = "STOPPED"

        self.insurance_check()
        time.sleep(0.3)

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)

    def test_insurance_scheduled_on_api_ready(self):
        """END-TO-END: _on_api_ready schedules the insurance check; with the
        container already RUNNING and no event seen, the restart happens."""
        self.fake.state = "RUNNING"

        self.controller._on_api_ready()

        self.assertTrue(self._wait_until(lambda: self.fake.stops == 1))
        self.assertTrue(self._wait_until(lambda: self.fake.starts == 1))

    def test_insurance_skipped_while_restart_in_flight(self):
        """A restart is already in flight: the insurance check is a no-op
        (the event-driven path owns the restart window)."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.controller._EeaAntivirusController__restart_in_flight = True
        self.fake.state = "RUNNING"

        self.insurance_check()
        time.sleep(0.3)

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)

    def test_insurance_skipped_when_restart_already_pending(self):
        """An insurance restart is already scheduled: no duplicate is set up."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.controller._EeaAntivirusController__insurance_restart_pending = True
        self.fake.state = "RUNNING"

        self.insurance_check()
        time.sleep(0.3)

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)

    def test_insurance_check_exception_logged(self):
        """The insurance check runs on a Timer thread: an unexpected error
        is logged, never raised."""
        self.controller._EeaAntivirusController__api_ready_seen = True
        self.fake.state = "RUNNING"
        with patch.object(
            self.controller,
            "_EeaAntivirusController__schedule",
            side_effect=RuntimeError("boom"),
        ):
            # Must not raise.
            self.insurance_check()

        self.mock_api.return_value.error.assert_called()

    # ------------------------------------------------------------------
    # Stop tolerance and rebind robustness (issue #172)
    # ------------------------------------------------------------------

    def test_restart_skipped_when_nothing_pending(self):
        """A scheduled restart with no pending generation and no insurance
        flag (e.g. a stale timer after coalescing already settled) skips
        without touching the container."""
        # Must not raise.
        self.restart_guarded()

        self.assertEqual(self.fake.stops, 0)
        self.assertEqual(self.fake.starts, 0)
        self.mock_api.return_value.error.assert_not_called()

    def test_stop_timeout_tolerated_and_restart_continues(self):
        """lxc-stop hangs: the timeout is tolerated (warn only) and the
        restart proceeds best-effort through the start path."""
        self.fake.state = "RUNNING"
        self.controller._EeaAntivirusController__pending_generation = 5
        fake = self.fake

        def hanging_stop(args, **kwargs):
            if (
                isinstance(args, list)
                and args
                and args[0].endswith("container-stop.sh")
            ):
                raise subprocess.TimeoutExpired("container-stop.sh", 30)
            return fake(args, **kwargs)

        self.mock_run.side_effect = hanging_stop

        # Must not raise.
        self.restart_guarded()

        self.mock_api.return_value.warn.assert_called()
        # Already RUNNING: the start path leaves it untouched and the ping
        # loop settles the restart (gate reopens).
        self.assertEqual(self.fake.starts, 0)
        self.assertTrue(
            self._wait_until(
                lambda: not self.controller._EeaAntivirusController__restart_in_flight
            )
        )

    def test_stop_nonzero_rc_and_stuck_state_tolerated(self):
        """lxc-stop returns non-zero and the container stays RUNNING: the
        bounded stop wait times out (warn) and the restart continues."""
        self.fake.state = "RUNNING"
        self.fake.stop_rc = 1  # the fake leaves the state RUNNING
        self.controller._EeaAntivirusController__pending_generation = 6

        with (
            patch(f"{EEA_MODULE}.CONTAINER_STOP_WAIT_TIMEOUT", 0.05),
            patch(f"{EEA_MODULE}.CONTAINER_STOP_POLL_INTERVAL", 0.01),
        ):
            # Must not raise.
            self.restart_guarded()

        self.mock_api.return_value.warn.assert_called()
        self.assertEqual(self.fake.starts, 0)  # already RUNNING: untouched
        self.assertTrue(
            self._wait_until(
                lambda: not self.controller._EeaAntivirusController__restart_in_flight
            )
        )

    def test_rebind_exception_logged(self):
        """An unexpected error inside the RUNNING rebind (ping thread) is
        logged, never raised."""
        self.controller._EeaAntivirusController__restart_in_flight = True
        self.controller._EeaAntivirusController__pending_generation = 7
        self.controller._EeaAntivirusController__restart_target_generation = 5
        with patch.object(
            self.controller,
            "_EeaAntivirusController__schedule",
            side_effect=RuntimeError("boom"),
        ):
            # Must not raise.
            self.controller._EeaAntivirusController__on_container_running()

        self.mock_api.return_value.error.assert_called()

    def test_ping_give_up_reopens_gate_after_failed_restart(self):
        """A ping-loop give-up while a restart is in flight reopens the
        analysis gate: requests fail visibly instead of being deferred
        forever."""
        self.fake.state = ""  # lxc-info fails: state unknown
        self.controller._EeaAntivirusController__restart_in_flight = True
        self.controller._EeaAntivirusController__ping_interval = 0.0
        self.controller._EeaAntivirusController__ping_max_attempts = 2

        self.controller._EeaAntivirusController__ping_eea()

        self.assertTrue(
            self._wait_until(
                lambda: not self.controller._EeaAntivirusController__ping_running
            )
        )
        self.assertFalse(self.controller._EeaAntivirusController__restart_in_flight)
        self.mock_api.return_value.error.assert_called()

    # ------------------------------------------------------------------
    # Force-stop of in-flight scans (Q4)
    # ------------------------------------------------------------------

    def test_force_stop_on_restart_publishes_no_result(self):
        """An in-flight scan force-stopped by the restart publishes NO result
        (a partial verdict must never surface): the scan is killed, the
        worker is freed and recovery relies on the GUI hold/resume."""
        controller = self.controller
        controller._AbstractAntivirusController__state = ComponentState.READY
        self.fake.state = "RUNNING"
        self.fake.scan_gate = threading.Event()
        # odscan killed by stop-all-scans.sh: the scan script exits with a
        # signal-derived return code.
        self.fake.scan_rc = 137

        with patch(f"{EEA_MODULE}.os.path.exists", return_value=True):
            scan_thread = threading.Thread(
                target=controller._analyse_file, args=("/file.txt", "DISK")
            )
            scan_thread.start()
            self.assertTrue(self._wait_until(lambda: self.fake.scans == 1))

            # Restart while the scan is in flight.
            self.remount_callback(9)
            self.assertTrue(self._wait_until(lambda: self.fake.stop_all_calls == 1))
            # The scan is killed: release the fake subprocess.
            self.fake.scan_gate.set()
            scan_thread.join(timeout=10)

        self.assertFalse(scan_thread.is_alive())
        self.assertEqual(self.fake.stop_all_calls, 1)
        # No result published for the aborted file.
        response_calls = [
            call
            for call in self.mock_api.return_value.publish.call_args_list
            if call.args and call.args[0] == f"{TOPIC_ANALYSIS}/response"
        ]
        self.assertEqual(response_calls, [])

    # ------------------------------------------------------------------
    # Robustness: never raise
    # ------------------------------------------------------------------

    def test_remount_callback_exception_never_propagates(self):
        """The remount callback runs on the Safecor watcher thread: any
        unexpected error is logged, never raised."""
        with patch.object(
            self.controller,
            "_EeaAntivirusController__schedule",
            side_effect=RuntimeError("boom"),
        ):
            # Must not raise.
            self.remount_callback(4)

        self.mock_api.return_value.error.assert_called()

    def test_restart_failure_logged_and_gate_reopens(self):
        """An unexpected failure inside the restart sequence is logged and
        the analysis gate reopens: the Timer thread must never crash nor
        wedge the gate."""
        self.fake.state = "RUNNING"
        self.controller._EeaAntivirusController__pending_generation = 5
        fake = self.fake

        def exploding(args, **kwargs):
            if (
                isinstance(args, list)
                and args
                and args[0].endswith("container-stop.sh")
            ):
                raise RuntimeError("container-stop.sh exploded")
            return fake(args, **kwargs)

        self.mock_run.side_effect = exploding

        # Must not raise.
        self.restart_guarded()

        self.assertFalse(self.controller._EeaAntivirusController__restart_in_flight)
        self.mock_api.return_value.error.assert_called()


if __name__ == "__main__":
    unittest.main()
