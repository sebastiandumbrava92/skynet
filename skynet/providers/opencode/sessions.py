"""OpenCode session projection, merge, and activation.

The session service writes through the conversation repository and the window
host. It does not own widgets or transport.
"""

import logging
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass

from skynet.domain.chat_data import tool_events_for_message
from skynet.providers.opencode.common import (
    OPENCODE_TOOL_KINDS,
    apply_shell_notification,
    apply_subagent_notification,
    normalize_shell_metadata,
    shell_id_from,
    subagent_child_id,
    synthetic_shell_notification,
    synthetic_subagent_notification,
)
from skynet.providers.opencode.session_merge import reconcile_session_messages
from skynet.settings import normalize_execution_steps

log = logging.getLogger(__name__)


def _session_time(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return value / 1000 if value > 1e11 else value


def _part_times(part):
    time_data = part.get('time') if isinstance(part.get('time'), dict) else {}
    state = part.get('state') if isinstance(part.get('state'), dict) else {}
    state_time = state.get('time') if isinstance(state.get('time'), dict) else {}
    started = None
    finished = None
    for value in (time_data.get('start'), time_data.get('created'),
                  state_time.get('start'), state_time.get('created'),
                  part.get('started'), part.get('created')):
        started = _session_time(value)
        if started is not None:
            break
    for value in (time_data.get('end'), time_data.get('completed'),
                  state_time.get('end'), state_time.get('completed'),
                  part.get('finished'), part.get('completed')):
        finished = _session_time(value)
        if finished is not None:
            break
    return started, finished


def _append_thinking(steps, text, started, finished, step_id):
    text = str(text or '')
    if not text:
        return
    if steps and steps[-1].get('kind') == 'thinking':
        step = steps[-1]
        step['text'] = (step.get('text', '') + '\n' + text).strip()
        if finished is not None:
            step['finished'] = finished
        if step_id:
            step.setdefault('step_id', step_id)
        return
    step = {'kind': 'thinking', 'text': text}
    if started is not None:
        step['started'] = started
    if finished is not None:
        step['finished'] = finished
    if step_id:
        step['step_id'] = step_id
    steps.append(step)


def _append_text(steps, text, started, finished, step_id):
    text = str(text or '')
    if not text.strip():
        return
    step = {'kind': 'text', 'text': text.strip()}
    if started is not None:
        step['started'] = started
    if finished is not None:
        step['finished'] = finished
    if step_id:
        step['step_id'] = step_id
    steps.append(step)


def _append_tool(steps, event, started, finished, step_id):
    if started is not None:
        event.setdefault('started', started)
    if finished is not None:
        event.setdefault('finished', finished)
    if steps and steps[-1].get('kind') == 'tools':
        step = steps[-1]
        step.setdefault('events', []).append(event)
        if finished is not None:
            step['finished'] = finished
        if step_id:
            step.setdefault('step_id', step_id)
        return
    step = {'kind': 'tools', 'events': [event]}
    if started is not None:
        step['started'] = started
    if finished is not None:
        step['finished'] = finished
    if step_id:
        step['step_id'] = step_id
    steps.append(step)


def _session_model(session, profile):
    model = session.get('model') or {}
    if isinstance(model, dict):
        model_id = model.get('id') or model.get('modelID')
        model = f"{model.get('providerID', 'opencode')}/{model_id}" if model_id else ''
    return str(model or profile.get('selected_model') or profile.get('default_model') or '')


def _shell_message(source, profile, model, directory):
    output = source.get('output') or ''
    if isinstance(output, dict):
        output = output.get('output') or (str(output.get('stdout', '')) + str(output.get('stderr', '')))
    shell_id = source.get('shellID') or source.get('shell_id') or source.get('id')
    metadata = {'command': source.get('command', ''), 'output': str(output)}
    if isinstance(shell_id, str) and shell_id:
        metadata['shell_id'] = shell_id
    event = {'id': shell_id or str(uuid.uuid4()),
             'kind': 'shell', 'name': 'shell', 'arguments': {'command': source.get('command', '')},
             'metadata': metadata,
             'output': str(output), 'state': 'failed' if source.get('exit', 0) else 'completed',
             'project_root': directory}
    steps = []
    started, finished = _part_times(source)
    _append_tool(steps, event, started, finished, str(source.get('id') or ''))
    message = {'role': 'assistant', 'content': '', 'model': model,
               'connection_id': profile['id'], 'connection_name': profile['name'],
               'tool_events': [event]}
    message['execution_steps'] = normalize_execution_steps(steps) or []
    return message


def _iter_tool_events(message):
    """Yield every tool event and its optional execution-step owner."""
    for event in message.get('tool_events') or []:
        if isinstance(event, dict):
            yield event, None
    for step in message.get('execution_steps') or []:
        if not isinstance(step, dict) or step.get('kind') != 'tools':
            continue
        for event in step.get('events') or []:
            if isinstance(event, dict):
                yield event, step


def _register_shell_events(index, message):
    for event, step in _iter_tool_events(message):
        if event.get('kind') != 'shell' and event.get('name') not in ('shell', 'bash'):
            continue
        shell_id = shell_id_from(event.get('metadata'))
        if not shell_id and str(event.get('id') or '').startswith('sh_'):
            shell_id = str(event['id'])
        if shell_id:
            metadata = dict(event.get('metadata') or {})
            metadata['shell_id'] = shell_id
            event['metadata'] = metadata
            index.setdefault(shell_id, []).append((event, step))


def _register_subagent_events(index, message):
    for event, step in _iter_tool_events(message):
        if event.get('kind') != 'subagent' and event.get('name') != 'subagent':
            continue
        child_id = subagent_child_id(event.get('metadata'))
        if child_id:
            event.setdefault('metadata', {})['child_session_id'] = child_id
            index.setdefault(child_id, []).append((event, step))


def _synthetic_shell_message(notification, profile, model, directory):
    """Represent an unmatched background-shell completion as a shell card."""
    event = {
        'id': notification['shell_id'],
        'kind': 'shell',
        'name': 'shell',
        'arguments': {'command': notification.get('command', '')},
        'metadata': {},
        'output': '',
        'state': notification.get('state') or 'completed',
        'project_root': directory,
    }
    apply_shell_notification(event, notification)
    event['started'] = notification.get('finished') or time.time()
    event['finished'] = notification.get('finished') or time.time()
    steps = []
    _append_tool(steps, event, event['started'], event['finished'],
                 notification['shell_id'])
    message = {'role': 'assistant', 'content': '', 'model': model,
               'connection_id': profile['id'], 'connection_name': profile['name'],
               'tool_events': [event]}
    message['execution_steps'] = normalize_execution_steps(steps) or []
    return message


def _message_model(source, fallback):
    message_model = source.get('model')
    if isinstance(message_model, dict) and (message_model.get('id') or message_model.get('modelID')):
        message_model = f"{message_model.get('providerID', 'opencode')}/{message_model.get('id') or message_model.get('modelID')}"
    if not isinstance(message_model, str):
        message_model = fallback
    return message_model


def _assistant_metrics(tokens):
    metrics = {dest: tokens[key] for key, dest in (
        ('input', 'input_tokens'), ('output', 'output_tokens'))
        if isinstance(tokens.get(key), (int, float))
        and not isinstance(tokens.get(key), bool)}
    cache = tokens.get('cache')
    if isinstance(cache, dict):
        for key, dest in (('read', 'cache_read_tokens'),
                          ('write', 'cache_write_tokens')):
            value = cache.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                metrics[dest] = value
    context_parts = [tokens.get(key, 0) for key in ('input', 'output', 'reasoning')]
    if isinstance(cache, dict):
        context_parts.extend(cache.get(key, 0) for key in ('read', 'write'))
    if context_parts and all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            for value in context_parts):
        context_tokens = sum(context_parts)
        if context_tokens > 0:
            metrics['context_tokens'] = context_tokens
    return metrics


