"""Drive one OpenCode V2 agent session and translate its events."""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QCoreApplication, QRunnable, QThread, QTimer

from skynet.platform.redaction import redact
from skynet.platform.tasks import spawn
from skynet.providers.opencode.agent_events import OpenCodeAgentEventsMixin
from skynet.providers.opencode.client import OpenCodeClient, OpenCodeServiceError
from skynet.providers.opencode.common import (
    SUBAGENT_ACTIVE_STATUSES,
    inbox_synthetic_payload,
    subagent_child_id,
)
from skynet.providers.opencode.events import dispatch_event
from skynet.providers.signals import WorkerSignals
from skynet.providers.usage import usage_adapter_for
from skynet.providers.worker import _StreamBuffer


class OpenCodeAgentWorker(OpenCodeAgentEventsMixin, QRunnable):
    """Drive one OpenCode V2 agent session and translate its events for Skynet."""

    always_managed_remotely = True

    def __init__(self, profile, request_id, model, prompt, project_root="", session_id="", observe_only=False, proxy_url=""):
        super().__init__()
        self.profile = dict(profile)
        self.request_id = request_id
        self.model = model
        self.prompt = prompt
        self.project_root = (str(Path(project_root).expanduser().resolve())
                             if project_root else str(Path.cwd()))
        self.session_id = session_id or ""
        self.observe_only = observe_only
        self.proxy_url = str(proxy_url or "")
        self.signals = WorkerSignals()
        self._stop_event = threading.Event()
        self._queue = queue.Queue()
        self._prelude: deque = deque()
        self._client = None
        self._stream_thread = None
        self._terminal = ""
        self._error = ""
        self._retry_scheduled = False
        self._tool_events = {}
        self._compaction_state = None
        self._subagent_children = {}
        self._subagent_pending = {}
        self._background_subagents: set[str] = set()
        self._permission_events = {}
        self._pending_forms = {}
        self._state_lock = threading.Lock()
        self._before_files = {}
        self._connected = threading.Event()
        self.turn_messages = []
        self.metrics = {}
        self._usage_adapter = usage_adapter_for(self.profile)
        self._stream_buffer = _StreamBuffer(self.signals, self.request_id)
        # OpenCode V2 identifies streamed text/reasoning by assistant message and
        # part ordinal. Step events bracket each assistant message. Tracking them
        # lets us ignore late fragments from an already completed message and,
        # critically, drain trailing parts before ``session.idle`` closes the
        # request. ``session.idle`` may overtake the last text/reasoning events
        # (OpenCode resumes a turn after a server restart and emits those parts
        # in several batches), so finishing on the first idle would leave the
        # live card visibly streaming after the completion notification.
        self._assistant_message_id = ""
        self._completed_assistant_ids = set()
        self._open_steps = set()
        self._streamed_parts = {}
        self._ended_parts = set()
        self._pending_terminal = ""
        self._pending_terminal_at = 0.0
        self._pending_terminal_quiet = 0.0
        self._terminal_drain_timeout = 3.0
        self._terminal_quiet_period = 0.15
        self._observer_deadline: float | None = None
        # Inbox items admitted while a turn is winding down (a steer submitted
        # just as the agent answers) start more work once the session is idle.
        # ``session.idle`` arrives before that follow-up turn, so keep the turn
        # open until the inbox reports each item delivered or cancelled.
        self._pending_inbox_ids: set[str] = set()
        self._pending_inbox_timeout = 30.0
        # Background shells and subagents complete through synthetic inbox
        # notices that wake this parent session. Keep a generous safety bound so
        # a missed notification or a long-lived job cannot keep a finished turn
        # open forever.
        self._background_shell_wait_timeout = 30 * 60.0

    def _emit_content(self, text):
        self._stream_buffer.content(text)

    def _emit_thinking(self, text):
        self._stream_buffer.thinking(text)

    def _flush_stream_buffer(self):
        self._stream_buffer.flush(force=True)

    @staticmethod
    def _assistant_id(data):
        if not isinstance(data, dict):
            return ''
        for key in ('assistantMessageID', 'assistantMessageId',
                    'messageID', 'messageId'):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value
        return ''

    @classmethod
    def _stream_key(cls, kind, data):
        ordinal = data.get('ordinal') if isinstance(data, dict) else None
        if not isinstance(ordinal, int) or isinstance(ordinal, bool):
            ordinal = 0
        return (cls._assistant_id(data), kind, ordinal)

    def _stream_started(self, kind, data):
        """Reset one text/reasoning part when OpenCode starts streaming it."""
        message_id = self._assistant_id(data)
        if message_id and message_id in self._completed_assistant_ids:
            return False
        if message_id:
            self._assistant_message_id = message_id
        key = self._stream_key(kind, data)
        self._streamed_parts[key] = []
        self._ended_parts.discard(key)
        return True

    def _stream_delta(self, kind, data):
        """Append one live text/reasoning fragment, ignoring stale messages."""
        message_id = self._assistant_id(data)
        if message_id and message_id in self._completed_assistant_ids:
            return False
        text = data.get('delta') if isinstance(data, dict) else ''
        if not isinstance(text, str) or not text:
            return False
        key = self._stream_key(kind, data)
        if key in self._ended_parts:
            return False
        if message_id:
            self._assistant_message_id = message_id
        parts = self._streamed_parts.get(key)
        if not isinstance(parts, list):
            parts = []
            self._streamed_parts[key] = parts
        parts.append(text)
        if kind == 'text':
            self._emit_content(text)
        else:
            self._emit_thinking(text)
        return True

    def _stream_ended(self, kind, data):
        """Apply the durable full part text without duplicating live deltas.

        Durable events are the authoritative value after a reconnect. Missing
        deltas (the client joined mid-part, or the server restarted) are filled
        in as the suffix that was not streamed yet.
        """
        message_id = self._assistant_id(data)
        if message_id and message_id in self._completed_assistant_ids:
            return False
        if message_id:
            self._assistant_message_id = message_id
        key = self._stream_key(kind, data)
        if key in self._ended_parts:
            return False
        previous_parts = self._streamed_parts.pop(key, None)
        previous = (''.join(previous_parts)
                    if isinstance(previous_parts, list) else '')
        text = data.get('text') if isinstance(data, dict) else ''
        if not isinstance(text, str):
            text = ''
        self._ended_parts.add(key)
        if not text or previous == text:
            return False
        if text.startswith(previous):
            suffix = text[len(previous):]
        elif previous.startswith(text):
            suffix = ''
        else:
            # We cannot retract text that is already on screen. Keep the live
            # value rather than duplicating a conflicting full part.
            suffix = ''
        if not suffix:
            return False
        if kind == 'text':
            self._emit_content(suffix)
        else:
            self._emit_thinking(suffix)
        return True

    def _step_started(self, data):
        message_id = self._assistant_id(data)
        if not message_id:
            return
        if (self._assistant_message_id
                and self._assistant_message_id != message_id):
            # One step is one assistant message; moving to a new message
            # freezes any late fragments from the previous one.
            self._completed_assistant_ids.add(self._assistant_message_id)
        self._assistant_message_id = message_id
        self._open_steps.add(message_id)

    def _step_finished(self, data):
        message_id = self._assistant_id(data)
        if message_id:
            self._open_steps.discard(message_id)
            self._completed_assistant_ids.add(message_id)
            if self._assistant_message_id == message_id:
                self._assistant_message_id = ''
        elif self._open_steps:
            self._open_steps.pop()

    def _defer_terminal(self, terminal):
        """Hold a successful terminal event until trailing parts are drained."""
        return terminal == 'finished'

    def _resume_execution(self):
        """Discard an idle marker belonging to the preceding execution."""
        self._pending_terminal = ''
        self._pending_terminal_at = 0.0
        self._pending_terminal_quiet = 0.0

    def _background_shells_pending(self):
        return any(event.get('kind') == 'shell' and event.get('state') == 'background'
                   for event in self._tool_events.values())

    def _background_subagents_pending(self):
        return bool(self._background_subagents)

    def _background_tasks_pending(self):
        return self._background_shells_pending() or self._background_subagents_pending()

    def _background_tasks_blocking(self, now=None):
        """Return whether a background job should still keep the turn open.

        Both shell tools and subagents can outlive the tool call that started
        them. Their completion notice wakes the parent session, so the idle
        emitted while they are running is not the end of the turn.
        """
        if not self._background_tasks_pending():
            return False
        if not self._pending_terminal:
            return True
        now = time.monotonic() if now is None else now
        return now < self._pending_terminal_at + self._background_shell_wait_timeout

    def _observer_wait_timeout(self):
        """Return the bounded wait for pending work found during attachment."""
        timeout = 0.0
        if self._pending_inbox_ids:
            timeout = self._pending_inbox_timeout
        if self._background_tasks_pending():
            timeout = max(timeout, self._background_shell_wait_timeout)
        return timeout

    def _observer_should_finish(self, session, *,
                                pending_forms=(), pending_permissions=()):
        """Return whether an attached observe-only session is already terminal.

        This mirrors the live worker's guards: pending forms, permissions,
        inbox items, or background jobs keep the stream open even when the
        session timing reports idle.
        """
        if pending_forms or pending_permissions:
            return False
        if self._pending_inbox_ids or self._background_tasks_pending():
            return False
        if not isinstance(session, dict):
            return False
        outcome = session.get('outcome')
        timing = session.get('time')
        timing = timing if isinstance(timing, dict) else {}
        busy = timing.get('busy', 0)
        idle = timing.get('idle', 0)
        return (
            outcome in ('succeeded', 'failed', 'interrupted')
            and (not busy or (idle and idle >= busy))
        )

    @staticmethod
    def _inbox_item_id(item):
        if not isinstance(item, dict):
            return ''
        nested = item.get('item') or item.get('inbox')
        if isinstance(nested, dict):
            item = dict(item, **nested)
        for key in ('inboxID', 'messageID', 'id'):
            value = item.get(key)
            if isinstance(value, str) and value:
                return value
        return ''

    def _seed_pending_inbox_ids(self, items):
        """Track inbox work that was already pending before the event stream."""
        for item in items if isinstance(items, (list, tuple)) else ():
            item_id = self._inbox_item_id(item)
            if item_id:
                self._pending_inbox_ids.add(item_id)

    def _seed_subagent_from_tool_event(self, event):
        if not isinstance(event, dict):
            return
        if event.get('kind') != 'subagent' and event.get('name') != 'subagent':
            return
        metadata = event.get('metadata')
        metadata = metadata if isinstance(metadata, dict) else {}
        child_id = subagent_child_id(metadata, self.session_id)
        if not child_id:
            return
        child = self._subagent_children.get(child_id)
        if child is None:
            child = self._new_subagent(child_id, emit=False)
        child['proven'] = True
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        if not child.get('title'):
            title = (arguments.get('description') or arguments.get('prompt')
                     or arguments.get('task') or '')
            if isinstance(title, str) and title.strip():
                child['title'] = title.strip().splitlines()[0][:120]
        if not child.get('agent'):
            agent = (arguments.get('agent') or arguments.get('subagent_type')
                     or arguments.get('type') or '')
            if isinstance(agent, str) and agent.strip():
                child['agent'] = agent.strip()[:80]
        status = metadata.get('child_status') or metadata.get('status')
        if not isinstance(status, str) or not status:
            status = event.get('state') if isinstance(event.get('state'), str) else ''
        if status:
            child['status'] = status
        started = event.get('started')
        if child.get('started') is None and isinstance(started, (int, float)):
            child['started'] = started
        if status in SUBAGENT_ACTIVE_STATUSES:
            self._background_subagents.add(child_id)

    def seed_observer_state(self, *, tool_events=(), subagents=None):
        """Seed live worker state from an imported recovery transcript.

        This lets progress and terminal events for tools, shells, and subagents
        that started before attach update the existing cards instead of
        creating a second, unrelated event.
        """
        for event in tool_events if isinstance(tool_events, (list, tuple)) else ():
            if not isinstance(event, dict):
                continue
            event_id = event.get('id')
            if not isinstance(event_id, str) or not event_id:
                continue
            self._tool_events[event_id] = deepcopy(event)
            self._seed_subagent_from_tool_event(event)

        source = subagents if isinstance(subagents, dict) else {}
        for session_id, summary in source.items():
            if not isinstance(session_id, str) or not session_id:
                continue
            if not isinstance(summary, dict):
                continue
            child = self._subagent_children.get(session_id)
            if child is None:
                child = self._new_subagent(session_id, emit=False)
            child['proven'] = True
            for key in ('parent_call_id', 'title', 'agent', 'model',
                        'status', 'started', 'finished', 'error'):
                if key in summary and summary[key] is not None:
                    child[key] = summary[key]
            if not isinstance(child.get('status'), str) or not child['status']:
                child['status'] = 'running'
            if child['status'] in SUBAGENT_ACTIVE_STATUSES:
                self._background_subagents.add(session_id)

    def _track_inbox_event(self, event_type, data):
        """Track admitted inbox work that survives the current ``session.idle``.

        A steer submitted near the end of a response is injected at the next
        model call; if the turn has already gone idle it becomes a follow-up
        turn. The idle event for the old turn arrives first, so completing on
        it would close the event stream before the follow-up response exists.

        Background shell and subagent completions also arrive as synthetic
        inbox items. OpenCode does not emit ``session.synthetic`` for them, so
        merge the carried completion notice here before tracking the item
        itself.
        """
        if not isinstance(data, dict):
            return
        synthetic = inbox_synthetic_payload(event_type, data)
        if synthetic is not None:
            self._handle_synthetic_payload(synthetic)
        nested = data.get('item') or data.get('inbox')
        if isinstance(nested, dict):
            data = dict(data, **nested)
        item_id = data.get('inboxID') or data.get('messageID') or data.get('id')
        if not item_id:
            return
        item_id = str(item_id)
        with self._state_lock:
            if event_type == 'session.inbox.enqueued':
                self._pending_inbox_ids.add(item_id)
            elif event_type in ('session.inbox.delivered', 'session.inbox.cancelled'):
                self._pending_inbox_ids.discard(item_id)
                if event_type == 'session.inbox.delivered' and self._pending_terminal:
                    # The stale idle belonged to the previous turn. Delivery starts
                    # (or resumes) work that must still be observed.
                    self._pending_terminal = ''
                    self._pending_terminal_at = 0.0
                    self._pending_terminal_quiet = 0.0

    def _terminal_drain_ready(self):
        if not self._pending_terminal:
            return False
        if self.observe_only:
            with self._state_lock:
                if self._pending_forms:
                    return False
                if any(event.get('state') == 'awaiting_approval'
                       for event in self._permission_events.values()):
                    return False
        now = time.monotonic()
        # A shell tool or background subagent can return before its job exits.
        # The intervening session idle is not completion: its synthetic result
        # will resume the agent, potentially much later than the normal
        # trailing-part timeout. The timeout is only a safety valve for missed
        # completions and intentionally long-lived jobs.
        if self._background_tasks_blocking(now):
            return False
        with self._state_lock:
            has_pending_inbox = bool(self._pending_inbox_ids)
        if has_pending_inbox:
            # Keep observing until the follow-up turn starts. The timeout is a
            # safety valve for a server that never delivers or cancels an item.
            return now >= self._pending_terminal_at + self._pending_inbox_timeout
        if now >= self._pending_terminal_at + self._terminal_drain_timeout:
            return True
        if self._open_steps:
            return False
        return now >= self._pending_terminal_quiet

    def cancel(self):
        self._stop_event.set()
        with self._state_lock:
            pending_permission_ids = [
                permission_id
                for permission_id, event in self._permission_events.items()
                if event.get('state') == 'awaiting_approval'
            ]
        state = 'disconnected' if self.observe_only else 'cancelled'
        output = (
            'Stopped following; the server request is still pending.'
            if self.observe_only
            else 'Permission request cancelled.'
        )
        for permission_id in pending_permission_ids:
            self._update_permission(
                permission_id, state, output, 'cancelled', defer_on_gui=True)
        client = self._client
        if client is not None:
            def stop_client():
                client.cancel()
                # Cancel pending forms after client.cancel() so the cancel
                # generation bump does not abort these dismissal requests.
                self.cancel_pending_forms()
                if self.session_id and not self.observe_only:
                    self._interrupt()
            spawn(stop_client, name="skynet-opencode-cancel")
        else:
            self.cancel_pending_forms()

    @property
    def cancelled(self):
        return self._stop_event.is_set()

    def _track_form(self, form):
        if not isinstance(form, dict):
            return ''
        form_id = form.get('id')
        if not isinstance(form_id, str) or not form_id:
            return ''
        with self._state_lock:
            self._pending_forms[form_id] = str(form.get('title') or 'Question')
        return form_id

    def _forget_form(self, form_id):
        if form_id is not None:
            with self._state_lock:
                self._pending_forms.pop(str(form_id), None)

    def discard_form(self, form_id):
        """Best-effort dismiss one form without surfacing a UI update."""
        if self.observe_only or not isinstance(form_id, str) or not form_id:
            return
        with self._state_lock:
            self._pending_forms.pop(form_id, None)
        self._start_form_action(form_id, None, True, force=True, notify=False)

    def cancel_pending_forms(self):
        """Dismiss every form this worker still considers open."""
        if self.observe_only:
            return
        with self._state_lock:
            form_ids = list(self._pending_forms)
            self._pending_forms.clear()
        for form_id in form_ids:
            self._start_form_action(form_id, None, True, force=True, notify=False)

    def _start_form_action(self, form_id, answer, cancel, force=False, notify=True):
        spawn(self._send_form, form_id, answer, cancel, force, notify,
              name="skynet-opencode-form")

    def _interrupt(self):
        try:
            if self._client is not None and self.session_id:
                self._client.interrupt(self.session_id)
        except Exception:  # noqa: S110,BLE001 - intentional best-effort
            # Best-effort server interrupt; the UI still detaches locally.
            pass

    def cancel_inbox_item(self, item_id):
        """Cancel one queued OpenCode inbox item and report the new state."""
        client = self._client
        if client is None or not self.session_id or self.cancelled:
            return
        spawn(self._cancel_inbox_item, client, item_id,
              name="skynet-opencode-inbox-cancel")

    def _cancel_inbox_item(self, client, item_id):
        try:
            client.cancel_inbox_item(self.session_id, item_id)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            # The item may already have been delivered. Reconcile the
            # optimistic local cancellation with the server state.
            self.signals.inbox_event.emit(self.request_id, {
                'type': 'session.inbox.cancel_failed',
                'data': {'inboxID': item_id, 'sessionID': self.session_id,
                         'error': str(exc)},
            })
            return
        # Cancellation issued through this worker bypasses ``dispatch_event``,
        # so clear the tracked item here as well. The footer phase otherwise
        # stays on "Queued" until some unrelated event supersedes it.
        with self._state_lock:
            self._pending_inbox_ids.discard(str(item_id))
            inbox_empty = not self._pending_inbox_ids
        if self.cancelled:
            return
        self.signals.inbox_event.emit(self.request_id, {
            'type': 'session.inbox.cancelled',
            'data': {'inboxID': item_id, 'sessionID': self.session_id},
        })
        if inbox_empty:
            self.signals.phase.emit(self.request_id, 'Working')

    def reply_form(self, form_id, answer):
        self._start_form_action(form_id, answer, False)

    def cancel_form(self, form_id):
        self._start_form_action(form_id, None, True)

    def _send_form(self, form_id, answer, cancel, force=False, notify=True):
        try:
            if self._client is None or (self.cancelled and not force):
                raise OpenCodeServiceError('The session is no longer being followed.')
            if cancel:
                self._client.cancel_form(self.session_id, form_id)
            else:
                self._client.reply_form(self.session_id, form_id, answer)
            self._forget_form(form_id)
            if notify:
                self.signals.form_updated.emit(self.request_id, {
                    'id': form_id,
                    'state': 'cancelled' if cancel else 'answered',
                    'action': 'dismiss' if cancel else 'reply',
                })
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if notify:
                self.signals.form_updated.emit(self.request_id, {'id': form_id, 'error': str(exc)})

    def resolve_approval(self, call_id, allowed):
        self._reply_permission(call_id, 'once' if allowed else 'reject')

    def resolve_approval_always(self, call_id):
        self._reply_permission(call_id, 'always')

    def _reply_permission(self, call_id, decision):
        if self._client is None or not self.session_id:
            return
        spawn(self._send_permission_reply, call_id, decision,
              name="skynet-opencode-permission")

    def _send_permission_reply(self, call_id, decision):
        try:
            self._client.reply_permission(self.session_id, call_id, decision)
        except (OpenCodeServiceError, InterruptedError) as exc:
            self._update_permission(call_id, 'failed', str(exc), decision)
            return
        self._update_permission(
            call_id, 'completed' if decision != 'reject' else 'denied',
            'Permission allowed.' if decision != 'reject' else 'Permission rejected.',
            decision)
        if decision == 'reject':
            with self._state_lock:
                sibling_ids = [
                    permission_id
                    for permission_id, event in self._permission_events.items()
                    if permission_id != call_id
                    and event.get('state') == 'awaiting_approval'
                ]
            for permission_id in sibling_ids:
                self._update_permission(
                    permission_id,
                    'denied',
                    'Permission rejected with the session request.',
                    decision,
                )

    def _update_permission(self, call_id, state, output, decision="", *, defer_on_gui=False):
        with self._state_lock:
            current = self._permission_events.get(str(call_id))
            if current is None:
                return
            event = deepcopy(current)
            event['state'] = state
            event['output'] = output
            event['finished'] = time.time()
            event.setdefault('metadata', {})['decision'] = decision
            self._permission_events[str(call_id)] = event
            emitted = deepcopy(event)
        if (
            defer_on_gui
            and QCoreApplication.instance() is not None
            and QThread.currentThread() == self.signals.thread()
        ):
            QTimer.singleShot(
                0,
                lambda payload=emitted: self.signals.tool_event.emit(self.request_id, payload),
            )
            return
        self.signals.tool_event.emit(self.request_id, emitted)

    def run(self):
        try:
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            self._client = OpenCodeClient(
                self.profile.get("url") or "", self.profile.get("api_key") or "",
                proxy_url=self.proxy_url)
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            session = self._ensure_session()
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            self.session_id = session["id"]
            self.signals.session_ready.emit(self.request_id, self.session_id)
            self._start_stream()
            if self.cancelled:
                self.signals.stopped.emit(self.request_id)
                return
            if self.observe_only:
                pending_forms = []
                pending_permissions = []
                try:
                    inbox_items = self._client.session_inbox(self.session_id)
                    self._seed_pending_inbox_ids(inbox_items)
                    self.signals.inbox_snapshot.emit(self.request_id, inbox_items)
                except OpenCodeServiceError as exc:
                    if 'HTTP 404' not in str(exc):
                        raise
                try:
                    pending_forms = self._client.pending_forms(self.session_id)
                    for form in pending_forms:
                        self._track_form(form)
                        self.signals.form_requested.emit(self.request_id, form)
                    pending = self._client.request('GET', f'/api/session/{quote(self.session_id, safe="")}/permission')
                    pending_permissions = pending.get('data', []) if isinstance(pending, dict) else []
                    for permission in pending_permissions:
                        self._permission_asked(permission)
                except OpenCodeServiceError as exc:
                    if 'HTTP 404' not in str(exc):
                        raise
                current = self._client.get_session(self.session_id) or {}
                if self.cancelled:
                    self.signals.stopped.emit(self.request_id)
                    return
                if self._observer_should_finish(
                        current,
                        pending_forms=pending_forms,
                        pending_permissions=pending_permissions):
                    self.signals.finished.emit(self.request_id)
                    return
                wait = self._observer_wait_timeout()
                if wait > 0:
                    self._observer_deadline = time.monotonic() + wait
                self.signals.phase.emit(self.request_id, 'Following session')
            else:
                self.signals.phase.emit(self.request_id, 'Starting')
                self._client.switch_model(self.session_id, self._model_ref())
                if self.cancelled:
                    self.signals.stopped.emit(self.request_id)
                    return
                self._client.prompt(self.session_id, self.prompt)
            self._consume()
            self._flush_stream_buffer()
            if self._stop_event.is_set() or self._terminal == 'stopped':
                self.signals.stopped.emit(self.request_id)
            elif self._terminal == 'failed':
                self.signals.failed.emit(
                    self.request_id, redact(self._error or 'OpenCode request failed.',
                                            secrets=(self.profile.get('api_key'),)))
            else:
                self.signals.finished.emit(self.request_id)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            self._flush_stream_buffer()
            if self._stop_event.is_set():
                self.signals.stopped.emit(self.request_id)
            else:
                self.signals.failed.emit(
                    self.request_id, redact(str(exc), secrets=(self.profile.get("api_key"),)))
        finally:
            self._stop_event.set()
            self._stream_buffer.content_parts.clear()
            self._stream_buffer.thinking_parts.clear()
            if self._client is not None:
                self._client.close_stream()
            stream_thread = self._stream_thread
            if (stream_thread is not None
                    and stream_thread is not threading.current_thread()):
                stream_thread.join(timeout=2.0)

    def _start_stream(self):
        self._stream_thread = spawn(self._stream_loop, name="skynet-opencode-stream")
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline and not self.cancelled:
            try:
                kind, payload = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == 'error':
                raise payload
            if kind == 'eof':
                raise OpenCodeServiceError('OpenCode closed the event stream before the request started.')
            if isinstance(payload, dict) and payload.get('type') == 'server.connected':
                self._connected.set()
                return
            if isinstance(payload, dict) and self.observe_only:
                # The snapshot phase runs after the stream connects. Preserve
                # events that arrived first so an idle/terminal marker or early
                # progress is not discarded during recovery attachment.
                self._prelude.append(payload)
        if not self.cancelled:
            raise OpenCodeServiceError(
                'OpenCode event stream did not become ready. Check the server and try again.')

    def _stream_loop(self):
        try:
            if self._client is not None:
                for event in self._client.events():
                    if self._stop_event.is_set():
                        break
                    self._queue.put(('event', event))
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if not self._stop_event.is_set():
                self._queue.put(('error', exc))
        finally:
            self._queue.put(('eof', None))

    def _consume(self):
        while not self._stop_event.is_set():
            if self._prelude:
                kind, payload = 'event', self._prelude.popleft()
            else:
                try:
                    kind, payload = self._queue.get(timeout=0.1)
                except queue.Empty:
                    if self._terminal_drain_ready():
                        self._terminal = self._pending_terminal
                        return
                    if (self.observe_only and self._observer_deadline is not None
                            and time.monotonic() >= self._observer_deadline):
                        # Recovery attachment found pending work, but the server
                        # never delivered its completion. Finish the watch and let
                        # the post-watch import reconcile whatever the server has.
                        self._observer_deadline = None
                        self._terminal = 'finished'
                        return
                    continue
            if kind == 'error':
                raise payload
            if kind == 'eof':
                if self._pending_terminal and not self._background_tasks_blocking():
                    self._terminal = self._pending_terminal
                    return
                break
            terminal = self._handle_event(payload)
            if terminal:
                if self._defer_terminal(terminal):
                    if not self._pending_terminal:
                        self._pending_terminal = terminal
                        self._pending_terminal_at = time.monotonic()
                    self._pending_terminal_quiet = (
                        time.monotonic() + self._terminal_quiet_period)
                    continue
                self._terminal = terminal
                return
            if self._pending_terminal:
                # Keep draining while the last parts and step boundary arrive.
                self._pending_terminal_quiet = (
                    time.monotonic() + self._terminal_quiet_period)
                if self._terminal_drain_ready():
                    self._terminal = self._pending_terminal
                    return
        if self._stop_event.is_set():
            self._terminal = 'stopped'
        elif not self._terminal:
            if self._pending_terminal and not self._background_tasks_blocking():
                self._terminal = self._pending_terminal
                return
            raise OpenCodeServiceError(
                'OpenCode disconnected before completion. The server may still be working. Use Follow session to reconnect without resending your message.')

    def _model_ref(self):
        if not isinstance(self.model, str) or not self.model.strip():
            raise OpenCodeServiceError('Select an OpenCode model before sending.')
        model = self.model.strip()
        if '/' in model:
            provider_id, model_id = model.split('/', 1)
        else:
            provider_id, model_id = 'opencode', model
        if not provider_id or not model_id:
            raise OpenCodeServiceError('The selected OpenCode model reference is invalid.')
        return {'id': model_id, 'providerID': provider_id}

    def _ensure_session(self):
        if self.session_id:
            try:
                session = self._client.get_session(self.session_id)
                if isinstance(session, dict):
                    return session
            except OpenCodeServiceError as exc:
                if 'HTTP 404' not in str(exc):
                    raise
                raise OpenCodeServiceError(
                    'This OpenCode session no longer exists. Open another server session or start a new chat; the saved transcript is preserved.') from exc
            raise OpenCodeServiceError(
                'This OpenCode session is no longer available. Open another server session or start a new chat; the saved transcript is preserved.')
        if self.observe_only:
            raise OpenCodeServiceError('Open a server session before following it.')
        title = (self.prompt.strip().splitlines() or ['Skynet chat'])[0][:80] or 'Skynet chat'
        return self._client.create_session(
            title, self._model_ref(), self.project_root, agent='build')

    def _handle_event(self, event):
        return dispatch_event(self, event)
