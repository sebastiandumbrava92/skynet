"""Message-row write helpers for conversation history."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from skynet.domain import Chat
from skynet.domain.chat_data import (
    apply_chat_limits,
    chat_search_fields,
    message_character_count,
    tool_events_for_message,
)
from skynet.storage.history_codec import (
    _CHAT_COLUMN_KEYS,
    _MESSAGE_CHAIN_KEY,
    _message_rows,
    _model_list,
    _models_json,
    _preview,
    _text,
    _time,
)
from skynet.storage.history_limits import HistoryLimits
from skynet.storage.history_sql import _APPEND_UPDATE, _MESSAGE_UPSERT
from skynet.storage.revisions import record_chat_revisions


def _sync_message_rows(connection, chat_id, message_rows):
    """Write only message rows whose content changed or are new."""
    existing = {
        int(row["ordinal"]): row["content_hash"]
        for row in connection.execute(
            "SELECT ordinal, content_hash FROM conversation_messages "
            "WHERE conversation_id = ?", (chat_id,))
    }
    new_rows = {int(row[1]): row for row in message_rows}
    changed = [
        row for ordinal, row in new_rows.items()
        if existing.get(ordinal) != row[5]
    ]
    removed = [ordinal for ordinal in existing if ordinal not in new_rows]
    if changed:
        connection.executemany(_MESSAGE_UPSERT, changed)
    if removed:
        connection.executemany(
            "DELETE FROM conversation_messages "
            "WHERE conversation_id = ? AND ordinal = ?",
            [(chat_id, ordinal) for ordinal in removed],
        )


def _append_conversation(connection, chat: dict, change: dict,
                         limits: HistoryLimits) -> bool:
    """Append new messages without decoding the existing transcript.

    Returns ``False`` when the database row cannot be matched exactly;
    the caller then falls back to a full normalized write.
    """
    chat_id = str(chat.get("id") or "")
    if not chat_id:
        return False
    row = connection.execute(
        "SELECT * FROM conversations WHERE id = ?", (chat_id,)
    ).fetchone()
    if row is None:
        return False
    try:
        base = int(row["message_count"] or 0)
        base_from_change = int(change.get("base_count", -1))
        expected_count = int(change.get("message_count", -1))
    except (TypeError, ValueError):
        return False
    raw = change.get("messages")
    if not isinstance(raw, list) or not raw or base_from_change != base:
        return False
    if [int(item[0]) for item in raw] != list(range(base, base + len(raw))):
        return False
    source_messages = [item[1] for item in raw if isinstance(item[1], dict)]
    if len(source_messages) != len(raw):
        return False
    if expected_count != base + len(raw):
        return False
    old_metadata = {}
    if isinstance(row["metadata"], str):
        try:
            decoded = json.loads(row["metadata"])
            old_metadata = decoded if isinstance(decoded, dict) else {}
        except json.JSONDecodeError:
            old_metadata = {}
    old_chain = old_metadata.get(_MESSAGE_CHAIN_KEY)
    if not isinstance(old_chain, str) or not old_chain:
        # Legacy rows have no rolling message-chain state yet; let the full
        # write path establish it once.
        return False
    existing_count = connection.execute(
        "SELECT COUNT(*) FROM conversation_messages WHERE conversation_id = ?",
        (chat_id,),
    ).fetchone()[0]
    if int(existing_count or 0) != base:
        return False
    cleaned_messages = deepcopy(source_messages)
    for message in cleaned_messages:
        for event in tool_events_for_message(message):
            if isinstance(event, dict):
                event.pop("revision_snapshot", None)
    wrapper = Chat.from_dict({
        "id": chat_id, "messages": cleaned_messages,
    }).to_dict()
    messages = wrapper.get("messages")
    if not isinstance(messages, list) or len(messages) != len(raw):
        return False
    apply_chat_limits(
        wrapper,
        trace_detail=limits.trace_detail,
        trace_budget_kb=limits.trace_budget_kb,
        tool_output_max_kb=limits.tool_output_max_kb,
        keep_reasoning=limits.keep_reasoning,
        keep_attachment_text=limits.keep_attachment_text,
    )
    messages = wrapper.get("messages")
    if not isinstance(messages, list) or len(messages) != len(raw):
        return False
    if expected_count != base + len(messages):
        return False
    try:
        record_chat_revisions(
            connection, chat_id, source_messages,
            project_root=_text(chat.get('project_root')),
            start_index=base)
    except (TypeError, ValueError):
        # Revision capture is best-effort; the message append remains
        # authoritative and will still be written below.
        pass
    new_rows = _message_rows({"id": chat_id, "messages": messages})
    new_rows = [
        (chat_id, base + int(item[1]), *item[2:])
        for item in new_rows
    ]
    metadata = {
        key: value for key, value in chat.items()
        if key != "messages" and key not in _CHAT_COLUMN_KEYS
    }
    payload = json.dumps(
        metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    chain = old_chain
    for item in new_rows:
        chain = hashlib.sha256(
            chain.encode("ascii") + str(item[5]).encode("ascii")
        ).hexdigest()
    hasher = hashlib.sha256(payload.encode("utf-8"))
    hasher.update(b"\0")
    hasher.update(chain.encode("ascii"))
    digest = hasher.hexdigest()

    usage = old_metadata.get("usage_messages")
    usage = list(usage) if isinstance(usage, list) else []
    usage.extend({
        key: message[key] for key in ("role", "created", "metrics")
        if key in message
    } for message in messages)
    new_metadata = dict(old_metadata)
    new_metadata.update(metadata)
    new_metadata["usage_messages"] = usage
    new_metadata[_MESSAGE_CHAIN_KEY] = chain
    metadata_column = json.dumps(
        new_metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    new_search = chat_search_fields(
        {**metadata, "messages": messages}, scope=limits.search_scope)

    def extend(old_value, new_value):
        old = _text(old_value)
        new = _text(new_value)
        return f"{old}\n{new}" if old and new else (old or new)

    models = _model_list(row["message_models"])
    for model in _model_list(_models_json({"messages": messages})):
        if model not in models:
            models.append(model)
    updated = _time(chat.get("updated")) or _time(row["updated"])
    last_submission = (
        _time(chat.get("last_user_submission"))
        or _time(row["last_user_submission"]))
    session_id = chat.get("opencode_session_id")
    connection.execute(_APPEND_UPDATE, (
        updated,
        last_submission,
        _text(chat["title"]) if "title" in chat else _text(row["title"]),
        int(bool(chat.get("favorite", row["favorite"]))),
        int(bool(chat.get("archived", row["archived"]))),
        _text(chat["project_root"]) if "project_root" in chat else _text(row["project_root"]),
        _text(chat["connection_id"]) if "connection_id" in chat else _text(row["connection_id"]),
        _text(chat["connection_name"]) if "connection_name" in chat else _text(row["connection_name"]),
        _text(chat["model"]) if "model" in chat else _text(row["model"]),
        (session_id if isinstance(session_id, str) and session_id else None)
        if "opencode_session_id" in chat else row["opencode_session_id"],
        base + len(messages),
        _preview(messages) or _text(row["preview"]),
        int(row["content_chars"] or 0) + sum(
            message_character_count(message) for message in messages),
        metadata_column,
        digest,
        payload,
        extend(row["search_text"], new_search["all"]),
        extend(row["search_user"], new_search["user"]),
        extend(row["search_assistant"], new_search["assistant"]),
        extend(row["search_thinking"], new_search["thinking"]),
        extend(row["search_tools"], new_search["tools"]),
        extend(row["search_files"], new_search["files"]),
        extend(row["search_meta"], new_search["meta"]),
        json.dumps(models),
        chat_id,
    ))
    connection.executemany(_MESSAGE_UPSERT, new_rows)
    return True
