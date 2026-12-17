"""Shared message and execution-step mapping helpers."""

from __future__ import annotations

from collections.abc import Mapping

from skynet.domain import Message


def _as_message(message):
    if isinstance(message, Message):
        return message
    if isinstance(message, dict):
        return Message.from_dict(message)
    return None


def _message_mapping(message):
    if isinstance(message, Mapping):
        return message
    if isinstance(message, Message):
        return message.to_dict()
    return {}


def _event_identity(event):
    if not isinstance(event, dict):
        return None
    value = event.get('id') or event.get('call_id')
    return value if isinstance(value, str) and value else None


def _step_tool_events(steps):
    events = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or step.get('kind') != 'tools':
            continue
        for event in step.get('events') or []:
            if isinstance(event, dict):
                events.append(event)
    return events


def _step_thinking(steps):
    parts = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or step.get('kind') != 'thinking':
            continue
        text = step.get('text')
        if isinstance(text, str) and text:
            parts.append(text)
    return ''.join(parts)
