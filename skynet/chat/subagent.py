"""Subagent and written-files event handling for chat runtime."""

from __future__ import annotations

import time

from skynet.domain.status import (
    SUBAGENT_ACTIVE_STATUSES,
    SUBAGENT_CLOSED_STATUSES,
    SUBAGENT_TERMINAL_STATUSES,
)
from skynet.notifications import event_enabled
from skynet.platform.constants import (
    SIDE_RAIL_INSET,
    SUBAGENT_RAIL_WIDTH,
    TURN_MINIMAP_GUTTER,
    TURN_MINIMAP_LEFT,
    TURN_MINIMAP_WIDTH,
)
from skynet.platform.constants import (
    WRITTEN_FILES_OVERLAY_WIDTH as OVERLAY_WIDTH,
)
from skynet.platform.constants import (
    WRITTEN_FILES_RAIL_WIDTH as RAIL_WIDTH,
)
from skynet.settings import (
    MAX_EXECUTION_STEP_EVENTS,
    MAX_EXECUTION_STEPS,
    MAX_EXECUTION_THINKING_CHARS,
)
from skynet.tools import WrittenFilesModel, normalize_feed_path

# Widest the centered transcript column grows; both side rails are measured
# against it so a rail only expands when the reading column keeps its width.
READING_COLUMN_WIDTH = 800


def visible_scrollbar_width(target):
    """Return the live vertical scrollbar width, or 0 when it is hidden.

    Accepts either a scroll area or its vertical scrollbar. A hidden QScrollBar
    can keep its previous/default geometry, so reading its width unconditionally
    shifts right-anchored rails left as the window narrows. Duck-typed stubs
    without ``isVisible`` are treated as visible.
    """
    if target is None:
        return 0
    try:
        scroll_bar = getattr(target, "verticalScrollBar", None)
        bar = scroll_bar() if callable(scroll_bar) else target
        if bar is None:
            return 0
        visible = getattr(bar, "isVisible", None)
        if callable(visible) and not visible():
            return 0
        width = getattr(bar, "width", None)
        return int(width()) if callable(width) else 0
    except (RuntimeError, TypeError, ValueError):
        return 0


def _page(host):
    """Resolve the chat page lazily; runtime tests may omit it."""
    return getattr(host, "chat_page_feature", None)


