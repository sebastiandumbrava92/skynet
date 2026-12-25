"""Conservative reconciliation of local chat messages with OpenCode history.

Follow session is a recovery path. The server transcript is authoritative, but
the local chat can contain pending inbox work, unsynced prompts, and a partial
assistant message that must continue in place. This module contains the merge
rules in one Qt-free place so the recovery cases can be tested without a live
server.

The rules are deliberately conservative: a local message is dropped only when
the server proves it is the same message (by server ID, message identity, or a
safe content/tool match). Ambiguous local messages are preserved.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from skynet.domain.chat_data import tool_events_for_message
from skynet.domain.status import InboxStatus

_PENDING_STATUSES = frozenset({
    InboxStatus.SUBMITTING.value,
    InboxStatus.WAITING.value,
    InboxStatus.LOCAL_QUEUE.value,
    InboxStatus.FAILED.value,
    InboxStatus.CANCELLED.value,
})

_PENDING_QUEUE_STATUSES = frozenset({
    InboxStatus.SUBMITTING.value,
    InboxStatus.WAITING.value,
})

# Local-only metadata that the server projection does not carry. Content,
# thinking, tool events, execution steps, status, and timing stay server-owned
# whenever a server copy exists.
_LOCAL_ONLY_KEYS = (
    "context_files",
    "local_message_id",
    "request_context",
    "protocol_messages",
    "form_results",
)


@dataclass(frozen=True)
class MergeResult:
    """The merged transcript plus merge diagnostics."""

    messages: list[dict]
    preserved_local: tuple[str, ...] = ()
    matched_local: tuple[str, ...] = ()
    dropped_local: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class _ServerEntry:
    message: dict
    local_index: int | None = None


def _message_id(message, index):
    if not isinstance(message, dict):
        return f"local:{index}"
    value = message.get("server_message_id") or message.get("local_message_id")
    if isinstance(value, str) and value:
        return value
    return f"local:{index}"


def _server_id(message):
    if not isinstance(message, dict):
        return ""
    value = message.get("server_message_id")
    return value if isinstance(value, str) else ""


def _resume_server_id(message):
    if not isinstance(message, dict):
        return ""
    value = message.get("resume_server_message_id")
    return value if isinstance(value, str) else ""


def _match_server_id(message):
    """Return the strongest server identity a local message carries.

    ``resume_server_message_id`` is written by a watch finalization before the
    post-watch import has confirmed the server copy. It can match a server
    message, but its absence from the server projection is not proof that the
    local message is stale, so it is never dropped for being absent.
    """

    return _server_id(message) or _resume_server_id(message)


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "".join(part for part in value if isinstance(part, str))
    return ""


def _content(message, key):
    return _text(message.get(key)) if isinstance(message, dict) else ""


def _event_ids(message):
    ids = set()
    if not isinstance(message, dict):
        return ids

    def add(event):
        if not isinstance(event, dict):
            return
        value = event.get("id")
        if isinstance(value, str) and value:
            ids.add(value)

    for event in message.get("tool_events") or ():
        add(event)
    for step in message.get("execution_steps") or ():
        if not isinstance(step, dict) or step.get("kind") != "tools":
            continue
        for event in step.get("events") or ():
            add(event)
    return ids


def _pending_local(message):
    if not isinstance(message, dict):
        return False
    return str(message.get("inbox_status") or "") in _PENDING_STATUSES


def _pending_queue(message):
    if not isinstance(message, dict) or message.get("inbox_delivery") != "queue":
        return False
    return str(message.get("inbox_status") or "") in _PENDING_QUEUE_STATUSES


def _field_match(local_value, server_value):
    """Return 0 for an exact match, 1 for a continuation prefix, else None.

    Only fields present on both sides are compared. A continuation can be
    longer on either side: the server may have more text than the local partial,
    or the local message may have streamed text the server has not persisted yet.
    """

    if not local_value or not server_value:
        return None
    if local_value == server_value:
        return 0
    if local_value.startswith(server_value) or server_value.startswith(local_value):
        return 1
    return None


def _weak_match_score(local, server):
    """Score a local/server pair without server-message identity.

    Lower is stronger. ``None`` means the messages must not be merged.
    """

    if not isinstance(local, dict) or not isinstance(server, dict):
        return None
    local_role = local.get("role")
    server_role = server.get("role")
    if not local_role or local_role != server_role:
        return None

    local_content = _content(local, "content")
    server_content = _content(server, "content")
    local_thinking = _content(local, "thinking")
    server_thinking = _content(server, "thinking")

    # A partial user prompt is not a supported recovery shape. Require an exact
    # user prompt so a short local prompt cannot be mistaken for a longer server
    # prompt that happens to start with the same characters.
    if local_role == "user":
        if not local_content or local_content != server_content:
            return None
        return 0
    if local_role == "compaction":
        if local_content and server_content:
            return _field_match(local_content, server_content)
        # Empty summaries (for example a failed compaction) still represent
        # the same compaction checkpoint when their server identity is absent.
        return 2 if not local_content and not server_content else None

    scores = []
    if local_content and server_content:
        score = _field_match(local_content, server_content)
        if score is None:
            return None
        scores.append(score)
    if local_thinking and server_thinking:
        score = _field_match(local_thinking, server_thinking)
        if score is None:
            return None
        scores.append(score)

    local_tools = _event_ids(local)
    server_tools = _event_ids(server)
    shared_tools = local_tools & server_tools

    if scores:
        return min(scores)

    # Tool-only assistant messages have no prose. Match them only by a shared
    # event identity; an empty assistant message is otherwise ambiguous.
    if shared_tools:
        return 2
    return None


_EVENT_STATE_RANK = {
    "running": 0,
    "streaming": 0,
    "awaiting_approval": 1,
    "background": 2,
    "completed": 3,
    "failed": 3,
    "denied": 3,
    "cancelled": 3,
    "disconnected": 3,
}


def _event_id(event):
    if not isinstance(event, dict):
        return ""
    value = event.get("id")
    return value if isinstance(value, str) else ""


def _event_output_length(event):
    if not isinstance(event, dict):
        return 0
    output = event.get("output")
    length = len(output) if isinstance(output, str) else 0
    metadata = event.get("metadata")
    if isinstance(metadata, dict):
        for key in ("output", "patch", "summary"):
            value = metadata.get(key)
            if isinstance(value, str):
                length += len(value)
    return length


def _event_prefers_local(local_event, server_event):
    local_state = str(local_event.get("state") or "")
    server_state = str(server_event.get("state") or "")
    local_rank = _EVENT_STATE_RANK.get(local_state, 0)
    server_rank = _EVENT_STATE_RANK.get(server_state, 0)
    if local_rank != server_rank:
        return local_rank > server_rank
    return _event_output_length(local_event) > _event_output_length(server_event)


def _replace_event_slots(message, event):
    event_id = _event_id(event)
    if not event_id:
        return
    for index, existing in enumerate(message.get("tool_events") or []):
        if _event_id(existing) == event_id:
            message["tool_events"][index] = deepcopy(event)
    for step in message.get("execution_steps") or []:
        if not isinstance(step, dict) or step.get("kind") != "tools":
            continue
        events = step.get("events")
        if not isinstance(events, list):
            continue
        for index, existing in enumerate(events):
            if _event_id(existing) == event_id:
                events[index] = deepcopy(event)


def _merge_tool_events(merged, local, server):
    """Keep more advanced local tool state when the server copy is incomplete."""
    if not isinstance(server, dict) or server.get("server_complete") is not False:
        return
    local_events = {
        event_id: event
        for event in tool_events_for_message(local)
        if (event_id := _event_id(event))
    }
    if not local_events:
        return
    server_events = {
        event_id: event
        for event in tool_events_for_message(server)
        if (event_id := _event_id(event))
    }
    chosen = {
        event_id: event for event_id, event in local_events.items()
        if event_id not in server_events
        or _event_prefers_local(event, server_events[event_id])
    }
    if not chosen:
        return

    merged["tool_events"] = deepcopy(server.get("tool_events") or [])
    merged["execution_steps"] = deepcopy(server.get("execution_steps") or [])
    for event in chosen.values():
        _replace_event_slots(merged, event)
        if (_event_id(event) not in server_events
                and not any(_event_id(existing) == _event_id(event)
                            for existing in merged["tool_events"])):
            merged["tool_events"].append(deepcopy(event))


def _merge_local_ui(server, local):
    merged = dict(server)
    for key in _LOCAL_ONLY_KEYS:
        if key not in local:
            continue
        value = local[key]
        if key not in merged or merged.get(key) in (None, "", [], {}):
            merged[key] = value

    # A server message that is still incomplete may lag behind text the local
    # client already streamed (or recovered after a disconnect). Keep the
    # longer continuation so follow does not truncate the local partial before
    # seeding the watch request. A completed server message always wins.
    if server.get("server_complete") is False:
        for key in ("content", "thinking"):
            local_value = _content(local, key)
            server_value = _content(server, key)
            if (local_value
                    and len(local_value) > len(server_value)
                    and (not server_value or local_value.startswith(server_value))):
                merged[key] = local_value
    if (server.get("role") == "compaction"
            and server.get("status") == "running"
            and local.get("status") in ("completed", "failed")):
        for key in ("content", "status", "completed", "error", "aborted",
                    "reason"):
            if key in local:
                merged[key] = local[key]
    _merge_tool_events(merged, local, server)
    return merged


def _diagnostic_id(message, index):
    return _message_id(message, index)


def _place_preserved(local_by_index, preserved, matched_by_local):
    """Place preserved local messages next to their nearest matched anchors."""
    after: dict[int | None, list[dict]] = {}
    for index in preserved:
        message = local_by_index[index]
        if _pending_queue(message):
            after.setdefault(None, []).append(message)
            continue
        previous = max(
            (matched for matched in matched_by_local if matched < index),
            default=None,
        )
        following = min(
            (matched for matched in matched_by_local if matched > index),
            default=None,
        )
        if previous is not None:
            slot = matched_by_local[previous]
        elif following is not None:
            slot = matched_by_local[following] - 1
        else:
            slot = None
        after.setdefault(slot, []).append(message)
    return after


def reconcile_session_messages(
    local_messages,
    server_messages,
    *,
    pending_ids=(),
) -> MergeResult:
    """Merge local and server messages using server identity where possible.

    ``pending_ids`` is accepted for callers that already know which local
    messages are pending; persisted inbox status remains the primary source of
    truth so a caller cannot accidentally import a pending message by omission.
    """

    diagnostics: list[str] = []
    local = [
        (index, message)
        for index, message in enumerate(local_messages or ())
        if isinstance(message, dict)
    ]
    local_by_index = dict(local)
    pending_keys = {
        str(value) for value in (pending_ids or ())
        if isinstance(value, str) and value
    }

    def is_pending(index, message):
        if _pending_local(message):
            return True
        return (
            _diagnostic_id(message, index) in pending_keys
            or str(index) in pending_keys
        )

    server: list[_ServerEntry] = []
    server_by_id: dict[str, _ServerEntry] = {}
    for index, message in enumerate(server_messages or ()):
        if not isinstance(message, dict):
            diagnostics.append(f"skipped non-message server entry {index}")
            continue
        server_id = _server_id(message)
        if server_id and server_id in server_by_id:
            diagnostics.append(f"duplicate server message id {server_id}")
            continue
        entry = _ServerEntry(dict(message))
        server.append(entry)
        if server_id:
            server_by_id[server_id] = entry

    used_local: set[int] = set()
    matched_local: list[str] = []
    dropped_local: list[str] = []
    matched_by_local: dict[int, int] = {}

    local_by_server_id: dict[str, list[int]] = {}
    for index, message in local:
        server_id = _match_server_id(message)
        if server_id:
            local_by_server_id.setdefault(server_id, []).append(index)

    # Strong identity: the server and local message are the same record.
    for server_index, entry in enumerate(server):
        server_id = _server_id(entry.message)
        if not server_id:
            continue
        candidates = local_by_server_id.get(server_id)
        if not candidates:
            continue
        first = candidates[0]
        entry.local_index = first
        entry.message = _merge_local_ui(entry.message, local_by_index[first])
        used_local.add(first)
        matched_by_local[first] = server_index
        matched_local.append(_diagnostic_id(local_by_index[first], first))
        for extra in candidates[1:]:
            used_local.add(extra)
            dropped_local.append(_diagnostic_id(local_by_index[extra], extra))
            diagnostics.append(f"duplicate local server id {server_id}")

    # Weak identity: only non-pending local messages without a server ID may be
    # matched by content or a shared tool-event identity. Pending work must be
    # preserved even when its text happens to match a server message.
    candidates = [
        index for index, message in local
        if index not in used_local
        and not _match_server_id(message)
        and not is_pending(index, message)
    ]
    cursor = 0
    for server_index, entry in enumerate(server):
        if entry.local_index is not None:
            continue
        chosen = None
        chosen_at = None
        for position in range(cursor, len(candidates)):
            local_index = candidates[position]
            score = _weak_match_score(local_by_index[local_index], entry.message)
            if score is not None:
                chosen = local_index
                chosen_at = position
                break
        if chosen is None:
            continue
        entry.local_index = chosen
        entry.message = _merge_local_ui(entry.message, local_by_index[chosen])
        used_local.add(chosen)
        matched_by_local[chosen] = server_index
        matched_local.append(_diagnostic_id(local_by_index[chosen], chosen))
        cursor = (chosen_at or 0) + 1

    # Local messages with a server ID that the server did not return are stale
    # unless they still represent pending work. Local messages without any
    # identity are preserved because the server has no proof they were synced.
    preserved: list[int] = []
    for index, message in local:
        if index in used_local:
            continue
        if _server_id(message) and not is_pending(index, message):
            dropped_local.append(_diagnostic_id(message, index))
            diagnostics.append(
                f"dropped local message with absent server id {_message_id(message, index)}"
            )
            continue
        preserved.append(index)

    # Place preserved local messages relative to their nearest matched anchors.
    # Pending queue entries belong at the tail: they are not part of the active
    # transcript until the server delivers them.
    after = _place_preserved(local_by_index, preserved, matched_by_local)

    messages: list[dict] = list(after.get(-1, ()))
    for server_index, entry in enumerate(server):
        messages.append(entry.message)
        messages.extend(after.get(server_index, ()))
    messages.extend(after.get(None, ()))

    return MergeResult(
        messages=messages,
        preserved_local=tuple(
            _diagnostic_id(local_by_index[index], index) for index in preserved
        ),
        matched_local=tuple(matched_local),
        dropped_local=tuple(dropped_local),
        diagnostics=tuple(diagnostics),
    )


_LOCAL_PARTIAL_STATUSES = frozenset({"disconnected", "failed", "stopped"})


def select_follow_seed(messages, *, include_local=False):
    """Return ``(index, message)`` for the last incomplete assistant message.

    A server-authoritative incomplete assistant is always preferred. When
    ``include_local`` is set, a recovered local partial is used only if the
    server transcript has no incomplete assistant copy. The caller should still
    reconcile the finished watch by content/identity so a later server copy can
    replace the local fallback.
    """

    fallback = None
    for index in range(len(messages or ()) - 1, -1, -1):
        message = messages[index]
        if not isinstance(message, dict):
            continue
        if message.get("role") != "assistant":
            continue
        if message.get("server_complete") is False:
            return index, message
        if (include_local and fallback is None
                and not _match_server_id(message)
                and message.get("status") in _LOCAL_PARTIAL_STATUSES):
            fallback = (index, message)
    return fallback if fallback is not None else (None, None)
