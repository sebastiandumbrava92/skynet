"""Normalization for persisted chats, messages, tool events, and recovery."""

from __future__ import annotations

import json

from skynet.domain.tool_kinds import tool_event_kind
from skynet.settings.config_constants import (
    MAX_CONTEXT_FILES,
    MAX_EXECUTION_STEP_EVENTS,
    MAX_EXECUTION_STEPS,
    MAX_EXECUTION_THINKING_CHARS,
    MAX_RECOVERY_REQUESTS,
    MAX_RECOVERY_TEXT_CHARS,
)
from skynet.settings.config_primitives import (
    _cfg_bool,
    _cfg_finite_number,
    _cfg_integer,
    _cfg_number,
    _cfg_text,
    _cfg_unique_id,
)


def _cfg_context_files(value):
    if not isinstance(value, list):
        return None
    files = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        if (isinstance(item.get("content"), str)
                or item.get("content_omitted") is True):
            files.append(dict(item))
    return files


def _cfg_tool_events(value):
    if not isinstance(value, list):
        return None
    events = []
    for item in value:
        if not isinstance(item, dict):
            continue
        event = dict(item)
        # Exact revision snapshots are persisted by the history revision store,
        # never inside config or in-flight recovery payloads.
        event.pop("revision_snapshot", None)
        name = _cfg_text(event.get("name"))
        event["version"] = _cfg_integer(event.get("version"), 1, 1)
        event["kind"] = _cfg_text(event.get("kind")) or tool_event_kind(name)
        event["id"] = _cfg_text(event.get("id"))
        event["name"] = name
        event["arguments"] = dict(event["arguments"]) if isinstance(event.get("arguments"), dict) else {}
        event["state"] = _cfg_text(event.get("state"), "completed")
        event["metadata"] = dict(event["metadata"]) if isinstance(event.get("metadata"), dict) else {}
        event["project_root"] = _cfg_text(event.get("project_root"))
        if "output" in event:
            output = event.get("output")
            if isinstance(output, str):
                event["output"] = output
            elif output is None:
                event["output"] = ""
            else:
                event["output"] = json.dumps(output, ensure_ascii=False)
        for key in ("started", "finished"):
            if key in event:
                event[key] = _cfg_number(event.get(key), 0.0, 0.0)
        events.append(event)
    return events


def _cfg_execution_steps(value):
    if not isinstance(value, list):
        return None
    steps = []
    for item in value:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind in ("thinking", "text"):
            text = _cfg_text(item.get("text"))
            if not text:
                continue
            step = {"version": 1, "kind": kind}
            if len(text) > MAX_EXECUTION_THINKING_CHARS:
                step["text"] = text[:MAX_EXECUTION_THINKING_CHARS]
                step["truncated"] = True
            else:
                step["text"] = text
        elif kind == "tools":
            events = _cfg_tool_events(item.get("events"))
            if not events:
                continue
            step = {"version": 1, "kind": "tools",
                    "events": events[:MAX_EXECUTION_STEP_EVENTS]}
            if len(events) > MAX_EXECUTION_STEP_EVENTS:
                step["truncated"] = True
        else:
            continue
        step_id = _cfg_text(item.get("step_id"))
        if step_id:
            step["step_id"] = step_id
        for key in ("started", "finished"):
            if key in item and item.get(key) is not None:
                step[key] = _cfg_number(item.get(key), 0.0, 0.0)
        steps.append(step)
        if len(steps) >= MAX_EXECUTION_STEPS:
            break
    return steps


def normalize_execution_steps(value):
    return _cfg_execution_steps(value)


