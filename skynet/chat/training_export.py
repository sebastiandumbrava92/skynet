"""Project saved conversations into the local trainer's JSONL format.

The trainer reads one conversation per JSONL line, with a ``messages`` list
and an optional ``source`` label. Assistant reasoning is written as
``reasoning``; canonical tool history is projected into assistant
``tool_calls`` followed by ``tool`` messages. Stored messages may compact
reasoning and tool events into ``execution_steps``; both are recovered here so
the export keeps the full turn. This module is Qt-free so the History feature
can call it through the public chat package.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from skynet.domain.chat_data import (
    thinking_for_message,
    tool_events_for_message,
    user_message_content,
)
from skynet.platform.files import write_private_lines
from skynet.platform.redaction import redact


class _Cancelled(Exception):
    """Internal signal used to discard a partially written export."""


@dataclass(frozen=True)
class TrainingExportOptions:
    """Content choices for one training-data export."""

    include_reasoning: bool = True
    include_tools: bool = True
    include_system: bool = True
    include_attachments: bool = False


@dataclass
class ExportSummary:
    """What one export wrote and skipped."""

    path: Path | None = None
    written: int = 0
    skipped: int = 0
    cancelled: bool = False
    skip_reasons: Counter = field(default_factory=Counter)


def _as_dict(value):
    if isinstance(value, dict):
        return value
    to_dict = getattr(value, "to_dict", None)
    return to_dict() if callable(to_dict) else {}


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _merge_text(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    return f"{left}\n\n{right}"


def _system_messages(chat, messages):
    """Return the captured system/developer context, once per conversation."""
    result = []

    def add(role, content):
        if role not in ("system", "developer"):
            return
        content = _text(content)
        if not content.strip():
            return
        item = {"role": role, "content": content}
        if item not in result:
            result.append(item)

    for message in messages:
        if message.get("role") in ("system", "developer"):
            add(message.get("role"), message.get("content"))
    if result:
        return result

    snapshots = []
    for message in messages:
        snapshot = message.get("request_context")
        if isinstance(snapshot, dict):
            snapshots.append(snapshot)
    last_snapshot = chat.get("last_request_context")
    if isinstance(last_snapshot, dict):
        snapshots.append(last_snapshot)
    for snapshot in reversed(snapshots):
        entries = snapshot.get("system_messages")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict):
                add(entry.get("role"), entry.get("content"))
        if result:
            break
    return result


def _user_content(message, options):
    if options.include_attachments and message.get("context_files"):
        return user_message_content(message)
    return _text(message.get("content"))


def _arguments(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return {} if value is None else value


def _tool_call(call):
    if not isinstance(call, dict):
        return None
    function = call.get("function")
    function = function if isinstance(function, dict) else {}
    name = call.get("name") or function.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    arguments = call.get("arguments", function.get("arguments", {}))
    return {"name": name, "arguments": _arguments(arguments)}


def _tool_content(value) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _assistant_reasoning(message):
    """Recover full reasoning even when storage compacted it into the trace."""
    reasoning = thinking_for_message(message)
    if not reasoning:
        reasoning = _text(message.get("reasoning")
                          or message.get("reasoning_content"))
    return reasoning


def _tool_event_call(event):
    if not isinstance(event, dict):
        return None
    name = event.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    return {"name": name, "arguments": _arguments(event.get("arguments"))}


def _tool_event_output(event):
    output = event.get("output")
    if not isinstance(output, str) or not output.strip():
        metadata = event.get("metadata")
        fallback = metadata.get("output") if isinstance(metadata, dict) else None
        if isinstance(fallback, str) and fallback.strip():
            output = fallback
    content = _tool_content(output)
    return content if content.strip() else "(no output)"


def _tool_event_failed(event):
    return event.get("error") is True or event.get("state") in ("failed", "denied")


def _tool_event_history(message):
    """Project stored tool events into calls and their result messages."""
    calls = []
    results = []
    for event in tool_events_for_message(message):
        call = _tool_event_call(event)
        if call is None:
            continue
        calls.append(call)
        result = {"role": "tool", "content": _tool_event_output(event)}
        if _tool_event_failed(event):
            result["error"] = True
        results.append(result)
    return calls, results


def _assistant_records(message, options):
    content = _text(message.get("content"))
    reasoning = _assistant_reasoning(message)
    calls = []
    results = []
    raw_calls = message.get("tool_calls")
    if options.include_tools and isinstance(raw_calls, list):
        calls = [call for call in (_tool_call(item) for item in raw_calls) if call]
    if options.include_tools and not calls:
        calls, results = _tool_event_history(message)
    evidence = {"role": "assistant"}
    if options.include_reasoning and reasoning.strip():
        evidence["reasoning"] = reasoning
    if calls:
        evidence["tool_calls"] = calls
    records = [evidence] if len(evidence) > 1 else []
    records.extend(results)
    if content.strip():
        records.append({"role": "assistant", "content": content})
    return records


def _protocol_record(entry, options):
    if not isinstance(entry, dict):
        return None
    role = entry.get("role")
    if role == "assistant":
        content = _text(entry.get("content"))
        reasoning = _text(entry.get("reasoning_content") or entry.get("reasoning"))
        calls = []
        raw_calls = entry.get("tool_calls")
        if options.include_tools and isinstance(raw_calls, list):
            calls = [call for call in (_tool_call(item) for item in raw_calls) if call]
        record = {"role": "assistant"}
        if content.strip():
            record["content"] = content
        if options.include_reasoning and reasoning.strip():
            record["reasoning"] = reasoning
        if calls:
            record["tool_calls"] = calls
        channels = entry.get("channels")
        if isinstance(channels, list):
            normalized = [
                {"name": _text(channel.get("name")),
                 "content": _text(channel.get("content"))}
                for channel in channels
                if isinstance(channel, dict) and _text(channel.get("name"))
            ]
            if normalized:
                record["channels"] = normalized
        return record if len(record) > 1 else None
    if role == "tool" and options.include_tools:
        content = _tool_content(entry.get("content"))
        if not content.strip():
            content = "(no output)"
        record = {"role": "tool", "content": content}
        if entry.get("error") is True:
            record["error"] = True
        return record
    return None


def _protocol_records(message, options):
    trace = message.get("protocol_messages")
    if not options.include_tools or not isinstance(trace, list) or not trace:
        return None
    records = [record for record in
               (_protocol_record(entry, options) for entry in trace) if record]
    if not any(record.get("role") == "assistant" for record in records):
        return None
    # The final assistant text normally already lives in the protocol trace.
    # Older or interrupted turns can leave it only on the saved message.
    last_assistant = next(
        (record for record in reversed(records)
         if record.get("role") == "assistant"), None)
    if last_assistant is not None:
        content = _text(message.get("content"))
        if content.strip() and not _text(last_assistant.get("content")).strip():
            last_assistant["content"] = content
        reasoning = _assistant_reasoning(message)
        if (options.include_reasoning and reasoning.strip()
                and not _text(last_assistant.get("reasoning")).strip()):
            last_assistant["reasoning"] = reasoning
    return records


def _conversation_messages(chat, options):
    raw = chat.get("messages")
    if not isinstance(raw, list):
        return []
    messages = [message for message in (_as_dict(item) for item in raw) if message]
    result = []
    if options.include_system:
        result.extend(_system_messages(chat, messages))
    for message in messages:
        role = message.get("role")
        if role in ("system", "developer"):
            continue
        if role == "user":
            content = _user_content(message, options)
            if content.strip():
                result.append({"role": "user", "content": content})
        elif role == "assistant":
            trace = _protocol_records(message, options)
            if trace:
                result.extend(trace)
            else:
                result.extend(_assistant_records(message, options))
        elif role == "tool" and options.include_tools:
            content = _tool_content(message.get("content"))
            if content.strip():
                record = {"role": "tool", "content": content}
                if message.get("error") is True:
                    record["error"] = True
                result.append(record)
    return _normalize(result)


def _has_prose(message):
    return bool(_text(message.get("content")).strip()
                or _text(message.get("reasoning")).strip())


def _merge_adjacent(messages):
    merged = []
    for message in messages:
        role = message.get("role")
        if merged and merged[-1].get("role") == role and role in ("user", "assistant"):
            previous = merged[-1]
            if role == "user":
                previous["content"] = _merge_text(
                    _text(previous.get("content")), _text(message.get("content")))
            else:
                if _text(message.get("content")).strip():
                    previous["content"] = _merge_text(
                        _text(previous.get("content")), _text(message.get("content")))
                if _text(message.get("reasoning")).strip():
                    previous["reasoning"] = _merge_text(
                        _text(previous.get("reasoning")), _text(message.get("reasoning")))
                calls = message.get("tool_calls")
                if isinstance(calls, list) and calls:
                    previous.setdefault("tool_calls", []).extend(calls)
        else:
            copy = dict(message)
            if isinstance(copy.get("tool_calls"), list):
                copy["tool_calls"] = list(copy["tool_calls"])
            if isinstance(copy.get("channels"), list):
                copy["channels"] = list(copy["channels"])
            merged.append(copy)
    return merged


def _trim(messages):
    prefix = []
    index = 0
    while index < len(messages) and messages[index].get("role") in (
            "system", "developer"):
        prefix.append(messages[index])
        index += 1
    while index < len(messages) and messages[index].get("role") != "user":
        index += 1
    messages = prefix + messages[index:]
    last_assistant = next(
        (index for index in range(len(messages) - 1, -1, -1)
         if messages[index].get("role") == "assistant"), None)
    if last_assistant is None:
        return []
    messages = messages[:last_assistant + 1]
    # A final tool call with no prose is an interrupted turn, not a useful
    # training target. Drop it and the tools/context that followed it.
    while messages:
        last = messages[-1]
        if (last.get("role") != "assistant"
                or _has_prose(last)
                or not last.get("tool_calls")):
            break
        messages = messages[:-1]
        last_assistant = next(
            (index for index in range(len(messages) - 1, -1, -1)
             if messages[index].get("role") == "assistant"), None)
        if last_assistant is None:
            return []
        messages = messages[:last_assistant + 1]
    return messages


def _drop_orphan_tools(messages):
    result = []
    previous = None
    for message in messages:
        role = message.get("role")
        if role == "tool":
            if previous is None or previous.get("role") != "assistant" or not previous.get(
                    "tool_calls"):
                continue
            result.append(message)
            continue
        if role == "assistant" and not _has_prose(message) and not message.get("tool_calls"):
            previous = None
            continue
        result.append(message)
        previous = message if role == "assistant" else None
    return result


def _normalize(messages):
    messages = _merge_adjacent(messages)
    messages = _trim(messages)
    messages = _drop_orphan_tools(messages)
    messages = _merge_adjacent(messages)
    messages = _trim(messages)
    return _drop_orphan_tools(messages)


def _valid(messages):
    dialogue = [message for message in messages
                if message.get("role") in ("user", "assistant", "tool")]
    if not dialogue:
        return False
    if dialogue[0].get("role") != "user" or dialogue[-1].get("role") != "assistant":
        return False
    for left, right in itertools.pairwise(dialogue):
        left_role, right_role = left.get("role"), right.get("role")
        if left_role == right_role and left_role != "tool":
            return False
    return all(
        message.get("role") != "assistant"
        or _has_prose(message) or bool(message.get("tool_calls"))
        for message in dialogue
    )


def training_record(chat, options=None, secrets=()):
    """Return ``(record, skip_reason)`` for one conversation."""
    options = options or TrainingExportOptions()
    chat = _as_dict(chat)
    raw = chat.get("messages")
    if not isinstance(raw, list) or not raw:
        return None, "no messages"
    messages = _conversation_messages(chat, options)
    if not messages:
        return None, "no complete user/assistant turn"
    if not _valid(messages):
        return None, "invalid conversation shape"
    source = (_text(chat.get("title")).strip()
              or _text(chat.get("id")).strip() or "Conversation")
    record = {"messages": messages, "source": source}
    return redact(record, secrets), None


def _failure_reason(error):
    detail = str(error).strip() or type(error).__name__
    return f"could not read conversation: {detail[:120]}"


def write_training_jsonl(chats, path, options=None, secrets=(),
                         on_progress=None, is_cancelled=None):
    """Write one trainer-compatible JSONL record per conversation.

    The destination is replaced atomically. Cancellation or an empty selection
    leaves an existing destination untouched. ``on_progress`` receives
    ``(completed, total)`` after each conversation.
    """
    options = options or TrainingExportOptions()
    path = Path(path)
    chats = list(chats)
    total = len(chats)
    summary = ExportSummary(path=path)

    def lines():
        for index, chat in enumerate(chats, start=1):
            if callable(is_cancelled) and is_cancelled():
                raise _Cancelled
            try:
                record, reason = training_record(chat, options, secrets)
            except Exception as error:  # noqa: BLE001 - skip one unreadable chat
                summary.skipped += 1
                summary.skip_reasons[_failure_reason(error)] += 1
            else:
                if record is None:
                    summary.skipped += 1
                    summary.skip_reasons[reason or "invalid conversation"] += 1
                else:
                    summary.written += 1
                    yield json.dumps(record, ensure_ascii=False) + "\n"
            if callable(on_progress):
                on_progress(index, total)

    try:
        write_private_lines(path, lines())
    except _Cancelled:
        summary.cancelled = True
    return summary
