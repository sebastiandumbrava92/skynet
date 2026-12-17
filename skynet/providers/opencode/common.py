"""Shared OpenCode event constants and subagent helpers."""

from __future__ import annotations

import re

OPENCODE_TOOL_KINDS = {
    'read': 'read',
    'glob': 'list',
    'grep': 'search',
    'write': 'file_edit',
    'edit': 'file_edit',
    'patch': 'file_edit',
    'shell': 'shell',
    'bash': 'shell',
    'subagent': 'subagent',
    'question': 'question',
}

TERMINAL_TOOL_STATES = ('completed', 'failed', 'denied', 'cancelled')
SUBAGENT_EVENT_TYPES = frozenset({
    'session.text.delta', 'session.text.ended',
    'session.reasoning.delta', 'session.reasoning.ended',
    'session.tool.input.started', 'session.tool.input.ended',
    'session.tool.called', 'session.tool.progress',
    'session.tool.success', 'session.tool.failed',
    'session.shell.started', 'session.shell.ended',
    'session.execution.started', 'session.execution.succeeded',
    'session.execution.failed', 'session.execution.interrupted',
    'session.idle', 'session.error',
    'session.synthetic', 'session.inbox.enqueued',
    'session.step.started', 'session.step.ended',
    'session.usage.updated', 'session.usage.recorded',
    'permission.asked', 'permission.replied',
})
SUBAGENT_ACTIVE_STATUSES = frozenset({'starting', 'running',
                                      'waiting_for_approval'})
SUBAGENT_TERMINAL_STATUSES = frozenset({'completed', 'failed', 'cancelled',
                                        'interrupted', 'unavailable'})
SUBAGENT_FOLLOW_TIMEOUT = 30 * 60
SUBAGENT_FOLLOW_REFRESH = 8.0

_SUBAGENT_STATE_STATUSES = {
    'completed': 'completed',
    'complete': 'completed',
    'succeeded': 'completed',
    'error': 'failed',
    'failed': 'failed',
    'cancelled': 'cancelled',
    'canceled': 'cancelled',
    'interrupted': 'interrupted',
}


def subagent_status(state):
    """Map one OpenCode subagent job state to a Skynet child status."""
    return _SUBAGENT_STATE_STATUSES.get(str(state or '').strip().lower(), '')


def subagent_child_id(metadata, parent_session_id=""):
    """Return the child session ID reported in subagent tool metadata.

    ``childID`` is the most explicit field for background completions, but
    progress and foreground terminal events use ``sessionID``. Never treat the
    parent session as a child.
    """
    if not isinstance(metadata, dict):
        return ""
    for key in ('childID', 'child_session_id', 'sessionID'):
        value = metadata.get(key)
        if (isinstance(value, str) and value
                and value != parent_session_id):
            return value
    return ""


def shell_id_from(metadata):
    """Return OpenCode's shell/job identifier from tool or notification metadata.

    OpenCode's shell tool result uses the camel-case ``shellID`` key while its
    shell events use ``shell_id``. Skynet stores the canonical snake-case key so
    background detection and server-task correlation work for both paths.
    """
    if not isinstance(metadata, dict):
        return ""
    for key in ('shell_id', 'shellID'):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def normalize_shell_metadata(metadata):
    """Copy shell metadata and expose ``shellID`` as canonical ``shell_id``."""
    if not isinstance(metadata, dict):
        return {}
    normalized = dict(metadata)
    shell_id = shell_id_from(normalized)
    if shell_id:
        normalized['shell_id'] = shell_id
    return normalized


def shell_terminal_state(status, exit_code=None):
    """Map one OpenCode shell status/exit pair to a Skynet tool state."""
    status = str(status or '').strip().lower()
    exit_ok = (isinstance(exit_code, int) and not isinstance(exit_code, bool)
               and exit_code == 0)
    if status in ('cancelled', 'canceled', 'aborted', 'interrupted'):
        return 'cancelled'
    if status in ('timeout', 'timed_out', 'killed', 'error', 'failed'):
        return 'failed'
    if exit_ok or (exit_code is None and status in (
            'completed', 'done', 'success', 'exited')):
        return 'completed'
    return 'failed'


def shell_notification_output(text, command=""):
    """Return the command output wrapped in OpenCode's synthetic shell notice.

    The notice is deliberately not valid XML because the command attribute is
    interpolated verbatim. The body follows the header line and precedes the
    final ``</shell>`` tag.
    """
    if not isinstance(text, str):
        return ''
    stripped = text.strip()
    user_prefix = 'The following shell command was executed by the user:\n'
    stripped = stripped.removeprefix(user_prefix)
    if not stripped.startswith('<shell'):
        return text
    end = stripped.rfind('</shell>')
    if end < 0:
        return stripped
    marker = f'command="{command}">\n' if command else ''
    start = stripped.find(marker) if marker else -1
    if start >= 0:
        start += len(marker)
    else:
        header = stripped.find('">\n')
        start = header + 3 if header >= 0 else stripped.find('>') + 1
    return stripped[start:end].strip('\n')


