"""Segment and subagent collection for the chat action graph builder."""

from __future__ import annotations

from collections.abc import Mapping

from skynet.graph.build_events import (
    _assistant_state,
    _message_events,
    _reply_content,
)


def _collect_segments(
    messages: list[dict], chat: dict, first_index: int
) -> tuple[list[dict], dict[int, dict], dict[int, dict], dict[int, int]]:
    """Partition messages into ordered events and per-segment reply/assistant state."""
    events: list[dict] = []
    sequence = 1
    turn = 1
    segment = 0
    segment_replies: dict[int, dict] = {}
    segment_assistant: dict[int, dict] = {}
    segment_turn: dict[int, int] = {}
    for message_index, message in enumerate(messages, start=first_index):
        role = str(message.get("role") or "")
        if role == "user":
            if events:
                turn += 1
            segment += 1
        segment_turn.setdefault(segment, turn)
        message_events, sequence = _message_events(
            message, turn, sequence, message_index)
        for event in message_events:
            event["segment"] = segment
        events.extend(message_events)
        if role == "assistant":
            state = _assistant_state(message, chat)
            state["message_index"] = message_index
            # Tool-only assistant messages and the reply that follows them
            # share a segment; the last assistant in the segment owns its
            # status and usage. A later assistant with visible content starts a
            # new segment and must not inherit the earlier milestone's state.
            segment_assistant[segment] = state
            content = _reply_content(message)
            if content:
                segment_replies[segment] = {
                    "content": content,
                    "turn": turn,
                    "model": str(message.get("model") or ""),
                    "created": message.get("created"),
                    "message_index": message_index,
                }
                segment_turn[segment] = turn
                segment += 1
    return events, segment_replies, segment_assistant, segment_turn


def _collect_subagents(
    chat: dict, request: Mapping | None
) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """Merge persisted and live subagent states and index them by parent call id."""
    subagents: dict[str, dict] = {}
    for source in (
        chat.get("subagents"),
        request.get("subagents") if isinstance(request, Mapping) else None,
    ):
        if not isinstance(source, dict):
            continue
        for session_id, state in source.items():
            if isinstance(state, dict):
                subagents[str(session_id)] = state
    children_by_parent: dict[str, list[str]] = {}
    for session_id, state in subagents.items():
        parent_call = str(state.get("parent_call_id") or "")
        if parent_call:
            children_by_parent.setdefault(parent_call, []).append(session_id)
    return subagents, children_by_parent
