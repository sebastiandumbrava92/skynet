"""Explicit turn states and the allowed lifecycle transitions.

This module is intentionally Qt-free. The reducer in :mod:`reducer` is the only
place that decides whether an event can advance a turn; callers may inspect the
transition table for diagnostics and tests.
"""

from __future__ import annotations

from enum import StrEnum


class TurnKind(StrEnum):
    """The kind of work a turn represents."""

    CHAT = "chat"
    WATCH = "watch"
    COMPACT = "compact"


class TurnPhase(StrEnum):
    """Where a turn is in its lifecycle."""

    STARTING = "starting"
    STREAMING = "streaming"
    AWAITING_APPROVAL = "awaiting_approval"
    FINALIZING = "finalizing"
    TERMINAL = "terminal"


class TurnOutcome(StrEnum):
    """The terminal outcome of a turn."""

    COMPLETED = "completed"
    EMPTY = "empty"
    STOPPED = "stopped"
    FAILED = "failed"
    DISCONNECTED = "disconnected"
    DISCARDED = "discarded"


TERMINAL_OUTCOMES = frozenset({
    TurnOutcome.COMPLETED,
    TurnOutcome.EMPTY,
    TurnOutcome.STOPPED,
    TurnOutcome.FAILED,
    TurnOutcome.DISCONNECTED,
    TurnOutcome.DISCARDED,
})

TRANSITIONS: dict[TurnPhase, frozenset[TurnPhase]] = {
    TurnPhase.STARTING: frozenset({
        TurnPhase.STREAMING,
        TurnPhase.AWAITING_APPROVAL,
        TurnPhase.FINALIZING,
    }),
    TurnPhase.STREAMING: frozenset({
        TurnPhase.AWAITING_APPROVAL,
        TurnPhase.FINALIZING,
    }),
    TurnPhase.AWAITING_APPROVAL: frozenset({
        TurnPhase.STREAMING,
        TurnPhase.FINALIZING,
    }),
    TurnPhase.FINALIZING: frozenset({TurnPhase.TERMINAL}),
    TurnPhase.TERMINAL: frozenset(),
}


def is_terminal(phase: TurnPhase) -> bool:
    return phase is TurnPhase.TERMINAL


def can_transition(source: TurnPhase, target: TurnPhase) -> bool:
    return target in TRANSITIONS.get(source, frozenset())


def ensure_transition(source: TurnPhase, target: TurnPhase) -> None:
    if not can_transition(source, target):
        raise ValueError(f"Invalid turn transition: {source.value} -> {target.value}")


def parse_kind(value) -> TurnKind:
    try:
        return TurnKind(str(value or "").lower())
    except ValueError:
        return TurnKind.CHAT
