"""Tool, subagent, diff, and permission event handling for the agent worker."""

from __future__ import annotations

import json
import time
from copy import deepcopy

from skynet.providers.opencode.agent_file_diffs import OpenCodeFileDiffMixin
from skynet.providers.opencode.agent_subagents import OpenCodeSubagentEventsMixin
from skynet.providers.opencode.common import (
    OPENCODE_TOOL_KINDS,
    SUBAGENT_ACTIVE_STATUSES,
    SUBAGENT_TERMINAL_STATUSES,
    TERMINAL_TOOL_STATES,
    apply_shell_notification,
    apply_subagent_notification,
    normalize_shell_metadata,
    shell_id_from,
    subagent_child_id,
    synthetic_shell_notification,
    synthetic_subagent_notification,
)
from skynet.providers.usage import merge_usage
from skynet.settings import cfg_text


class OpenCodeAgentEventsMixin(OpenCodeSubagentEventsMixin, OpenCodeFileDiffMixin):
    """Translate OpenCode tool, subagent, file, and permission events."""

    def _new_tool_event(self, data, id_prefix=""):
        call_id = data.get('id')
        if not isinstance(call_id, str) or not call_id:
            return None
        call_id = f"{id_prefix}{call_id}"
        name = cfg_text(data.get('name'), '')
        if not name:
            # A terminal subagent event may arrive without the original
            # input-start event after a recovery attach. Its metadata carries
            # the child session identity, which is enough to preserve the
            # subagent semantics instead of degrading to a generic tool card.
            metadata = data.get('metadata')
            if subagent_child_id(metadata, self.session_id):
                name = 'subagent'
        name = name or 'tool'
        return {
            'version': 1,
            'kind': OPENCODE_TOOL_KINDS.get(name, 'tool'),
            'id': call_id,
            'name': name,
            'arguments': {},
            'state': 'running',
            'started': time.time(),
            'project_root': self.project_root,
            'metadata': {},
            'output': '',
        }

    def _set_tool_arguments(self, event, data, capture=True):
        text = data.get('text')
        arguments = data.get('input')
        if not isinstance(arguments, dict) and isinstance(text, str):
            try:
                arguments = json.loads(text)
            except (ValueError, TypeError):
                arguments = {'invalid_arguments': text}
        if isinstance(arguments, dict):
            event['arguments'] = arguments
            if capture:
                self._capture_before(event['id'], event['name'], arguments)
        return event

    def _apply_tool_progress(self, event, data):
        if event is None or event.get('state') in TERMINAL_TOOL_STATES:
            # A late progress event must not regress a terminal tool event.
            return False
        metadata = data.get('metadata')
        if not isinstance(metadata, dict):
            return False
        event.setdefault('metadata', {}).update(normalize_shell_metadata(metadata))
        if event.get('name') == 'subagent':
            child_id = subagent_child_id(metadata, self.session_id)
            if child_id:
                event['metadata']['child_session_id'] = child_id
            status = metadata.get('status')
            if isinstance(status, str) and status:
                event['metadata']['child_status'] = status
        return True

    def _finalize_tool_event(self, event, data, completed, state=None):
        name = event.get('name', 'tool')
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        output = self._content_text(data.get('content'))
        reported_metadata = data.get('metadata')
        reported_metadata = (normalize_shell_metadata(reported_metadata)
                             if isinstance(reported_metadata, dict) else {})
        if event.get('name') == 'subagent':
            metadata = {**(event.get('metadata') or {}), **reported_metadata}
            child_id = (subagent_child_id(reported_metadata, self.session_id)
                        or subagent_child_id(metadata, self.session_id))
            if child_id:
                metadata['child_session_id'] = child_id
            # The terminal event's own status wins over the stale progress
            # status. ``running`` is valid here for background subagents.
            status = (reported_metadata.get('child_status')
                      or reported_metadata.get('status'))
            if not (isinstance(status, str) and status):
                status = 'completed' if completed else 'failed'
            metadata['child_status'] = status
            if child_id:
                if (completed and not state
                        and status in SUBAGENT_ACTIVE_STATUSES):
                    # OpenCode returns immediately for a background subagent,
                    # reporting the child as still running. The parent turn may
                    # go idle before the job completes; keep the stream open
                    # for the synthetic completion notice that resumes it.
                    self._background_subagents.add(child_id)
                elif status in SUBAGENT_TERMINAL_STATUSES:
                    self._background_subagents.discard(child_id)
        else:
            metadata = ({**(event.get('metadata') or {}), **reported_metadata}
                        if event.get('kind') in ('file_edit', 'shell')
                        else reported_metadata)
        if not output:
            error = data.get('error')
            if isinstance(error, dict):
                output = str(error.get('message') or error)
            elif error:
                output = str(error)
        kind = event.get('kind')
        shell_id = shell_id_from(metadata) if kind == 'shell' else ''
        background = bool(
            shell_id and completed and not state
            and str(metadata.get('status') or '').strip().lower() == 'running')
        event = deepcopy(event)
        event['metadata'] = metadata
        event['output'] = output
        if shell_id:
            event['metadata']['shell_id'] = shell_id
        event['state'] = state or (
            'background' if background else
            'completed' if completed else 'failed')
        event['finished'] = None if background else time.time()
        if kind == 'file_edit':
            file_metadata, snapshot = self._file_diff_metadata(
                event.get('id'), name, arguments, metadata)
            event['metadata'].update(file_metadata)
            if snapshot is not None:
                event['revision_snapshot'] = snapshot
        elif kind == 'read':
            path = self._tool_path(arguments)
            event['metadata'].update({
                'file': self._relative_path(path),
                'bytes': len(output.encode('utf-8')),
                'lines': len(output.splitlines()),
            })
        elif kind == 'list':
            event['metadata'].update({
                'pattern': arguments.get('pattern') or arguments.get('path') or '',
                'file_count': sum(1 for line in output.splitlines() if line.strip()),
                'truncated': bool(metadata.get('truncated')),
            })
        elif kind == 'search':
            event['metadata'].update({
                'query': arguments.get('pattern') or arguments.get('query') or '',
                'match_count': sum(1 for line in output.splitlines() if line.strip()),
                'truncated': bool(metadata.get('truncated')),
            })
        elif kind == 'shell':
            event['metadata'].update({
                'command': arguments.get('command') or arguments.get('cmd') or '',
                'cwd': arguments.get('workdir') or self.project_root,
                'output': output,
                'truncated': bool(metadata.get('truncated')),
            })
        return event

    def _tool_start(self, data):
        event = self._new_tool_event(data)
        if event is None:
            return
        self._tool_events[event['id']] = event
        self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _tool_input_ended(self, data):
        event = self._tool_events.get(data.get('id'))
        if event is None:
            return
        self._set_tool_arguments(event, data)
        if event.get('name') == 'subagent':
            self._bind_subagent(event['id'], event)
        self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _tool_called(self, data):
        event = self._tool_events.get(data.get('id'))
        if event is None:
            return
        self._set_tool_arguments(event, data)
        if event.get('name') == 'subagent':
            self._bind_subagent(event['id'], event)
        self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _tool_progress(self, data):
        call_id = data.get('id')
        event = self._tool_events.get(call_id)
        if self._apply_tool_progress(event, data):
            if event.get('name') == 'subagent':
                self._bind_subagent(call_id, event)
            self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _tool_finished(self, data, completed, state=None):
        call_id = data.get('id')
        event = self._tool_events.get(call_id)
        if event is None:
            event = self._new_tool_event(data)
            if event is None:
                return
            self._set_tool_arguments(event, data, capture=False)
        event = self._finalize_tool_event(event, data, completed, state)
        self._tool_events[call_id] = event
        if event.get('name') == 'subagent':
            self._bind_subagent(call_id, event)
        self.signals.tool_event.emit(self.request_id, event)

    # -- Background shell completion ---------------------------------------

    def _find_shell_event(self, shell_id, events=None):
        """Find the shell tool event carrying one OpenCode shell ID."""
        if not isinstance(shell_id, str) or not shell_id:
            return None
        source = events if events is not None else self._tool_events.values()
        for event in source:
            if not isinstance(event, dict) or event.get('kind') != 'shell':
                continue
            if event.get('id') == shell_id:
                return event
            if shell_id_from(event.get('metadata')) == shell_id:
                return event
        return None

    def _apply_shell_completion(self, event, notification):
        event = apply_shell_notification(event, notification)
        if isinstance(event, dict):
            event.setdefault('kind', 'shell')
            event.setdefault('name', 'shell')
            if not isinstance(event.get('arguments'), dict):
                event['arguments'] = {}
            command = notification.get('command')
            if command and not event['arguments'].get('command'):
                event['arguments']['command'] = command
        return event

    def _synthetic_shell(self, data):
        """Merge a background command completion into its live tool card.

        Shell-tool background jobs do not emit ``session.shell.ended``. Their
        output arrives as a synthetic message carrying the shell ID and final
        state. Without this merge the card stays frozen at "moved to the
        background" and the real output is lost.
        """
        notification = synthetic_shell_notification(data)
        if notification is None:
            return
        # Admitting this synthetic user message resumes the agent. An idle
        # seen while the shell was running belongs to the previous execution;
        # wait for the resumed answer's own terminal event.
        self._resume_execution()
        event = self._find_shell_event(notification['shell_id'])
        if event is None:
            event = {
                'version': 1,
                'kind': 'shell',
                'id': notification['shell_id'],
                'name': 'shell',
                'arguments': {},
                'state': 'background',
                'started': time.time(),
                'project_root': self.project_root,
                'metadata': {},
                'output': '',
            }
            self._tool_events[notification['shell_id']] = event
        event = self._apply_shell_completion(event, notification)
        event['finished'] = notification.get('finished') or time.time()
        self._tool_events[event['id']] = event
        self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _shell_exited(self, data):
        """Record process exit for a background shell from its location event.

        ``shell.exited`` carries no session ID and no output, so it is
        correlated by shell ID against the events this worker already tracks.
        The synthetic inbox notice remains authoritative: it supplies the final
        output and resumes the agent, and only then may the shell card become
        terminal. Marking it terminal here would let the turn finish before the
        resumed answer arrives.
        """
        if not isinstance(data, dict):
            return
        shell_id = data.get('id') or data.get('shellID')
        event = self._find_shell_event(shell_id)
        if event is None or event.get('state') != 'background':
            return
        status = str(data.get('status') or '').strip().lower()
        exit_code = data.get('exit')
        event = deepcopy(event)
        metadata = dict(event.get('metadata') or {})
        metadata['status'] = status or metadata.get('status')
        if exit_code is not None:
            metadata['exit_code'] = exit_code
        event['metadata'] = metadata
        self._tool_events[event['id']] = event
        self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _child_synthetic_shell(self, child, data):
        notification = synthetic_shell_notification(data)
        if notification is None:
            return
        event = self._find_shell_event(
            notification['shell_id'], child.get('tool_map', {}).values())
        if event is None:
            event = {
                'version': 1,
                'kind': 'shell',
                'id': f"{child['id']}:{notification['shell_id']}",
                'name': 'shell',
                'arguments': {},
                'state': 'background',
                'started': time.time(),
                'project_root': self.project_root,
                'metadata': {},
                'output': '',
            }
        event = self._apply_shell_completion(event, notification)
        event['finished'] = notification.get('finished') or time.time()
        self._store_child_tool(child, event)

    def _find_subagent_event(self, child_id):
        """Find the parent tool event that launched one child session."""
        if not isinstance(child_id, str) or not child_id:
            return None
        for event in self._tool_events.values():
            if not isinstance(event, dict) or event.get('kind') != 'subagent':
                continue
            if subagent_child_id(event.get('metadata'), self.session_id) == child_id:
                return event
            if subagent_child_id(event.get('arguments'), self.session_id) == child_id:
                return event
        return None

    def _synthetic_subagent(self, data):
        """Merge a background-subagent completion and resume the parent turn.

        OpenCode wakes the parent session after the child finishes; the idle
        observed while the child was running belongs to the previous execution.
        Forget it so the resumed answer is observed as part of this turn.
        """
        notification = synthetic_subagent_notification(data)
        if notification is None:
            return
        child_id = notification['child_id']
        status = notification['status']
        self._resume_execution()
        self._background_subagents.discard(child_id)
        child = self._subagent_children.get(child_id)
        created = child is None
        if created:
            child = self._new_subagent(child_id, emit=False)
            child['proven'] = True
        description = notification.get('description')
        if isinstance(description, str) and description and not child.get('title'):
            child['title'] = description[:120]
        if notification.get('agent') and not child.get('agent'):
            child['agent'] = notification['agent']
        if created:
            self._emit_subagent(child, 'started')
        self._set_child_status(child, status)
        event = self._find_subagent_event(child_id)
        if event is not None:
            event = deepcopy(event)
            apply_subagent_notification(event, notification)
            self._tool_events[event['id']] = event
            self.signals.tool_event.emit(self.request_id, deepcopy(event))

    def _handle_synthetic_payload(self, data):
        """Apply any synthetic background-job completion carried by an event."""
        self._synthetic_shell(data)
        self._synthetic_subagent(data)

    # -- Subagent (child session) routing ---------------------------------


    def _permission_asked(self, data):
        permission_id = data.get('id')
        if not isinstance(permission_id, str) or not permission_id:
            return
        action = cfg_text(data.get('action'), 'action')
        resources = data.get('resources')
        resources = [str(item) for item in resources] if isinstance(resources, list) else []
        event = {
            'version': 1,
            'kind': 'tool',
            'id': permission_id,
            'name': f'OpenCode {action} permission',
            'arguments': {'action': action, 'resources': resources},
            'state': 'awaiting_approval',
            'started': time.time(),
            'project_root': self.project_root,
            'metadata': {
                'action': action,
                'resources': resources,
                'source': data.get('source'),
                'save': data.get('save'),
            },
            'output': '',
        }
        lock = getattr(self, '_state_lock', None)
        if lock is not None:
            with lock:
                self._permission_events[permission_id] = event
                emitted = deepcopy(event)
        else:
            self._permission_events[permission_id] = event
            emitted = deepcopy(event)
        self.signals.tool_event.emit(self.request_id, emitted)
        proposal = {
            'id': permission_id,
            'name': f'OpenCode {action} permission',
            'arguments': {'action': action, 'resources': resources},
            'project_root': self.project_root,
            'metadata': event['metadata'],
            'preview': f'{action}: ' + ', '.join(resources),
            'warning': 'OpenCode is requesting permission for this action.',
        }
        self.signals.approval_requested.emit(self.request_id, proposal)

    def _record_usage(self, data, context_usage=False):
        values = self._usage_adapter.parse(data, context_usage=context_usage)
        merge_usage(self.metrics, values)
        if values:
            self.signals.metrics.emit(self.request_id, dict(self.metrics))