class ChatSubagentMixin:
    @staticmethod
    def _new_subagent_state(session_id):
        return {
            'id': session_id, 'parent_call_id': '', 'title': 'Subagent',
            'agent': '', 'model': '', 'status': 'starting',
            'started': time.time(), 'finished': None, 'content': '',
            'thinking': '', 'tool_events': [], 'steps': [], 'unread': False,
            'truncated': False, 'error': '',
        }

    def _merge_subagent_payload(self, states, payload):
        """Merge one worker payload into a per-session subagent state map."""
        session_id = payload.get('session_id')
        if not isinstance(session_id, str) or not session_id:
            return None, False, ''
        state = states.get(session_id)
        is_new = state is None
        if is_new:
            state = self._new_subagent_state(session_id)
            states[session_id] = state
        for key in ('parent_call_id', 'title', 'agent', 'model', 'status',
                    'started', 'finished', 'truncated', 'error'):
            if key in payload and payload[key] is not None:
                state[key] = payload[key]
        kind = payload.get('type')
        if kind == 'text':
            self._append_subagent_step(state, payload.get('delta'), 'text')
        elif kind == 'thinking':
            self._append_subagent_step(state, payload.get('delta'), 'thinking')
        elif kind == 'tool':
            self._append_subagent_tool(state, payload.get('event'))
        if state.get('status') in SUBAGENT_CLOSED_STATUSES:
            if not state.get('finished'):
                state['finished'] = time.time()
            for step in state.get('steps', []):
                if isinstance(step, dict) and step.get('finished') is None:
                    step['finished'] = time.time()
        else:
            # A follow-up ("running") payload revives a child that was only
            # marked server_maybe_running when its parent turn ended.
            state['finished'] = None
        return state, is_new, kind

    def _record_subagent_started(self, chat_id, state, fallback_model=''):
        """Report a newly started child in the session activity log."""
        settings = getattr(self, 'settings', {}) or {}
        if not event_enabled(
                settings.get('notification_events'), 'subagent_started'):
            return
        feature = getattr(self.host, 'dashboard_feature', None)
        record_activity = getattr(feature, 'record_activity', None)
        if not callable(record_activity):
            return
        model = state.get('model') or fallback_model or ''
        record_activity(
            'started', 'Subagent started', chat_id or '', model,
            'subagent_started')

    def _on_subagent_event(self, request_id, payload):
        host = self.host
        request = self.requests.get(request_id)
        if not request or not isinstance(payload, dict):
            return
        subagents = request.setdefault('subagents', {})
        state, is_new, kind = self._merge_subagent_payload(subagents, payload)
        if state is None:
            return
        if is_new and kind == 'started':
            self._record_subagent_started(
                request.get('chat_id'), state, request.get('model', ''))
        overlay = getattr(_page(host), 'subagent_overlay', None)
        if overlay is not None and host.active_chat_id == request.get('chat_id'):
            overlay.upsert_child(state)
            if is_new:
                self._refresh_written_files_panel()
                # A new card may have auto-expanded the rail; collapse it again
                # when the current window is too narrow to host it.
                self._resize_subagent_overlay()
            if kind == 'status':
                overlay.notify_attention(state)
            minimap = getattr(_page(host), 'turn_minimap', None)
            if minimap is not None:
                minimap.reposition()
        if state.get('status') in SUBAGENT_TERMINAL_STATUSES:
            self._persist_subagents(request.get('chat_id'), subagents)

    def _on_subagent_follow_event(self, chat_id, payload):
        host = self.host
        if (not isinstance(chat_id, str)
                or chat_id not in host.subagent_follows
                or not isinstance(payload, dict)):
            return
        states = host.subagent_follows.setdefault(chat_id, {})
        state, is_new, kind = self._merge_subagent_payload(states, payload)
        if state is None:
            return
        if is_new and kind == 'started':
            self._record_subagent_started(chat_id, state)
        if host.active_chat_id == chat_id:
            overlay = getattr(_page(host), 'subagent_overlay', None)
            if overlay is not None:
                overlay.upsert_child(state)
                if is_new:
                    self._refresh_written_files_panel()
                    self._resize_subagent_overlay()
                if kind == 'status':
                    overlay.notify_attention(state)
                minimap = getattr(_page(host), 'turn_minimap', None)
                if minimap is not None:
                    minimap.reposition()
        if state.get('status') in SUBAGENT_TERMINAL_STATUSES:
            self._persist_subagents(chat_id, states)

    @staticmethod
    def _close_subagent_step(state, at=None):
        """Freeze the newest step so its elapsed time stops at the next action."""
        steps = state.get('steps') if isinstance(state, dict) else None
        if not isinstance(steps, list) or not steps:
            return
        step = steps[-1]
        if not isinstance(step, dict) or step.get('finished') is not None:
            return
        step['finished'] = (at if isinstance(at, (int, float))
                            and not isinstance(at, bool) else time.time())

    @classmethod
    def _append_subagent_step(cls, state, delta, kind):
        if not isinstance(delta, str) or not delta:
            return
        key = 'thinking' if kind == 'thinking' else 'content'
        state[key] = (state.get(key, '') + delta)[:MAX_EXECUTION_THINKING_CHARS]
        if len(state[key]) >= MAX_EXECUTION_THINKING_CHARS:
            state['truncated'] = True
        steps = state.setdefault('steps', [])
        last = steps[-1] if steps and isinstance(steps[-1], dict) else None
        # Only extend an open step of the same kind. Closing transitions here
        # keeps every earlier reasoning timer frozen instead of letting each
        # unfinished CoT row keep counting up after the agent moves on.
        if (last is not None and last.get('kind') == kind
                and last.get('finished') is None):
            last['text'] = last.get('text', '') + delta
        else:
            cls._close_subagent_step(state)
            steps.append({'kind': kind, 'text': delta,
                          'started': time.time(), 'finished': None})
        if len(steps) > MAX_EXECUTION_STEPS:
            del steps[:len(steps) - MAX_EXECUTION_STEPS]
            state['truncated'] = True

    @classmethod
    def _append_subagent_tool(cls, state, event):
        if not isinstance(event, dict):
            return
        tools = state.setdefault('tool_events', [])
        index = next((i for i, item in enumerate(tools)
                      if item.get('id') == event.get('id')), None)
        if index is None:
            tools.append(event)
        else:
            tools[index] = event
        if len(tools) > MAX_EXECUTION_STEP_EVENTS:
            del tools[:len(tools) - MAX_EXECUTION_STEP_EVENTS]
            state['truncated'] = True
        steps = state.setdefault('steps', [])
        started = event.get('started')
        if not isinstance(started, (int, float)) or isinstance(started, bool):
            started = time.time()
        target = None
        events = []
        for step in steps:
            if not isinstance(step, dict) or step.get('kind') != 'tools':
                continue
            step_events = step.get('events')
            if not isinstance(step_events, list):
                step_events = []
                step['events'] = step_events
            if any(isinstance(item, dict) and item.get('id') == event.get('id')
                   for item in step_events):
                target = step
                events = step_events
                break
        if target is None:
            last = steps[-1] if steps and isinstance(steps[-1], dict) else None
            if (last is not None and last.get('kind') == 'tools'
                    and last.get('finished') is None):
                target = last
                events = target.setdefault('events', [])
                if not isinstance(events, list):
                    events = []
                    target['events'] = events
                target.setdefault('started', started)
            else:
                cls._close_subagent_step(state, started)
                events = []
                target = {'kind': 'tools', 'events': events,
                          'started': started, 'finished': None}
                steps.append(target)
        index = next((i for i, item in enumerate(events)
                      if item.get('id') == event.get('id')), None)
        if index is None:
            events.append(event)
        else:
            events[index] = event
        if len(events) > MAX_EXECUTION_STEP_EVENTS:
            del events[:len(events) - MAX_EXECUTION_STEP_EVENTS]
            state['truncated'] = True
        target['finished'] = cls._timeline_event_finished(events)

    def _finalize_subagents(self, request, status):
        host = self.host
        overlay = getattr(_page(host), 'subagent_overlay', None)
        live = []
        for state in (request.get('subagents') or {}).values():
            if not isinstance(state, dict):
                continue
            if state.get('status') in SUBAGENT_ACTIVE_STATUSES:
                live.append(self._subagent_summary(state))
                if status == 'stopped':
                    state['status'] = 'cancelled'
                    state['finished'] = state.get('finished') or time.time()
                elif status == 'failed':
                    state['status'] = 'failed'
                    state['finished'] = state.get('finished') or time.time()
                else:
                    state['status'] = 'server_maybe_running'
                    state['finished'] = state.get('finished') or time.time()
            for step in state.get('steps', []):
                if isinstance(step, dict) and step.get('finished') is None:
                    step['finished'] = time.time()
            if (overlay is not None
                    and host.active_chat_id == request.get('chat_id')):
                overlay.upsert_child(state)
        self._persist_subagents(request.get('chat_id'), request.get('subagents'))
        if live and status not in ('stopped', 'failed'):
            # Background children outlive the parent turn, including turns
            # whose parent response was empty. Keep watching them so the cards
            # and panel eventually show real terminal states.
            self._start_subagent_follow(request.get('chat_id'),
                                        request.get('connection_id'), live)

    def _sync_subagent_overlay(self):
        host = self.host
        overlay = getattr(_page(host), 'subagent_overlay', None)
        if overlay is None:
            return
        overlay.clear()
        chat_id = host.active_chat_id
        if not isinstance(chat_id, str) or not chat_id:
            return
        chat = next((item for item in self.chats if item.get('id') == chat_id),
                    None)
        states = {}
        sources = [(chat or {}).get('subagents') or {}]
        _request_id, request = self.request_for_chat(chat_id)
        sources.append((request or {}).get('subagents') or {})
        sources.append(host.subagent_follows.get(chat_id) or {})
        for source in sources:
            if not isinstance(source, dict):
                continue
            for session_id, state in source.items():
                if isinstance(session_id, str) and isinstance(state, dict):
                    states[session_id] = state
        for state in states.values():
            overlay.upsert_child(state)
        self._resize_subagent_overlay()
        minimap = getattr(_page(host), 'turn_minimap', None)
        if minimap is not None:
            minimap.reposition()

    # -- Written-files sidecar ---------------------------------------

    def _rail_minimap_width(self):
        if not self.settings.get('chat_show_turn_minimap', True):
            return 0
        navigator = getattr(_page(self.host), 'turn_minimap', None)
        enabled = getattr(navigator, 'surface_enabled', None)
        if callable(enabled) and not enabled():
            return 0
        reserved = getattr(navigator, 'reserved_width', None)
        return (reserved() if callable(reserved) else
                TURN_MINIMAP_LEFT + TURN_MINIMAP_WIDTH + TURN_MINIMAP_GUTTER)

    def _rail_has_room(self, side):
        """Whether a rail of ``side`` width fits beside the reading column.

        The reading column is centered, so each rail gets half of the spare
        width. The minimap and an expanded right rail share that space; count
        both, plus the rail inset and scrollbar, so a rail collapses instead of
        opening over the minimap and making it disappear.
        """
        host = self.host
        page = _page(host)
        area = getattr(page, 'chat_area', None)
        width = area.width() if area is not None else host.width()
        minimap = self._rail_minimap_width() or TURN_MINIMAP_GUTTER
        scrollbar = visible_scrollbar_width(
            getattr(page, 'chat_scroll', None))
        right_side = minimap + side + SIDE_RAIL_INSET + scrollbar
        return width >= READING_COLUMN_WIDTH + 2 * right_side

    def _written_files_has_room(self):
        overlay = getattr(_page(self.host), 'subagent_overlay', None)
        overlay_open = bool(
            overlay is not None and overlay.isVisible()
            and getattr(overlay, 'stack_header', None) is not None
            and overlay.stack_header.isVisible())
        side = OVERLAY_WIDTH if overlay_open else RAIL_WIDTH
        return self._rail_has_room(side)

    def _subagent_has_room(self):
        return self._rail_has_room(SUBAGENT_RAIL_WIDTH)

    def _resize_subagent_overlay(self):
        """Re-evaluate the subagent rail against the current chat width."""
        overlay = getattr(_page(self.host), 'subagent_overlay', None)
        if overlay is None:
            return
        overlay.set_rail_room(self._subagent_has_room())
        overlay.reposition()

    def _present_written_files(self, entries, chat_id=None):
        host = self.host
        panel = getattr(_page(host), 'written_files_panel', None)
        if panel is None:
            return
        preferences = self.settings.get('written_files_panels')
        if not isinstance(preferences, dict):
            preferences = {}
            self.settings['written_files_panels'] = preferences
        choice = preferences.get(chat_id or host.active_chat_id)
        if choice is True:
            expanded = True
        elif choice is False:
            expanded = False
        else:
            expanded = (
                bool(entries)
                and self._written_files_has_room()
                and not self.settings.get(
                    'chat_written_files_start_collapsed', False)
            )
        panel.set_entries(entries)
        if not self.settings.get('chat_show_written_files', True):
            panel.set_expanded(False)
            panel.hide()
            return
        panel.set_expanded(expanded)
        panel.reposition()

    def _refresh_file_viewer(self, chat_id, paths=None):
        """Keep the File Viewer revision rail in step with the Files rail."""
        refresh = getattr(self.actions, 'refresh_file_viewer', None)
        if callable(refresh):
            refresh(chat_id, paths)

    def _refresh_written_files_panel(self):
        host = self.host
        model = host.written_files_model
        if model is None or model.chat_id != host.active_chat_id:
            return
        self._present_written_files(model.entries(), model.chat_id)

    def _resize_written_files_panel(self):
        host = self.host
        panel = getattr(_page(host), 'written_files_panel', None)
        if panel is None:
            return
        model = host.written_files_model
        chat_id = host.active_chat_id
        if model is not None and model.chat_id == chat_id:
            preferences = self.settings.get('written_files_panels')
            preferences = preferences if isinstance(preferences, dict) else {}
            if chat_id not in preferences:
                panel.set_expanded(
                    bool(model.entries())
                    and self._written_files_has_room()
                    and not self.settings.get(
                        'chat_written_files_start_collapsed', False))
        panel.reposition()

    def _sync_written_files_feed(self):
        host = self.host
        panel = getattr(_page(host), 'written_files_panel', None)
        if panel is None:
            return
        chat = self.active_chat()
        if chat is None:
            model = host.written_files_model
            if model is not None:
                model.clear()
            panel.set_entries([])
            panel.set_expanded(False)
            panel.hide()
            return
        _request_id, request = self.request_for_chat(chat.get('id'))
        if request is not None and request.get('chat_id') != chat.get('id'):
            request = None
        model = WrittenFilesModel()
        model.reset(chat, request)
        host.written_files_model = model
        self._present_written_files(model.entries(), chat.get('id'))
        self._refresh_file_viewer(chat.get('id'))

    def _on_written_file_event(self, request, event):
        host = self.host
        chat = self.active_chat()
        if chat is None or (request or {}).get('chat_id') != host.active_chat_id:
            return
        model = host.written_files_model
        if model is None or model.chat_id != chat.get('id'):
            self._sync_written_files_feed()
            model = host.written_files_model
        if model is None:
            return
        entry = model.apply(event, chat.get('project_root', ''))
        if entry is not None:
            self._present_written_files(model.entries(), chat.get('id'))
            self._refresh_file_viewer(chat.get('id'), [entry.get('path')])

    def _remember_written_files_expansion(self, expanded):
        host = self.host
        chat_id = host.active_chat_id
        if not isinstance(chat_id, str) or not chat_id:
            return
        preferences = self.settings.get('written_files_panels')
        if not isinstance(preferences, dict):
            preferences = {}
            self.settings['written_files_panels'] = preferences
        preferences[chat_id] = bool(expanded)
        self.save()

    def _forget_written_files_chat(self, chat_id):
        host = self.host
        preferences = self.settings.get('written_files_panels')
        if isinstance(preferences, dict):
            preferences.pop(chat_id, None)
        model = host.written_files_model
        if model is not None and model.chat_id == chat_id:
            model.clear()

    def _open_chat_file_change(self, path):
        chat = self.active_chat()
        if chat is None:
            return
        normalized = normalize_feed_path(chat.get('project_root', ''), path)
        if not normalized:
            self.show_toast('That change is outside this chat project.')
            return
        self.actions.open_inspector('Files', focus_path=normalized)