def _cfg_protocol_messages(value):
    if not isinstance(value, list):
        return None
    messages = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("role"), str):
            continue
        message = dict(item)
        message["content"] = _cfg_text(message.get("content"))
        calls = message.get("tool_calls")
        if isinstance(calls, list):
            normalized_calls = []
            for call in calls:
                if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                    continue
                call = dict(call)
                call["id"] = _cfg_text(call.get("id"))
                function = dict(call["function"])
                function["name"] = _cfg_text(function.get("name"))
                if not isinstance(function.get("arguments"), (str, dict)):
                    function["arguments"] = ""
                call["function"] = function
                normalized_calls.append(call)
            if normalized_calls:
                message["tool_calls"] = normalized_calls
            else:
                message.pop("tool_calls", None)
        elif calls is not None:
            message.pop("tool_calls", None)
        if not isinstance(message.get("extra_content"), (dict, type(None))):
            message.pop("extra_content", None)
        if "reasoning_content" in message:
            message["reasoning_content"] = _cfg_text(message.get("reasoning_content"))
        messages.append(message)
    return messages


def _cfg_metrics(value):
    if not isinstance(value, dict):
        return None
    return {key: item for key, item in value.items()
            if isinstance(key, str) and _cfg_finite_number(item)}


def _cfg_text_map(value):
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items()
            if isinstance(key, str) and isinstance(item, str)}


def _cfg_draft_files(value):
    """Store attachment paths and small metadata, never full file contents."""
    if not isinstance(value, list):
        return []
    files = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        entry = {"path": item["path"]}
        size = item.get("size")
        if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
            entry["size"] = size
        elif isinstance(item.get("content"), str):
            entry["size"] = len(item["content"].encode("utf-8"))
        files.append(entry)
        if len(files) >= MAX_CONTEXT_FILES:
            break
    return files


