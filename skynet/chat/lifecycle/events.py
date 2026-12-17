"""Immutable events accepted by the turn reducer.

Only lifecycle-relevant events are modelled here. High-volume token and tool
deltas stay on :class:`~skynet.chat.lifecycle.record.TurnRecord`; they do not
need to allocate a new event per delta.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OutputReceived:
    """Content, thinking, or a phase update made the turn visibly active."""


@dataclass(frozen=True, slots=True)
class ApprovalRequested:
    """A tool or provider is waiting for operator approval."""


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    """The pending approval was answered or cancelled."""


@dataclass(frozen=True, slots=True)
class StopRequested:
    """A stop was requested; the worker has not reported terminal yet."""


@dataclass(frozen=True, slots=True)
class WorkerFinished:
    """The worker completed normally."""

    empty: bool = False


@dataclass(frozen=True, slots=True)
class WorkerStopped:
    """The worker acknowledged cancellation."""


@dataclass(frozen=True, slots=True)
class WorkerFailed:
    """The worker failed."""

    error: str = ""


@dataclass(frozen=True, slots=True)
class WatchDetached:
    """The operator stopped observing a server-managed session."""

    error: str = ""


@dataclass(frozen=True, slots=True)
class Shutdown:
    """The application is closing and active turns become stopped."""


TurnEvent = (
    OutputReceived
    | ApprovalRequested
    | ApprovalResolved
    | StopRequested
    | WorkerFinished
    | WorkerStopped
    | WorkerFailed
    | WatchDetached
    | Shutdown
)
