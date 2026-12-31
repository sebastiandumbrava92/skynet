"""Chat inspection: agent activity, request inputs, and file changes."""

from __future__ import annotations

import os
import time
import uuid
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QObject, QPoint, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from skynet.domain.chat_data import (
    user_message_content,
)
from skynet.domain.injection import pick
from skynet.platform.files import write_private_text
from skynet.providers import OpenCodeClient
from skynet.settings import is_opencode_agent_provider
from skynet.ui.inspector.report import build_json, build_markdown
from skynet.ui.inspector.window import InspectorWindow
from skynet.ui.ports.host_adapters import (
    HostChatActions,
    HostToastSink,
)


class InspectorFeature:
    """Own the modeless Inspect window and its server-backed fetches."""

    def __init__(
        self,
        host=None,
        *,
        chats=None,
        active_chat_id=None,
        settings=None,
        request_for_chat=None,
        connections=None,
        chat_context=None,
        selected_profile=None,
        current_project_root=None,
        redact=None,
        toast=None,
        save=None,
        schedule_save=None,
        run_read=None,
        chat_actions=None,
        open_file_viewer=None,
        conversation_export=None,
        parent=None,
    ):
        self.chats = pick(chats, host, "chats", [])
        self.active_chat_id = active_chat_id or (
            lambda: getattr(host, "active_chat_id", ""))
        self.settings = pick(settings, host, "settings", {})
        self.request_for_chat = request_for_chat or host.workspace_feature.request_for_chat
        self.connections = pick(connections, host, "connections", [])
        self.chat_context = chat_context or host.chat_context
        self.selected_profile = selected_profile or host.selected_profile
        self.current_project_root = current_project_root or host.current_project_root
        self.redact = redact or host.redact
        self.toast = toast or HostToastSink(host)
        self.save = save or host.product_feature.save
        self.schedule_save = schedule_save or host.schedule_save
        self.run_read = run_read or host.run_read
        self.chat_actions = chat_actions or HostChatActions(host)
        self.open_file_viewer = open_file_viewer
        self.conversation_export = conversation_export
        self.parent = parent or host
        self.window = None
        self._chat_id = None
        timer_parent = self.parent if isinstance(self.parent, QObject) else None
        self._refresh_timer = QTimer(timer_parent)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(120)
        self._refresh_timer.timeout.connect(self._refresh_window)
        self._generation = {}
        self._task_cache = {}
        self._server_tasks = []
        self._output_pending = {}
        self._last_request_id = None
        self._pinned_chat_id = None
        self._pinned_label = ""
        self._paused = False
        self._context_copies = []
        self._profile_source = None
        self._profile_copy = None
        self._turns_cache_key = None
        self._turns_cache = []
        self._turns_cache_chat = None

    # -- chat targets -------------------------------------------------------

    def _chat_by_id(self, chat_id):
        chat_id = str(chat_id or "")
        if not chat_id:
            return None
        return next(
            (chat for chat in self.chats if chat.get("id") == chat_id),
            None,
        )

    def _target_chat_id(self):
        if self._pinned_chat_id and self._chat_by_id(self._pinned_chat_id) is not None:
            return self._pinned_chat_id
        return self.active_chat_id()

    def _target_chat(self):
        return self._chat_by_id(self._target_chat_id()) or {}

    def _pin_display_label(self):
        if not self._pinned_chat_id:
            return ""
        chat = self._chat_by_id(self._pinned_chat_id) or {}
        return str(chat.get("title") or self._pinned_label or "Chat")

    def _task_state(self, chat_id):
        chat_id = str(chat_id or "")
        state = self._task_cache.get(chat_id)
        if state is None:
            state = {"tasks": [], "fetched_at": 0.0, "pending": False,
                     "session_id": ""}
            self._task_cache[chat_id] = state
        return state

    def _task_state_for_chat(self, chat):
        """Return the task cache for a chat, discarding a previous session."""
        chat = chat if isinstance(chat, dict) else {}
        state = self._task_state(chat.get("id"))
        session_id = str(chat.get("opencode_session_id") or "")
        if state.get("session_id", "") != session_id:
            # Shell tasks are attributed to one OpenCode session. Never show a
            # previous session's commands while the new session loads.
            state["tasks"] = []
            state["fetched_at"] = 0.0
            state["session_id"] = session_id
        return state

    def _trim_task_cache(self, keep_chat_id):
        if len(self._task_cache) <= 8:
            return
        for chat_id in list(self._task_cache):
            if chat_id == keep_chat_id:
                continue
            del self._task_cache[chat_id]
            if len(self._task_cache) <= 8:
                return

    def _next_generation(self, chat_id, resource):
        key = (str(chat_id or ""), str(resource))
        self._generation[key] = self._generation.get(key, 0) + 1
        return self._generation[key]

    def _generation_matches(self, chat_id, resource, token):
        key = (str(chat_id or ""), str(resource))
        return self._generation.get(key, 0) == token

    def _cached_context_copy(self, snapshot):
        """Return an isolated snapshot copy shared across refresh ticks."""
        for source, copied in self._context_copies:
            if source is snapshot:
                return copied
        copied = deepcopy(snapshot)
        self._context_copies.insert(0, (snapshot, copied))
        del self._context_copies[4:]
        return copied

    def _copy_profile(self, profile):
        if (profile is self._profile_source
                and self._profile_copy is not None
                and profile == self._profile_copy):
            return self._profile_copy
        copied = deepcopy(profile)
        self._profile_source = profile
        self._profile_copy = copied
        return copied

    def _profile_for_chat(self, chat):
        connection_id, _model = self.chat_context(chat)
        if connection_id:
            profile = next(
                (item for item in self.connections
                 if item.get("id") == connection_id), None)
            if profile is not None:
                return self._copy_profile(profile)
        return self._copy_profile(self.selected_profile() or {})

    # -- request snapshots -------------------------------------------------

    def _inspector_request_context(self, chat_id, message_index=None):
        if message_index is not None:
            chat = next((item for item in self.chats if item.get('id') == chat_id), {})
            messages = chat.get('messages', [])
            if 0 <= message_index < len(messages):
                snapshot = messages[message_index].get('request_context')
                if isinstance(snapshot, dict):
                    return self._cached_context_copy(snapshot)
            return {'source': 'unavailable', 'system_messages': None}
        request = self.request_for_chat(chat_id)[1]
        if request is not None:
            snapshot = request.get('request_context')
            if isinstance(snapshot, dict):
                return self._cached_context_copy(snapshot)
            return {'source': 'server_managed' if request.get('kind') == 'watch' else 'pending',
                    'provider': request.get('provider', ''),
                    'model': request.get('model', ''), 'system_messages': None}
        chat = next((item for item in self.chats if item['id'] == chat_id), {})
        snapshot = chat.get('last_request_context')
        if isinstance(snapshot, dict):
            return self._cached_context_copy(snapshot)
        for message in reversed(chat.get('messages', [])):
            if isinstance(message.get('request_context'), dict):
                return self._cached_context_copy(message['request_context'])
        return {'source': 'server_managed' if chat.get('opencode_session_id') else 'unavailable',
                'system_messages': None}

    def _inspector_request_turns(self, chat_id):
        chat = next((item for item in self.chats if item.get('id') == chat_id), {})
        messages = chat.get('messages', [])
        try:
            count = len(messages)
        except (TypeError, RuntimeError):
            count = 0
        key = (chat_id, id(chat), count, chat.get('updated'))
        if (chat is self._turns_cache_chat
                and key == self._turns_cache_key):
            return self._turns_cache
        turns = [{'key': 'latest', 'label': 'Latest turn', 'message_index': None}]
        ordinal = 0
        for index, message in enumerate(messages):
            if not isinstance(message, dict) or message.get('role') != 'assistant':
                continue
            # Match the Activity tab's assistant-message numbering rather than
            # numbering only the turns that captured a request snapshot.
            ordinal += 1
            if not isinstance(message.get('request_context'), dict):
                continue
            label = f'Turn {ordinal}'
            model = str(message.get('model') or '')
            if model:
                label += f' · {model}'
            turns.append({'key': f'message:{index}', 'label': label,
                          'message_index': index})
        self._turns_cache_chat = chat
        self._turns_cache_key = key
        self._turns_cache = turns
        return turns

    def _inspector_preview_snapshot(self, chat_id=None):
        target_id = str(chat_id or self._target_chat_id())
        chat = deepcopy(self._chat_by_id(target_id) or {})
        profile = self._profile_for_chat(chat)
        is_active = target_id == self.active_chat_id()
        if is_active:
            draft = self.chat_actions.composer_text()
            model = self.chat_actions.model_text()
            project_root = self.current_project_root()
        else:
            draft = self.chat_actions.draft(target_id)
            model = (chat.get('model') or profile.get('selected_model')
                     or profile.get('default_model', ''))
            project_root = chat.get('project_root', '')
        attached = deepcopy(self.chat_actions.context_drafts(target_id))
        outgoing = {'role': 'user', 'content': draft, 'context_files': attached}
        # Materialize into a temporary mapping first: loading a paged transcript
        # can clear cached metadata on the owning chat dictionary.
        preview_chat = deepcopy({
            **chat,
            "messages": list(chat.get("messages") or []),
        })
        preview_chat.update(
            connection_id=profile.get('id', ''),
            model=model,
            project_root=project_root,
        )
        if draft:
            preview_chat.setdefault('messages', []).append(outgoing)
        preview_request = {
            'message': user_message_content(outgoing),
            'attached_files': [file.get('path') for file in attached],
        }
        if is_opencode_agent_provider(profile):
            preview_request.update(
                agent_files_included=False, history='OpenCode session',
                session=chat.get('opencode_session_id', ''))
            system_messages = []
        else:
            messages = self.chat_actions.messages_for_request(preview_chat)
            preview_request = {'messages': messages,
                               'attached_files': preview_request['attached_files']}
            system_messages = [message for message in messages
                               if message.get('role') in ('system', 'developer')]
        return {
            'source': 'preview',
            'provider': profile.get('provider', ''),
            'model': model,
            'system_messages': deepcopy(system_messages),
            'tools': None,
            'messages': deepcopy(preview_request.get('messages') or []),
            'attached_files': deepcopy(preview_request.get('attached_files') or []),
            'draft': draft,
        }

    @staticmethod
    def _server_context_system_messages(payload):
        if not isinstance(payload, dict):
            return []
        if isinstance(payload.get('data'), dict):
            payload = payload['data']
        messages = payload.get('messages')
        if isinstance(messages, list):
            system_messages = [deepcopy(message) for message in messages
                               if isinstance(message, dict)
                               and message.get('role') in ('system', 'developer')]
            if system_messages:
                return system_messages
        for key in ('system', 'system_prompt'):
            if isinstance(payload.get(key), str):
                return [{'role': 'system', 'content': payload[key]}]
            if isinstance(payload.get(key), list) and all(
                    isinstance(part, str) for part in payload[key]):
                return [{'role': 'system', 'content': part} for part in payload[key]]
        return []

    # -- window lifecycle ---------------------------------------------------

    def _open_inspector(self, tab='Activity', focus_path='', focus_event_id='',
                        focus_message_index=None, chat_id=None):
        if chat_id:
            chat = self._chat_by_id(chat_id)
            if chat is None:
                self.toast.show("That agent chat is no longer available.")
                return None
            self._pinned_chat_id = str(chat_id)
            self._pinned_label = str(chat.get("title") or "Chat")
        else:
            self._pinned_chat_id = None
            self._pinned_label = ""
        if self.window is None:
            self._create_window()
        window = self.window
        self._chat_id = self._target_chat_id()
        self._apply_chat()
        window.select_lens(tab)
        if focus_path:
            window.select_lens('Files')
            window.changes.focus_path(focus_path)
        if focus_event_id:
            window.select_lens('Activity')
            window.activity.select_event(focus_event_id)
        if focus_message_index is not None:
            tab_name = window.TABS[window.tabs.currentIndex()]
            if tab_name == 'Activity':
                window.activity.select_message(focus_message_index)
            elif tab_name == 'Trace':
                window.trace.focus_message(focus_message_index)
            elif tab_name == 'Request':
                window.request.focus_message(focus_message_index)
            elif tab_name == 'Files':
                window.changes.focus_message(focus_message_index)
            elif (tab_name == 'Graph'
                  and not window.graph.focus_chat_message(focus_message_index)):
                self.toast.show(
                    "That message is not available in the action graph.",
                    timeout=5000)
        window.apply_theme()
        if not window.isVisible() or window.isMinimized():
            window._restore_maximized = bool(
                self.settings.get('inspector_maximized', False))
            if window.isMinimized():
                window.showNormal()
            else:
                window.show()
            if getattr(window, '_restore_maximized', False):
                window.showMaximized()
        window.raise_()
        window.activateWindow()
        return window

    def _follow_active_chat(self):
        self._pinned_chat_id = None
        self._pinned_label = ""
        if self.window is None:
            return
        self._chat_id = self._target_chat_id()
        self._apply_chat()

    def _create_window(self):
        window = InspectorWindow(self.parent, self.parent)
        window.closed.connect(self._window_closed)
        window.hidden.connect(self._window_hidden)
        window.follow_active.connect(self._follow_active_chat)
        window.live_paused.connect(self._set_live_paused)
        window.export_report_requested.connect(self._export_report)
        window.conversation_export_requested.connect(self._export_conversation)
        window.graph_export_requested.connect(self._export_graph)
        window.activity.show_in_chat.connect(self._show_message)
        window.activity.view_file.connect(self._view_path)
        window.activity.open_file.connect(self._open_path)
        window.activity.open_subagent.connect(self._open_subagent)
        window.subagents.open_subagent.connect(self._open_subagent)
        window.trace.open_subagent.connect(self._open_subagent)
        window.trace.view_file.connect(self._view_path)
        window.activity.load_output.connect(
            lambda task_id: self._load_server_output(task_id, append=False))
        window.activity.more_output.connect(
            lambda task_id: self._load_server_output(task_id, append=True))
        window.shell.show_in_chat.connect(self._show_message)
        window.shell.open_activity.connect(self._focus_activity_event)
        window.shell.open_subagent.connect(self._open_subagent)
        window.shell.load_output.connect(
            lambda task_id: self._load_server_output(task_id, append=False))
        window.shell.more_output.connect(
            lambda task_id: self._load_server_output(task_id, append=True))
        window.changes.view_file.connect(self._view_path)
        window.changes.open_file.connect(self._open_path)
        window.changes.show_in_chat.connect(self._show_message)
        window.graph.show_in_chat.connect(self._show_message)
        window.graph.focus_message.connect(self._focus_graph_message)
        window.graph.show_event.connect(self._focus_activity_event)
        window.graph.focus_file.connect(self._focus_graph_file)
        window.graph.view_file.connect(self._view_path)
        window.graph.open_file.connect(self._open_path)
        window.graph.open_subagent.connect(self._open_subagent)
        window.changes.server_changes_requested.connect(self._fetch_server_changes)
        window.request.server_context_requested.connect(self._fetch_server_context)
        self._restore_window_state(window)
        self.window = window

    def _toggle_inspector(self):
        window = self.window
        if window is not None and window.isVisible() and not window.isMinimized():
            window.hide()
            return
        if window is not None and self._pinned_chat_id:
            if self._chat_by_id(self._pinned_chat_id) is not None:
                self._open_inspector(self._last_tab(), chat_id=self._pinned_chat_id)
                return
            self._pinned_chat_id = None
            self._pinned_label = ""
        self._open_inspector(self._last_tab())

    def _last_tab(self):
        tab = self.settings.get('inspector_tab', 'Activity')
        return tab if tab in InspectorWindow.TABS else 'Activity'

    def _window_closed(self):
        self._stop_timers()
        self._reset_pause()
        self._save_window_state(self.window)

    def _window_hidden(self):
        self._stop_timers()
        self._reset_pause()
        self._save_window_state(self.window)

    def _set_live_paused(self, paused):
        self._paused = bool(paused)
        if not self._paused and self.window is not None and self.window.isVisible():
            self._chat_id = self._target_chat_id()
            self._apply_chat()

    def _reset_pause(self):
        self._paused = False
        if self.window is not None:
            self.window.set_paused(False)

    def _restore_window_state(self, window):
        geometry = self.settings.get('inspector_geometry')
        if isinstance(geometry, (list, tuple)) and len(geometry) == 4:
            try:
                x, y, width, height = (int(value) for value in geometry)
            except (TypeError, ValueError):
                pass
            else:
                if width >= window.minimumWidth() and height >= window.minimumHeight():
                    screen = QGuiApplication.screenAt(QPoint(x, y)) or window.screen()
                    if screen is not None:
                        area = screen.availableGeometry()
                        width = min(width, area.width())
                        height = min(height, area.height())
                        x = max(area.left(), min(x, area.right() - width + 1))
                        y = max(area.top(), min(y, area.bottom() - height + 1))
                    window.setGeometry(x, y, width, height)
        window.restore_splitter_state(self.settings.get('inspector_splitters'))
        window.restore_activity_layout(
            self.settings.get('inspector_activity_layout'))
        window._restore_maximized = bool(self.settings.get('inspector_maximized', False))
        window.select_lens(self._last_tab())

    def _save_window_state(self, window):
        if window is None:
            return
        geometry = window.normalGeometry() if window.isMaximized() else window.geometry()
        self.settings['inspector_geometry'] = [
            int(geometry.x()), int(geometry.y()),
            int(geometry.width()), int(geometry.height()),
        ]
        self.settings['inspector_maximized'] = bool(window.isMaximized())
        self.settings['inspector_tab'] = window.TABS[window.tabs.currentIndex()]
        self.settings['inspector_splitters'] = window.splitter_state()
        self.settings['inspector_activity_layout'] = window.activity_layout()
        if callable(self.schedule_save):
            self.schedule_save(500)
        else:
            self.save()

    def _apply_chat(self):
        window = self.window
        if window is None:
            return
        chat_id = str(self._target_chat_id() or "")
        chat = self._chat_by_id(chat_id) or {}
        request_id, request = self.request_for_chat(chat_id)
        state = self._task_state_for_chat(chat)
        self._trim_task_cache(chat_id)
        self._server_tasks = state["tasks"]
        profile = self._profile_for_chat(chat)
        window.set_chat(
            chat, request=request, request_id=request_id, profile=profile)
        window.set_server_tasks(self._server_tasks)
        window.set_live(bool(request))
        window.set_pin(self._pin_display_label(), bool(self._pinned_chat_id))
        self._last_request_id = request_id
        self._maybe_load_server_tasks(chat, request, profile=profile)

    def _lose_pin(self):
        if not self._pinned_chat_id:
            return
        label = self._pinned_label or "The pinned chat"
        self._pinned_chat_id = None
        self._pinned_label = ""
        if getattr(self, "window", None) is not None:
            self.window.set_pin("", False)
        self.toast.show(
            f"{label} is no longer available. Inspect is following the active chat.",
            timeout=6000)

    def _refresh_window(self):
        if self.window is None or not self.window.isVisible() or self._paused:
            return
        if self._pinned_chat_id and self._chat_by_id(self._pinned_chat_id) is None:
            self._lose_pin()
        self._chat_id = self._target_chat_id()
        self._apply_chat()

    def _schedule_refresh(self):
        if (self.window is not None and self.window.isVisible()
                and not self._paused and not self._refresh_timer.isActive()):
            # Throttle instead of debounce: activity can arrive every few
            # milliseconds while streaming, and restarting the timer each
            # time would postpone the refresh indefinitely.
            self._refresh_timer.start()

    def _inspector_chat_changed(self):
        if self.window is None:
            return
        if self._pinned_chat_id:
            if self._chat_by_id(self._pinned_chat_id) is None:
                self._lose_pin()
            elif self.window.isVisible() and not self._paused:
                self._schedule_refresh()
            return
        if self._paused:
            return
        self._chat_id = self.active_chat_id()
        if self.window.isVisible():
            self._schedule_refresh()

    def _inspector_activity_changed(self):
        self._schedule_refresh()

    # -- refresh lifecycle --------------------------------------------------

    def _stop_timers(self):
        self._refresh_timer.stop()

    # -- server data --------------------------------------------------------

    def _profile_and_chat(self):
        chat = self._target_chat()
        return self._profile_for_chat(chat), chat

    def _opencode_client(self, profile):
        return OpenCodeClient(
            profile.get('url', ''),
            profile.get('api_key', ''),
            proxy_url=str(self.settings.get('proxy_url', '')),
        )

    def _fetch_server_context(self):
        profile, chat = self._profile_and_chat()
        if not chat.get('opencode_session_id'):
            self.toast.show('Select an OpenCode session to inspect server context.')
            return
        sid = quote(str(chat['opencode_session_id']), safe='')
        chat_id = str(chat.get('id') or "")
        token = self._next_generation(chat_id, "context")
        if self.window is not None:
            self.window.request.set_server_busy(True)

        def ready(payload):
            if not self._generation_matches(chat_id, "context", token):
                return
            if self.window is None or chat_id != str(self._target_chat_id() or ""):
                return
            self.window.request.set_server_busy(False)
            data = payload.get('data', payload) if isinstance(payload, dict) else payload
            self.window.request.set_server_context({
                'source': 'server',
                'data': data,
                'fetched_at': time.time(),
            }, fetched_at=time.time())

        def failed(message):
            if not self._generation_matches(chat_id, "context", token):
                return
            if chat_id != str(self._target_chat_id() or ""):
                return
            if self.window is not None:
                self.window.request.set_server_busy(False)
                self.window.request.set_server_error(self.redact(message))
            self.toast.show(self.redact(message), timeout=8000)

        self.run_read(
            lambda: self._opencode_client(profile).request(
                'GET', f'/api/session/{sid}/context'), ready, failed)

    def _fetch_server_changes(self):
        profile, chat = self._profile_and_chat()
        if not chat.get('opencode_session_id'):
            self.toast.show('Select an OpenCode session to inspect server changes.')
            return
        sid = quote(str(chat['opencode_session_id']), safe='')
        chat_id = str(chat.get('id') or "")
        token = self._next_generation(chat_id, "changes")
        if self.window is not None:
            self.window.changes.set_server_busy(True)

        def ready(payload):
            if not self._generation_matches(chat_id, "changes", token):
                return
            if self.window is None or chat_id != str(self._target_chat_id() or ""):
                return
            self.window.changes.set_server_busy(False)
            self.window.changes.set_server_changes(
                payload, fetched_at=time.time())

        def failed(message):
            if not self._generation_matches(chat_id, "changes", token):
                return
            if chat_id != str(self._target_chat_id() or ""):
                return
            if self.window is not None:
                self.window.changes.set_server_busy(False)
                self.window.changes.set_server_error(self.redact(message))
            self.toast.show(self.redact(message), timeout=8000)

        self.run_read(
            lambda: self._opencode_client(profile).request(
                'GET', f'/api/session/{sid}/diff'), ready, failed)

    def _load_server_output(self, task_id, append=False):
        profile, chat = self._profile_and_chat()
        if not chat.get('opencode_session_id') or not task_id:
            return
        chat_id = str(chat.get('id') or "")
        state = self._task_state_for_chat(chat)
        task = next((item for item in state["tasks"]
                     if str(item.get('id')) == str(task_id)), None)
        if task is None:
            return
        cursor = task.get('cursor', 0) if append else 0
        if not isinstance(cursor, int) or isinstance(cursor, bool) or cursor < 0:
            cursor = 0
        sid = quote(str(task_id), safe='')
        resource = f"output:{task_id}"
        token = self._next_generation(chat_id, resource)
        pending_key = (chat_id, str(task_id))
        if pending_key in self._output_pending:
            return
        self._output_pending[pending_key] = token
        if not append:
            task['output'] = ''

        def finish():
            if self._output_pending.get(pending_key) == token:
                self._output_pending.pop(pending_key, None)

        def ready(payload):
            finish()
            if not self._generation_matches(chat_id, resource, token):
                return
            if self.window is None or chat_id != str(self._target_chat_id() or ""):
                return
            current = next(
                (item for item in state["tasks"]
                 if str(item.get('id')) == str(task_id)), None)
            if current is None:
                return
            value = payload.get('data', {}) if isinstance(payload, dict) else {}
            text = value.get('output', '')
            if not isinstance(text, str):
                text = str(text)
            current['output'] = str(current.get('output') or '') + text
            next_cursor = value.get('cursor', cursor)
            if not isinstance(next_cursor, int) or isinstance(next_cursor, bool):
                next_cursor = cursor
            current['cursor'] = next_cursor
            size = value.get('size')
            if isinstance(size, int) and not isinstance(size, bool):
                current['size'] = size
            current['truncated'] = bool(value.get('truncated'))
            self.window.set_server_tasks(state["tasks"])
            self.window.activity.select_event(str(task_id))

        def failed(message):
            finish()
            if (self._generation_matches(chat_id, resource, token)
                    and chat_id == str(self._target_chat_id() or "")):
                self.toast.show(self.redact(message), timeout=8000)

        self.run_read(
            lambda: self._opencode_client(profile).request(
                'GET', f'/api/shell/{sid}/output?cursor={int(cursor)}'), ready, failed)

    def _task_matches_chat(self, task, chat):
        session_id = str(chat.get('opencode_session_id') or "")
        task_session = ""
        for key in ("sessionID", "sessionId", "session_id", "session"):
            value = task.get(key)
            if isinstance(value, str) and value:
                task_session = value
                break
        if task_session:
            return bool(session_id) and task_session == session_id
        # Legacy payloads do not attribute tasks to a session. Never mix those
        # into a pinned agent; it is safe to show them only for the active chat.
        return str(chat.get('id') or "") == str(self.active_chat_id() or "")

    def _maybe_load_server_tasks(self, chat, request, profile=None):
        profile = profile or self._profile_for_chat(chat)
        sid = chat.get('opencode_session_id')
        if not is_opencode_agent_provider(profile) or not sid:
            return
        chat_id = str(chat.get('id') or "")
        state = self._task_state(chat_id)
        state["session_id"] = str(sid or "")
        now = time.monotonic()
        if state["pending"] or now - state["fetched_at"] < 5.0:
            return
        state["pending"] = True
        token = self._next_generation(chat_id, "tasks")

        def ready(payload):
            state["pending"] = False
            state["fetched_at"] = time.monotonic()
            if not self._generation_matches(chat_id, "tasks", token):
                return
            if state.get("session_id", "") != str(sid or ""):
                return
            if self.window is None or chat_id != str(self._target_chat_id() or ""):
                return
            values = payload.get('data', []) if isinstance(payload, dict) else payload
            previous = {str(task.get('id')): task for task in state["tasks"]
                        if isinstance(task, dict)}
            merged = []
            for task in values or []:
                if not isinstance(task, dict):
                    continue
                if not self._task_matches_chat(task, chat):
                    continue
                old = previous.get(str(task.get('id')))
                if old:
                    for key in ('output', 'cursor', 'size', 'truncated'):
                        if key in old:
                            task[key] = old[key]
                merged.append(task)
            state["tasks"] = merged
            self._server_tasks = merged
            self.window.set_server_tasks(merged)

        def failed(_message):
            state["pending"] = False
            state["fetched_at"] = time.monotonic()

        self.run_read(
            lambda: self._opencode_client(profile).request(
                'GET', '/api/shell'), ready, failed)

    # -- navigation and files ----------------------------------------------

    def _show_message(self, message_index):
        chat_id = self._target_chat_id()
        chat = self._chat_by_id(chat_id)
        if not chat or not isinstance(message_index, int) or isinstance(message_index, bool):
            return
        if self.active_chat_id() != chat_id:
            self.chat_actions.load_chat(chat_id, mark_recent=False)
            chat = self._chat_by_id(chat_id) or chat
        messages = chat.get('messages', [])
        if not 0 <= message_index < len(messages):
            return
        self.chat_actions.reveal_message(chat_id, message_index)

    def _focus_graph_message(self, message_index):
        if self.window is None:
            return
        self.window.select_lens("Activity")
        self.window.activity.select_message(message_index)

    def _focus_activity_event(self, event_id):
        if self.window is None:
            return
        self.window.select_lens("Activity")
        self.window.activity.select_event(event_id)

    def _focus_graph_file(self, path):
        if self.window is None:
            return
        self.window.select_lens("Files")
        self.window.changes.focus_path(path)

    def _view_path(self, path, focus_event_id=""):
        """Open a file in File Viewer, or fall back to the OS opener."""
        if callable(self.open_file_viewer):
            server_values = None
            if self.window is not None:
                server_values = getattr(self.window.changes, 'server_values', None)
            self.open_file_viewer(
                path, event_id=focus_event_id,
                chat_id=self._target_chat_id(),
                server_values=server_values)
            return
        self._open_path(path)

    def _open_path(self, path):
        chat = self._target_chat()
        root = Path(chat.get("project_root") or self.current_project_root()
                    or Path.cwd()).resolve()
        candidate = (root / str(path)).resolve()
        try:
            inside = candidate == root or root in candidate.parents
        except (OSError, ValueError, RuntimeError):
            inside = False
        # File cards may carry an absolute path for a change the user explicitly
        # approved outside the project. Relative escapes are still refused.
        recorded_external = Path(str(path)).is_absolute()
        if candidate.is_file() and (inside or recorded_external):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(candidate)))
        else:
            self.toast.show('That file is outside the project or no longer exists.')

    def _open_subagent(self, session_id):
        chat_id = str(self._target_chat_id() or "")
        if chat_id and self.active_chat_id() != chat_id:
            chat = self._chat_by_id(chat_id)
            if chat is not None:
                self.chat_actions.load_chat(chat_id, mark_recent=False)
                self.chat_actions.sync_subagent()
        self.chat_actions.show_subagent(session_id)

    def _export_conversation(self):
        chat = self._target_chat()
        if not chat:
            self.toast.show("There is no chat to export.")
            return
        chat_id = str(chat.get("id") or "")
        if not chat_id or not callable(self.conversation_export):
            self.toast.show("Conversation export is not available.")
            return
        self.conversation_export(chat_id, self.window)

    def _export_graph(self):
        if self.window is None:
            return
        chat = self._target_chat() or {}
        title = str(chat.get('title') or 'chat')
        safe_title = "".join(
            char if char.isalnum() or char in " -_." else "_"
            for char in title).strip() or "chat"
        path, selected = QFileDialog.getSaveFileName(
            self.window,
            "Export visible graph view",
            f"{safe_title}-action-graph.png",
            "PNG image (*.png);;SVG image (*.svg);;PDF document (*.pdf)",
        )
        if not path:
            return
        lower = path.lower()
        if "SVG" in selected and not lower.endswith(".svg"):
            path += ".svg"
        elif "PDF" in selected and not lower.endswith(".pdf"):
            path += ".pdf"
        elif not lower.endswith((".png", ".svg", ".pdf")):
            path += ".png"
        target = Path(path)
        temporary = target.with_name(
            f".{target.stem}.{uuid.uuid4().hex}.tmp{target.suffix}")

        def finish(exported, error=None):
            try:
                if error is not None:
                    raise error
                if not exported:
                    self.toast.show("There is no graph view to export yet.")
                    return
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
                os.replace(temporary, target)
            except (OSError, ValueError) as exc:
                self.toast.show(f"Could not export the action graph: {exc}")
                return
            finally:
                try:
                    if temporary.exists():
                        temporary.unlink()
                except OSError:
                    pass
            self.toast.show(f"Graph view saved to {path}", timeout=6000)

        export_async = getattr(self.window.graph, "export_image_async", None)
        if callable(export_async):
            export_async(str(temporary), finish)
            return
        try:
            exported = self.window.graph.export_image(str(temporary))
        except (OSError, ValueError) as exc:
            finish(False, exc)
            return
        finish(exported, None)

    def _export_report(self):
        chat = self._target_chat()
        if not chat:
            self.toast.show("There is no chat to export.")
            return
        chat_id = str(chat.get('id') or "")
        request_id, request = self.request_for_chat(chat_id)
        snapshot = (self.window.request._source_snapshot() if self.window is not None
                    else self._inspector_request_context(chat_id))
        server_tasks = self._task_state_for_chat(chat)["tasks"]
        subagent_follows = getattr(self.parent, "subagent_follows", {})
        title = str(chat.get('title') or 'chat')
        safe_title = "".join(
            char if char.isalnum() or char in " -_." else "_"
            for char in title).strip() or "chat"
        path, selected = QFileDialog.getSaveFileName(
            self.window,
            "Export Inspect report",
            f"{safe_title}-inspector.md",
            "Markdown (*.md);;JSON (*.json)",
        )
        if not path:
            return
        if "JSON" in selected and not path.lower().endswith(".json"):
            path += ".json"
        elif "Markdown" in selected and not path.lower().endswith(".md"):
            path += ".md"
        try:
            if path.lower().endswith(".json"):
                text = build_json(
                    chat, request=request, request_id=request_id,
                    snapshot=snapshot, redact=self.redact,
                    server_tasks=server_tasks,
                    subagent_follows=subagent_follows)
            else:
                text = build_markdown(
                    chat, request=request, request_id=request_id,
                    snapshot=snapshot, redact=self.redact,
                    server_tasks=server_tasks,
                    subagent_follows=subagent_follows)
            write_private_text(path, text)
        except OSError as exc:
            self.toast.show(
                self.redact(f"Could not export the Inspect report: {exc}"),
                timeout=8000)
            return
        self.toast.show(f"Inspect report saved to {path}", timeout=6000)

    def open_inspector(self, *args, **kwargs):
        """Public feature API for open inspector."""
        return self._open_inspector(*args, **kwargs)

    def toggle_inspector(self, *args, **kwargs):
        """Public feature API for toggle inspector."""
        return self._toggle_inspector(*args, **kwargs)

    def inspector_activity_changed(self, *args, **kwargs):
        """Public feature API for inspector activity changed."""
        return self._inspector_activity_changed(*args, **kwargs)

    def inspector_chat_changed(self, *args, **kwargs):
        """Public feature API for inspector chat changed."""
        return self._inspector_chat_changed(*args, **kwargs)