def projected_tool(part, root):
    """Project one server tool part into Skynet's tool-event shape."""
    part = part if isinstance(part, dict) else {}
    state = part.get('state')
    state = state if isinstance(state, dict) else {}
    name = part.get('name')
    name = name if isinstance(name, str) and name else 'tool'
    kind = OPENCODE_TOOL_KINDS.get(name, 'tool')
    metadata = state.get('metadata')
    metadata = deepcopy(metadata) if isinstance(metadata, dict) else {}
    arguments = state.get('input') if isinstance(state.get('input'), dict) else {}
    output = state.get('content') or []
    if isinstance(output, list):
        output = '\n'.join(
            str(item.get('text', '')) for item in output
            if isinstance(item, dict))
    elif not isinstance(output, str):
        output = str(output)
    if state.get('error'):
        error = state['error']
        output = (str(error.get('message') or error)
                  if isinstance(error, dict) else str(error))
    if kind in ('file_edit', 'read'):
        metadata.setdefault(
            'file',
            arguments.get('filePath') or arguments.get('path')
            or arguments.get('file', ''))
    if kind == 'shell':
        metadata = normalize_shell_metadata(metadata)
        metadata.setdefault('command', arguments.get('command', ''))
        metadata.setdefault('output', output)
        metadata.setdefault('cwd', root)
    if kind == 'subagent':
        child_id = subagent_child_id(metadata)
        if child_id:
            metadata['child_session_id'] = child_id
        status = metadata.get('status')
        if not (isinstance(status, str) and status):
            status = ('failed' if state.get('status') == 'error'
                      else state.get('status') or 'completed')
        metadata['child_status'] = status
    event_state = ('failed' if state.get('status') == 'error'
                   else state.get('status', 'completed'))
    if (kind == 'shell'
            and str(metadata.get('status') or '').strip().lower() == 'running'
            and metadata.get('shell_id')):
        event_state = 'background'
    return {
        'id': str(part.get('id') or uuid.uuid4()),
        'kind': kind,
        'name': name,
        'arguments': arguments,
        'metadata': metadata,
        'output': output,
        'project_root': root,
        'state': event_state,
    }


