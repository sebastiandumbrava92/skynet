"""Conversation export projection with known secrets redacted."""

import json
from copy import deepcopy

from skynet.domain import Chat
from skynet.domain.chat_data import (
    _duration_text,
    _execution_label,
    metrics_text,
    tool_events_for_message,
)
from skynet.platform.redaction import redact


def _trace_markdown(steps):
    lines = ['### Execution trace', '']
    for step in steps:
        if not isinstance(step, dict):
            continue
        duration = _duration_text(step)
        if step.get('kind') in ('thinking', 'text'):
            label = ('Thought' if step.get('kind') == 'thinking' else 'Agent')
            if duration:
                label += f' ({duration})'
            lines += [f'**{label}**', '', str(step.get('text', '')), '']
        elif step.get('kind') == 'tools':
            events = [event for event in step.get('events') or []
                      if isinstance(event, dict)]
            label = _execution_label(events) or 'Tool activity'
            if duration:
                label += f' ({duration})'
            lines += [f'**{label}**', '', '```json',
                      json.dumps(events, ensure_ascii=False, indent=2), '```', '']
    return lines



def _safe_chat(chat, secrets):
    chat = chat.to_dict() if isinstance(chat, Chat) else chat
    safe = redact(chat, secrets)
    for message in safe.get('messages', []) if isinstance(safe, dict) else ():
        if not isinstance(message, dict):
            continue
        for event in tool_events_for_message(message):
            if isinstance(event, dict):
                event.pop('revision_snapshot', None)
    return safe


def _conversation_markdown(safe_chat):
    lines = ['# ' + safe_chat.get('title', 'Conversation'), '']
    if safe_chat.get('model'):
        lines += ['Model: ' + safe_chat['model'], '']
    for message in safe_chat.get('messages', []):
        heading = {
            'user': 'You',
            'assistant': 'Agent',
            'system': 'System',
            'compaction': 'Context compaction',
        }.get(message.get('role'), 'Message')
        lines += ['## ' + heading, '']
        steps = message.get('execution_steps')
        has_thinking_step = bool(isinstance(steps, list) and any(
            isinstance(step, dict) and step.get('kind') == 'thinking'
            for step in steps))
        if isinstance(steps, list) and steps:
            lines += _trace_markdown(steps)
        lines += [message.get('content', ''), '']
        if message.get('context_files'):
            lines += ['### Attached files', '', '```json', json.dumps(message['context_files'], ensure_ascii=False, indent=2), '```', '']
        if message.get('thinking') and not has_thinking_step:
            lines += ['### Thinking', '', message['thinking'], '']
        if message.get('tool_events'):
            lines += ['### Tool activity', '', '```json', json.dumps(message['tool_events'], ensure_ascii=False, indent=2), '```', '']
        if message.get('status'):
            lines += ['Status: ' + message['status'], '']
        if message.get('error'):
            lines += ['Error: ' + message['error'], '']
        if message.get('metrics'):
            lines += [metrics_text(message['metrics']), '']
    return '\n'.join(lines)


def export_conversation(chat, format, secrets=()):
    """Serialize a conversation for export with known secrets redacted."""
    safe_chat = _safe_chat(chat, secrets)
    if format == 'json':
        return json.dumps(deepcopy(safe_chat), ensure_ascii=False, indent=2) + '\n'
    return _conversation_markdown(safe_chat)


def export_conversations(chats, format, secrets=()):
    """Serialize several conversations as one Markdown or JSON document."""
    chats = list(chats)
    if format == 'json':
        payload = [_safe_chat(chat, secrets) for chat in chats]
        return json.dumps(payload, ensure_ascii=False, indent=2) + '\n'
    if format == 'markdown':
        return '\n\n---\n\n'.join(
            _conversation_markdown(_safe_chat(chat, secrets))
            for chat in chats)
    raise ValueError(f'unsupported export format: {format!r}')

