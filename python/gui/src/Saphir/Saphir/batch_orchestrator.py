"""Pure-Python batch orchestrator: the run registry, lot dispatch, the
fingerprint-before-analysis pipeline and verdict consensus (ADR-0020 core).

Analysis runs are planned with :func:`Saphir.lot_planner.plan_lots` and
dispatched as lots: every lot is published to **all** AV components
(consensus needs both verdicts, ``ANTIVIRUS_NEEDED = 2``), at most
:data:`MAX_IN_FLIGHT_LOTS_PER_COMPONENT` lots are in flight per component,
and each file is fingerprinted on ``sys-usb`` *before* its lot is
dispatched.  Lot N+1 fingerprinting overlaps lot N scanning, so analysis
starts after roughly one lot of hashing, not the whole disk.

Run control follows protocol section 3.6: :meth:`BatchOrchestrator.stop`
halts dispatch (in-flight lots may still resolve), :meth:`BatchOrchestrator.resume`
re-dispatches only files without a terminal verdict — and only to the
components still missing that verdict — under new ``lot_id``s within the
same ``run_id``, and :meth:`BatchOrchestrator.reset` discards the whole run
registry.

The module is deliberately pure (no Qt, no MQTT, no I/O): every side effect
goes through callables injected at construction time:

* ``dispatch_lot(component, lot)`` — publishes one lot to one AV component
  (the MQTT layer maps this to ``saphir/analysis/batch-request``);
* ``fingerprint(path)`` — computes a file fingerprint on ``sys-usb``
  (``get_file_fingerprint``); raising signals a fingerprint error;
* ``file_updated(path, status)`` — per-file status transitions, mapped by
  the GUI layer onto the existing ``fileUpdated(filepath, roles)`` MVVM path;
* ``on_run_complete(summary)`` — fired once when every file of the run
  reached a terminal status.

Event-driven inputs (AV ``response``/``status`` messages) are fed back in
through :meth:`BatchOrchestrator.report_file_result` and
:meth:`BatchOrchestrator.report_lot_done`.  The pipeline advances by
repeatedly calling :meth:`BatchOrchestrator.pump`: one pump fingerprints the
head pending lot and dispatches it when a window slot is free.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from libsaphir import ANTIVIRUS_NEEDED, AnalysisLot, FileStatus, LotFile

from Saphir.lot_planner import plan_lots

# Hard bound on the number of lots in flight per AV component (ESET: K=4
# workers verified safe; rc=100 beyond 5 concurrent ``odscan`` invocations).
# A slot frees when the component announces its lot's ``phase: "done"``.
MAX_IN_FLIGHT_LOTS_PER_COMPONENT = 4

# Statuses a terminal file can carry: such files are final and are never
# re-scanned by resume (protocol section 3.6 lot-based note, ADR-0020).
TERMINAL_STATUSES = frozenset(
    {
        FileStatus.FileClean,
        FileStatus.FileInfected,
        FileStatus.FileAnalysisError,
        FileStatus.FileFingerprintError,
    }
)

# Verdicts an AV component may report for a single file (``response``
# payload); anything else is protocol garbage and ignored.
_COMPONENT_VERDICTS = frozenset(
    {
        FileStatus.FileClean,
        FileStatus.FileInfected,
        FileStatus.FileAnalysisError,
    }
)

DispatchCallback = Callable[[str, AnalysisLot], None]
FingerprintProvider = Callable[[str], str]
FileStatusCallback = Callable[[str, FileStatus], None]
RunCompleteCallback = Callable[["RunSummary"], None]


@dataclass(frozen=True)
class RunSummary:
    """Terminal outcome of one analysis run."""

    run_id: str
    total: int
    clean: int
    infected: int
    analysis_error: int
    fingerprint_error: int
    skipped_copy: int


@dataclass
class _FileState:
    """Per-file bookkeeping for one run."""

    path: str
    size: int | None = None
    fingerprint: str | None = None
    status: FileStatus = FileStatus.FileStatusUndefined
    terminal: bool = False
    skip_copy: bool = False
    verdicts: dict[str, FileStatus] = field(default_factory=dict)
    active_lot_ids: set[str] = field(default_factory=set)


@dataclass
class _PendingLot:
    """A lot waiting for fingerprinting/dispatch, kept in plan order."""

    paths: list[str]
    components: tuple[str, ...]


@dataclass
class _InFlightLot:
    """A dispatched lot awaiting its components' ``phase: "done"``."""

    lot_id: str
    disk: str
    paths: list[str]
    components: tuple[str, ...]
    done_components: set[str] = field(default_factory=set)


