"""Reuse one activity projection across Inspector views and reports."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping

from skynet.chat import build_activity
from skynet.ui.inspector.revision_cache import (
    content_signature,
    conversation_digest,
    message_revision,
    scalar_key,
)

_CACHE: OrderedDict = OrderedDict()
_MAX_ENTRIES = 12
_BASE_CACHE: OrderedDict = OrderedDict()
_MAX_BASE_ENTRIES = 8


def _message_signature(message):
    return message_revision(message)


def _server_tasks_signature(server_tasks):
    if not isinstance(server_tasks, list):
        return None
    return tuple(
        (
            str(task.get("id") or ""),
            str(task.get("status") or ""),
            content_signature(task.get("output") or ""),
            scalar_key(task.get("cursor")),
            scalar_key(task.get("size")),
            content_signature(task.get("command") or ""),
            content_signature(task.get("cwd") or ""),
            scalar_key(task.get("started") or task.get("created")),
            scalar_key(task.get("finished")),
            bool(task.get("truncated")),
        )
        for task in server_tasks if isinstance(task, dict)
    )


def _snapshot_key(chat, request, request_id, server_tasks):
    chat = chat if isinstance(chat, dict) else {}
    messages = chat.get("messages") or []
    chat_signature = (
        str(chat.get("id") or ""),
        id(chat),
        len(messages),
        conversation_digest(messages),
    )
    request_signature = None
    if isinstance(request, Mapping):
        request_signature = (
            str(request_id or ""),
            id(request),
            scalar_key(request.get("started_at")),
            message_revision(request),
        )
    return chat_signature, request_signature, _server_tasks_signature(server_tasks)


def _base_turns(chat, chat_signature):
    cached = _BASE_CACHE.get(chat_signature)
    if cached is not None:
        _BASE_CACHE.move_to_end(chat_signature)
        return cached
    turns = tuple(build_activity(chat))
    _BASE_CACHE[chat_signature] = turns
    _BASE_CACHE.move_to_end(chat_signature)
    while len(_BASE_CACHE) > _MAX_BASE_ENTRIES:
        _BASE_CACHE.popitem(last=False)
    return turns


def activity_snapshot(chat, request=None, request_id=None, server_tasks=None):
    """Return a cached ``build_activity`` result for the current revision."""
    chat_signature, request_signature, task_signature = _snapshot_key(
        chat, request, request_id, server_tasks)
    key = (chat_signature, request_signature, task_signature)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
        return cached
    base = _base_turns(chat, chat_signature)
    has_live = isinstance(request, Mapping) and bool(request.get("tool_events"))
    if has_live or server_tasks:
        turns = build_activity(
            chat, request=request, request_id=request_id,
            server_tasks=server_tasks, completed_turns=base)
    else:
        turns = list(base)
    _CACHE[key] = turns
    _CACHE.move_to_end(key)
    while len(_CACHE) > _MAX_ENTRIES:
        _CACHE.popitem(last=False)
    return turns
