"""OpenCode event-to-tool mapping.

The worker owns transport and session lifecycle; this module owns the mapping
from server event types to worker signals and tool/subagent state.
"""

import time

from skynet.providers.opencode.common import shell_terminal_state

_INBOX_EVENTS = frozenset({
    'session.inbox.enqueued', 'session.inbox.delivered',
    'session.inbox.cancelled', 'session.inbox.delivery.changed',
})

_PHASE_EVENTS = {
    'session.execution.started': 'Working',
    'session.retry.scheduled': 'Server retry scheduled',
}

_TOOL_EVENTS = {
    'session.tool.input.started': lambda worker, data: worker._tool_start(data),
    'session.tool.input.ended': lambda worker, data: worker._tool_input_ended(data),
    'session.tool.called': lambda worker, data: worker._tool_called(data),
    'session.tool.progress': lambda worker, data: worker._tool_progress(data),
    'session.tool.success': lambda worker, data: worker._tool_finished(data, completed=True),
    'session.tool.failed': lambda worker, data: worker._tool_finished(data, completed=False),
}

_STREAM_PREFIXES = {
    'session.text': 'text',
    'session.reasoning': 'reasoning',
}

_TERMINAL_EVENTS = {
    'session.idle': 'finished',
    'session.execution.succeeded': 'finished',
    'session.execution.interrupted': 'stopped',
}


def _handle_shell_started(worker, data):
    info = data.get('shell') if isinstance(data.get('shell'), dict) else data
    shell = dict(data, id=info.get('id') or data.get('shellID'), name='shell')
    worker._tool_start(shell)
    metadata = dict(info.get('metadata') or {}) if isinstance(info.get('metadata'), dict) else {}
    metadata.update({'shell_id': shell.get('id'), 'status': info.get('status')})
    worker._tool_progress(dict(shell, metadata=metadata))
    worker._tool_called(dict(shell, input={
        'command': info.get('command', ''),
        'workdir': info.get('cwd', worker.project_root)}))


def _handle_shell_ended(worker, data):
    info = data.get('shell') if isinstance(data.get('shell'), dict) else data
    call_id = info.get('id') or data.get('shellID')
    output = data.get('output', '')
    text = output.get('output', '') if isinstance(output, dict) else str(output)
    if call_id not in worker._tool_events:
        worker._tool_start(dict(data, id=call_id, name='shell'))
        worker._tool_called(dict(data, id=call_id, input={
            'command': info.get('command', ''),
            'workdir': info.get('cwd', worker.project_root)}))
    status = str(info.get('status') or 'completed').strip().lower()
    exit_code = info.get('exit')
    terminal_state = shell_terminal_state(status, exit_code)
    worker._tool_finished(
        dict(data, id=call_id, content=text,
             metadata={'exit_code': exit_code,
                       'status': status,
                       'truncated': bool(output.get('truncated')) if isinstance(output, dict) else False}),
        completed=terminal_state == 'completed', state=terminal_state)


def _handle_synthetic(worker, data):
    handler = getattr(worker, '_handle_synthetic_payload', None)
    if callable(handler):
        handler(data)
        return
    shell = getattr(worker, '_synthetic_shell', None)
    if callable(shell):
        shell(data)


_SESSION_EVENT_HANDLERS = {
    'session.shell.started': _handle_shell_started,
    'session.shell.ended': _handle_shell_ended,
    'session.synthetic': _handle_synthetic,
}


def _stream_kind(event_type):
    prefix = event_type.rsplit('.', 1)[0]
    return _STREAM_PREFIXES.get(prefix)


def _handle_stream_started(worker, data, kind):
    started = getattr(worker, '_stream_started', None)
    if callable(started):
        started(kind, data)


def _handle_stream_delta(worker, data, kind):
    delta = data.get('delta')
    if not isinstance(delta, str) or not delta:
        return
    streamed = getattr(worker, '_stream_delta', None)
    if callable(streamed):
        streamed(kind, data)
    elif kind == 'text':
        worker._emit_content(delta)
    else:
        worker._emit_thinking(delta)


def _handle_stream_ended(worker, data, kind):
    ended = getattr(worker, '_stream_ended', None)
    if callable(ended):
        ended(kind, data)


def _handle_permission_replied(worker, data):
    decision = data.get('decision') or data.get('reply')
    worker._update_permission(
        data.get('requestID') or data.get('id', ''),
        'completed' if decision != 'reject' else 'denied',
        'Permission allowed.' if decision != 'reject' else 'Permission rejected.',
        str(decision or ''))