class BatchOrchestrator:
    """Owns one lot-based analysis run (the ADR-0020 orchestration core).

    The orchestrator is event-driven and single-threaded: the integration
    layer (B2) feeds AV ``response``/``status`` events in through
    :meth:`report_file_result`/:meth:`report_lot_done` and calls
    :meth:`pump` whenever the pipeline should advance (timer, MQTT event,
    fingerprint completion).  All lot publishing, fingerprinting and UI
    updates happen through the callables injected at construction.
    """

    def __init__(
        self,
        components: Sequence[str],
        dispatch_lot: DispatchCallback,
        fingerprint: FingerprintProvider,
        file_updated: FileStatusCallback,
        on_run_complete: RunCompleteCallback | None = None,
    ) -> None:
        if len(components) < ANTIVIRUS_NEEDED:
            raise ValueError(
                f"at least {ANTIVIRUS_NEEDED} AV components are required "
                "for consensus verdicts"
            )
        if len(set(components)) != len(components):
            raise ValueError("duplicate AV component names")
        self.__components = tuple(components)
        self.__dispatch_lot = dispatch_lot
        self.__fingerprint = fingerprint
        self.__file_updated = file_updated
        self.__on_run_complete = on_run_complete

        self.__run_id: str | None = None
        self.__disk = ""
        self.__stopped = False
        self.__run_complete = False
        self.__files: dict[str, _FileState] = {}
        self.__pending: list[_PendingLot] = []
        self.__pending_files: set[str] = set()
        self.__active_lots: dict[str, _InFlightLot] = {}
        self.__in_flight = {component: 0 for component in self.__components}

    # ------------------------------------------------------------------
    # Public properties
    # ------------------------------------------------------------------

    @property
    def run_id(self) -> str | None:
        """The ``run_id`` of the active run, or None when no run exists."""
        return self.__run_id

    @property
    def stopped(self) -> bool:
        """True while the run is paused (no new dispatch, no fingerprinting)."""
        return self.__stopped

    @property
    def components(self) -> tuple[str, ...]:
        """The AV components lots are dispatched to, in order."""
        return self.__components

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------

    def start(self, disk: str, files: Iterable[tuple[str, object]]) -> str:
        """Begin a new analysis run over ``(path, size)`` pairs.

        Builds the deterministic lot plan, seeds the per-file registry and
        returns the freshly minted ``run_id``.  Nothing is fingerprinted or
        dispatched yet: that happens as :meth:`pump` is called.  A run must
        not already be active (:meth:`reset` first).
        """
        if self.__run_id is not None:
            raise RuntimeError("a run is already active; call reset() first")

        self.__run_id = str(uuid.uuid4())
        self.__disk = disk
        self.__stopped = False
        self.__run_complete = False
        self.__files = {}
        self.__pending = []
        self.__pending_files = set()
        self.__active_lots = {}
        self.__in_flight = {component: 0 for component in self.__components}

        # Duplicate enumeration entries are dropped, first occurrence wins.
        seen: set[str] = set()
        unique_files: list[tuple[str, object]] = []
        for path, size in files:
            if path in seen:
                continue
            seen.add(path)
            unique_files.append((path, size))

        for planned_lot in plan_lots(unique_files).lots:
            paths = [planned.path for planned in planned_lot.files]
            for path in paths:
                planned = planned_lot.files[paths.index(path)]
                self.__files[path] = _FileState(path=path, size=planned.size)
            self.__pending.append(
                _PendingLot(paths=paths, components=self.__components)
            )
            self.__pending_files.update(paths)

        self.__check_run_complete()
        return self.__run_id

    def stop(self) -> None:
        """Halt new dispatch and fingerprinting; in-flight lots may resolve.

        Lots already in flight keep running: their ``response``/``status``
        events are still reconciled through :meth:`report_file_result` and
        :meth:`report_lot_done`.
        """
        self.__require_run()
        self.__stopped = True

    def resume(self) -> None:
        """Re-dispatch the remainder of the run after a stop.

        The stale pending queue is dropped and rebuilt: every file without
        a terminal verdict is re-lotified (re-planned, deterministic), and
        only for the components still missing that file's verdict, under
        **new** ``lot_id``s within the **same** ``run_id`` (protocol section
        3.6).  Files already carrying a terminal verdict are never
        re-scanned.  In-flight lots are left untouched and may still
        resolve.  Files no lot can advance anymore (fully verdicted, no
        pending or in-flight lot — e.g. their completion event was lost)
        are resolved by consensus instead of hanging the run.
        """
        self.__require_run()
        self.__stopped = False

        for pending in self.__pending:
            self.__pending_files.difference_update(pending.paths)
        self.__pending = []

        for component in self.__components:
            pairs = [
                (path, self.__files[path].size)
                for path, state in self.__files.items()
                if not state.terminal and component not in state.verdicts
            ]
            for planned_lot in plan_lots(pairs).lots:
                paths = [planned.path for planned in planned_lot.files]
                self.__pending.append(_PendingLot(paths=paths, components=(component,)))
                self.__pending_files.update(paths)

        for path in list(self.__files):
            state = self.__files[path]
            if (
                not state.terminal
                and path not in self.__pending_files
                and not state.active_lot_ids
            ):
                self.__resolve_file(path)

        self.__check_run_complete()

    def reset(self) -> None:
        """Discard the run registry: run, lots, verdicts and pipeline state.

        No callbacks fire; the next :meth:`start` mints a new ``run_id``.
        """
        self.__run_id = None
        self.__disk = ""
        self.__stopped = False
        self.__run_complete = False
        self.__files = {}
        self.__pending = []
        self.__pending_files = set()
        self.__active_lots = {}
        self.__in_flight = {component: 0 for component in self.__components}

    # ------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------

    def pump(self) -> None:
        """Advance the pipeline by one lot step.

        Fingerprints the head pending lot (file by file, via the injected
        provider) and then dispatches it when it still has files and every
        target component has a free in-flight slot.  Fingerprinting is not
        gated by the window, so lot N+1 hashing overlaps lot N scanning.
        Call this repeatedly (e.g. from the event loop) until the queue
        drains; it is a no-op while stopped or without an active run.

        The fingerprint round trip blocks the caller, so the run identity is
        re-checked before dispatching: a ``reset`` (or a new run replacing
        this one) or a ``stop`` while the round trip was in flight must not
        let this call dispatch the discarded lot.  When the queue drained,
        the completion check still runs — it defers while stopped and fires
        once every file is terminal.
        """
        run_id = self.__run_id
        if self.__stopped or run_id is None or not self.__pending:
            return
        self.__fingerprint_head_lot()
        if self.__run_id != run_id:
            # Reset (or a new run took over) while fingerprinting: the lot
            # this call was working on belongs to a discarded run.
            return
        if self.__stopped or not self.__pending:
            # Stopped: dispatch is blocked (MEDIUM-1); the completion check
            # defers until resume.  Drained queue: nothing to dispatch, but
            # the completion check still applies.
            self.__check_run_complete()
            return
        self.__dispatch_head_lot()
        self.__check_run_complete()

    # ------------------------------------------------------------------
    # Event-driven inputs (AV response/status reconciliation)
    # ------------------------------------------------------------------

    def report_file_result(
        self, component: str, path: str, verdict: FileStatus
    ) -> None:
        """Record one AV component's verdict for a file (``response`` event).

        Verdicts for unknown files or components, invalid verdicts, or
        verdicts arriving after the file reached a terminal status are
        ignored: terminal verdicts are final (protocol section 3.6).
        """
        if self.__run_id is None:
            return
        if component not in self.__components:
            return
        if verdict not in _COMPONENT_VERDICTS:
            return
        state = self.__files.get(path)
        if state is None or state.terminal:
            return
        state.verdicts[component] = verdict

    def report_lot_done(self, component: str, lot_id: str) -> None:
        """Handle one component's lot completion (``status`` ``phase: done``).

        Frees the component's in-flight slot.  When every component of the
        lot has completed it, the lot's files are resolved: consensus over
        the recorded verdicts, or ``FileAnalysisError`` + ``skip_copy`` when
        fewer than ``ANTIVIRUS_NEEDED`` verdicts were collected.  Unknown,
        duplicate or foreign-lot events are ignored.
        """
        lot = self.__active_lots.get(lot_id)
        if lot is None or component not in lot.components:
            return
        if component in lot.done_components:
            return
        lot.done_components.add(component)
        self.__in_flight[component] -= 1
        if lot.done_components != set(lot.components):
            return
        del self.__active_lots[lot_id]
        for path in lot.paths:
            state = self.__files.get(path)
            if state is not None:
                state.active_lot_ids.discard(lot_id)
            self.__resolve_file(path)
        self.__check_run_complete()

    def report_lot_error(self, component: str, lot_id: str) -> None:
        """Handle one component's lot failure (``error`` topic, lot-shaped).

        No verdict is recorded for the lot's files: they stay **non-terminal**
        (no ``FileAnalysisError`` resolution) so a later :meth:`resume`
        re-dispatches them to the components still missing a verdict.  The
        in-flight slots not yet released are freed (the reporting component's
        and the other components' ones): no verdict will ever be recorded for
        this lot, so their late ``done`` events find no active lot and are
        ignored by :meth:`report_lot_done` (freeing the slots here avoids a
        leak).  Unknown, duplicate or foreign-lot events are ignored (same
        guards as :meth:`report_lot_done`).
        """
        lot = self.__active_lots.get(lot_id)
        if lot is None or component not in lot.components:
            return
        if component in lot.done_components:
            return
        # Free every slot not yet released: components that already reported
        # ``done`` had their slot freed by :meth:`report_lot_done`.
        for done_component in lot.components:
            if done_component not in lot.done_components:
                self.__in_flight[done_component] -= 1
        lot.done_components.add(component)
        del self.__active_lots[lot_id]
        for path in lot.paths:
            state = self.__files.get(path)
            if state is not None:
                state.active_lot_ids.discard(lot_id)
        self.__check_run_complete()

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def get_file_status(self, path: str) -> FileStatus | None:
        """Current status of a run file, or None when not part of the run."""
        state = self.__files.get(path)
        return None if state is None else state.status

    def is_copy_skipped(self, path: str) -> bool:
        """True when the file must be excluded from the copy step."""
        state = self.__files.get(path)
        return state is not None and state.skip_copy

    def in_flight_lot_count(self, component: str) -> int:
        """Number of lots currently in flight for one component."""
        return self.__in_flight.get(component, 0)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def __require_run(self) -> None:
        if self.__run_id is None:
            raise RuntimeError("no active run")

    def __fingerprint_head_lot(self) -> None:
        """Hash every file of the head pending lot still missing one.

        A failing provider marks the file ``FileFingerprintError`` (terminal,
        excluded from the copy) and drops it from the lot; the lot is
        skipped entirely when no file survives.

        The provider blocks the caller, so the registry may be cleared
        mid-round-trip by a concurrent ``reset``: missing files are skipped
        and the lot is only popped from the queue while it is still the
        head, leaving a discarded run's state untouched.
        """
        if not self.__pending:
            return
        pending = self.__pending[0]
        for path in list(pending.paths):
            state = self.__files.get(path)
            if state is None:
                # Registry cleared mid-fingerprint (reset): nothing to do.
                continue
            if state.fingerprint is not None or state.terminal:
                continue
            self.__set_file_status(path, FileStatus.FileFingerprinting)
            try:
                state.fingerprint = self.__fingerprint(path)
            except Exception:  # noqa: BLE001 - any injected-provider failure
                # (I/O error, missing tool, arbitrary exception) is a
                # fingerprint error: the file is terminal and never enters
                # a lot again.
                state.fingerprint = None
                state.terminal = True
                state.skip_copy = True
                self.__set_file_status(path, FileStatus.FileFingerprintError)
                pending.paths.remove(path)
                self.__pending_files.discard(path)
        if self.__pending and self.__pending[0] is pending and not pending.paths:
            self.__pending.pop(0)

    def __dispatch_head_lot(self) -> None:
        """Dispatch the head pending lot when all its components have a slot.

        The lot carries one shared ``lot_id`` to every component (protocol
        section 3.7); files move from pending to in-flight and are notified
        ``FileAnalysisRequested``.  When the window is full the lot stays
        queued — already fingerprinted, ready to go as soon as a slot frees.
        """
        if not self.__pending:
            return
        pending = self.__pending[0]
        if not pending.paths:
            self.__pending.pop(0)
            return
        if not all(
            self.__in_flight[component] < MAX_IN_FLIGHT_LOTS_PER_COMPONENT
            for component in pending.components
        ):
            return
        lot_id = str(uuid.uuid4())
        lot = AnalysisLot(
            run_id=self.__run_id or "",
            lot_id=lot_id,
            disk=self.__disk,
            files=[
                LotFile(path=path, fingerprint=self.__files[path].fingerprint or "")
                for path in pending.paths
            ],
        )
        record = _InFlightLot(
            lot_id=lot_id,
            disk=self.__disk,
            paths=list(pending.paths),
            components=pending.components,
        )
        self.__active_lots[lot_id] = record
        for path in pending.paths:
            self.__pending_files.discard(path)
            self.__files[path].active_lot_ids.add(lot_id)
            self.__set_file_status(path, FileStatus.FileAnalysisRequested)
        for component in pending.components:
            self.__in_flight[component] += 1
            self.__dispatch_lot(component, lot)
        self.__pending.pop(0)

    def __resolve_file(self, path: str) -> None:
        """Finalize one file's status once no lot can bring new verdicts.

        Consensus needs ``ANTIVIRUS_NEEDED`` verdicts: any ``Infected`` wins,
        clean only when every verdict agrees on clean.  Fewer verdicts than
        needed (or a mixed clean/error outcome) yields ``FileAnalysisError``
        and flags the file ``skip_copy``.  Resolution is deferred while a
        pending or in-flight lot may still bring verdicts for the file.
        """
        state = self.__files.get(path)
        if state is None or state.terminal:
            return
        if path in self.__pending_files or state.active_lot_ids:
            return
        verdicts = list(state.verdicts.values())
        if len(verdicts) < ANTIVIRUS_NEEDED:
            state.skip_copy = True
            state.terminal = True
            self.__set_file_status(path, FileStatus.FileAnalysisError)
            return
        if any(verdict == FileStatus.FileInfected for verdict in verdicts):
            result = FileStatus.FileInfected
        elif all(verdict == FileStatus.FileClean for verdict in verdicts):
            result = FileStatus.FileClean
        else:
            state.skip_copy = True
            result = FileStatus.FileAnalysisError
        state.terminal = True
        self.__set_file_status(path, result)

    def __set_file_status(self, path: str, status: FileStatus) -> None:
        state = self.__files.get(path)
        if state is None:
            # Registry cleared mid-flight (reset): the file belonged to a
            # discarded run — there is nothing left to stamp or notify.
            return
        state.status = status
        self.__file_updated(path, status)

    def __check_run_complete(self) -> None:
        """Fire ``on_run_complete`` once every file reached a terminal status."""
        if (
            self.__run_complete
            or self.__run_id is None
            or self.__pending
            or self.__active_lots
        ):
            return
        if self.__stopped:
            # The run is stopped (user pause, F3): in-flight lots may still
            # resolve while stopped, but the completion is deferred — the
            # app suppresses the callback for a stopped run, and ``resume``
            # re-evaluates it (the ``__run_complete`` latch must not be set
            # here or the resume would never report the completion).
            return
        if not all(state.terminal for state in self.__files.values()):
            return
        states = list(self.__files.values())
        summary = RunSummary(
            run_id=self.__run_id,
            total=len(states),
            clean=sum(1 for s in states if s.status == FileStatus.FileClean),
            infected=sum(1 for s in states if s.status == FileStatus.FileInfected),
            analysis_error=sum(
                1 for s in states if s.status == FileStatus.FileAnalysisError
            ),
            fingerprint_error=sum(
                1 for s in states if s.status == FileStatus.FileFingerprintError
            ),
            skipped_copy=sum(1 for s in states if s.skip_copy),
        )
        self.__run_complete = True
        if self.__on_run_complete is not None:
            self.__on_run_complete(summary)
