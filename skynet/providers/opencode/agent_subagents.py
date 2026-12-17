"""Subagent child-session event handling for OpenCodeAgentWorker."""

from __future__ import annotations

import time
from collections import deque
from copy import deepcopy

from skynet.providers.opencode.common import (
    SUBAGENT_EVENT_TYPES,
    SUBAGENT_TERMINAL_STATUSES,
    inbox_synthetic_payload,
    shell_terminal_state,
    subagent_child_id,
)
from skynet.settings import (
    MAX_EXECUTION_STEP_EVENTS,
    MAX_EXECUTION_THINKING_CHARS,
)


class OpenCodeSubagentEventsMixin:
    """Track and route OpenCode child subagent sessions and tool activity."""

    def _new_subagent(self, child_id, emit=True):
        child = {
            'id': child_id,
            'parent_call_id': '',
            'title': '',
            'agent': '',
            'model': '',
            'status': 'starting',
            'started': time.time(),
            'finished': None,
            'content': '',
            'thinking': '',
            'tool_events': [],
            'tool_map': {},
            'proven': False,
            'truncated': False,
            'error': '',
        }
        self._subagent_children[child_id] = child
        if emit:
            self._emit_subagent(child, 'started')
        return child

    def _subagent_summary(self, child):
        payload = {
            'session_id': child['id'],
            'parent_call_id': child.get('parent_call_id', ''),
            'title': child.get('title', ''),
            'agent': child.get('agent', ''),
            'model': child.get('model', ''),
            'status': child.get('status', 'starting'),
            'started': child.get('started'),
            'finished': child.get('finished'),
            'truncated': bool(child.get('truncated')),
        }
        if child.get('error'):
            payload['error'] = child['error']
        return payload

    def _emit_subagent(self, child, kind):
        self.signals.subagent_event.emit(
            self.request_id, {'type': kind, **self._subagent_summary(child)})

    def _bind_subagent(self, call_id, event):
        metadata = event.get('metadata')
        metadata = metadata if isinstance(metadata, dict) else {}
        child_id = subagent_child_id(metadata, self.session_id)
        if not child_id:
            # Continuation calls can carry the child session ID in their input.
            child_id = subagent_child_id(event.get('arguments'), self.session_id)
        if not child_id:
            return
        if not metadata.get('child_session_id'):
            event.setdefault('metadata', {})['child_session_id'] = child_id
        child = self._subagent_children.get(child_id)
        created = child is None
        before = None
        if created:
            child = self._new_subagent(child_id, emit=False)
        else:
            before = (child.get('title'), child.get('agent'),
                      child.get('status'), child.get('parent_call_id'))
        child['parent_call_id'] = call_id
        arguments = event.get('arguments')
        arguments = arguments if isinstance(arguments, dict) else {}
        if not child.get('title'):
            child['title'] = self._subagent_text(arguments)
        if not child.get('agent'):
            child['agent'] = self._subagent_agent(arguments)
        status = metadata.get('child_status') or metadata.get('status')
        if isinstance(status, str) and status:
            child['status'] = status
            if status in SUBAGENT_TERMINAL_STATUSES and not child.get('finished'):
                child['finished'] = time.time()
        after = (child.get('title'), child.get('agent'),
                 child.get('status'), child.get('parent_call_id'))
        if created:
            self._emit_subagent(child, 'started')
        elif before != after:
            self._emit_subagent(child, 'updated')

    def _handle_session_created(self, data):
        info = data.get('session') if isinstance(data.get('session'), dict) else data
        child_id = info.get('sessionID') or info.get('id')
        parent_id = info.get('parentID') or data.get('parentID')
        if (not isinstance(child_id, str) or not child_id
                or child_id == self.session_id or parent_id != self.session_id):
            return
        child = self._subagent_children.get(child_id)
        created = child is None
        if created:
            child = self._new_subagent(child_id, emit=False)
        child['proven'] = True
        title = info.get('title')
        if isinstance(title, str) and title.strip():
            child['title'] = title.strip().splitlines()[0][:120]
        agent = info.get('agent') or info.get('agentID')
        if isinstance(agent, str) and agent:
            child['agent'] = agent
        model = info.get('model') or info.get('modelID')
        if isinstance(model, str) and model:
            child['model'] = model
        self._emit_subagent(child, 'updated' if not created else 'started')
        self._flush_subagent_pending(child_id)

    @staticmethod
    def _subagent_text(arguments):
        for key in ('description', 'prompt', 'task', 'title'):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip().splitlines()[0][:120]
        return ''

    @staticmethod
    def _subagent_agent(arguments):
        for key in ('agent', 'subagent_type', 'subagentType', 'type'):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:80]
        return ''

    def _route_subagent_event(self, session_id, event_type, data, form):
        child = self._subagent_children.get(session_id)
        if child is not None and child.get('proven'):
            self._handle_child_event(child, event_type, data, form)
            return
        if event_type not in SUBAGENT_EVENT_TYPES:
            return
        pending = self._subagent_pending.get(session_id)
        if pending is None:
            if len(self._subagent_pending) >= 16:
                self._subagent_pending.pop(next(iter(self._subagent_pending)))
            pending = self._subagent_pending[session_id] = deque(maxlen=64)
        pending.append((event_type, deepcopy(data), deepcopy(form)))

    def _flush_subagent_pending(self, child_id):
        child = self._subagent_children.get(child_id)
        pending = self._subagent_pending.pop(child_id, None)
        if child is None or not pending:
            return
        for event_type, data, form in pending:
            self._handle_child_event(child, event_type, data, form)

    def _set_child_status(self, child, status, error=''):
        if child.get('status') == status and child.get('error') == error:
            return
        child['status'] = status
        if error:
            child['error'] = error
        if status in SUBAGENT_TERMINAL_STATUSES and not child.get('finished'):
            child['finished'] = time.time()
        self._emit_subagent(child, 'status')

    def _append_child_text(self, child, key, delta, kind):
        if not isinstance(delta, str) or not delta:
            return
        if len(child.get(key, '')) >= MAX_EXECUTION_THINKING_CHARS:
            child['truncated'] = True
            return
        child[key] = (child.get(key, '') + delta)[:MAX_EXECUTION_THINKING_CHARS]
        self.signals.subagent_event.emit(
            self.request_id,
            {'type': kind, 'session_id': child['id'], 'delta': delta})

    def _handle_child_event(self, child, event_type, data, form):
        if event_type == 'session.text.delta':
            self._append_child_text(child, 'content', data.get('delta'), 'text')
        elif event_type == 'session.reasoning.delta':
            self._append_child_text(child, 'thinking', data.get('delta'), 'thinking')
        elif event_type == 'session.tool.input.started':
            self._child_tool_start(child, data)
        elif event_type == 'session.tool.input.ended':
            self._child_tool_input_ended(child, data)
        elif event_type == 'session.tool.called':
            self._child_tool_called(child, data)
        elif event_type == 'session.tool.progress':
            self._child_tool_progress(child, data)
        elif event_type == 'session.tool.success':
            self._child_tool_finished(child, data, True)
        elif event_type == 'session.tool.failed':
            self._child_tool_finished(child, data, False)
        elif event_type == 'session.shell.started':
            info = data.get('shell') if isinstance(data.get('shell'), dict) else data
            shell = dict(data, id=info.get('id') or data.get('shellID'), name='shell')
            self._child_tool_start(child, shell)
            metadata = dict(info.get('metadata') or {}) if isinstance(info.get('metadata'), dict) else {}
            metadata.update({'shell_id': shell.get('id'), 'status': info.get('status')})
            self._child_tool_progress(child, dict(shell, metadata=metadata))
            self._child_tool_called(child, dict(
                shell, input={'command': info.get('command', ''),
                              'workdir': info.get('cwd', self.project_root)}))
        elif event_type == 'session.synthetic':
            self._child_synthetic_shell(child, data)
        elif event_type == 'session.inbox.enqueued':
            synthetic = inbox_synthetic_payload(event_type, data)
            if synthetic is not None:
                self._child_synthetic_shell(child, synthetic)
        elif event_type == 'session.shell.ended':
            info = data.get('shell') if isinstance(data.get('shell'), dict) else data
            call_id = info.get('id') or data.get('shellID')
            output = data.get('output', '')
            text = output.get('output', '') if isinstance(output, dict) else str(output)
            status = str(info.get('status') or 'completed').strip().lower()
            exit_code = info.get('exit')
            terminal_state = shell_terminal_state(status, exit_code)
            self._child_tool_finished(child, dict(
                data, id=call_id, name='shell', content=text,
                metadata={'exit_code': exit_code, 'status': status,
                          'truncated': bool(output.get('truncated')) if isinstance(output, dict) else False}),
                completed=terminal_state == 'completed', state=terminal_state)
        elif event_type == 'session.execution.started':
            self._set_child_status(child, 'running')
        elif event_type in ('session.idle', 'session.execution.succeeded'):
            self._set_child_status(child, 'completed')
        elif event_type == 'session.execution.interrupted':
            self._set_child_status(child, 'cancelled')
        elif event_type == 'session.error' or event_type == 'session.execution.failed':
            error = data.get('error')
            message = (str(error.get('message') or error) if isinstance(error, dict)
                       else str(error or 'Subagent failed.'))
            self._set_child_status(child, 'failed', message)
        elif event_type == 'permission.asked':
            self._set_child_status(child, 'waiting_for_approval')
        elif (event_type == 'permission.replied'
              and child.get('status') == 'waiting_for_approval'):
            self._set_child_status(child, 'running')

    def _child_tool_start(self, child, data):
        raw_id = data.get('id')
        if not isinstance(raw_id, str) or not raw_id:
            return
        event = self._new_tool_event(data, id_prefix=f"{child['id']}:")
        if event is None:
            return
        child['tool_map'][raw_id] = event
        self._store_child_tool(child, event)

    def _child_tool_input_ended(self, child, data):
        event = child['tool_map'].get(data.get('id'))
        if event is None:
            return
        self._set_tool_arguments(event, data)
        self._store_child_tool(child, event)

    def _child_tool_called(self, child, data):
        event = child['tool_map'].get(data.get('id'))
        if event is None:
            return
        self._set_tool_arguments(event, data)
        self._store_child_tool(child, event)

    def _child_tool_progress(self, child, data):
        event = child['tool_map'].get(data.get('id'))
        if self._apply_tool_progress(event, data):
            self._store_child_tool(child, event)

    def _child_tool_finished(self, child, data, completed, state=None):
        raw_id = data.get('id')
        event = child['tool_map'].get(raw_id)
        if event is None:
            if not isinstance(raw_id, str) or not raw_id:
                return
            event = self._new_tool_event(data, id_prefix=f"{child['id']}:")
            if event is None:
                return
            child['tool_map'][raw_id] = event
        event = self._finalize_tool_event(event, data, completed, state)
        child['tool_map'][raw_id] = event
        self._store_child_tool(child, event)

    def _store_child_tool(self, child, event):
        event_id = event.get('id')
        tools = child['tool_events']
        index = next((i for i, item in enumerate(tools)
                      if item.get('id') == event_id), None)
        if index is None:
            tools.append(event)
            if len(tools) > MAX_EXECUTION_STEP_EVENTS:
                tools.pop(0)
                child['truncated'] = True
        else:
            tools[index] = event
        self.signals.subagent_event.emit(
            self.request_id,
            {'type': 'tool', 'session_id': child['id'], 'event': deepcopy(event)})

