"""Explicit, Qt-free turn lifecycle primitives."""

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
from .persistence import (
    from_recovery_mapping,
    from_request_state,
    to_recovery_mapping,
    to_request_state,
)
from .record import TextBuffer, TurnRecord
from .reducer import Transition, event_for_outcome, finalize_turn, reduce_turn
from .registry import TurnObserver, TurnRegistry
from .states import (
    TERMINAL_OUTCOMES,
    TRANSITIONS,
    TurnKind,
    TurnOutcome,
    TurnPhase,
    can_transition,
    ensure_transition,
    is_terminal,
    parse_kind,
)
from .store import TurnStore

__all__ = [
    "TERMINAL_OUTCOMES",
    "TRANSITIONS",
    "ApprovalRequested",
    "ApprovalResolved",
    "FinalizeTurn",
    "OutputReceived",
    "Shutdown",
    "StopRequested",
    "TextBuffer",
    "Transition",
    "TurnCommand",
    "TurnEvent",
    "TurnKind",
    "TurnObserver",
    "TurnOutcome",
    "TurnPhase",
    "TurnRecord",
    "TurnRegistry",
    "TurnStore",
    "WatchDetached",
    "WorkerFailed",
    "WorkerFinished",
    "WorkerStopped",
    "can_transition",
    "ensure_transition",
    "event_for_outcome",
    "finalize_turn",
    "from_recovery_mapping",
    "from_request_state",
    "is_terminal",
    "parse_kind",
    "reduce_turn",
    "to_recovery_mapping",
    "to_request_state",
]