def _handle_step_event(worker, event_type, data):
    step_started = getattr(worker, '_step_started', None)
    step_finished = getattr(worker, '_step_finished', None)
    if event_type == 'session.step.started':
        # A retry has succeeded and the model call is producing a new step.
        # Clear the retry banner; otherwise it lingers between tool events
        # until the next execution/compaction phase update.
        if getattr(worker, '_retry_scheduled', False):
            worker._retry_scheduled = False
            worker.signals.phase.emit(worker.request_id, 'Working')
        if callable(step_started):
            step_started(data)
        worker.signals.step.emit(worker.request_id, {
            'phase': 'started', 'started': time.time(),
            'step_id': str(data.get('id') or data.get('stepID') or ''),
        })
        return
    if callable(step_finished):
        step_finished(data)
    if event_type == 'session.step.ended':
        worker._record_usage(data, context_usage=True)
    worker.signals.step.emit(worker.request_id, {
        'phase': 'ended', 'finished': time.time(),
        'step_id': str(data.get('id') or data.get('stepID') or ''),
    })


def _compaction_error(data):
    error = data.get('error')
    if isinstance(error, dict):
        kind = str(error.get('type') or error.get('name') or '').strip()
        detail = str(error.get('message') or kind or '').strip()
        return detail, kind
    if error:
        return str(error).strip(), ''
    return '', ''


def _compaction_id(event, data):
    """Return the durable compaction message ID carried by an event."""
    for key in ('inputID', 'compactionID', 'messageID'):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    event_id = event.get('id') if isinstance(event, dict) else ''
    if isinstance(event_id, str) and event_id:
        return ('msg_' + event_id[4:]
                if event_id.startswith('evt_') else event_id)
    return ''


def _compaction_model(data):
    value = data.get('model')
    if isinstance(value, dict):
        model_id = value.get('id') or value.get('modelID')
        provider_id = value.get('providerID')
        if provider_id and model_id:
            return f"{provider_id}/{model_id}"
        return str(model_id or '')
    return value if isinstance(value, str) else ''


def _compaction_payload(state, event_state, *, finished=None, error='',
                        aborted=False):
    payload = {
        'id': str(state.get('id') or ''),
        'state': event_state,
        'summary': str(state.get('summary') or ''),
        'started': state.get('started'),
        'reason': str(state.get('reason') or ''),
    }
    if state.get('model'):
        payload['model'] = state['model']
    if finished is not None:
        payload['finished'] = finished
    if error:
        payload['error'] = error
    if aborted:
        payload['aborted'] = True
    return payload


def _handle_compaction_event(worker, event, event_type, data):
    state = getattr(worker, '_compaction_state', None)
    state = state if isinstance(state, dict) else None
    if event_type == 'session.compaction.started':
        compaction_id = _compaction_id(event, data)
        if state is None or state.get('id') != compaction_id:
            state = {
                'id': compaction_id,
                'started': time.time(),
                'summary': '',
                'reason': data.get('reason') or '',
                'model': _compaction_model(data),
            }
            worker._compaction_state = state
        else:
            state['summary'] = ''
        worker._retry_scheduled = False
        worker.signals.phase.emit(worker.request_id, 'Compacting context')
        worker.signals.compaction_event.emit(
            worker.request_id,
            _compaction_payload(state, 'running'))
        return
    if state is None:
        state = {
            'id': _compaction_id(event, data),
            'started': time.time(),
            'summary': '',
            'reason': data.get('reason') or '',
            'model': _compaction_model(data),
        }
        worker._compaction_state = state
    if event_type == 'session.compaction.delta':
        delta = data.get('text')
        if isinstance(delta, str) and delta:
            state['summary'] = str(state.get('summary') or '') + delta
        worker.signals.compaction_event.emit(
            worker.request_id,
            _compaction_payload(state, 'running'))
        return
    if event_type == 'session.compaction.ended':
        text = data.get('text')
        if isinstance(text, str):
            state['summary'] = text
        worker._compaction_state = None
        worker._retry_scheduled = False
        worker.signals.phase.emit(worker.request_id, 'Working')
        worker.signals.compaction_event.emit(
            worker.request_id,
            _compaction_payload(state, 'completed', finished=time.time()))
        return
    error, error_type = _compaction_error(data)
    worker._compaction_state = None
    worker.signals.phase.emit(
        worker.request_id,
        f"Compaction failed: {error}" if error else "Compaction failed",
    )
    worker.signals.compaction_event.emit(
        worker.request_id,
        _compaction_payload(
            state, 'failed', finished=time.time(), error=error,
            aborted=error_type == 'aborted'))


_COMPACTION_EVENTS = frozenset({
    'session.compaction.started',
    'session.compaction.delta',
    'session.compaction.ended',
    'session.compaction.failed',
})


def _handle_phase(worker, event_type):
    if event_type == 'session.execution.started':
        resume = getattr(worker, '_resume_execution', None)
        if callable(resume):
            resume()
    # Only ``session.retry.scheduled`` leaves a retry pending. Every other
    # phase event supersedes it, so the next step can clear the banner safely.
    worker._retry_scheduled = event_type == 'session.retry.scheduled'
    worker.signals.phase.emit(worker.request_id, _PHASE_EVENTS[event_type])