def _notice_time(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return value / 1000 if value > 1e11 else float(value)


def inbox_synthetic_payload(event_type, data):
    """Return the payload of a synthetic inbox item, if this event carries one.

    OpenCode finishes background shell-tool jobs by admitting a synthetic inbox
    item. The completion notice is available on ``session.inbox.enqueued`` as
    ``item.type == "synthetic"`` / ``item.payload``. ``session.synthetic`` is
    only emitted for synthetic messages created directly by the API or plugins.
    """
    if event_type != 'session.inbox.enqueued' or not isinstance(data, dict):
        return None
    item = data.get('item') or data.get('inbox')
    if not isinstance(item, dict) or item.get('type') != 'synthetic':
        return None
    payload = item.get('payload')
    return payload if isinstance(payload, dict) else None


def synthetic_shell_notification(data):
    """Describe one background-shell completion notice.

    OpenCode finishes background shell-tool jobs by admitting a synthetic inbox
    item whose metadata has ``source: "shell"``. That notice is the only place
    the final command output is delivered; no ``session.shell.ended`` event is
    emitted for the shell tool. Direct ``session.synthetic`` events carry the
    same text/metadata shape and are accepted as well.
    """
    if not isinstance(data, dict):
        return None
    metadata = normalize_shell_metadata(data.get('metadata'))
    text = data.get('text')
    text = text if isinstance(text, str) else ''
    if metadata.get('source') != 'shell' and not text.lstrip().startswith('<shell'):
        return None
    shell_id = shell_id_from(metadata)
    command = metadata.get('command') or data.get('description') or ''
    if not shell_id:
        # Fall back to the header attributes for old synthetic notices that
        # omitted metadata.
        head = text[:512]
        for key in ('id', 'shellID'):
            marker = f'{key}="'
            index = head.find(marker)
            if index >= 0:
                close = head.find('"', index + len(marker))
                if close > index:
                    shell_id = head[index + len(marker):close]
                    break
        if shell_id:
            metadata['shell_id'] = shell_id
    if not shell_id:
        return None
    if not metadata.get('state'):
        head = text[:512]
        marker = 'state="'
        index = head.find(marker)
        if index >= 0:
            close = head.find('"', index + len(marker))
            if close > index:
                metadata['state'] = head[index + len(marker):close]
    state = shell_terminal_state(metadata.get('state'), metadata.get('exit'))
    timing = data.get('time') if isinstance(data.get('time'), dict) else {}
    finished = _notice_time(timing.get('created') or data.get('created'))
    return {
        'shell_id': shell_id,
        'state': state,
        'command': str(command or ''),
        'output': shell_notification_output(text, str(command or '')),
        'metadata': metadata,
        'finished': finished,
    }


def apply_shell_notification(event, notification):
    """Merge one completion notice into a shell tool event in place."""
    if not isinstance(event, dict) or not isinstance(notification, dict):
        return event
    metadata = dict(event.get('metadata') or {})
    reported = notification.get('metadata')
    if isinstance(reported, dict):
        metadata.update(reported)
    metadata['shell_id'] = notification.get('shell_id') or shell_id_from(metadata)
    metadata['status'] = notification.get('state') or metadata.get('status')
    if notification.get('command'):
        metadata.setdefault('command', notification['command'])
    if 'output' in notification:
        metadata['output'] = notification.get('output', '')
    event['metadata'] = metadata
    event['output'] = notification.get('output', '')
    event['state'] = notification.get('state') or event.get('state')
    if notification.get('finished') is not None:
        event['finished'] = notification['finished']
    return event


def _subagent_wrapper_value(text, key):
    match = re.search(rf'{key}="([^"]*)"', text[:1024])
    return match.group(1) if match else ''


def synthetic_subagent_notification(data):
    """Describe one background-subagent completion notice.

    OpenCode's ``SubagentJob`` admits a synthetic inbox item when a background
    subagent ends, then wakes the parent session so it can consume the result.
    The item carries ``metadata.source == "subagent"`` with ``childID`` and
    ``state``, and its text is a ``<subagent ...>`` wrapper. Direct API and
    plugin messages use ``session.synthetic`` with the same shape.
    """
    if not isinstance(data, dict):
        return None
    metadata = data.get('metadata') if isinstance(data.get('metadata'), dict) else {}
    text = data.get('text') if isinstance(data.get('text'), str) else ''
    if metadata.get('source') != 'subagent' and not text.lstrip().startswith('<subagent'):
        return None
    child_id = ''
    for key in ('childID', 'childSessionID', 'child_session_id'):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            child_id = value
            break
    if not child_id:
        child_id = _subagent_wrapper_value(text, 'sessionID')
    state = metadata.get('state')
    if not isinstance(state, str) or not state:
        state = _subagent_wrapper_value(text, 'state')
    status = subagent_status(state)
    if not child_id or not status:
        return None
    description = data.get('description')
    if not isinstance(description, str):
        description = ''
    if not description:
        description = _subagent_wrapper_value(text, 'description')
    agent = metadata.get('agent') if isinstance(metadata.get('agent'), str) else ''
    timing = data.get('time') if isinstance(data.get('time'), dict) else {}
    finished = _notice_time(timing.get('created') or data.get('created'))
    return {
        'child_id': child_id,
        'state': str(state or '').strip().lower(),
        'status': status,
        'description': description,
        'agent': agent,
        'metadata': metadata,
        'finished': finished,
    }


def apply_subagent_notification(event, notification):
    """Merge one background-subagent completion into its parent tool event."""
    if not isinstance(event, dict) or not isinstance(notification, dict):
        return event
    metadata = dict(event.get('metadata') or {})
    child_id = notification.get('child_id')
    if isinstance(child_id, str) and child_id:
        metadata['child_session_id'] = child_id
    status = notification.get('status')
    if isinstance(status, str) and status:
        metadata['child_status'] = status
    agent = notification.get('agent')
    if isinstance(agent, str) and agent:
        metadata.setdefault('agent', agent)
    event['metadata'] = metadata
    if status in ('failed', 'cancelled', 'interrupted'):
        event['state'] = status
    elif status == 'completed' and event.get('state') in (
            'background', 'running', 'streaming', 'starting'):
        event['state'] = 'completed'
    if notification.get('finished') is not None and event.get('finished') is None:
        event['finished'] = notification['finished']
    return event
