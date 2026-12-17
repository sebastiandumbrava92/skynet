"""Shared semantic status vocabularies.

These are views over existing persisted and wire values. Do not rename values
without a storage migration.
"""

from __future__ import annotations

from enum import StrEnum


class SubagentStatus(StrEnum):
    STARTING = "starting"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
    SERVER_MAYBE_RUNNING = "server_maybe_running"
    UNAVAILABLE = "unavailable"


SUBAGENT_ACTIVE_STATUSES = frozenset({
    SubagentStatus.STARTING,
    SubagentStatus.RUNNING,
    SubagentStatus.WAITING_FOR_APPROVAL,
})
SUBAGENT_TERMINAL_STATUSES = frozenset({
    SubagentStatus.COMPLETED,
    SubagentStatus.FAILED,
    SubagentStatus.CANCELLED,
    SubagentStatus.INTERRUPTED,
    SubagentStatus.UNAVAILABLE,
})
SUBAGENT_CLOSED_STATUSES = SUBAGENT_TERMINAL_STATUSES | {
    SubagentStatus.SERVER_MAYBE_RUNNING,
}


class ToolState(StrEnum):
    RUNNING = "running"
    STREAMING = "streaming"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    DENIED = "denied"
    CANCELLED = "cancelled"
    DISCONNECTED = "disconnected"
    BACKGROUND = "background"
    UNKNOWN = "unknown"


TOOL_ACTIVE_STATES = frozenset({
    ToolState.RUNNING,
    ToolState.STREAMING,
    ToolState.AWAITING_APPROVAL,
})
TOOL_FAILED_STATES = frozenset({
    ToolState.FAILED,
    ToolState.DENIED,
    ToolState.DISCONNECTED,
})
TOOL_FINISHED_STATES = frozenset({
    ToolState.COMPLETED,
    ToolState.FAILED,
    ToolState.DENIED,
    ToolState.CANCELLED,
    ToolState.DISCONNECTED,
})


class InboxStatus(StrEnum):
    SUBMITTING = "submitting"
    WAITING = "waiting"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    FAILED = "failed"
    LOCAL_QUEUE = "local_queue"