def _project_message(source, role, profile, model, directory):
    source_id = str(source.get('id') or '')
    source_parts = source.get('content')
    if not isinstance(source_parts, list):
        source_parts = source.get('parts')
    if not isinstance(source_parts, list):
        source_parts = None
    steps = []
    tools = []
    content_parts = []
    thinking_parts = []
    if source_parts is not None:
        last_text_index = max(
            (index for index, part in enumerate(source_parts)
             if isinstance(part, dict) and part.get('type') == 'text'),
            default=-1)
        for index, part in enumerate(source_parts):
            if not isinstance(part, dict):
                continue
            part_type = part.get('type')
            started, finished = _part_times(part)
            if part_type == 'reasoning':
                text = str(part.get('text', ''))
                thinking_parts.append(text)
                _append_thinking(steps, text, started, finished, source_id)
            elif part_type == 'text':
                text = str(part.get('text', ''))
                if index < last_text_index:
                    _append_text(steps, text, started, finished, source_id)
                else:
                    content_parts.append(text)
            elif part_type == 'tool':
                event = projected_tool(part, directory)
                tools.append(event)
                _append_tool(steps, event, started, finished, source_id)
        content = '\n'.join(content_parts)
        thinking = '\n'.join(thinking_parts)
    else:
        content = source.get('content', source.get('parts', source.get('text', '')))
        thinking = ''
        if not isinstance(content, str):
            content = ''
    stamp = source.get('time', {}).get('created', time.time()) if isinstance(source.get('time'), dict) else time.time()
    if isinstance(stamp, (int, float)) and stamp > 1e11:
        stamp /= 1000
    message = {'role': role, 'content': content, 'thinking': thinking, 'created': stamp,
               'server_message_id': source.get('id', ''), 'connection_id': profile['id'],
               'connection_name': profile['name'], 'model': _message_model(source, model)}
    if tools:
        message['tool_events'] = tools
    steps = normalize_execution_steps(steps)
    if steps:
        message['execution_steps'] = steps
    if role == 'assistant':
        tokens = source.get('tokens') or {}
        if isinstance(tokens, dict):
            message['metrics'] = _assistant_metrics(tokens)
        if isinstance(source.get('cost'), (int, float)):
            message.setdefault('metrics', {})['cost_usd'] = source['cost']
        source_time = source.get('time') if isinstance(source.get('time'), dict) else {}
        message['server_complete'] = bool(source_time.get('completed') or source.get('finish'))
    if source.get('error'):
        message.update(status='failed', error=str(source['error']))
    return message