def _handle_inbox_event(worker, event, event_type, data):
    track = getattr(worker, '_track_inbox_event', None)
    if callable(track):
        track(event_type, data)
    worker.signals.inbox_event.emit(worker.request_id, event)
    if event_type == 'session.inbox.enqueued':
        worker.signals.phase.emit(worker.request_id, 'Queued')
    elif event_type == 'session.inbox.delivered':
        worker.signals.phase.emit(worker.request_id, 'Working')
    elif event_type == 'session.inbox.cancelled':
        # A cancelled prompt never starts its own turn, so return the footer to
        # normal activity once no inbox item is left waiting. Previously the
        # last "Queued" phase lingered until an unrelated event replaced it.
        pending = getattr(worker, '_pending_inbox_ids', None)
        if not pending:
            worker.signals.phase.emit(worker.request_id, 'Working')


def _handle_session_event(worker, event, event_type, data, form):
    if event_type == 'form.created':
        form_id = worker._track_form(form)
        if worker.cancelled:
            if form_id:
                worker.discard_form(form_id)
            return ""
        worker.signals.form_requested.emit(worker.request_id, form)
        return ""
    if event_type in _INBOX_EVENTS:
        _handle_inbox_event(worker, event, event_type, data)
        return ""
    if event_type in ('form.replied', 'form.cancelled'):
        form_id = data.get('id')
        worker._forget_form(form_id)
        worker.signals.form_updated.emit(worker.request_id, {
            'id': form_id,
            'state': 'cancelled' if event_type == 'form.cancelled' else 'answered',
            'action': 'dismiss' if event_type == 'form.cancelled' else 'reply'})
        return ""
    if event_type in _COMPACTION_EVENTS:
        _handle_compaction_event(worker, event, event_type, data)
        return ""
    if event_type in _PHASE_EVENTS:
        _handle_phase(worker, event_type)
        return ""
    session_handler = _SESSION_EVENT_HANDLERS.get(event_type)
    if session_handler is not None:
        session_handler(worker, data)
        return ""
    kind = _stream_kind(event_type)
    if kind is not None:
        suffix = event_type.rsplit('.', 1)[-1]
        if suffix == 'started':
            _handle_stream_started(worker, data, kind)
        elif suffix == 'delta':
            _handle_stream_delta(worker, data, kind)
        elif suffix == 'ended':
            _handle_stream_ended(worker, data, kind)
        return ""
    tool_handler = _TOOL_EVENTS.get(event_type)
    if tool_handler is not None:
        tool_handler(worker, data)
        return ""
    if event_type == 'permission.asked':
        worker._permission_asked(data)
        return ""
    if event_type == 'permission.replied':
        _handle_permission_replied(worker, data)
        return ""
    if event_type in ('session.step.started', 'session.step.ended', 'session.step.failed'):
        _handle_step_event(worker, event_type, data)
        return ""
    if event_type in ('session.usage.updated', 'session.usage.recorded'):
        # Session-level usage reports are not part of the assistant turn:
        # ``updated`` carries lifetime session totals (adding it would count
        # every earlier step again), and ``recorded`` covers title/compaction
        # work. Turn counters come from ``session.step.ended`` below.
        return ""
    if event_type in _TERMINAL_EVENTS:
        return _TERMINAL_EVENTS[event_type]
    if event_type == 'session.error':
        error = data.get('error')
        worker._error = str(error.get('message') or error) if isinstance(error, dict) else str(error or 'OpenCode request failed.')
        return 'failed'
    if event_type == 'session.execution.failed':
        error = data.get('error')
        if isinstance(error, dict):
            worker._error = str(error.get('message') or error)
        else:
            worker._error = str(error or 'OpenCode execution failed.')
        return 'failed'
    return ""


def dispatch_event(worker, event):
    """Dispatch one OpenCode event and return a terminal marker if any."""
    if not isinstance(event, dict):
        return ""
    event_type = event.get('type')
    data = event.get('data', event.get('properties'))
    data = data if isinstance(data, dict) else {}
    if event_type not in ('session.text.delta', 'session.reasoning.delta'):
        flush = getattr(worker, '_flush_stream_buffer', None)
        if callable(flush):
            flush()
    form = data.get('form') if isinstance(data.get('form'), dict) else {}
    if event_type == 'session.created':
        worker._handle_session_created(data)
        return ""
    if event_type == 'shell.exited':
        # Location-level event without a session ID; the worker correlates it
        # by shell ID against the tools it is already observing.
        handler = getattr(worker, '_shell_exited', None)
        if callable(handler):
            handler(data)
        return ""
    session_id = data.get('sessionID') or form.get('sessionID')
    if not worker.session_id:
        return ""
    if session_id != worker.session_id:
        if session_id:
            worker._route_subagent_event(session_id, event_type, data, form)
        return ""
    return _handle_session_event(worker, event, event_type, data, form)