def _cfg_project_drafts(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for root, draft in value.items():
        if not isinstance(root, str) or not isinstance(draft, dict):
            continue
        result[root] = {
            "text": _cfg_text(draft.get("text")),
            "files": _cfg_draft_files(draft.get("files")),
        }
    return result


def _cfg_context_drafts(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for key, files in value.items():
        if not isinstance(key, str):
            continue
        result[key] = _cfg_draft_files(files)
    return result


def _cfg_inflight_requests(value):
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for request_id, request in value.items():
        if len(result) >= MAX_RECOVERY_REQUESTS:
            break
        if not isinstance(request_id, str) or not isinstance(request, dict):
            continue
        item = {}
        for key in ("chat_id", "connection_id", "connection_name", "model",
                    "content", "thinking"):
            if key in request:
                item[key] = _cfg_text(request.get(key))[:MAX_RECOVERY_TEXT_CHARS]
        events = _cfg_tool_events(request.get("tool_events"))
        if events is not None:
            item["tool_events"] = events
        steps = _cfg_execution_steps(request.get("execution_steps"))
        if steps is not None:
            item["execution_steps"] = steps
        metrics = _cfg_metrics(request.get("metrics"))
        if metrics is not None:
            item["metrics"] = metrics
        result[request_id] = item
    return result


def normalize_recovery_requests(value):
    """Return bounded, JSON-safe in-flight recovery data."""
    return _cfg_inflight_requests(value)


def _cfg_window_geometry(value):
    if (isinstance(value, (list, tuple)) and len(value) == 4
            and all(isinstance(item, int) and not isinstance(item, bool)
                    for item in value)):
        return list(value)
    return None


def _cfg_message(value):
    if not isinstance(value, dict):
        return None
    role = value.get("role")
    if role not in ("user", "assistant", "system", "compaction"):
        return None
    content = value.get("content", "")
    if not isinstance(content, str):
        return None
    value = dict(value)
    value["role"] = role
    value["content"] = content
    for key in ("thinking", "status", "error", "model", "connection_id",
                "connection_name", "tool_call_id", "name", "tool_name",
                "inbox_error", "inbox_session_id", "inbox_id",
                "inbox_submission_id", "inbox_original_text", "local_message_id",
                "reason", "compaction_id"):
        if key in value:
            value[key] = _cfg_text(value.get(key))
    for key in ("aborted", "server_complete"):
        if key in value:
            value[key] = _cfg_bool(value.get(key), False)
    if value.get('inbox_delivery') not in (None, 'steer', 'queue'):
        value.pop('inbox_delivery', None)
    if value.get('inbox_status') not in (
            None, 'submitting', 'waiting', 'delivered', 'cancelled', 'failed', 'local_queue'):
        value.pop('inbox_status', None)
    if "context_files" in value:
        files = _cfg_context_files(value.get("context_files"))
        if files is None:
            value.pop("context_files", None)
        else:
            value["context_files"] = files
    if "tool_events" in value:
        events = _cfg_tool_events(value.get("tool_events"))
        if events is None:
            value.pop("tool_events", None)
        else:
            value["tool_events"] = events
    if "execution_steps" in value:
        steps = _cfg_execution_steps(value.get("execution_steps"))
        if steps is None:
            value.pop("execution_steps", None)
        else:
            value["execution_steps"] = steps
    if "protocol_messages" in value:
        protocol = _cfg_protocol_messages(value.get("protocol_messages"))
        if protocol is None:
            value.pop("protocol_messages", None)
        else:
            value["protocol_messages"] = protocol
    if "metrics" in value:
        metrics = _cfg_metrics(value.get("metrics"))
        if metrics is None:
            value.pop("metrics", None)
        else:
            value["metrics"] = metrics
    return value


def _cfg_subagents(value):
    """Normalize persisted background-subagent summaries."""
    if not isinstance(value, dict):
        return {}
    result: dict = {}
    for session_id, item in list(value.items()):
        if len(result) >= 50:
            break
        if (not isinstance(session_id, str) or not session_id
                or not isinstance(item, dict)):
            continue
        summary: dict = {"id": session_id}
        for key in ("parent_call_id", "title", "agent", "model", "status"):
            summary[key] = _cfg_text(item.get(key))[:160]
        for key in ("started", "finished"):
            number = item.get(key)
            summary[key] = number if _cfg_finite_number(number) else None
        summary["truncated"] = _cfg_bool(item.get("truncated"), False)
        error = _cfg_text(item.get("error"))[:500]
        if error:
            summary["error"] = error
        result[session_id] = summary
    return result


def _cfg_chat(value, seen_ids):
    if not isinstance(value, dict) or not isinstance(value.get("messages"), list):
        return None
    lazy = getattr(value.get("messages"), "_lazy_messages", False)
    # Lazy chats keep the identity owned by the history loader so their
    # metadata can be dropped when the payload is finally opened.
    value = value if lazy else dict(value)
    value["id"] = _cfg_unique_id(value.get("id"), seen_ids)
    value["title"] = _cfg_text(value.get("title"), "New chat") or "New chat"
    value["updated"] = _cfg_number(value.get("updated"), 0.0)
    value["last_user_submission"] = _cfg_number(value.get("last_user_submission"),
                                                value["updated"])
    value["favorite"] = _cfg_bool(value.get("favorite"), False)
    value["archived"] = _cfg_bool(value.get("archived"), False)
    value["project_root"] = _cfg_text(value.get("project_root"))
    value["connection_id"] = _cfg_text(value.get("connection_id"))
    value["connection_name"] = _cfg_text(value.get("connection_name"))
    value["model"] = _cfg_text(value.get("model"))
    value["opencode_session_id"] = _cfg_text(value.get("opencode_session_id"))
    value["subagents"] = _cfg_subagents(value.get("subagents"))
    for key in ('branch_parent_id', 'branch_parent_title', 'branch_root_title', 'branch_path', 'branch_from_message'):
        value.pop(key, None)
    value["compact_iteration"] = _cfg_integer(value.get("compact_iteration"), 0, 0)
    value["compact_origin_title"] = _cfg_text(value.get("compact_origin_title"))
    value["compact_root_chat_id"] = _cfg_text(value.get("compact_root_chat_id"))
    value["compacted_from_chat_id"] = _cfg_text(value.get("compacted_from_chat_id"))
    messages = value["messages"]
    if getattr(messages, "_lazy_messages", False):
        # History loading keeps payloads behind a lazy list. Normalizing here
        # would defeat startup laziness; saved payloads are normalized already.
        value["messages"] = messages
        return value
    normalized_messages = []
    for item in messages:
        normalized = _cfg_message(item)
        if normalized is not None:
            normalized_messages.append(normalized)
    value["messages"] = normalized_messages
    return value