def _project_compaction_message(source, profile, model):
    """Project a server compaction checkpoint into a transcript notice."""
    stamp = (source.get('time', {}).get('created', time.time())
             if isinstance(source.get('time'), dict) else time.time())
    if isinstance(stamp, (int, float)) and stamp > 1e11:
        stamp /= 1000
    status = str(source.get('status') or 'completed').strip().lower()
    if status not in ('running', 'completed', 'failed'):
        status = 'completed'
    summary = source.get('summary')
    summary = summary if isinstance(summary, str) else ''
    message = {
        'role': 'compaction',
        'content': summary,
        'created': stamp,
        'server_message_id': str(source.get('id') or ''),
        'server_complete': status != 'running',
        'connection_id': profile['id'],
        'connection_name': profile['name'],
        'model': _message_model(source, model),
        'status': status,
    }
    reason = source.get('reason')
    if isinstance(reason, str) and reason:
        message['reason'] = reason
    error = source.get('error')
    error_type = ''
    if isinstance(error, dict):
        error_type = str(error.get('type') or '')
        error = error.get('message') or error_type
    if error:
        message['error'] = str(error)
    if error_type == 'aborted':
        message['aborted'] = True
    return message


def _subagent_summary_from_event(event):
    """Project one subagent tool event into the persisted summary shape."""
    metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
    child_id = subagent_child_id(metadata)
    if not child_id:
        return None
    arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
    title = arguments.get('description') or arguments.get('prompt') or arguments.get('task') or 'Subagent'
    title = str(title).strip().splitlines()[0][:120] if str(title).strip() else 'Subagent'
    agent = arguments.get('agent') or arguments.get('subagent_type') or arguments.get('type') or ''
    status = metadata.get('child_status') or metadata.get('status') or event.get('state') or 'completed'
    summary = {
        'id': child_id,
        'parent_call_id': str(event.get('id') or ''),
        'title': title,
        'agent': str(agent or ''),
        'model': str(event.get('model') or ''),
        'status': str(status or 'completed'),
        'started': event.get('started'),
        'finished': event.get('finished'),
        'truncated': bool(metadata.get('truncated')),
    }
    error = metadata.get('error') or event.get('error')
    if isinstance(error, dict):
        error = error.get('message') or error.get('name')
    if error:
        summary['error'] = str(error)[:500]
    return summary


_TERMINAL_SUBAGENT_STATUSES = frozenset({
    'completed', 'failed', 'cancelled', 'interrupted', 'unavailable',
})


def _merge_subagent_summaries(existing, messages):
    """Merge imported subagent tool events into a chat's summary map."""
    merged = {
        session_id: dict(summary)
        for session_id, summary in (existing or {}).items()
        if isinstance(session_id, str) and isinstance(summary, dict)
    }
    changed = False
    for message in messages if isinstance(messages, list) else ():
        for event in tool_events_for_message(message):
            if event.get('kind') != 'subagent' and event.get('name') != 'subagent':
                continue
            summary = _subagent_summary_from_event(event)
            if summary is None:
                continue
            child_id = summary['id']
            previous = merged.get(child_id)
            if previous is None:
                merged[child_id] = summary
                changed = True
                continue
            updated = dict(previous)
            preserve_terminal = (
                previous.get('status') in _TERMINAL_SUBAGENT_STATUSES
                and summary.get('status') not in _TERMINAL_SUBAGENT_STATUSES
            )
            for key, value in summary.items():
                if preserve_terminal and key in ('status', 'finished'):
                    continue
                if value not in (None, '', False) or key not in updated:
                    updated[key] = value
            if updated != previous:
                merged[child_id] = updated
                changed = True
    return merged, changed


@dataclass(frozen=True)
class SessionProjection:
    """Pure projection and reconciliation result ready for GUI application."""

    model: str
    messages: list[dict]
    subagents: dict
    subagents_changed: bool


