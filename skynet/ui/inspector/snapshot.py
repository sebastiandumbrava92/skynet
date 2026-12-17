"""Reuse one activity projection across Inspector views and reports."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from collections.abc import Mapping

from skynet.chat import build_activity

_CACHE = OrderedDict()
_MAX_ENTRIES = 12


def _digest(value):
    return hashlib.sha256(
        str(value).encode("utf-8", "replace")).hexdigest()


def _step_signature(step):
    if not isinstance(step, dict):
        return None
    events = tuple(
        (str(event.get("id") or ""), str(event.get("state") or ""),
         _digest(event.get("output") or ""),
         _digest(event.get("error") or ""))
        for event in step.get("events") or []
        if isinstance(event, dict))
    return (
        str(step.get("kind") or ""),
        _digest(step.get("text") or ""),
        step.get("started"),
        step.get("finished"),
        events,
    )


def _message_signature(message):
    if not isinstance(message, Mapping):
        return None
    steps = message.get("execution_steps")
    step_signature = tuple(
        _step_signature(step) for step in steps or []
        if isinstance(step, dict)) if isinstance(steps, list) else ()
    tool_signature = tuple(
        (str(event.get("id") or ""), str(event.get("state") or ""),
         _digest(event.get("output") or ""),
         _digest(event.get("error") or ""))
        for event in message.get("tool_events") or []
        if isinstance(event, dict))
    return (
        id(message),
        _digest(message.get("content") or ""),
        _digest(message.get("thinking") or ""),
        str(message.get("status") or ""),
        step_signature,
        tool_signature,
    )


def _server_tasks_signature(server_tasks):
    if not isinstance(server_tasks, list):
        return None
    return tuple(
        (str(task.get("id") or ""), str(task.get("status") or ""),
         _digest(task.get("output") or ""), task.get("cursor"))
        for task in server_tasks if isinstance(task, dict))


def _snapshot_key(chat, request, request_id, server_tasks):
    chat = chat if isinstance(chat, dict) else {}
    messages = chat.get("messages") or []
    chat_signature = (
        str(chat.get("id") or ""),
        id(chat),
        len(messages),
        tuple(_message_signature(message) for message in messages),
    )
    request_signature = None
    if isinstance(request, Mapping):
        request_signature = (
            str(request_id or ""),
            id(request),
            _message_signature(request),
        )
    return chat_signature, request_signature, _server_tasks_signature(server_tasks)


def activity_snapshot(chat, request=None, request_id=None, server_tasks=None):
    """Return a cached ``build_activity`` result for the current revision."""
    key = _snapshot_key(chat, request, request_id, server_tasks)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
        return cached
    turns = build_activity(
        chat, request=request, request_id=request_id,
        server_tasks=server_tasks)
    _CACHE[key] = turns
    _CACHE.move_to_end(key)
    while len(_CACHE) > _MAX_ENTRIES:
        _CACHE.popitem(last=False)
    return turns


