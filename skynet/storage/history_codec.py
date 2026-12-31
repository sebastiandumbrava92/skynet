"""Serialize conversations into the history database's row shape.

These helpers are deliberately independent of a live connection so the same
rules can be used by normal saves, compaction, and schema migration.
"""

from __future__ import annotations

import hashlib
import json
import re

from skynet.domain.chat_data import (
    apply_chat_limits,
    chat_search_fields,
    compact_chat_for_storage,
    message_character_count,
    tool_events_for_message,
)
from skynet.storage.history_limits import HistoryLimits

PREVIEW_CHARS = 500

_MESSAGE_CHAIN_KEY = "_message_chain_hash"
_CHAT_META_KEYS = frozenset({
    "message_count", "preview", "content_chars", "usage_messages",
    _MESSAGE_CHAIN_KEY,
})
_CHAT_COLUMN_KEYS = _CHAT_META_KEYS | frozenset({"message_models"})


def _clear_chat_metadata(chat: dict) -> None:
    for key in _CHAT_META_KEYS:
        chat.pop(key, None)


def _model_list(value) -> list[str]:
    try:
        models = json.loads(value) if isinstance(value, str) else value
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(models, list):
        return []
    return [model for model in models if isinstance(model, str) and model]


def _models_json(chat: dict) -> str:
    models: list[str] = []
    seen: set[str] = set()

    def add(value) -> None:
        if isinstance(value, str) and value and value not in seen:
            seen.add(value)
            models.append(value)

    add(chat.get("model"))
    messages = chat.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, dict):
                add(message.get("model"))
    return json.dumps(models, ensure_ascii=False, separators=(",", ":"))


def _time(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _preview(messages) -> str:
    for message in reversed(messages) if isinstance(messages, list) else ():
        if not isinstance(message, dict):
            continue
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if not isinstance(content, str) or not content:
            continue
        text = re.sub(r"\s+", " ", content).strip()
        return text[:PREVIEW_CHARS]
    return ""


def _message_rows(chat: dict) -> list[tuple]:
    messages = chat.get("messages")
    if not isinstance(messages, list):
        return []
    rows = []
    for ordinal, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        payload = json.dumps(
            message, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        message_id = (
            message.get("local_message_id")
            or message.get("server_message_id")
            or message.get("id")
            or ""
        )
        rows.append((
            str(chat.get("id")),
            ordinal,
            _text(message_id),
            _text(message.get("role")),
            _time(message.get("created")),
            digest,
            payload,
        ))
    return rows


def _chain_hash(message_hashes) -> str:
    """Return a rolling hash of message content hashes that appends cheaply."""
    chain = hashlib.sha256(b"").hexdigest()
    for message_hash in message_hashes:
        chain = hashlib.sha256(
            chain.encode("ascii") + message_hash.encode("ascii")
        ).hexdigest()
    return chain


def _row(chat: dict, payload: str, digest: str,
         search_scope: str = "all", *, message_chain_hash: str = "") -> tuple:
    messages = chat.get("messages")
    message_count = len(messages) if isinstance(messages, list) else 0
    metadata_values = {key: value for key, value in chat.items()
                       if key != "messages" and key not in _CHAT_COLUMN_KEYS}
    metadata_values["usage_messages"] = [
        {key: message[key] for key in ("role", "created", "metrics") if key in message}
        for message in messages if isinstance(message, dict)
    ] if isinstance(messages, list) else []
    if message_chain_hash:
        metadata_values[_MESSAGE_CHAIN_KEY] = message_chain_hash
    metadata = json.dumps(
        metadata_values,
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    content_chars = sum(
        message_character_count(message)
        for message in messages if isinstance(message, dict)
    ) if isinstance(messages, list) else 0
    updated = _time(chat.get("updated"))
    created = _time(chat.get("created")) or updated
    last_submission = _time(chat.get("last_user_submission")) or updated
    session_id = chat.get("opencode_session_id")
    search = chat_search_fields(chat, scope=search_scope)
    return (
        str(chat.get("id")),
        created,
        updated,
        last_submission,
        _text(chat.get("title")),
        1 if chat.get("favorite") else 0,
        1 if chat.get("archived") else 0,
        _text(chat.get("project_root")),
        _text(chat.get("connection_id")),
        _text(chat.get("connection_name")),
        _text(chat.get("model")),
        session_id if isinstance(session_id, str) and session_id else None,
        message_count,
        _preview(messages),
        content_chars,
        metadata,
        2,
        digest,
        payload,
        search["all"],
        search["user"],
        search["assistant"],
        search["thinking"],
        search["tools"],
        search["files"],
        search["meta"],
        _models_json(chat),
    )


def _strip_revision_snapshots(messages):
    if not isinstance(messages, list):
        return
    for message in messages:
        if not isinstance(message, dict):
            continue
        for event in tool_events_for_message(message):
            if isinstance(event, dict):
                event.pop("revision_snapshot", None)


def _prepare_conversation(chat: dict, limits: HistoryLimits):
    """Serialize one conversation and its message rows exactly once."""
    _strip_revision_snapshots(chat.get("messages"))
    compact_chat_for_storage(chat)
    apply_chat_limits(
        chat,
        trace_detail=limits.trace_detail,
        trace_budget_kb=limits.trace_budget_kb,
        tool_output_max_kb=limits.tool_output_max_kb,
        keep_reasoning=limits.keep_reasoning,
        keep_attachment_text=limits.keep_attachment_text,
    )
    metadata = {
        key: value for key, value in chat.items()
        if key != "messages" and key not in _CHAT_COLUMN_KEYS
    }
    payload = json.dumps(
        metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    message_rows = _message_rows(chat)
    chain = _chain_hash(row[5] for row in message_rows)
    hasher = hashlib.sha256(payload.encode("utf-8"))
    hasher.update(b"\0")
    hasher.update(chain.encode("ascii"))
    digest = hasher.hexdigest()
    return _row(
        chat, payload, digest, search_scope=limits.search_scope,
        message_chain_hash=chain,
    ), message_rows, digest