def project_session(profile, session, projected, *,
                    existing_messages=(), existing_model='',
                    existing_subagents=None):
    """Project and reconcile one server session without touching Qt."""
    cid = session.get('id') if isinstance(session, dict) else None
    if not isinstance(cid, str) or not cid:
        return None
    model = (_session_model(session, {})
             or existing_model
             or _session_model(session, profile))
    messages = []
    shell_events = {}
    subagent_events = {}
    location_data = session.get('location')
    directory = (location_data.get('directory', '')
                 if isinstance(location_data, dict) else '')
    for source in projected:
        if not isinstance(source, dict):
            continue
        role = source.get('role') or source.get('type')
        if role == 'synthetic':
            notification = synthetic_shell_notification(source)
            if notification is not None:
                matches = shell_events.get(notification['shell_id'])
                if matches:
                    finished = notification.get('finished') or time.time()
                    for event, step in matches:
                        apply_shell_notification(event, notification)
                        event['finished'] = finished
                        if isinstance(step, dict):
                            step['finished'] = finished
                    continue
                message = _synthetic_shell_message(
                    notification, profile, model, directory)
                messages.append(message)
                _register_shell_events(shell_events, message)
                continue
            subagent = synthetic_subagent_notification(source)
            if subagent is not None:
                for event, _step in subagent_events.get(
                        subagent['child_id'], []):
                    apply_subagent_notification(event, subagent)
                continue
            continue
        if role == 'shell':
            message = _shell_message(source, profile, model, directory)
            messages.append(message)
            _register_shell_events(shell_events, message)
            continue
        if role == 'compaction':
            messages.append(_project_compaction_message(source, profile, model))
            continue
        if role not in ('user', 'assistant'):
            continue
        message = _project_message(
            source, role, profile, model, directory)
        messages.append(message)
        _register_shell_events(shell_events, message)
        _register_subagent_events(subagent_events, message)
    merged = reconcile_session_messages(
        existing_messages or [], messages)
    messages = merged.messages
    if merged.matched_local or merged.preserved_local or merged.dropped_local:
        log.debug(
            "Reconciled OpenCode transcript: matched=%s preserved=%s dropped=%s",
            len(merged.matched_local),
            len(merged.preserved_local),
            len(merged.dropped_local),
        )
    for diagnostic in merged.diagnostics:
        log.debug("OpenCode transcript merge: %s", diagnostic)
    subagents, subagents_changed = _merge_subagent_summaries(
        existing_subagents, messages)
    return SessionProjection(
        model=model,
        messages=messages,
        subagents=subagents,
        subagents_changed=subagents_changed,
    )


def import_session(conversations, active_chat_id, actions, profile, session,
                   projected, activate=True, follow=True, projection=None):
    """Project server messages into a conversation and optionally activate it."""
    cid = session.get('id') if isinstance(session, dict) else None
    if not isinstance(cid, str) or not cid:
        return
    chat = conversations.find_session(cid, profile['id'])
    if chat and actions.request_for_chat(chat['id'])[0]:
        if activate:
            actions.load_chat(chat['id'])
        return
    if projection is None:
        existing = chat or {}
        projection = project_session(
            profile, session, projected,
            existing_messages=existing.get('messages') or (),
            existing_model=existing.get('model', ''),
            existing_subagents=existing.get('subagents'),
        )
    if projection is None:
        return
    if chat is None:
        chat = conversations.create(
            messages=[], favorite=False, archived=False)
    location = session.get('location') or {}
    conversations.update(
        chat['id'],
        title=session.get('title') or chat.get('title') or 'OpenCode session',
        model=projection.model,
        messages=projection.messages,
        connection_id=profile['id'], connection_name=profile['name'],
        opencode_session_id=cid, source='opencode',
        project_root=(location.get('directory', chat.get('project_root', ''))
                      if isinstance(location, dict)
                      else chat.get('project_root', '')),
        updated=time.time())
    if projection.subagents_changed:
        conversations.set_subagents(chat['id'], projection.subagents)
    actions.record_diagnostic('Session opened', {'connection': profile['name'], 'session': cid})
    actions.save_data()
    actions.render_chat_list()
    if activate:
        actions.load_chat(chat['id'])
        timing = session.get('time') if isinstance(session.get('time'), dict) else {}
        busy, idle = timing.get('busy', 0), timing.get('idle', 0)
        if follow and busy and (not idle or busy > idle):
            actions.attach_current_session()
    elif active_chat_id == chat['id']:
        actions.render_chat()
        actions.sync_written_files_feed()
