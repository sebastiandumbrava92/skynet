"""Storage compaction, output limits, and message counting."""

from __future__ import annotations

from skynet.domain.chat_common import (
    _event_identity,
    _message_mapping,
    _step_thinking,
    _step_tool_events,
)


def tool_events_for_message(message):
    """Return every tool event once, preferring the flat stored list.

    Older transcripts store the same events in ``tool_events`` and again under
    ``execution_steps``. Newer transcripts omit the flat copy when the trace
    already contains it. Either shape resolves to the same ordered list.
    """
    values = _message_mapping(message)
    top = values.get('tool_events')
    events = [event for event in top if isinstance(event, dict)] \
        if isinstance(top, list) else []
    steps = values.get('execution_steps')
    if not isinstance(steps, list):
        return events
    seen = {_event_identity(event) for event in events}
    for event in _step_tool_events(steps):
        identity = _event_identity(event)
        if identity is not None and identity in seen:
            continue
        if identity is None and any(event is existing for existing in events):
            continue
        if identity is not None:
            seen.add(identity)
        events.append(event)
    return events


def thinking_for_message(message):
    """Return full reasoning text, merging truncated trace copies."""
    values = _message_mapping(message)
    thinking = values.get('thinking')
    thinking = thinking if isinstance(thinking, str) else ''
    step_text = _step_thinking(values.get('execution_steps'))
    if not step_text:
        return thinking
    if not thinking:
        return step_text
    if thinking == step_text or thinking.startswith(step_text):
        return thinking
    return thinking if len(thinking) >= len(step_text) else step_text


def compact_message_for_storage(message):
    """Drop tool/thinking copies that the execution trace already carries.

    The transformation is lossless: :func:`tool_events_for_message` and
    :func:`thinking_for_message` reconstruct the original values. Messages
    without an execution trace are left untouched for backward compatibility.
    """
    if not isinstance(message, dict):
        return message
    steps = message.get('execution_steps')
    if not isinstance(steps, list) or not steps:
        return message
    step_events = _step_tool_events(steps)
    step_ids = {_event_identity(event) for event in step_events}
    step_ids.discard(None)
    top = message.get('tool_events')
    if isinstance(top, list):
        extras = []
        for event in top:
            if not isinstance(event, dict):
                continue
            identity = _event_identity(event)
            if identity is not None and identity in step_ids:
                continue
            extras.append(event)
        if extras:
            message['tool_events'] = extras
        else:
            message.pop('tool_events', None)
    thinking = message.get('thinking')
    if (isinstance(thinking, str) and thinking
            and thinking == _step_thinking(steps)):
        message.pop('thinking', None)
    return message


def compact_chat_for_storage(chat):
    """Compact every message in one stored conversation."""
    messages = chat.get('messages') if isinstance(chat, dict) else None
    if isinstance(messages, list):
        for message in messages:
            compact_message_for_storage(message)
    return chat


def _mark_output_truncated(event, original_chars):
    if not isinstance(event, dict):
        return
    metadata = event.get('metadata')
    metadata = dict(metadata) if isinstance(metadata, dict) else {}
    metadata['truncated'] = True
    metadata.setdefault('original_output_chars', original_chars)
    event['metadata'] = metadata


def _apply_output_limit(event, max_chars):
    if not isinstance(event, dict):
        return 0
    output = event.get('output')
    if not isinstance(output, str) or len(output) <= max_chars:
        return 0
    removed = len(output) - max_chars
    event['output'] = output[:max_chars]
    _mark_output_truncated(event, len(output))
    return removed


def apply_message_limits(message, *, trace_detail='compact', trace_budget_kb=0,
                         tool_output_max_kb=0, keep_reasoning=True,
                         keep_attachment_text=True):
    """Apply persisted-history limits to one message after compaction.

    ``trace_detail='budgeted'`` keeps the newest tool output first and blanks
    older output once the per-message budget is exhausted. Tool names,
    arguments, and trace structure remain so the inspector can still explain
    what happened.
    """
    if not isinstance(message, dict):
        return message
    if tool_output_max_kb > 0:
        max_chars = max(0, int(tool_output_max_kb)) * 1024
        for event in tool_events_for_message(message):
            _apply_output_limit(event, max_chars)
    if trace_detail == 'budgeted' and trace_budget_kb > 0:
        budget = max(0, int(trace_budget_kb)) * 1024
        remaining = budget
        for event in reversed(tool_events_for_message(message)):
            output = event.get('output') if isinstance(event, dict) else None
            if not isinstance(output, str) or not output:
                continue
            if remaining <= 0:
                if output:
                    _mark_output_truncated(event, len(output))
                    event['output'] = ''
                continue
            if len(output) > remaining:
                event['output'] = output[:remaining]
                _mark_output_truncated(event, len(output))
            remaining -= min(len(output), remaining)
    if not keep_reasoning:
        message.pop('thinking', None)
        steps = message.get('execution_steps')
        if isinstance(steps, list):
            message['execution_steps'] = [
                step for step in steps
                if not (isinstance(step, dict) and step.get('kind') == 'thinking')
            ]
    if not keep_attachment_text:
        for key in ('context_files', 'attachments'):
            files = message.get(key)
            if not isinstance(files, list):
                continue
            for item in files:
                if not isinstance(item, dict) or 'content' not in item:
                    continue
                item.pop('content', None)
                item['content_omitted'] = True
    return message


def apply_chat_limits(chat, *, trace_detail='compact', trace_budget_kb=0,
                      tool_output_max_kb=0, keep_reasoning=True,
                      keep_attachment_text=True):
    """Apply persisted-history limits to every message in a conversation."""
    messages = chat.get('messages') if isinstance(chat, dict) else None
    if not isinstance(messages, list):
        return chat
    for message in messages:
        compact_message_for_storage(message)
        apply_message_limits(
            message,
            trace_detail=trace_detail,
            trace_budget_kb=trace_budget_kb,
            tool_output_max_kb=tool_output_max_kb,
            keep_reasoning=keep_reasoning,
            keep_attachment_text=keep_attachment_text,
        )
    return chat


def message_character_count(message):
    """Count canonical transcript text once for context estimates."""
    values = _message_mapping(message)
    content = values.get('content')
    total = len(content) if isinstance(content, str) else 0
    total += len(thinking_for_message(values))
    steps = values.get('execution_steps')
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict) and step.get('kind') == 'text':
                text = step.get('text')
                if isinstance(text, str) and text:
                    total += len(text)
    for event in tool_events_for_message(values):
        output = event.get('output')
        if isinstance(output, str) and output:
            total += len(output)
    return total


def chat_message_count(chat):
    """Return a conversation's message count without loading lazy messages."""
    if not isinstance(chat, dict):
        return 0
    count = chat.get('message_count')
    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
        return count
    messages = chat.get('messages')
    return len(messages) if isinstance(messages, list) else 0
