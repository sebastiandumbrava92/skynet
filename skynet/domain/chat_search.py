"""Conversation search fields, scopes, and matching rules."""

from __future__ import annotations

import re
from collections.abc import Mapping

from skynet.domain import ToolEvent
from skynet.domain.chat_common import _as_message, _message_mapping

SEARCH_FIELD_KEYS = ("user", "assistant", "thinking", "tools", "files", "meta")
SEARCH_SCOPE_FIELDS = {
    "all": SEARCH_FIELD_KEYS,
    "text": ("user", "assistant", "thinking", "files", "meta"),
    "messages": ("user", "assistant", "meta"),
}
_SEARCH_FILE_KEYS = ("path", "file", "name")
_SEARCH_FILE_COLLECTIONS = ("files", "paths", "targets")


def search_terms(query, mode="phrase"):
    """Split an advanced query into the terms the selected match mode uses."""
    text = query.casefold().strip() if isinstance(query, str) else ""
    if not text:
        return []
    if mode in ("all", "any"):
        terms = [term for term in re.split(r"\s+", text) if term]
        return terms or [text]
    return [text]


def search_scopes(scopes=None):
    """Normalize scope names without widening an invalid explicit selection."""
    if scopes is None:
        return list(SEARCH_FIELD_KEYS)
    requested = (scopes,) if isinstance(scopes, str) else scopes
    if not isinstance(requested, (list, tuple, set, frozenset)):
        return []
    return [key for key in SEARCH_FIELD_KEYS if key in requested]


def search_fields_match(fields, query, scopes=None, mode="phrase"):
    """Match an advanced query against selected, lowercased field projections."""
    fields = fields if isinstance(fields, Mapping) else {}
    selected = [key for key in search_scopes(scopes) if key in fields]
    terms = search_terms(query, mode)
    if not terms or not selected:
        return False

    def term_matches(term):
        return any(term in str(fields.get(key) or "") for key in selected)

    if mode == "all":
        return all(term_matches(term) for term in terms)
    return any(term_matches(term) for term in terms)


def _add_search_text(bucket, value):
    if isinstance(value, str) and value.strip():
        bucket.append(value)


def _collect_file_references(bucket, value, depth=0):
    if depth > 3:
        return
    if isinstance(value, str):
        _add_search_text(bucket, value)
        return
    if isinstance(value, dict):
        for key in _SEARCH_FILE_KEYS:
            _add_search_text(bucket, value.get(key))
        for key in _SEARCH_FILE_COLLECTIONS:
            if key in value:
                _collect_file_references(bucket, value.get(key), depth + 1)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_file_references(bucket, item, depth + 1)


def _search_event_mapping(event):
    if isinstance(event, dict):
        return event
    if isinstance(event, ToolEvent):
        return event.to_dict()
    return {}


def _collect_tool_search_fields(buckets, event):
    values = _search_event_mapping(event)
    if not values:
        return
    tools, files = buckets["tools"], buckets["files"]
    _add_search_text(tools, values.get("output"))
    metadata = values.get("metadata")
    if isinstance(metadata, dict):
        _add_search_text(tools, metadata.get("command"))
        _add_search_text(tools, metadata.get("query"))
    _collect_file_references(files, metadata)
    arguments = values.get("arguments")
    if isinstance(arguments, dict):
        _collect_file_references(files, arguments.get("path"))
        _collect_file_references(files, arguments.get("file"))
        for key in _SEARCH_FILE_COLLECTIONS:
            if key in arguments:
                _collect_file_references(files, arguments.get(key))


def _collect_message_search_fields(buckets, message):
    values = _message_mapping(message)
    if not values:
        return
    role = values.get("role") if isinstance(values.get("role"), str) else ""
    if role == "user":
        _add_search_text(buckets["user"], values.get("content"))
    else:
        _add_search_text(buckets["assistant"], values.get("content"))
    _add_search_text(buckets["thinking"], values.get("thinking"))
    _add_search_text(buckets["meta"], values.get("model"))
    for key in ("context_files", "attachments"):
        if key in values:
            _collect_file_references(buckets["files"], values.get(key))

    steps = values.get("execution_steps")
    for step in steps if isinstance(steps, list) else ():
        if not isinstance(step, dict):
            continue
        kind = step.get("kind")
        if kind == "thinking":
            _add_search_text(buckets["thinking"], step.get("text"))
        elif kind == "text":
            _add_search_text(buckets["assistant"], step.get("text"))
        elif kind == "tools":
            for event in step.get("events") or []:
                _collect_tool_search_fields(buckets, event)
    events = values.get("tool_events")
    for event in events if isinstance(events, list) else ():
        _collect_tool_search_fields(buckets, event)


def chat_search_fields(chat, scope="all"):
    """Return lowercased search projections grouped by conversation content.

    The returned mapping has one entry per scope in :data:`SEARCH_FIELD_KEYS`
    plus an ``all`` projection. Storage persists these groups so advanced
    History searches never have to parse an unopened transcript. ``scope``
    narrows which groups contribute and blanks excluded columns.
    """
    selected = SEARCH_SCOPE_FIELDS.get(
        scope if isinstance(scope, str) else "all", SEARCH_FIELD_KEYS)
    allowed = set(selected)
    if not isinstance(chat, dict):
        return dict.fromkeys((*SEARCH_FIELD_KEYS, "all"), "")
    buckets: dict[str, list[str]] = {key: [] for key in SEARCH_FIELD_KEYS}
    for key in ("title", "project_root", "model", "connection_name"):
        _add_search_text(buckets["meta"], chat.get(key))
    messages = chat.get("messages")
    if isinstance(messages, list):
        for message in messages:
            _collect_message_search_fields(buckets, message)
    fields = {
        key: " ".join(values).casefold() if key in allowed else ""
        for key, values in buckets.items()
    }
    fields["all"] = "\n".join(
        fields[key] for key in SEARCH_FIELD_KEYS if fields[key])
    return fields


def chat_search_text(chat):
    """Return a searchable projection of one conversation without mutating it.

    The history list and its search index both need the same notion of what is
    searchable. Callers that only have conversation metadata must not call this
    for an unloaded transcript; storage computes and persists the projection
    instead.
    """
    return chat_search_fields(chat)["all"]


def message_search_text(message):
    """Return searchable text from visible prose, reasoning, and tool output."""
    if isinstance(message, dict):
        content = message.get('content')
        thinking = message.get('thinking')
        steps = message.get('execution_steps')
        tool_events = message.get('tool_events')
    else:
        record = _as_message(message)
        if record is None:
            return ''
        content = record.content
        thinking = record.thinking
        steps = record.execution_steps
        tool_events = record.tool_events
    parts = []

    def add(value):
        if isinstance(value, str) and value:
            parts.append(value)

    add(content)
    add(thinking)
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            if step.get('kind') in ('thinking', 'text'):
                add(step.get('text'))
            elif step.get('kind') == 'tools':
                for event in step.get('events') or []:
                    if isinstance(event, dict):
                        add(event.get('output'))
                        metadata = event.get('metadata')
                        if isinstance(metadata, dict):
                            add(metadata.get('command'))
                            add(metadata.get('query'))
                            add(metadata.get('file'))
    for event in tool_events or []:
        if isinstance(event, ToolEvent):
            add(event.output)
            metadata = event.metadata
        elif isinstance(event, dict):
            add(event.get('output'))
            metadata = event.get('metadata')
        else:
            continue
        if isinstance(metadata, dict):
            add(metadata.get('command'))
            add(metadata.get('query'))
            add(metadata.get('file'))
    return '\n'.join(parts)
