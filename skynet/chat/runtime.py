"""Skynet chat request lifecycle, streaming, and approvals."""

import uuid
from collections.abc import Mapping
from copy import deepcopy

from PySide6.QtCore import QTimer

from skynet.chat.command_router import ComposerCommandRouter
from skynet.chat.finalization import ChatFinalizationMixin
from skynet.chat.generation import ChatGenerationMixin
from skynet.chat.inbox import InboxController
from skynet.chat.lifecycle import StopRequested, TurnRecord, TurnRegistry
from skynet.chat.session import ChatSessionRegistry
from skynet.chat.stream import ChatStreamMixin
from skynet.chat.subagent import ChatSubagentMixin
from skynet.chat.submission import ChatSubmissionMixin
from skynet.domain.chat_data import (
    user_message_content,
)
from skynet.domain.injection import pick
from skynet.platform.constants import (
    AGENT_STATE_FILES,
)
from skynet.platform.tasks import spawn
from skynet.providers import OpenCodeClient
from skynet.settings import is_opencode_agent_provider


class ChatRuntimeFeature(
    ChatSubmissionMixin, ChatStreamMixin, ChatFinalizationMixin,
    ChatGenerationMixin, ChatSubagentMixin,
):
    """Coordinate chat requests with injected state, services, and callbacks."""

    def __init__(
        self, host=None, *, parent=None,
        settings=None,
        connections=None,
        chats=None,
        conversations=None,
        requests=None,
        workers=None,
        queue=None,
        recents=None,
        drafts=None,
        context_drafts=None,
        request_for_chat=None,
        active_chat=None,
        chat_context=None,
        selected_profile=None,
        save=None,
        show_toast=None,
        show_status=None,
        finish_generation=None,
        render_chat=None,
        refresh_queue=None,
        render_chat_list=None,
        render_dashboard=None,
        load_chat=None,
        notify_needs_input=None,
        form_requested=None,
        form_updated=None,
        request_phase=None,
        work_changed=None,
        estimate_context=None,
        inspector_changed=None,
        inbox=None,
        inbox_submission_workers=None,
        inbox_event_cache=None,
        turn_registry=None,
        actions=None,
        session_registry=None,
    ):
        self.parent = parent or host
        self.host = host
        self.actions = actions
        self.orchestration_bridge = None
        self.settings = pick(settings, host, "settings", {})
        self.connections = pick(connections, host, "connections", [])
        self.chats = pick(chats, host, "chats", [])
        self.conversations = pick(conversations, host, "conversations", None)
        self.requests = pick(requests, host, "requests", {})
        self.workers = pick(workers, host, "workers", {})
        self.turn_registry = (
            turn_registry if turn_registry is not None else TurnRegistry())
        self.queue = pick(queue, host, "queue", None)
        self.recents = pick(recents, host, "recents", None)
        self.drafts = pick(drafts, host, "_drafts", {})
        self.context_drafts = pick(context_drafts, host, "_context_drafts", {})
        self._bind_callbacks(
            host,
            request_for_chat=request_for_chat,
            active_chat=active_chat,
            chat_context=chat_context,
            selected_profile=selected_profile,
            save=save,
            show_toast=show_toast,
            show_status=show_status,
            finish_generation=finish_generation,
            render_chat=render_chat,
            refresh_queue=refresh_queue,
            render_chat_list=render_chat_list,
            render_dashboard=render_dashboard,
            load_chat=load_chat,
            notify_needs_input=notify_needs_input,
            form_requested=form_requested,
            form_updated=form_updated,
            request_phase=request_phase,
            work_changed=work_changed,
            estimate_context=estimate_context,
            inspector_changed=inspector_changed,
        )
        self.command_router = ComposerCommandRouter(
            status=lambda text, timeout=0: self.show_status(text, timeout),
            show_help=self._show_composer_command_help,
            compact=self._compact_from_command,
        )
        self.sessions = (
            session_registry
            if session_registry is not None
            else getattr(host, "session_registry", None)
        )
        if self.sessions is None:
            self.sessions = ChatSessionRegistry(
                chats=self.chats, requests=self.requests,
                queue=self.queue, conversations=self.conversations)
        elif self.sessions.requests is not self.requests:
            self.sessions.chats = self.chats
            self.sessions.requests = self.requests
            self.sessions.queue = self.queue
            self.sessions.conversations = self.conversations
        self.sessions.set_runtime(self)
        self.inbox = self._make_inbox(
            host, inbox, inbox_submission_workers, inbox_event_cache)

    def _show_composer_command_help(self):
        self.show_toast(self.command_router.help_text(), timeout=10000)

    def _compact_from_command(self, chat, profile, _model):
        """Execute /compact against the active provider."""
        if not isinstance(chat, dict) or chat.get("id") != getattr(
                self.host, "active_chat_id", None):
            return False
        return bool(self._compact_chat())

    def _bind_callbacks(self, host, request_for_chat, active_chat, chat_context,
                        selected_profile, save, show_toast, show_status,
                        finish_generation, render_chat, refresh_queue,
                        render_chat_list, render_dashboard, load_chat,
                        notify_needs_input, form_requested, form_updated,
                        request_phase, work_changed, estimate_context,
                        inspector_changed):
        self.request_for_chat = request_for_chat if request_for_chat is not None else (
            lambda chat_id: host.workspace_feature.request_for_chat(chat_id))
        self.active_chat = active_chat if active_chat is not None else (
            lambda: host.workspace_feature.active_chat())
        self.chat_context = chat_context if chat_context is not None else (
            lambda chat: host.workspace_feature.chat_context(chat))
        self.selected_profile = selected_profile if selected_profile is not None else (
            lambda: host.workspace_feature.selected_profile())
        self.save = save if save is not None else (
            lambda: host.product_feature.save())
        self.show_toast = show_toast if show_toast is not None else (
            lambda *args, **kwargs: host.shell_feature.show_toast(*args, **kwargs))
        self.show_status = show_status if show_status is not None else (
            lambda text, timeout=0: host.statusBar().showMessage(text, timeout))
        self.finish_generation = finish_generation if finish_generation is not None else (
            lambda request_id, outcome: host.generation.finish(request_id, outcome))
        self.render_chat = render_chat or host.chat_page_feature.render_chat
        self.refresh_queue = refresh_queue or host.chat_page_feature.refresh_queue
        self.render_chat_list = render_chat_list or host.product_feature.render_chat_list
        self.render_dashboard = render_dashboard or host.product_feature.render_dashboard_chats
        self.load_chat = load_chat or host.chat_page_feature.load_chat
        self.notify_needs_input = notify_needs_input or host.product_feature.notify_needs_input
        self.form_requested = form_requested or host.product_feature.on_form_requested
        self.form_updated = form_updated or host.product_feature.on_form_updated
        self.request_phase = request_phase or host.product_feature.on_request_phase
        self.work_changed = work_changed or (lambda: None)
        self.estimate_context = estimate_context or host.workspace_feature.estimate_chat_context
        self.inspector_changed = inspector_changed if inspector_changed is not None else (
            lambda: host.product_feature.inspector_activity_changed())

    def _make_inbox(self, host, inbox, inbox_submission_workers,
                    inbox_event_cache):
        def clear_composer():
            speech = getattr(host.chat_page_feature, "speech", None)
            if speech is not None:
                speech.stop(final=False)
            host.chat_page_feature.composer.clear()
        return inbox if inbox is not None else InboxController(
            chats=self.chats, requests=self.requests, conversations=self.conversations,
            settings=self.settings, queue=self.queue, context_drafts=self.context_drafts,
            request_for_chat=self.request_for_chat,
            active_chat_id=lambda: getattr(host, "active_chat_id", None),
            request_text=self._request_text, clear_request_text=self._clear_request_text,
            close_timeline_step=self._close_timeline_step, save=self.save,
            clear_composer=clear_composer,
            render_chat=self.render_chat, refresh_queue=self.refresh_queue,
            render_chat_list=self.render_chat_list,
            render_dashboard=self.render_dashboard,
            start_worker=lambda worker: host.pool.start(worker), show_status=self.show_status,
            dispatch_queued_later=lambda chat_id: QTimer.singleShot(
                0, self.parent, lambda: self._dispatch_queued(chat_id)),
            cancel_message=self._cancel_inbox_message,
            submission_workers=pick(
                inbox_submission_workers, host, "_inbox_submission_workers", {}),
            event_cache=pick(inbox_event_cache, host, "_opencode_inbox_event_cache", {}),
        )

    def send_prompt_for_chat(self, chat_id, text, attachments=None,
                             send_options=None, *, delivery="steer",
                             source_view=None, origin=None):
        """Submit a prompt on behalf of one view using an explicit payload."""
        return self._send_message_for_chat(
            chat_id, text, attachments=attachments,
            send_options=send_options, delivery=delivery,
            source_view=source_view, origin=origin)

    def stop_chat(self, chat_id):
        """Stop the running turn for one conversation, independent of main."""
        request_id, _request = self.request_for_chat(chat_id)
        if not request_id:
            return False
        worker = self.workers.get(request_id) if self.workers else None
        if worker is None:
            return False
        self._turn_event(request_id, StopRequested())
        worker.cancel()
        modes = getattr(self.host, "shell_feature", None)
        if (request_id and modes is not None
                and getattr(self.host, "active_chat_id", None) == str(chat_id)):
            page = getattr(self.host, "chat_page_feature", None)
            if page is not None:
                page.stop_button.setEnabled(False)
                page.stop_button.setToolTip("Stopping…")
        for view in self._view_bindings(chat_id):
            handler = getattr(view, "on_stop_requested", None)
            if callable(handler):
                try:
                    handler(request_id)
                except RuntimeError:
                    pass
        return True

    def compact_chat_for_chat(self, chat_id):
        """Compact one conversation without consulting main's selection."""
        return self._compact_chat_for_chat(chat_id)

    def set_chat_model(self, chat_id, connection_id, model):
        """Update one conversation's provider/model and notify every view."""
        return self._set_chat_model_for_chat(chat_id, connection_id, model)

    def set_chat_project(self, chat_id, project_root):
        """Update one conversation's project root and notify every view."""
        return self._set_chat_project_for_chat(chat_id, project_root)

    def _chat_by_id(self, chat_id):
        return next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and str(chat.get("id")) == str(chat_id)),
            None)

    def _set_chat_model_for_chat(self, chat_id, connection_id, model):
        chat = self._chat_by_id(chat_id)
        if chat is None:
            return False
        profile = next(
            (item for item in self.connections
             if item.get("id") == connection_id), None)
        if profile is None:
            return False
        self.conversations.set_model(
            chat_id, profile["id"], str(model or ""),
            profile.get("name", "Connection"), clear_subagents=False)
        self._publish_session(
            chat_id, "chat_metadata_changed",
            connection_id=profile["id"],
            connection_name=profile.get("name", "Connection"),
            model=str(model or ""))
        self.save()
        return True

    def _set_chat_project_for_chat(self, chat_id, project_root):
        chat = self._chat_by_id(chat_id)
        if chat is None:
            return False
        root = str(project_root or "")
        if root:
            try:
                from pathlib import Path
                root = str(Path(root).expanduser().resolve())
            except (OSError, ValueError):
                root = str(project_root or "")
        self.conversations.set_project(chat_id, root)
        roots = self.settings.get("recent_project_roots")
        if not isinstance(roots, list):
            roots = []
            self.settings["recent_project_roots"] = roots
        if root and root not in roots:
            roots.insert(0, root)
            del roots[32:]
        self._publish_session(
            chat_id, "chat_metadata_changed", project_root=root)
        if getattr(self.host, "active_chat_id", None) == str(chat_id):
            try:
                self.host.workspace_feature.refresh_project_choices(root)
                self.actions.sync_written_files_feed()
            except (AttributeError, RuntimeError):
                pass
        self.save()
        return True

    def _ensure_turn(self, request_id):
        record = self.turn_registry.get(request_id)
        if record is not None:
            return record
        request = self.requests.get(request_id)
        if request is None:
            return None
        record = request if isinstance(request, TurnRecord) else TurnRecord.from_request(
            request_id, request)
        self.turn_registry.add(record)
        return record

    def _turn_event(self, request_id, event):
        """Advance the shadow lifecycle record without affecting request dicts."""
        if self._ensure_turn(request_id) is None:
            return None
        return self.turn_registry.dispatch(request_id, event)

    def notify_work_changed(self):
        """Public feature API: signal that runnable agent work changed."""
        self.work_changed()

    def connect_session_worker(self, worker, finished, stopped):
        """Bind watch events to their runtime and Product owners."""
        for signal, callback in (
            (worker.signals.content, self._on_content),
            (worker.signals.thinking, self._on_thinking),
            (worker.signals.tool_event, self._on_tool_event),
            (worker.signals.subagent_event, self._on_subagent_event),
            (worker.signals.approval_requested, self._on_tool_approval_requested),
            (worker.signals.form_requested, self.form_requested),
            (worker.signals.form_updated, self.form_updated),
            (worker.signals.phase, self.request_phase),
            (worker.signals.compaction_event, self._on_session_compaction),
            (worker.signals.step, self._on_request_step),
            (worker.signals.metrics, self._on_metrics),
            (worker.signals.inbox_event, self._on_opencode_inbox_event),
            (worker.signals.inbox_snapshot, self._on_opencode_inbox_snapshot),
            (worker.signals.finished, finished),
            (worker.signals.stopped, stopped),
            (worker.signals.failed, self._on_chat_failed),
        ):
            signal.connect(callback)

    def activate_session(self):
        self._set_generation_active()

    def finish_session(self, request_id):
        self._on_chat_finished(request_id)

    def stop_session(self, request_id):
        request = self.requests.get(request_id)
        if request and request.get('kind') == 'watch':
            content = (self._request_text(request)
                       or self._request_text(request, 'thinking')
                       or request.get('tool_events'))
            self._finalize_generation(request_id, status='disconnected',
                                      error='Stopped following; server work may continue.' if content else '')
            self._set_request_idle()
            self.show_status('Stopped following', 4000)
            return
        self._on_chat_stopped(request_id)

    def _on_metrics(self, request_id, metrics):
        request = self.requests.get(request_id)
        if request:
            updated = dict(metrics)
            if "context_tokens" not in updated:
                seeded = request.get("context_seed_tokens")
                if isinstance(seeded, int) and not isinstance(seeded, bool) and seeded >= 0:
                    updated["context_tokens"] = seeded
            reported = updated.get('context_tokens')
            if reported is not None and reported != request.get('metrics', {}).get('context_tokens'):
                request['context_observed_chars'] = request.get(
                    'observed_stream_chars',
                    self._request_text_length(request)
                    + self._request_text_length(request, 'thinking'))
            request['metrics'] = updated
            self._refresh_response_activity(request)

    def _retry_response(self, chat_id, message_index):
        host = self.host
        source = next((chat for chat in self.chats if chat['id'] == chat_id), None)
        if (not source or not 0 <= message_index < len(source['messages'])
                or self.request_for_chat(chat_id)[0] or self.queue.has(chat_id)):
            return
        user_index = next((i for i in range(message_index - 1, -1, -1)
                           if source['messages'][i].get('role') == 'user'), None)
        if user_index is None:
            return
        connection_id, model = self.chat_context(source)
        message = source['messages'][user_index]
        # Explicit resends use the same submission path while leaving the composer draft intact.
        self._send_message(queued={
            'chat_id': chat_id, 'text': message.get('content', ''),
            'files': deepcopy(message.get('context_files', [])),
            'connection_id': connection_id, 'model': model,
            'thinking': host.chat_page_feature.thinking_check.isChecked()})


    @staticmethod
    def _request_text(request, key="content"):
        """Materialize streamed text without quadratic dict ``+=`` copies."""
        if isinstance(request, TurnRecord):
            return request.text(key)
        if not isinstance(request, Mapping):
            return ""
        parts = request.get(key + "_parts")
        if not isinstance(parts, list):
            value = request.get(key)
            return value if isinstance(value, str) else ""
        if request.get(key + "_dirty", True):
            value = "".join(parts)
            request[key] = value
            request[key + "_dirty"] = False
        value = request.get(key)
        return value if isinstance(value, str) else ""

    @staticmethod
    def _request_text_length(request, key="content"):
        """Return the streamed length without joining the buffered parts."""
        if isinstance(request, TurnRecord):
            return len(request.thinking if key == "thinking" else request.content)
        if not isinstance(request, Mapping):
            return 0
        length = request.get(key + "_length")
        if isinstance(length, int) and not isinstance(length, bool) and length >= 0:
            return length
        value = request.get(key)
        return len(value) if isinstance(value, str) else 0

    @classmethod
    def _append_request_text(cls, request, key, text):
        if not text:
            return
        if isinstance(request, TurnRecord):
            request.append_text(key, text)
            return
        parts = request.get(key + "_parts")
        if not isinstance(parts, list):
            parts = []
            existing = request.get(key)
            if isinstance(existing, str) and existing:
                parts.append(existing)
            request[key + "_length"] = len(existing) if isinstance(existing, str) else 0
        parts.append(text)
        if request.get(key + "_parts") is not parts:
            request[key + "_parts"] = parts
        request[key + "_length"] = request.get(key + "_length", 0) + len(text)
        request[key + "_dirty"] = True

    @staticmethod
    def _clear_request_text(request, key):
        request[key] = ""
        request.pop(key + "_parts", None)
        request.pop(key + "_dirty", None)
        request.pop(key + "_length", None)

    @staticmethod
    def _last_context_tokens(chat):
        """Return the most recent saved context count for a conversation."""
        messages = chat.get("messages", [])
        window = getattr(messages, "window", None)
        if callable(window):
            total = len(messages)
            messages = window(max(0, total - 64), total)
        for message in reversed(messages):
            if not isinstance(message, dict):
                continue
            metrics = message.get("metrics")
            if isinstance(metrics, dict):
                value = metrics.get("context_tokens")
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    return value
            value = message.get("context_estimate_tokens")
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return None

    def _messages_for_request(self, chat):
        profile = next((item for item in self.connections if item.get("id") == chat.get("connection_id")), None)
        if is_opencode_agent_provider(profile):
            latest = next((item for item in reversed(chat.get("messages", []))
                           if item.get("role") == "user"), None)
            return [{"role": "user", "content": user_message_content(latest)}] if latest else []
        messages = []
        system_prompt = self._system_prompt_for_model(chat.get("connection_id", ""), chat.get("model", ""))
        if system_prompt or self.actions.model_default_disabled(chat.get("connection_id", ""), chat.get("model", "")):
            messages.append({"role": "system", "content": system_prompt})
        for item in chat.get("messages", []):
            if item.get("role") in ("system", "developer", "compaction"):
                continue
            trace = item.get("protocol_messages")
            if item.get("role") == "assistant" and isinstance(trace, list) and trace:
                messages.extend(deepcopy([entry for entry in trace
                                          if entry.get("role") not in ("system", "developer")]))
            else:
                messages.append({"role": item["role"], "content": user_message_content(item) if item["role"] == "user" else item.get("content", "")})
        return messages

    def _system_prompt_for_model(self, _connection_id, _model):
        profile = next((item for item in self.connections if item.get("id") == _connection_id), None)
        if not profile or profile.get("location") != "local" or is_opencode_agent_provider(profile):
            return ""
        selected_id = self.settings.get("default_system_prompt_id", "")
        selected = next((prompt for prompt in self.settings.get("system_prompts", [])
                         if selected_id and prompt.get("id") == selected_id), None)
        configured = profile.get("model_settings", {}).get(_model, {})
        content = str(configured.get("system_prompt", (selected or {}).get("content", ""))).strip()
        sections = [content] if content else []
        # State files require an explicit per-file opt-in and a local connection.
        if profile and profile.get("location") == "local":
            enabled = self.settings.get("agent_state_enabled", {})
            state = self.settings.get("agent_state_files", {})
            for filename, _description, _default in AGENT_STATE_FILES:
                content = str(state.get(filename, "")).strip()
                if enabled.get(filename) is True and content:
                    sections.append(f"# {filename}\n{content}")
        return "\n\n".join(sections)


    # -- Subagent sidecar state --------------------------------------

    @staticmethod
    def _subagent_summary(state):
        summary = {key: state.get(key) for key in (
            'id', 'parent_call_id', 'title', 'agent', 'model', 'status',
            'started', 'finished', 'truncated')}
        if state.get('error'):
            summary['error'] = state['error']
        return summary

    def _persist_subagents(self, chat_id, states=None):
        host = self.host
        if not isinstance(chat_id, str) or not chat_id:
            return
        chat = next((item for item in self.chats if item.get('id') == chat_id),
                    None)
        if chat is None:
            return
        merged = {}
        follows = getattr(host, 'subagent_follows', {})
        for source in (chat.get('subagents') or {}, states or {},
                       follows.get(chat_id) or {}):
            if not isinstance(source, dict):
                continue
            for session_id, state in source.items():
                if isinstance(session_id, str) and isinstance(state, dict):
                    merged[session_id] = self._subagent_summary(state)
        self.conversations.set_subagents(chat_id, merged)
        save = self.save
        if callable(save):
            save()

    def _start_subagent_follow(self, chat_id, connection_id, children):
        host = self.host
        if host.closing or not isinstance(chat_id, str) or not chat_id:
            return
        profile = next((item for item in self.connections
                        if item.get('id') == connection_id), None)
        if profile is None or not is_opencode_agent_provider(profile):
            return
        chat = next((item for item in self.chats if item.get('id') == chat_id),
                    None)
        if chat is None:
            return
        parent_session_id = chat.get('opencode_session_id', '')
        project_root = chat.get('project_root', '')
        follower_id = str(uuid.uuid4())
        from skynet.providers import SubagentFollowWorker
        proxy_url = str(self.settings.get('proxy_url', ''))
        worker = SubagentFollowWorker(profile, chat_id, parent_session_id,
                                      children, follower_id=follower_id,
                                      project_root=project_root,
                                      proxy_url=proxy_url)
        worker.signals.subagent_event.connect(self._on_subagent_follow_event)
        worker.signals.finished.connect(self._on_subagent_follow_finished)
        host.subagent_followers[follower_id] = worker
        self.notify_work_changed()
        states = host.subagent_follows.setdefault(chat_id, {})
        for child in children:
            session_id = child.get('id') if isinstance(child, dict) else ''
            if not isinstance(session_id, str) or not session_id:
                continue
            state = states.setdefault(session_id,
                                      self._new_subagent_state(session_id))
            for key, value in child.items():
                if value is not None:
                    state[key] = value
        pool = getattr(host, 'subagent_pool', None) or host.pool
        pool.start(worker)

    def _on_subagent_follow_finished(self, follower_id):
        host = self.host
        worker = host.subagent_followers.pop(follower_id, None)
        if worker is None:
            return
        self.notify_work_changed()
        chat_id = getattr(worker, 'chat_id', '')
        if chat_id:
            self._persist_subagents(chat_id)

    def _cancel_subagent_follows(self, chat_id):
        host = self.host
        host.subagent_follows.pop(chat_id, None)
        removed = False
        for follower_id, worker in list(
                getattr(host, 'subagent_followers', {}).items()):
            if getattr(worker, 'chat_id', '') == chat_id:
                worker.cancel()
                host.subagent_followers.pop(follower_id, None)
                removed = True
        if removed:
            self.notify_work_changed()

    def _interrupt_subagent(self, session_id):
        host = self.host
        if not isinstance(session_id, str) or not session_id:
            return
        chat = self.active_chat()
        _request_id, request = self.request_for_chat(host.active_chat_id)
        connection_id = (request.get('connection_id') if request
                         else (chat or {}).get('connection_id', ''))
        profile = next((item for item in self.connections
                        if item.get('id') == connection_id), None)
        if profile is None:
            profile = self.selected_profile()
        if not profile or not is_opencode_agent_provider(profile):
            return

        proxy_url = str(self.settings.get('proxy_url', ''))

        def work():
            try:
                OpenCodeClient(
                    profile.get('url', ''),
                    profile.get('api_key', ''),
                    proxy_url=proxy_url,
                ).interrupt(session_id)
            except Exception:  # noqa: S110,BLE001 - intentional best-effort
                # Best-effort server interrupt; the overlay remains usable.
                pass
        spawn(work, name="skynet-subagent-interrupt")
        self.show_status('Interrupt requested for subagent…', 4000)

    def _on_opencode_session(self, request_id, session_id):
        host = self.host
        request = self.requests.get(request_id)
        if not request:
            return
        chat = next((item for item in self.chats if item["id"] == request.get("chat_id")), None)
        if chat is not None:
            self.conversations.set_session(chat["id"], session_id)
            self.save()
            if host.active_chat_id == chat['id']:
                self._set_generation_active()
            self.render_dashboard()

    def _on_protocol_update(self, request_id, messages):
        request = self.requests.get(request_id)
        if request:
            request["protocol_messages"] = messages

    def _on_request_context(self, request_id, context):
        host = self.host
        request = self.requests.get(request_id)
        if request is None or not isinstance(context, dict):
            return
        snapshot = deepcopy(context)
        request['request_context'] = snapshot
        self.conversations.update(
            request['chat_id'], last_request_context=deepcopy(snapshot))
        if self.conversations.find(request['chat_id']) is not None:
            schedule = host.product_feature.schedule_save
            if callable(schedule):
                schedule(1000)
            else:
                self.save()
        self.inspector_changed()

    def messages_for_request(self, *args, **kwargs):
        """Public feature API for messages for request."""
        return self._messages_for_request(*args, **kwargs)

    def last_context_tokens(self, *args, **kwargs):
        """Public feature API for last context tokens."""
        return self._last_context_tokens(*args, **kwargs)

    def request_text(self, *args, **kwargs):
        """Public feature API for request text."""
        return self._request_text(*args, **kwargs)

    def finalize_subagents(self, *args, **kwargs):
        """Public feature API for finalize subagents."""
        return self._finalize_subagents(*args, **kwargs)

    def finalize_execution_steps(self, *args, **kwargs):
        """Public feature API for finalize execution steps."""
        return self._finalize_execution_steps(*args, **kwargs)

    def refresh_response_activity(self, *args, **kwargs):
        """Public feature API for refresh response activity."""
        return self._refresh_response_activity(*args, **kwargs)

    def dispatch_queued(self, *args, **kwargs):
        """Public feature API for dispatch queued."""
        return self._dispatch_queued(*args, **kwargs)

    def complete_compaction(self, *args, **kwargs):
        """Public feature API for complete compaction."""
        return self._complete_compaction(*args, **kwargs)

    def fail_compaction(self, *args, **kwargs):
        """Public feature API for fail compaction."""
        return self._fail_compaction(*args, **kwargs)

    def flush_stream_updates(self, *args, **kwargs):
        """Public feature API for flush stream updates."""
        return self._flush_stream_updates(*args, **kwargs)

    @property
    def cancel_subagent_follows(self):
        return self._cancel_subagent_follows

    @cancel_subagent_follows.setter
    def cancel_subagent_follows(self, value):
        self._cancel_subagent_follows = value

    def always_allow_inline(self, *args, **kwargs):
        """Public feature API for always allow inline."""
        return self._always_allow_inline(*args, **kwargs)

    def apply_context_tracker(self, *args, **kwargs):
        """Public feature API for apply context tracker."""
        return self._apply_context_tracker(*args, **kwargs)

    def cancel_inbox_message(self, *args, **kwargs):
        """Public feature API for cancel inbox message."""
        return self._cancel_inbox_message(*args, **kwargs)

    def compact_chat(self, *args, **kwargs):
        """Public feature API for compact chat."""
        return self._compact_chat(*args, **kwargs)

    def dashboard_submit_prompt(self, *args, **kwargs):
        """Public feature API for dashboard submit prompt."""
        return self._dashboard_submit_prompt(*args, **kwargs)

    def interrupt_subagent(self, *args, **kwargs):
        """Public feature API for interrupt subagent."""
        return self._interrupt_subagent(*args, **kwargs)

    def open_chat_file_change(self, *args, **kwargs):
        """Public feature API for open chat file change."""
        return self._open_chat_file_change(*args, **kwargs)

    def queue_composer_message(self, *args, **kwargs):
        """Public feature API for queue composer message."""
        return self._queue_composer_message(*args, **kwargs)

    def remember_written_files_expansion(self, *args, **kwargs):
        """Public feature API for remember written files expansion."""
        return self._remember_written_files_expansion(*args, **kwargs)

    def resolve_inline_approval(self, *args, **kwargs):
        """Public feature API for resolve inline approval."""
        return self._resolve_inline_approval(*args, **kwargs)

    def retry_response(self, *args, **kwargs):
        """Public feature API for retry response."""
        return self._retry_response(*args, **kwargs)

    def send_message(self, *args, **kwargs):
        """Public feature API for send message."""
        return self._send_message(*args, **kwargs)

    def set_generation_active(self, *args, **kwargs):
        """Public feature API for set generation active."""
        return self._set_generation_active(*args, **kwargs)

    def stop_generation(self, *args, **kwargs):
        """Public feature API for stop generation."""
        return self._stop_generation(*args, **kwargs)

    def sync_subagent_overlay(self, *args, **kwargs):
        """Public feature API for sync subagent overlay."""
        return self._sync_subagent_overlay(*args, **kwargs)

    def sync_written_files_feed(self, *args, **kwargs):
        """Public feature API for sync written files feed."""
        return self._sync_written_files_feed(*args, **kwargs)

    def context_usage_values(self, *args, **kwargs):
        """Public feature API for context usage values."""
        return self._context_usage_values(*args, **kwargs)

    def finalize_live_card(self, *args, **kwargs):
        """Public feature API for finalize live card."""
        return self._finalize_live_card(*args, **kwargs)

    def forget_written_files_chat(self, *args, **kwargs):
        """Public feature API for forget written files chat."""
        return self._forget_written_files_chat(*args, **kwargs)

    def replace_live_card(self, *args, **kwargs):
        """Public feature API for replace live card."""
        return self._replace_live_card(*args, **kwargs)

    def response_activity(self, *args, **kwargs):
        """Public feature API for response activity."""
        return self._response_activity(*args, **kwargs)




