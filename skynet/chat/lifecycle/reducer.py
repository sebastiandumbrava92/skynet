"""Pure turn reducer: one legal place for lifecycle transitions."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .commands import FinalizeTurn, TurnCommand
from .events import (
    ApprovalRequested,
    ApprovalResolved,
    OutputReceived,
    Shutdown,
    StopRequested,
    TurnEvent,
    WatchDetached,
    WorkerFailed,
    WorkerFinished,
    WorkerStopped,
)
from .record import TurnRecord
from .states import (
    TurnKind,
    TurnOutcome,
    TurnPhase,
    can_transition,
)


@dataclass(frozen=True, slots=True)
class Transition:
    """The result of dispatching one event."""

    record: TurnRecord
    commands: tuple[TurnCommand, ...] = ()
    changed: bool = False
    ignored: str = ""

    @property
    def terminal(self) -> bool:
        return bool(self.commands) and self.record.phase is TurnPhase.TERMINAL


def reduce_turn(record: TurnRecord, event: TurnEvent) -> Transition:
    """Advance ``record`` by ``event`` without side effects."""
    if record.phase is TurnPhase.TERMINAL:
        return Transition(record, ignored="turn is already terminal")
    if isinstance(event, OutputReceived):
        if record.phase is TurnPhase.STARTING:
            return _advance(record, TurnPhase.STREAMING)
        return Transition(record, ignored="output does not change this phase")
    if isinstance(event, ApprovalRequested):
        if record.phase in (TurnPhase.STARTING, TurnPhase.STREAMING):
            return _advance(record, TurnPhase.AWAITING_APPROVAL)
        return Transition(record, ignored="approval is not available in this phase")
    if isinstance(event, ApprovalResolved):
        if record.phase is TurnPhase.AWAITING_APPROVAL:
            return _advance(record, TurnPhase.STREAMING)
        return Transition(record, ignored="no approval is pending")
    if isinstance(event, StopRequested):
        if record.phase is TurnPhase.FINALIZING:
            return Transition(record, ignored="turn is already finalizing")
        if not can_transition(record.phase, TurnPhase.FINALIZING):
            return Transition(record, ignored="cannot stop this phase")
        return _advance(record, TurnPhase.FINALIZING)
    if isinstance(event, WorkerFinished):
        requested = TurnOutcome.EMPTY if event.empty else TurnOutcome.COMPLETED
        return _finish(record, requested)
    if isinstance(event, WorkerStopped):
        return _finish(record, TurnOutcome.STOPPED)
    if isinstance(event, WorkerFailed):
        return _finish(record, TurnOutcome.FAILED, event.error)
    if isinstance(event, WatchDetached):
        return _finish(record, TurnOutcome.DISCONNECTED, event.error)
    if isinstance(event, Shutdown):
        return _finish(record, TurnOutcome.STOPPED)
    return Transition(record, ignored="unknown event")


def finalize_turn(
    record: TurnRecord, requested: TurnOutcome, error: str = ""
) -> Transition:
    """Convenience entry point for callers that already know the terminal kind."""
    return _finish(record, requested, error)


def event_for_outcome(outcome) -> TurnEvent:
    """Map a legacy terminal kind to the reducer event."""
    kind = str(getattr(outcome, "kind", outcome) or "completed").lower()
    error = str(getattr(outcome, "error", "") or "")
    if kind == "stopped":
        return WorkerStopped()
    if kind == "failed":
        return WorkerFailed(error)
    if kind == "disconnected":
        return WatchDetached(error)
    if kind == "empty":
        return WorkerFinished(empty=True)
    return WorkerFinished()


def _advance(record: TurnRecord, target: TurnPhase) -> Transition:
    if not can_transition(record.phase, target):
        return Transition(record, ignored=f"{record.phase.value} -> {target.value} is not allowed")
    return Transition(replace(record, phase=target), changed=True)


def _finish(record: TurnRecord, requested: TurnOutcome, error: str = "") -> Transition:
    if record.phase is TurnPhase.FINALIZING:
        finalizing = record
    elif can_transition(record.phase, TurnPhase.FINALIZING):
        finalizing = replace(record, phase=TurnPhase.FINALIZING)
    else:
        return Transition(record, ignored="cannot finalize this phase")
    outcome = _normalize_outcome(finalizing, requested, error)
    error_text = str(error or "")
    terminal = replace(
        finalizing,
        phase=TurnPhase.TERMINAL,
        outcome=outcome,
        error=error_text,
    )
    command = FinalizeTurn(turn=terminal, outcome=outcome, error=error_text)
    return Transition(terminal, commands=(command,), changed=True)


def _normalize_outcome(
    record: TurnRecord, requested: TurnOutcome, error: str
) -> TurnOutcome:
    # A silent watch turn is a no-op, not an empty assistant message.
    if (record.kind is TurnKind.WATCH
            and not record.has_output
            and not record.execution_steps
            and not record.subagents
            and not error
            and requested in (
                TurnOutcome.COMPLETED,
                TurnOutcome.EMPTY,
                TurnOutcome.STOPPED,
                TurnOutcome.DISCONNECTED,
            )):
        return TurnOutcome.DISCARDED
    if requested is TurnOutcome.COMPLETED:
        return TurnOutcome.COMPLETED if record.has_output else TurnOutcome.EMPTY
    return requested
