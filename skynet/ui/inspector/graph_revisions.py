"""Compact revision fingerprints for invalidating the Inspect action graph."""

from __future__ import annotations

import zlib
from collections.abc import Mapping

try:  # graphcore is vendored in the repository root.
    from skynet.graph.signature import value_digest
except ImportError:  # pragma: no cover
    value_digest = None


def _event_revision(event) -> tuple:
    """Return a compact revision tuple for one tool event.

    Content is fingerprinted so a state-only change and an edited output both
    invalidate the graph. Lengths alone are not enough: a provider can replace
    an error with a same-length result.
    """
    if not isinstance(event, Mapping):
        return ()
    output = event.get("output")
    output = output if isinstance(output, str) else ""
    error = event.get("error")
    error = error if isinstance(error, str) else ""
    return (
        str(event.get("id") or event.get("call_id") or ""),
        str(event.get("name") or ""),
        str(event.get("kind") or ""),
        str(event.get("state") or ""),
        event.get("started"),
        event.get("finished"),
        len(output),
        zlib.crc32(output.encode("utf-8", "replace")),
        len(error),
        zlib.crc32(error.encode("utf-8", "replace")),
        value_digest(event.get("arguments")),
        # Metadata carries the real outcome of an edit: changed/no-change,
        # operation, and target paths. A terminal event can gain or lose that
        # metadata without its state changing, so it must invalidate the graph.
        value_digest(event.get("metadata")),
    )


def _steps_revision(steps) -> tuple:
    if not isinstance(steps, list):
        return ()
    revision = []
    for step in steps:
        if not isinstance(step, Mapping):
            continue
        text = step.get("text")
        text = text if isinstance(text, str) else ""
        events = step.get("events")
        revision.append((
            str(step.get("kind") or ""),
            len(text),
            zlib.crc32(text.encode("utf-8", "replace")),
            step.get("started"),
            step.get("finished"),
            tuple(
                _event_revision(event) for event in events or []
                if isinstance(event, Mapping)
            ) if isinstance(events, list) else (),
        ))
    return tuple(revision)


def _message_revision(message) -> tuple:
    if not isinstance(message, Mapping):
        return ()
    content = message.get("content")
    content = content if isinstance(content, str) else ""
    thinking = message.get("thinking")
    thinking = thinking if isinstance(thinking, str) else ""
    tool_events = message.get("tool_events")
    context_files = message.get("context_files")
    metrics = message.get("metrics")
    metrics = metrics if isinstance(metrics, Mapping) else {}
    # Only the metrics the Agent card actually renders. Timings and other
    # per-refresh values should not force a rebuild.
    metric_values = tuple(
        metrics.get(key) for key in (
            "input_tokens",
            "prompt_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "context_limit",
        )
    )
    return (
        id(message),
        str(message.get("role") or ""),
        str(message.get("model") or ""),
        len(content),
        zlib.crc32(content.encode("utf-8", "replace")),
        len(thinking),
        zlib.crc32(thinking.encode("utf-8", "replace")),
        str(message.get("status") or ""),
        value_digest(metric_values),
        message.get("created"),
        message.get("updated"),
        _steps_revision(message.get("execution_steps")),
        tuple(
            _event_revision(event) for event in tool_events or []
            if isinstance(event, Mapping)
        ) if isinstance(tool_events, list) else (),
        len(context_files) if isinstance(context_files, list) else 0,
    )


def _conversation_digest(messages) -> int:
    digest = zlib.crc32(b"")
    for index, message in enumerate(messages):
        digest = zlib.crc32(
            repr((index, _message_revision(message))).encode(
                "utf-8", "replace"),
            digest,
        )
    return digest


def _subagents_revision(subagents) -> tuple:
    if not isinstance(subagents, Mapping):
        return ()
    revision = []
    for session_id, state in subagents.items():
        if not isinstance(state, Mapping):
            continue
        content = state.get("content")
        content = content if isinstance(content, str) else ""
        revision.append((
            str(session_id),
            str(state.get("status") or ""),
            str(state.get("agent") or ""),
            str(state.get("title") or ""),
            str(state.get("parent_call_id") or ""),
            len(content),
            zlib.crc32(content.encode("utf-8", "replace")),
            state.get("started"),
            state.get("finished"),
        ))
    return tuple(sorted(revision))


