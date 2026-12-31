"""Event extraction helpers for the chat action graph builder."""

from __future__ import annotations

import os
import re
import zlib
from collections.abc import Mapping

from skynet.domain.chat_data import (
    final_message_text,
    tool_events_for_message,
)
from skynet.domain.status import (
    TOOL_ACTIVE_STATES,
    TOOL_FAILED_STATES,
    TOOL_FINISHED_STATES,
)
from skynet.graph.signature import value_digest

_ACTIVE_STATES = {state.value for state in TOOL_ACTIVE_STATES}
_FAILED_STATES = {state.value for state in TOOL_FAILED_STATES}
_FINISHED_STATES = {state.value for state in TOOL_FINISHED_STATES}


def _group_state(members) -> str:
    states = {
        str(member.get("state") or "").strip().lower()
        for member in members if isinstance(member, dict)
    }
    states.discard("")
    if "awaiting_approval" in states or "waiting_for_approval" in states:
        return "waiting"
    if states & _ACTIVE_STATES or "starting" in states:
        return "running"
    if states & _FAILED_STATES:
        return "failed"
    if states and states <= _FINISHED_STATES:
        return "complete"
    return ""


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def request_text(request, key: str = "content") -> str:
    """Return buffered live-request text without mutating the request.

    Streaming keeps ``*_parts`` as the authoritative buffer and only refreshes
    the joined value lazily. Reading the plain ``content`` key would therefore
    show stale text (or nothing) while a response is still arriving.
    """
    if not isinstance(request, Mapping):
        return ""
    text_method = getattr(request, "text", None)
    if callable(text_method):
        try:
            value = text_method(key)
        except (KeyError, TypeError):
            value = None
        if isinstance(value, str):
            return value
    parts = request.get(f"{key}_parts")
    if isinstance(parts, list):
        if request.get(f"{key}_dirty") is False:
            cached = request.get(key)
            if isinstance(cached, str):
                return cached
        return "".join(part for part in parts if isinstance(part, str))
    value = request.get(key)
    return value if isinstance(value, str) else ""


def _steps_digest(steps) -> int:
    """Cheap fingerprint of live execution steps for graph rebuild checks."""
    digest = zlib.crc32(b"")
    if not isinstance(steps, list):
        return digest
    for step in steps:
        if not isinstance(step, dict):
            continue
        text = step.get("text")
        text = text if isinstance(text, str) else ""
        digest = zlib.crc32(repr((
            step.get("kind"),
            step.get("started"),
            step.get("finished"),
            len(text),
            zlib.crc32(text.encode("utf-8", "replace")),
        )).encode("utf-8", "replace"), digest)
        events = step.get("events")
        if not isinstance(events, list):
            continue
        for event in events:
            if not isinstance(event, dict):
                continue
            output = event.get("output")
            output = output if isinstance(output, str) else ""
            digest = zlib.crc32(repr((
                event.get("id"),
                event.get("call_id"),
                event.get("name"),
                event.get("kind"),
                event.get("state"),
                event.get("started"),
                event.get("finished"),
                event.get("target"),
                len(output),
                zlib.crc32(output.encode("utf-8", "replace")),
                value_digest(event.get("arguments")),
                value_digest(event.get("metadata")),
            )).encode("utf-8", "replace"), digest)
    return digest


def request_signature(request) -> tuple:
    """Return a value that changes as a live request streams."""
    if not isinstance(request, Mapping):
        return ()
    content = request_text(request, "content")
    thinking = request_text(request, "thinking")
    steps = request.get("execution_steps")
    # Providers and older transcripts can carry tool events only in the flat
    # list. Include it when there is no execution trace to fingerprint.
    flat_events = 0 if isinstance(steps, list) and steps else value_digest(
        request.get("tool_events"))
    return (
        len(content),
        zlib.crc32(content.encode("utf-8", "replace")),
        len(thinking),
        zlib.crc32(thinking.encode("utf-8", "replace")),
        _steps_digest(steps),
        flat_events,
        str(request.get("model") or ""),
        str(request.get("status") or ""),
    )


