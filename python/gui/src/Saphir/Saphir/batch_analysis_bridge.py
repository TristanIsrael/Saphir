"""MQTT integration layer for the batch analysis flow (ADR-0020, B2a).

Bridges the pure :class:`~Saphir.batch_orchestrator.BatchOrchestrator` to the
Safecor MQTT API, following the wire protocol in ``docs/development/protocol.md``
(sections 3.3, 3.4, 3.5 and 3.7):

* every dispatched lot is published once on ``saphir/analysis/batch-request``
  (``{run_id, lot_id, disk, files:[{path, fingerprint}]}``).  MQTT broadcast
  delivers the message to **both** AV domains, and the orchestrator invokes
  the dispatch callback once per component, so publishes are deduplicated by
  ``lot_id`` — one message per lot, as required by protocol section 3.7;
* incoming ``response``, ``status`` and ``error`` messages are enqueued on
  the pump owner's wake queue and correlated with the active run by ``run_id``
  + ``lot_id`` when drained, then fed to the orchestrator's
  ``report_file_result`` / ``report_lot_done`` / ``report_lot_error`` — the
  MQTT handlers never mutate the orchestrator on the paho network thread.
  Messages without a ``run_id`` (the legacy per-file flow, Q-A1) or carrying a
  foreign/unknown ``run_id`` or ``lot_id`` are ignored at drain time, and the
  per-file ``saphir/analysis/request`` and ``saphir/analysis/error`` paths
  remain fully handled by ``AnalysisController``;
* while the source disk is held (``source_held`` predicate, D3 stale-failure
  guard): failure verdicts and lot errors are dropped, and completed lots are
  failed instead of resolved, so no terminal verdict is recorded while the
  source is disconnected; ``resume`` re-dispatches the non-terminal files;
* ``status`` lot phases ``scanning`` / ``log-parsing`` are lifecycle noise
  (acknowledged, no slot freed); only ``phase: "done"`` reconciles the lot;
* the orchestrator pipeline advances (``pump``) after every correlated MQTT
  event, after ``start``/``resume``, and from the background worker started
  by :meth:`start_pump_loop`; the orchestrator is only ever mutated by its
  pump owner (the worker, or the calling thread when no worker runs);

Fingerprint acquisition (B2b) publishes ``Topics.FILE_FINGERPRINT`` requests
through sys-usb and blocks the pump thread until the correlated response
arrives; a timeout or an empty/missing fingerprint raises, which the
orchestrator maps to the terminal ``FileFingerprintError`` status.  The run's
disk is tracked only once the start is applied (N-6): a fingerprint request
still draining from a discarded run fails the provider's disk guard instead
of being attributed to the next run.  Per-file
status changes refresh the shared files dict and are announced through the
injected ``status_emitter`` (the application controller's ``fileUpdated``
signal).  MQTT callbacks only enqueue correlated events and pump wake-ups —
they never mutate the orchestrator nor block the network thread on a
fingerprint round-trip.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Iterable, Sequence

from libsaphir import TOPIC_ANALYSIS, AnalysisLot, FileStatus
from PySide6.QtCore import QObject
from safecor import Api, MqttHelper, Topics

from .batch_orchestrator import (
    BatchOrchestrator,
    FileStatusCallback,
    FingerprintProvider,
    RunCompleteCallback,
    RunSummary,
)

# Lot lifecycle phases announced on ``status`` (protocol section 3.4).  Only
# ``done`` carries counters and frees a dispatch slot.
LOT_PHASES = frozenset({"scanning", "log-parsing", "done"})

# Timeout (seconds) of one sys-usb fingerprint round-trip.  The per-file flow
# waits indefinitely; the batch pipeline bounds the wait instead, so a stalled
# hash cannot freeze the whole run.  Exceeding it — like an empty or missing
# fingerprint — raises, and the orchestrator marks the file
# ``FileFingerprintError``.
FINGERPRINT_TIMEOUT_S = 600.0

# Join timeout (seconds) when stopping the background pump worker.
PUMP_JOIN_TIMEOUT_S = 2.0

# Timeout (seconds) of the synchronous handshake of ``start()`` with the pump
# worker: the queued start command must be applied by the worker (the sole
# orchestrator owner) within this window, otherwise ``start()`` raises.  The
# window only has to cover one drain-and-pump cycle; a fingerprint round trip
# in progress is woken by ``reset()`` first, never waited out here.
START_APPLY_TIMEOUT_S = 10.0

# Queue poll interval (seconds) of the background pump worker: on expiry it
# runs a safety pump (correlated events can be lost if a message arrives
# before the subscription is acknowledged).
PUMP_POLL_INTERVAL_S = 1.0

_LOGGER = logging.getLogger(__name__)


def _source_not_held() -> bool:
    """Default ``source_held`` predicate: the source disk is never held."""
    return False


class FingerprintUnavailableError(RuntimeError):
    """sys-usb could not fingerprint a file (timeout, empty or missing result).

    Raised by the default fingerprint provider; the orchestrator maps any
    provider failure to the terminal ``FileFingerprintError`` status.
    """


class BatchAnalysisBridge(QObject):
    """Wires a :class:`BatchOrchestrator` to the Safecor MQTT API.

    Parameters
    ----------
    components : sequence of str
        The AV component names lots are dispatched to (at least
        ``ANTIVIRUS_NEEDED``), e.g. ``["ClamAV", "ESET"]``.
    fingerprint_provider : callable, optional
        ``path -> fingerprint`` provider injected into the orchestrator.
        Defaults to the sys-usb round-trip (see
        :meth:`__default_fingerprint_provider`); injectable for tests.
    file_updated : callable, optional
        ``path -> FileStatus`` callback invoked on every per-file status
        change.  Defaults to refreshing the shared files dict and calling
        ``status_emitter`` (see :meth:`__default_file_updated`).
    on_run_complete : callable, optional
        Invoked once with the :class:`~Saphir.batch_orchestrator.RunSummary`
        when every file of the run reached a terminal status.  Completions of
        a run discarded by :meth:`reset` are dropped while the discard is in
        progress (N6-R1): forwarding is re-armed by the next :meth:`start`,
        before the new run is applied (N6-R1-B).
    api : object, optional
        The Safecor ``Api`` instance (injectable for tests without a broker).
    files : dict, optional
        The shared files dict (``FileQueue.files``) whose entries are kept in
        sync with the orchestrator's per-file statuses.  Defaults to an empty
        dict (introspection only).
    status_emitter : callable, optional
        ``(filepath, fields) -> None`` callback invoked after the dict refresh
        of the default ``file_updated`` sink — the application controller
        emits its ``fileUpdated`` signal through it.
    fingerprint_timeout_s : float, optional
        Bound of one sys-usb fingerprint round-trip; defaults to
        :data:`FINGERPRINT_TIMEOUT_S` (tests inject a small value).
    source_held : callable, optional
        ``() -> bool`` predicate reporting whether the source disk is held
        (disconnected).  While it returns True, failure verdicts and lot
        errors are dropped and completed lots are failed instead of
        resolved (D3 stale-failure guard, mirroring the per-file flow);
        defaults to never held.
    """

    def __init__(
        self,
        components: Sequence[str],
        fingerprint_provider: FingerprintProvider | None = None,
        file_updated: FileStatusCallback | None = None,
        on_run_complete: RunCompleteCallback | None = None,
        api: Api | None = None,
        files: dict | None = None,
        status_emitter: Callable[[str, list], None] | None = None,
        fingerprint_timeout_s: float | None = None,
        source_held: Callable[[], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        QObject.__init__(self, parent)
        self.__api = api if api is not None else Api()
        self.__published_lot_ids: set[str] = set()
        self.__files: dict = files if files is not None else {}
        self.__status_emitter = status_emitter
        self.__source_held = _source_not_held if source_held is None else source_held
        self.__fingerprint_timeout_s = (
            FINGERPRINT_TIMEOUT_S
            if fingerprint_timeout_s is None
            else fingerprint_timeout_s
        )
        # Disk of the active run, tracked here because the orchestrator keeps
        # it private; consumed by the default fingerprint provider.  Cleared
        # on ``start``/``reset`` and set only when the start is applied (N-6).
        self.__disk: str = ""
        # Discard latch (N6-R1): set synchronously by ``reset()`` while a run
        # is being discarded, so the completion of the discarded run — which
        # can still fire from the pump worker's in-progress ``pump()`` while
        # the queued reset (and a preceding stop) are not applied yet — is
        # dropped at the forwarding gate instead of reaching the controller.
        # Cleared by ``start`` before the new run is applied (inline path or
        # applied start command), so a zero-lot run's synchronous completion
        # is delivered too (N6-R1-B).
        self.__discard_in_progress: bool = False
        # Fingerprint round-trip state: pending responses keyed by
        # (filepath, disk), one event per in-flight request, plus a guard so
        # only one fingerprint runs at a time (the provider is called inline
        # from the pump, file by file).
        self.__fingerprint_lock = threading.Lock()
        self.__pending_fingerprints: dict[tuple[str, str], threading.Event] = {}
        self.__fingerprint_results: dict[tuple[str, str], str] = {}
        # MQTT callbacks run on the paho network thread: they only enqueue
        # correlated events and wake-ups, never mutate the orchestrator nor
        # block (a blocking handler would starve the very response it waits
        # for).  Items are ``(kind, payload)`` pairs: ``"response"`` /
        # ``"status"`` / ``"error"`` carry one correlated analysis event to
        # apply, ``"command"`` carries a lifecycle mutation (``start`` /
        # ``stop`` / ``resume`` / ``reset``) for the pump owner to apply
        # (N-1), ``"wake"`` is a pump request without an event and ``"stop"``
        # is the worker shutdown signal.  The pump worker started by
        # ``start_pump_loop`` drains and applies them; without a worker the
        # bridge drains and pumps inline (synchronous unit tests,
        # single-threaded embedders).
        self.__wake_queue: queue.Queue[tuple[str, dict]] = queue.Queue()
        self.__pump_thread: threading.Thread | None = None
        self.__pump_stop = threading.Event()
        # The controller's completion callback, forwarded through the discard
        # gate ``__notify_run_complete`` (N6-R1).
        self.__on_run_complete = on_run_complete
        self.__orchestrator = BatchOrchestrator(
            components=components,
            dispatch_lot=self.__publish_lot,
            fingerprint=fingerprint_provider or self.__default_fingerprint_provider,
            file_updated=file_updated or self.__default_file_updated,
            on_run_complete=self.__notify_run_complete,
        )
        self.__api.add_message_callback(self.__on_api_message)
        self.__api.subscribe(f"{TOPIC_ANALYSIS}/response")
        self.__api.subscribe(f"{TOPIC_ANALYSIS}/status")
        self.__api.subscribe(f"{TOPIC_ANALYSIS}/error")
        self.__api.subscribe(f"{Topics.FILE_FINGERPRINT}/response")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def orchestrator(self) -> BatchOrchestrator:
        """The wrapped orchestrator (introspection and B2b wiring)."""
        return self.__orchestrator

    @property
    def run_id(self) -> str | None:
        """The ``run_id`` of the active run, or None when no run exists."""
        return self.__orchestrator.run_id

    def start(self, disk: str, files: Iterable[tuple[str, object]]) -> str:
        """Begin a run over ``(path, size)`` pairs and pump the first lot.

        The ``run_id`` is returned synchronously (the controller wires the
        first lot on its return value): with a pump worker running the start
        command is queued for the worker — the sole orchestrator owner (N-1)
        — and this method blocks on a bounded handshake until the worker
        applied it; without a worker, or when the caller is the worker itself
        (the ``on_run_complete`` → controller → ``start()`` chain), the
        orchestrator is mutated inline and the caller pumps.

        ``__disk`` is tracked only once the start is actually applied (by the
        worker, or inline here): the caller clears it first, so a fingerprint
        request still draining from the previous run fails the provider's
        disk guard instead of being attributed to the new disk (N-6).  The
        discard latch (N6-R1) is cleared before the run is applied, re-arming
        the completion forwarding for the new run: a zero-lot run (empty file
        list) completes synchronously inside ``orchestrator.start``, so
        clearing it only afterwards would drop the new run's own legitimate
        completion (N6-R1-B).
        """
        self.__disk = ""
        if self.__worker_owns_pump():
            return self.__start_on_worker(disk, files)
        # Clear the discard latch BEFORE starting (N6-R1-B): a zero-lot run
        # (empty file list) completes synchronously inside
        # ``orchestrator.start`` — ``__check_run_complete`` passes vacuously
        # when there are no files — so clearing after the call would drop the
        # new run's own completion at the gate.  Safe here: the pump owner is
        # single-threaded with a FIFO queue, so by the time start() runs any
        # stale pump cycle queued before reset() has already been processed —
        # clearing early cannot let a stale completion through.  In the
        # re-entrant case (caller is the pump worker itself) the queue ordering
        # does not protect: the backstop is the controller's run_id guard,
        # ``__on_batch_run_complete`` rejecting any summary whose run_id does
        # not match the active run.
        self.__discard_in_progress = False
        run_id = self.__orchestrator.start(disk, files)
        self.__disk = disk
        self.__published_lot_ids.clear()
        self.__wake_pump()
        return run_id

    def __start_on_worker(self, disk: str, files: Iterable[tuple[str, object]]) -> str:
        """Queue the start command and wait for the worker to apply it.

        The command carries a completion event and a result dict: the worker
        stores the ``run_id`` — or the exception ``orchestrator.start``
        raised — in the payload and always sets the event, so a failed start
        surfaces here as the original exception instead of killing the
        worker's drain cycle.
        """
        done = threading.Event()
        result: dict = {}
        self.__wake_queue.put(
            (
                "command",
                {
                    "action": "start",
                    "disk": disk,
                    "files": list(files),
                    "done": done,
                    "result": result,
                },
            )
        )
        if not done.wait(START_APPLY_TIMEOUT_S):
            raise RuntimeError(
                "the pump worker did not apply the batch start command within "
                f"{START_APPLY_TIMEOUT_S}s"
            )
        if "error" in result:
            raise result["error"]
        return result["run_id"]

    def stop(self) -> None:
        """Halt new dispatch; in-flight lots may still resolve.

        Fire-and-forget: with a pump worker running the stop command is queued
        for it (N-1), otherwise the orchestrator is mutated inline.  The
        worker's own drain-and-pump cycle observes the halt.
        """
        if self.__worker_owns_pump():
            self.__wake_queue.put(("command", {"action": "stop"}))
            return
        self.__orchestrator.stop()

    def resume(self) -> None:
        """Resume dispatch under the same ``run_id`` and pump.

        Fire-and-forget, like :meth:`stop` (N-1): the queued command is
        applied by the pump worker, whose drain-and-pump cycle then
        re-dispatches the pending files.
        """
        if self.__worker_owns_pump():
            self.__wake_queue.put(("command", {"action": "resume"}))
            return
        self.__orchestrator.resume()
        self.__wake_pump()

    def reset(self) -> None:
        """Discard the run, its dispatch registry and the fingerprint round-trips.

        The orchestrator mutation follows the lifecycle rule (N-1): queued for
        the pump worker when one runs and the caller is not the worker, inline
        otherwise.  The fingerprint registries are purged here on the caller
        thread — immediately, not when the command is applied — under
        ``__fingerprint_lock``:

        * a late fingerprint response from the discarded run finds no pending
          entry and is ignored, so it can never be attributed to a subsequent
          run;
        * every waiter blocked on an in-flight round-trip is woken after the
          purge (N-2): it finds no result, raises ``FingerprintUnavailableError``
          promptly and the discarded run absorbs the error.  Without the wake
          the waiter would block until the round-trip timeout, and a following
          ``start`` would wait behind it;
        * ``__disk`` is cleared first, so the next file of the discarded lot
          fails the provider's disk guard instead of publishing a fresh
          round-trip for a run that is already gone;
        * the discard latch is set here, synchronously (N6-R1): the discarded
          run's completion can still fire from the pump worker's in-progress
          ``pump()`` — while this reset (and a preceding stop) sit queued and
          ``run_id``/``stopped`` still look valid to the controller's guards —
          and is dropped at the forwarding gate instead of being honoured.

        A subsequent ``start`` re-requests the same ``(filepath, disk)`` fresh,
        without an "already in flight" conflict; the FIFO wake queue keeps the
        reset ordered before it.  The ``start`` clears the discard latch —
        before applying the new run, so a zero-lot run's synchronous
        completion is delivered too (N6-R1-B) — re-arming the completion
        forwarding.
        """
        self.__discard_in_progress = True
        self.__disk = ""
        self.__published_lot_ids.clear()
        with self.__fingerprint_lock:
            waiters = list(self.__pending_fingerprints.values())
            self.__pending_fingerprints.clear()
            self.__fingerprint_results.clear()
        for event in waiters:
            event.set()
        if self.__worker_owns_pump():
            self.__wake_queue.put(("command", {"action": "reset"}))
            return
        self.__orchestrator.reset()

    def pump(self) -> None:
        """Advance the orchestrator pipeline by one lot step.

        Safe to call from any thread: the orchestrator itself is only ever
        mutated from the caller's thread, so the application controller must
        drive every pump through a single owner (the pump worker below, or
        the event thread when no worker runs).
        """
        self.__orchestrator.pump()

    def start_pump_loop(self) -> None:
        """Start the background worker that drains MQTT events and pumps.

        The worker owns the orchestrator while it runs: MQTT handlers only
        enqueue correlated events and wake-ups (they must never mutate the
        orchestrator nor block the paho network thread), and the worker
        blocks on the queue, waking on every event.  Without a worker,
        handlers drain and pump inline on the network thread — fine for
        synchronous unit tests, but unsafe with a blocking fingerprint
        provider, so production wiring always starts the loop.
        """
        if self.__pump_thread is not None and self.__pump_thread.is_alive():
            return
        self.__pump_stop.clear()
        self.__pump_thread = threading.Thread(
            target=self.__pump_worker, name="batch-analysis-pump", daemon=True
        )
        self.__pump_thread.start()

    def stop_pump_loop(self) -> None:
        """Stop the background pump worker, if any (joins it briefly).

        When the join times out — the worker is stuck inside a blocking
        fingerprint round-trip — the reference is kept: dropping it would let
        the MQTT thread pump inline while the stuck worker is still alive,
        mutating the orchestrator from two threads.  The reference self-heals
        once the worker exits (``start_pump_loop``/``__wake_pump`` check
        ``is_alive()``).
        """
        thread = self.__pump_thread
        if thread is not None and thread.is_alive():
            self.__pump_stop.set()
            # Unblock a pending queue.get so the worker can observe the stop.
            self.__wake_queue.put(("stop", {}))
            thread.join(PUMP_JOIN_TIMEOUT_S)
            if not thread.is_alive():
                self.__pump_thread = None
        else:
            self.__pump_thread = None

    def __pump_worker(self) -> None:
        """Drain the wake queue: apply the queued events, then pump once.

        The worker is the sole owner of the orchestrator: the MQTT handlers
        only enqueue ``(kind, payload)`` items, and the correlation guards
        and ``report_*`` calls happen here (or inline, when no worker runs) —
        never on the paho network thread.  Each wake-up applies the item
        that woke it plus every other queued event, then triggers one
        orchestrator step.  A fingerprint round trip happens inside
        ``pump`` (the provider blocks until the response arrives), so the
        queue is only drained beforehand: no second lot is fingerprinted
        while one is in flight.  An unexpected failure inside the drain or
        the pump is logged and the loop continues: the worker must outlive
        any single bad event or pipeline exception.
        """
        while not self.__pump_stop.is_set():
            item = None
            try:
                item = self.__wake_queue.get(timeout=PUMP_POLL_INTERVAL_S)
            except queue.Empty:
                # Periodic safety pump: correlated events can be lost if a
                # message arrives before the subscription is acknowledged.
                pass
            try:
                # The blocking get() consumed one item: apply it before the
                # rest of the queue, so no event is ever dropped.
                if item is not None:
                    self.__apply_item(item)
                self.__drain_queued_events()
                self.pump()
            except Exception:
                # The worker must survive any single failure: a poison event
                # or a pipeline exception must not stop the analysis run for
                # good; ``.exception()`` logs the traceback for diagnosis.
                _LOGGER.exception("batch analysis pump failed; continuing")

    # ------------------------------------------------------------------
    # Dispatch callback (orchestrator -> MQTT)
    # ------------------------------------------------------------------

    def __publish_lot(self, component: str, lot: AnalysisLot) -> None:
        """Publish one lot on ``batch-request``, once per ``lot_id``.

        The orchestrator invokes this callback once per target component;
        MQTT broadcast delivers a single message to both AV domains, so the
        lot is published only the first time it is seen (protocol section
        3.7: one message per lot).  ``component`` is kept for callback
        signature symmetry and is not part of the payload.
        """
        del component  # broadcast topic: one publish covers both domains
        if lot.lot_id in self.__published_lot_ids:
            return
        self.__published_lot_ids.add(lot.lot_id)
        payload = {
            "run_id": lot.run_id,
            "lot_id": lot.lot_id,
            "disk": lot.disk,
            "files": [
                {"path": lot_file.path, "fingerprint": lot_file.fingerprint}
                for lot_file in lot.files
            ],
        }
        self.__api.publish(f"{TOPIC_ANALYSIS}/batch-request", payload)

    # ------------------------------------------------------------------
    # Run completion gate (orchestrator -> controller)
    # ------------------------------------------------------------------

    def __notify_run_complete(self, summary: RunSummary) -> None:
        """Forward a run completion, unless a discard is in progress (N6-R1).

        ``stop()`` and ``reset()`` are fire-and-forget queue puts applied
        later by the pump worker: the completion of a discarded run can still
        fire from inside the worker's in-progress ``pump()`` — while the
        restart sequence (stop/reset/start) is queued and ``run_id`` and
        ``stopped`` still look valid to the controller's guards.  ``reset()``
        sets the discard latch synchronously on the caller thread, so this
        gate drops the stale summary instead of forwarding it.  ``start``
        clears the latch BEFORE the new run is applied (inline path or
        applied start command, N6-R1-B): a zero-lot run (empty file list)
        completes synchronously inside ``orchestrator.start``, so clearing
        it only afterwards would drop the new run's own completion — the new
        run's completion is always delivered.
        """
        if self.__discard_in_progress:
            return
        if self.__on_run_complete is not None:
            self.__on_run_complete(summary)

    # ------------------------------------------------------------------
    # MQTT message correlation (AV domains -> orchestrator)
    # ------------------------------------------------------------------

    def __on_api_message(self, topic: str, payload: dict) -> None:
        """Route one MQTT message; never block the paho network thread.

        Analysis messages are enqueued on the wake queue for the pump owner
        to correlate and apply — the orchestrator is only ever mutated by its
        owner.  Fingerprint responses are stored inline and their waiting
        provider woken: they never touch the orchestrator, so they legitimately
        stay on the network thread.
        """
        if topic == f"{TOPIC_ANALYSIS}/response":
            self.__handle_response(payload)
        elif topic == f"{TOPIC_ANALYSIS}/status":
            self.__handle_status(payload)
        elif topic == f"{TOPIC_ANALYSIS}/error":
            self.__handle_error(payload)
        elif topic == f"{Topics.FILE_FINGERPRINT}/response":
            self.__handle_fingerprint_response(payload)

    def __enqueue_event(self, kind: str, payload: dict) -> None:
        """Queue one correlated analysis event for the pump owner to apply.

        Runs on the paho network thread: the item is the wake-up itself (the
        worker blocks on the queue), so no separate signal is needed when a
        worker is running.  Without a worker the caller drains and pumps
        inline via :meth:`__wake_pump`.
        """
        self.__wake_queue.put((kind, payload))
        self.__wake_pump()

    def __wake_pump(self) -> None:
        """Ask the pump owner to drain the wake queue and pump.

        With a pump worker running, the worker owns the orchestrator and a
        wake item is queued.  Without one (synchronous unit tests,
        single-threaded embedders) the caller drains the queued events and
        pumps inline, as B2a did.
        """
        if self.__pump_thread is not None and self.__pump_thread.is_alive():
            self.__wake_queue.put(("wake", {}))
        else:
            self.__drain_queued_events()
            self.pump()

    def __worker_owns_pump(self) -> bool:
        """True when the pump worker runs and the caller is not the worker.

        The worker is the sole orchestrator owner (N-1): lifecycle methods
        queue their mutation for it instead of mutating on the caller thread,
        so no run state is ever half-built under a concurrent pump.  Two
        cases keep the mutation inline: no worker (synchronous unit tests,
        single-threaded embedders) and the worker itself — the
        ``on_run_complete`` callback chain (``__check_run_complete`` →
        controller → ``reset()``/``start()``) runs on the worker thread and
        must not queue commands behind its own pump.
        """
        thread = self.__pump_thread
        return (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        )

    def __drain_queued_events(self) -> None:
        """Apply every correlated event currently queued, in order.

        Called by the pump owner only (the worker, or the inline fallback):
        the correlation guards (``run_id``/``lot_id``, payload shape, D3
        source-held) run here, on the owner's thread, so the orchestrator is
        never mutated by the MQTT handlers.
        """
        while True:
            try:
                item = self.__wake_queue.get_nowait()
            except queue.Empty:
                return
            self.__apply_item(item)

    def __apply_item(self, item: tuple[str, dict]) -> None:
        """Apply one queued ``(kind, payload)`` item.

        ``"response"``/``"status"``/``"error"`` items carry one correlated
        event and are applied through the guarded ``__apply_*`` methods;
        ``"command"`` items carry a lifecycle mutation applied here on the
        pump owner thread (N-1); ``"wake"``/``"stop"`` items are wake-up
        signals without an event and unknown kinds are ignored.
        """
        kind, payload = item
        if kind == "response":
            self.__apply_response(payload)
        elif kind == "status":
            self.__apply_status(payload)
        elif kind == "error":
            self.__apply_error(payload)
        elif kind == "command":
            self.__apply_command(payload)

    def __apply_command(self, payload: dict) -> None:
        """Apply one queued lifecycle command on the pump owner thread (N-1).

        The start command carries the caller's completion handshake: the
        ``run_id`` — or the exception ``orchestrator.start`` raised — is
        stored in the result dict and the caller's event is always set, so a
        failed start surfaces at the caller (``start()`` re-raises) instead
        of interrupting the worker's drain cycle.  A successful start also
        tracks the run's disk here on the owner thread (N-6), so fingerprint
        requests still draining from a previous run fail the disk guard
        instead of being attributed to the new run.
        """
        action = payload.get("action")
        if action == "start":
            result = payload["result"]
            try:
                # Clear the discard latch BEFORE starting (N6-R1-B): a zero-lot
                # run (empty file list) completes synchronously inside
                # ``orchestrator.start``, so clearing afterwards would drop the
                # new run's own legitimate completion at the gate.  Safe on
                # this single-threaded, FIFO worker: by the time this command
                # is applied, any stale pump cycle queued before ``reset()``
                # has already been processed — clearing early cannot let a
                # stale completion through.  Should ``orchestrator.start``
                # raise, the stale window is already past (the reset command
                # applied before this one discarded the old run), so leaving
                # the latch cleared is fine; the next ``reset()`` re-arms it.
                self.__discard_in_progress = False
                result["run_id"] = self.__orchestrator.start(
                    payload["disk"], payload["files"]
                )
                # Track the disk only once the run exists (N-6): the worker
                # pumps right after this command, so the first fingerprint
                # request of the new run sees the right disk, while requests
                # still draining from a previous run hit the disk guard.
                self.__disk = payload["disk"]
            except Exception as exc:  # noqa: BLE001 - handed back to the caller
                result["error"] = exc
            finally:
                payload["done"].set()
        elif action == "stop":
            self.__orchestrator.stop()
        elif action == "resume":
            self.__orchestrator.resume()
        elif action == "reset":
            self.__orchestrator.reset()

    def __matches_run(self, payload: dict) -> bool:
        """True when the payload belongs to the active run.

        Correlation is ``run_id`` + ``lot_id`` scoped (protocol section 3.7):
        messages without a ``run_id`` (legacy per-file flow), with a foreign
        ``run_id`` or with an unknown ``lot_id`` do not match.
        """
        run_id = self.__orchestrator.run_id
        if run_id is None:
            return False
        if payload.get("run_id") != run_id:
            return False
        return payload.get("lot_id") in self.__published_lot_ids

    def __handle_response(self, payload: dict) -> None:
        """Queue one per-file verdict for the pump owner to apply.

        Runs on the paho thread: it must not touch the orchestrator (HIGH-1).
        The correlated event is enqueued and the pump woken; the guards and
        the verdict recording happen in :meth:`__apply_response`.
        """
        self.__enqueue_event("response", payload)

    def __apply_response(self, payload: dict) -> None:
        """Apply one queued per-file verdict; records it in the orchestrator."""
        if not self.__matches_run(payload):
            return
        if not MqttHelper.check_payload(payload, ["component", "filepath", "success"]):
            return
        fingerprint_error = bool(payload.get("fingerprint_error"))
        success = bool(payload.get("success"))
        # D3 stale-failure guard (mirrors the per-file flow): while the
        # source is held, scan failures are caused by the disconnection,
        # not by the file — drop them; resume re-dispatches the files.
        if self.__source_held() and (not success or fingerprint_error):
            return
        if fingerprint_error:
            verdict = FileStatus.FileAnalysisError
        elif success:
            verdict = FileStatus.FileClean
        else:
            verdict = FileStatus.FileInfected
        self.__orchestrator.report_file_result(
            payload.get("component", ""),
            payload.get("filepath", ""),
            verdict,
        )

    def __handle_status(self, payload: dict) -> None:
        """Queue one lot lifecycle event for the pump owner to apply.

        Runs on the paho thread: enqueue only (HIGH-1); the correlation and
        the ``done`` reconciliation happen in :meth:`__apply_status`.
        """
        self.__enqueue_event("status", payload)

    def __apply_status(self, payload: dict) -> None:
        """Apply one queued lifecycle event; only ``done`` reconciles the lot."""
        phase = payload.get("phase")
        if phase not in LOT_PHASES:
            # Per-file progress shape (no ``phase``) or unknown phase: the
            # per-file flow owns it (Q-A1), the batch layer stays silent.
            return
        if not self.__matches_run(payload):
            return
        if phase != "done":
            # ``scanning`` / ``log-parsing``: lifecycle noise, no slot freed.
            return
        if not MqttHelper.check_payload(payload, ["component"]):
            return
        component = payload.get("component", "")
        lot_id = payload.get("lot_id", "")
        if self.__source_held():
            # D3: while the source is held, a completed lot must not resolve
            # its files to a terminal status — any failure verdicts recorded
            # so far are stale.  Route through the error path instead: the
            # slots are freed and the files stay non-terminal, so ``resume``
            # re-dispatches them.
            self.__orchestrator.report_lot_error(component, lot_id)
        else:
            self.__orchestrator.report_lot_done(component, lot_id)

    def __handle_error(self, payload: dict) -> None:
        """Queue one lot-shaped error for the pump owner to apply.

        Runs on the paho thread: enqueue only (HIGH-1); the guards and the
        lot error recording happen in :meth:`__apply_error`.

        The error topic carries two shapes: the legacy per-file shape
        ``{disk, filepath, error}`` (no ``run_id``, protocol section 3.5),
        which stays owned by the per-file flow (Q-A1) and fails
        :meth:`__matches_run`, and the lot-shaped error additionally
        carrying ``component``, ``run_id`` and ``lot_id``.  A non-empty
        ``error`` field is required.  No verdict is recorded for the lot's
        files: they stay non-terminal and ``resume`` re-dispatches them.
        While the source is held, the error is dropped (D3).
        """
        self.__enqueue_event("error", payload)

    def __apply_error(self, payload: dict) -> None:
        """Apply one queued lot error; fails the lot without verdicts."""
        if not self.__matches_run(payload):
            return
        if not MqttHelper.check_payload(payload, ["component", "error"]):
            return
        if not payload.get("error"):
            # check_payload only rejects missing/None keys: an empty error
            # string is protocol garbage.
            return
        if self.__source_held():
            return
        self.__orchestrator.report_lot_error(
            payload.get("component", ""),
            payload.get("lot_id", ""),
        )

    # ------------------------------------------------------------------
    # Default fingerprint provider (sys-usb round-trip, B2b)
    # ------------------------------------------------------------------

    def __default_fingerprint_provider(self, path: str) -> str:
        """Fingerprint ``path`` through sys-usb and block until answered.

        Publishes the ``Topics.FILE_FINGERPRINT`` request (same wire contract
        as the per-file flow) and blocks the calling thread on the correlated
        response, keyed by ``(filepath, disk)``.  An empty or missing
        fingerprint, a missing response within :attr:`__fingerprint_timeout_s`
        or a failed request raises :class:`FingerprintUnavailableError`, which
        the orchestrator maps to the terminal ``FileFingerprintError``.

        Must not run on the paho network thread: the response callback would
        be starved by the wait itself.  Production wiring drives the pump from
        :meth:`start_pump_loop`'s worker thread; inline pumping (no worker)
        is only safe with a non-blocking injected provider.
        """
        disk = self.__disk
        if not disk:
            raise FingerprintUnavailableError(
                f"no disk tracked for fingerprint request of {path}"
            )
        key = (path, disk)
        event = threading.Event()
        with self.__fingerprint_lock:
            if key in self.__pending_fingerprints:
                raise FingerprintUnavailableError(
                    f"fingerprint already in flight for {path}"
                )
            self.__pending_fingerprints[key] = event
            self.__fingerprint_results.pop(key, None)
        try:
            self.__api.get_file_fingerprint(path, disk)
        except Exception:
            # The request itself failed: drop the pending entry and fail fast
            # instead of waiting for a response that will never come.
            with self.__fingerprint_lock:
                self.__pending_fingerprints.pop(key, None)
            raise
        if not event.wait(self.__fingerprint_timeout_s):
            with self.__fingerprint_lock:
                self.__pending_fingerprints.pop(key, None)
                self.__fingerprint_results.pop(key, None)
            raise FingerprintUnavailableError(
                f"fingerprint of {path} timed out after {self.__fingerprint_timeout_s}s"
            )
        with self.__fingerprint_lock:
            self.__pending_fingerprints.pop(key, None)
            fingerprint = self.__fingerprint_results.pop(key, "")
        if not fingerprint:
            raise FingerprintUnavailableError(
                f"empty fingerprint for {path} on disk {disk}"
            )
        return fingerprint

    def __handle_fingerprint_response(self, payload: dict) -> None:
        """Correlate one sys-usb fingerprint response and wake its waiter.

        Runs on the paho network thread: it only records the result and sets
        the waiting event, never pumps.  Responses for files this bridge did
        not request (the per-file flow, unknown disks) are ignored here —
        ``AnalysisController`` owns those.

        Wire contract (shared with the per-file flow, deliberately without a
        ``run_id``): the request/response pair is keyed by ``(filepath,
        disk)`` only, because ``sys-usb`` is a single shared domain outside
        any Saphir run — it cannot echo a run identity it never received.
        Content-addressing by ``(filepath, disk)`` is what makes this safe:
        a response is attributed to the bridge only when that exact key has
        a pending waiter.  Stale responses from a discarded run are made
        harmless by :meth:`reset`, which clears both registries: a late
        response finds no pending entry and is dropped, and the next run
        re-requests the same key fresh.
        """
        if not MqttHelper.check_payload(payload, ["filepath", "disk", "fingerprint"]):
            return
        key = (payload["filepath"], payload["disk"])
        with self.__fingerprint_lock:
            event = self.__pending_fingerprints.get(key)
            if event is None:
                return
            self.__fingerprint_results[key] = payload["fingerprint"]
            event.set()

    # ------------------------------------------------------------------
    # Default status sink (shared dict refresh + fileUpdated emission)
    # ------------------------------------------------------------------

    def __default_file_updated(self, path: str, status: FileStatus) -> None:
        """Refresh the shared files dict entry, then announce the change.

        The dict is updated before the emitter runs so sinks reading it from
        the ``fileUpdated`` signal (the queue list model) observe the new
        status.  ``progress`` follows the per-file convention: 0 while the
        file is being prepared, 100 once the status is terminal.
        """
        entry = self.__files.get(path)
        if entry is not None:
            entry["status"] = status
            # Carry the copy exclusion into the shared dict: the copy step
            # (FileQueue.get_clean_files) skips entries flagged ``skip_copy``.
            # The orchestrator sets the flag before emitting the terminal
            # status, so the introspection below is always up to date.
            entry["skip_copy"] = self.__orchestrator.is_copy_skipped(path)
            if status in (
                FileStatus.FileFingerprinting,
                FileStatus.FileAnalysisRequested,
            ):
                entry["progress"] = 0
            elif status in (
                FileStatus.FileClean,
                FileStatus.FileInfected,
                FileStatus.FileAnalysisError,
                FileStatus.FileFingerprintError,
            ):
                entry["progress"] = 100
        if self.__status_emitter is not None:
            self.__status_emitter(path, ["status", "progress"])