def _duration(step_or_event: dict) -> str:
    started = step_or_event.get("started")
    finished = step_or_event.get("finished")
    if not (isinstance(started, (int, float)) and not isinstance(started, bool)
            and isinstance(finished, (int, float)) and not isinstance(finished, bool)):
        return ""
    seconds = max(0.0, float(finished) - float(started))
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:.1f}s"




def _tool_kind(name: str, kind: str = "") -> str:
    key = f"{name} {kind}".strip().lower()
    if any(word in key for word in ("edit", "write", "patch", "create")):
        return "edit"
    if any(word in key for word in ("read", "list", "glob")):
        return "read"
    if any(word in key for word in ("search", "grep", "find")):
        return "search"
    if any(word in key for word in ("shell", "bash", "exec", "command", "terminal")):
        return "shell"
    if any(word in key for word in ("subagent", "task", "delegate")):
        return "subagent"
    if any(word in key for word in ("question", "ask", "form")):
        return "question"
    return "tool"




def _tool_target(event: dict) -> str:
    metadata = event.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    arguments = event.get("arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    for key in ("file", "path", "query", "command", "url"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("file", "path", "query", "command", "url"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _normalize_path(path: str, project_root: str) -> str:
    text = str(path or "").strip()
    if not text:
        return ""
    text = re.sub(r"/+", "/", text)
    if text.startswith(("/", "~")):
        return text
    root = str(project_root or "").strip()
    if root:
        return os.path.normpath(os.path.join(root, text))
    return os.path.normpath(text)


def _line_delta(text: str) -> tuple[int, int]:
    additions = 0
    deletions = 0
    for line in text.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
    return additions, deletions


def _diff_from_event(event: dict) -> tuple[str, int, int]:
    """Return a compact diff and its line delta when the event carries one."""
    metadata = event.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    arguments = event.get("arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    text = ""
    for source in (arguments, metadata):
        for key in ("diff", "patch", "unified_diff"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                text = value
                break
        if text:
            break
    if not text:
        old = arguments.get("old_string") or arguments.get("old")
        new = arguments.get("new_string") or arguments.get("new")
        if isinstance(old, str) or isinstance(new, str):
            additions = len(_text(new).splitlines()) if isinstance(new, str) else 0
            deletions = len(_text(old).splitlines()) if isinstance(old, str) else 0
            text = f"- {_text(old)}\n+ {_text(new)}".strip()
            return text, additions, deletions
    if not text:
        output = _text(event.get("output"))
        if any(line.startswith(("+", "-", "@@")) for line in output.splitlines()):
            text = output
    additions, deletions = _line_delta(text) if text else (0, 0)
    return text, additions, deletions


def _file_paths(event: dict) -> list[str]:
    """Extract plausible file paths from one tool event."""
    candidates: list[str] = []

    def add(value):
        if isinstance(value, str):
            text = value.strip()
            if text:
                candidates.append(text)
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(item)
        elif isinstance(value, dict):
            for key in ("path", "file", "name", "target"):
                add(value.get(key))
            for key in ("files", "paths", "targets"):
                add(value.get(key))

    for source in (event.get("arguments"), event.get("metadata")):
        if not isinstance(source, dict):
            continue
        for key in ("path", "file", "files", "paths", "targets"):
            add(source.get(key))

    result = []
    seen = set()
    for candidate in candidates:
        if not candidate or candidate.startswith(("http://", "https://")):
            continue
        # Keep the display compact but stable: collapse redundant separators.
        path = re.sub(r"/+", "/", candidate)
        if len(path) > 240 or path in seen:
            continue
        seen.add(path)
        result.append(path)
    return result[:8]


def _tool_events(message: dict) -> list[dict]:
    """Return the canonical tool events for one Skynet message."""
    return tool_events_for_message(message)


def _thinking_steps(message: dict) -> list[str]:
    steps = message.get("execution_steps")
    if not isinstance(steps, list):
        return []
    result = []
    for step in steps:
        if isinstance(step, dict) and step.get("kind") == "thinking":
            text = _text(step.get("text"))
            if text:
                result.append(text)
    return result


def _same_text(left: str, right: str) -> bool:
    left = re.sub(r"\s+", " ", left).strip()
    right = re.sub(r"\s+", " ", right).strip()
    if not left or not right:
        return False
    return left == right or left in right or right in left


def _format_time(value) -> str:
    from datetime import datetime

    try:
        timestamp = float(value or 0)
        if timestamp <= 0:
            return ""
        return datetime.fromtimestamp(timestamp).strftime("%H:%M:%S")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def format_tokens(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}m"
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def _assistant_state(message: dict, chat: dict) -> dict:
    """Return the display state for one assistant message."""
    message = message if isinstance(message, dict) else {}
    metrics = message.get("metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    context = metrics.get("input_tokens") or metrics.get("prompt_tokens") or 0
    context += metrics.get("cache_read_tokens") or 0
    context += metrics.get("cache_write_tokens") or 0
    output = metrics.get("output_tokens") or 0
    limit = metrics.get("context_limit") or chat.get("context_limit") or 0
    return {
        "model": str(message.get("model") or chat.get("model") or ""),
        "context_tokens": (
            max(0, int(context)) if isinstance(context, (int, float)) else 0),
        "output_tokens": (
            max(0, int(output)) if isinstance(output, (int, float)) else 0),
        "context_limit": (
            max(0, int(limit)) if isinstance(limit, (int, float)) else 0),
        "status": str(message.get("status") or ""),
        "created": message.get("created"),
        "message_index": None,
    }


def _turn_metadata(messages: list[dict], chat: dict) -> dict[int, dict]:
    """Collect per-turn prompt, model, metrics, and context state."""
    info: dict[int, dict] = {}
    turn = 1
    current = 1

    def entry(number: int) -> dict:
        return info.setdefault(number, {
            "prompt": "",
            "created": None,
            "assistants": [],
            "model": str(chat.get("model") or ""),
            "context_tokens": 0,
            "context_limit": 0,
            "output_tokens": 0,
            "status": "awaiting",
            "response_text": "",
        })

    for message in messages:
        role = str(message.get("role") or "")
        if role == "user":
            current = turn
            item = entry(current)
            item["prompt"] = _text(message.get("content"))
            item["created"] = message.get("created")
            turn += 1
        elif role == "assistant":
            item = entry(current)
            item["assistants"].append(message)
        elif role == "tool":
            entry(current)

    for item in info.values():
        assistants = item.get("assistants") or []
        assistant = assistants[-1] if assistants else {}
        state = _assistant_state(assistant, chat)
        item["model"] = state["model"] or str(item.get("model") or "")
        item["context_tokens"] = state["context_tokens"]
        item["output_tokens"] = state["output_tokens"]
        item["context_limit"] = state["context_limit"]
        item["status"] = state["status"] or (
            "complete" if assistants else "awaiting")
        response_text = _text(assistant.get("content"))
        if not response_text:
            steps = assistant.get("execution_steps")
            if isinstance(steps, list):
                for step in reversed(steps):
                    if isinstance(step, dict) and step.get("kind") == "text":
                        response_text = _text(step.get("text"))
                        if response_text:
                            break
        item["response_text"] = response_text
    return info




def _message_events_for_message(
        message: dict, turn: int, sequence: int) -> tuple[list[dict], int]:
    """Return ordered event specs for one message and the next sequence."""
    role = str(message.get("role") or "")
    created = message.get("created")
    events: list[dict] = []

    if role == "user":
        content = _text(message.get("content"))
        events.append({
            "kind": "prompt",
            "lane": "prompt",
            "text": content,
            "created": created,
            "turn": turn,
            "sequence": sequence,
            "message": message,
        })
        sequence += 1
        for path in _context_files(message):
            events.append({
                "kind": "attachment",
                "lane": "file",
                "path": path,
                "sequence": sequence - 1,
                "turn": turn,
            })
        return events, sequence

    if role in ("system", "developer", "compaction"):
        return events, sequence

    if role == "tool":
        event = message if isinstance(message, dict) else {}
        events.append({
            "kind": "tool",
            "lane": "tool",
            "event": event,
            "created": created,
            "turn": turn,
            "sequence": sequence,
        })
        return events, sequence + 1

    # Assistant message: reasoning, intermediate text, tool calls, final text.
    thinking = _text(message.get("thinking"))
    step_thinking = _thinking_steps(message)
    if thinking and not any(_same_text(thinking, step) for step in step_thinking):
        events.append({
            "kind": "thinking",
            "lane": "thinking",
            "text": thinking,
            "created": created,
            "turn": turn,
            "sequence": sequence,
        })
        sequence += 1

    steps = message.get("execution_steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            kind = step.get("kind")
            if kind == "thinking":
                text = _text(step.get("text"))
                if text:
                    events.append({
                        "kind": "thinking",
                        "lane": "thinking",
                        "text": text,
                        "created": step.get("started") or created,
                        "duration": _duration(step),
                        "turn": turn,
                        "sequence": sequence,
                    })
                    sequence += 1
            elif kind == "tools":
                for event in step.get("events") or []:
                    if not isinstance(event, dict):
                        continue
                    events.append({
                        "kind": "tool",
                        "lane": "tool",
                        "event": event,
                        "created": event.get("started") or created,
                        "duration": _duration(event),
                        "turn": turn,
                        "sequence": sequence,
                    })
                    sequence += 1

    # Tool calls stored only in the flat list still belong before the final text.
    seen_tools = {
        str(item["event"].get("id") or item["event"].get("call_id") or "")
        for item in events if item["kind"] == "tool"
    }
    seen_tool_objects = {
        id(item["event"]) for item in events if item["kind"] == "tool"
    }
    for event in _tool_events(message):
        identity = str(event.get("id") or event.get("call_id") or "")
        if identity and identity in seen_tools:
            continue
        if not identity and id(event) in seen_tool_objects:
            continue
        if identity:
            seen_tools.add(identity)
        seen_tool_objects.add(id(event))
        events.append({
            "kind": "tool",
            "lane": "tool",
            "event": event,
            "created": event.get("started") or created,
            "duration": _duration(event),
            "turn": turn,
            "sequence": sequence,
        })
        sequence += 1

    return events, sequence


def _message_events(message: dict, turn: int, sequence: int,
                    message_index: int) -> tuple[list[dict], int]:
    """Return event specs annotated with their source message index."""
    events, next_sequence = _message_events_for_message(message, turn, sequence)
    for event in events:
        event["message_index"] = message_index
    return events, next_sequence


def _context_files(message: dict) -> list[str]:
    paths: list[str] = []
    for key in ("context_files", "attachments"):
        values = message.get(key)
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, str):
                paths.append(item)
            elif isinstance(item, dict):
                value = item.get("path") or item.get("file") or item.get("name")
                if isinstance(value, str) and value.strip():
                    paths.append(value.strip())
    seen = set()
    unique = []
    for path in paths:
        path = re.sub(r"/+", "/", path.strip())
        if path and path not in seen:
            seen.add(path)
            unique.append(path)
    return unique[:12]

GROUP_ORDER = ("reasoning", "read", "search", "edit", "shell", "question", "subagent", "tool")
GROUP_LABELS = {
    "reasoning": "Thinking",
    "read": "Read",
    "search": "Search",
    "edit": "Edit",
    "shell": "Shell",
    "question": "Question",
    "subagent": "Subagent",
    "tool": "Tool",
}


def _reply_content(message: dict) -> str:
    """Return visible assistant prose, including promoted final text steps."""
    content, _steps = final_message_text(message)
    return _text(content)


def _provisional_message(chat: dict, request: Mapping | None) -> dict | None:
    """Return a synthetic assistant message for an in-flight request."""
    if not isinstance(request, Mapping):
        return None
    content = _text(request_text(request, "content"))
    thinking = _text(request_text(request, "thinking"))
    steps = request.get("execution_steps")
    if not (content or thinking or steps):
        return None
    return {
        "role": "assistant",
        "content": content,
        "thinking": thinking,
        "execution_steps": steps if isinstance(steps, list) else [],
        "model": str(request.get("model") or chat.get("model") or ""),
        "status": str(request.get("status") or "live"),
    }
