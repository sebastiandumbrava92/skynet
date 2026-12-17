"""Skynet chat page construction and message rendering."""

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QTextCursor

from skynet.chat import is_pending_queue_message
from skynet.domain.injection import pick
from skynet.settings import normalize_turn_minimap_style
from skynet.storage import StorageError
from skynet.ui.chat.adapters import (
    HostChatPageActions,
    HostComposerSurface,
    HostConversationSearchSurface,
    HostMessageViewSurface,
    HostPaginationSurface,
)
from skynet.ui.chat.builder import ChatPageBuilderMixin
from skynet.ui.chat.composer import ComposerFeature
from skynet.ui.chat.memory import ChatMemoryMixin
from skynet.ui.chat.message_view import MessageViewFeature
from skynet.ui.chat.messages import ChatMessagesMixin
from skynet.ui.chat.pagination import PaginationFeature
from skynet.ui.chat.pinned_header import ChatPinnedHeaderMixin
from skynet.ui.chat.public_api import ChatPagePublicApiMixin
from skynet.ui.chat.render import ChatRenderMixin
from skynet.ui.chat.reveal import ChatRevealAdapter
from skynet.ui.chat.scroll import ChatScrollMixin
from skynet.ui.chat.search import ConversationSearchFeature
from skynet.ui.chat.speech import SpeechController
from skynet.ui.chat.state import ChatState
from skynet.ui.chat.turn import ChatTurnMixin
from skynet.ui.chat.turn_navigation import ChatTurnNavigationMixin

# Keep the newest cards fully formatted so the visible conversation is ready
# on the first frame; older cards format in small GUI-thread batches.
DEFERRED_VISIBLE_CARDS = 2
DEFERRED_CONTENT_BATCH = 1
OLDER_MESSAGE_BATCH = 12
CHAT_SURFACE_KEYS = frozenset({
    "chat_show_written_files",
    "chat_written_files_start_collapsed",
    "chat_show_subagents",
    "chat_subagents_start_collapsed",
    "chat_show_turn_minimap",
    "chat_turn_minimap_style",
    "composer_context_placement",
    "composer_typing_glow",
    "composer_glow_style",
})
COMPOSER_GLOW_KEYS = frozenset({
    "composer_typing_glow",
    "composer_glow_style",
})
SPEECH_KEYS = frozenset({"speech_enabled"})
CHAT_TRANSCRIPT_KEYS = frozenset({
    "chat_hide_thinking",
    "chat_hide_tool_calls",
    "chat_hide_shell_commands",
    "chat_hide_turn_summary",
    "chat_truncate_prompts",
    "chat_collapse_work",
    "chat_summarize_actions",
    "chat_summarize_include_thinking",
})
CHAT_MEMORY_KEYS = frozenset({
    "chat_transcript_cache_size",
    "chat_view_cache_size",
    "chat_initial_messages",
    "chat_release_when_hidden",
})



class ChatPageFeature(
        ChatTurnMixin, ChatMessagesMixin, ChatRenderMixin, ChatScrollMixin,
        ChatPinnedHeaderMixin, ChatPageBuilderMixin, ChatMemoryMixin,
        ChatTurnNavigationMixin, ChatPagePublicApiMixin):
    """Explicit chatpage feature; the window is the host."""

    def __init__(
        self, host: ChatState | None = None, *, parent=None, actions=None,
        search_surface=None, pagination_surface=None,
        composer_surface=None, message_surface=None,
        settings=None,
        settings_service=None,
        connections=None,
        chats=None,
        requests=None,
        queue=None,
        recents=None,
        drafts=None,
        context_drafts=None,
        event_expansion=None,
        request_for_chat=None,
        active_chat=None,
        chat_context=None,
        selected_profile=None,
        current_project_root=None,
        save=None,
        show_toast=None,
        motion=None,
        start_worker=None,
    ):
        self.parent = parent or host
        self.host = host
        self.actions = actions or HostChatPageActions(host)
        # Transcript and scroll state is owned by the chat page; consumers
        # reach it through this feature rather than through the window.
        self._init_chat_state()
        self.settings = pick(settings, host, "settings", {})
        # A stored "collapsed" choice is only meaningful while the global
        # start-collapsed default is enabled. When the default is off, stale
        # per-chat choices from an earlier run must not keep panels collapsed
        # after a restart.
        self._discard_collapsed_written_files_overrides()
        self.settings_service = pick(settings_service, host, "settings_service")
        self.connections = pick(connections, host, "connections", [])
        self.chats = pick(chats, host, "chats", [])
        self.requests = pick(requests, host, "requests", {})
        self.queue = pick(queue, host, "queue", None)
        self.recents = pick(recents, host, "recents", None)
        self.drafts = pick(drafts, host, "_drafts", {})
        self.context_drafts = pick(context_drafts, host, "_context_drafts", {})
        self.event_expansion = pick(event_expansion, host, "_event_expansion", {})
        self.motion = motion
        self.reveal = ChatRevealAdapter(motion) if motion is not None else None
        self.request_for_chat = request_for_chat or (
            host.request_for_chat if host is not None else None)
        self.active_chat = active_chat or (
            host.active_chat if host is not None else None)
        self.chat_context = chat_context or (
            host.chat_context if host is not None else None)
        self.selected_profile = selected_profile or (
            host.selected_profile if host is not None else None)
        self.save = save or (host.save if host is not None else None)
        self.show_toast = show_toast or (
            host.show_toast if host is not None else None)
        self.current_project_root = current_project_root or (
            host.current_project_root if host is not None else None)
        self.search = ConversationSearchFeature(
            search_surface or HostConversationSearchSurface(host), active_chat=self.active_chat)
        self.pagination = PaginationFeature(
            pagination_surface or HostPaginationSurface(host), active_chat=self.active_chat)
        self.composer_view = ComposerFeature(
            composer_surface or HostComposerSurface(host),
            settings=self.settings, settings_service=self.settings_service,
            context_drafts=self.context_drafts, request_for_chat=self.request_for_chat,
            current_project_root=self.current_project_root, save=self.save,
            show_toast=self.show_toast)
        self.speech = SpeechController(
            settings=self.settings,
            settings_service=self.settings_service,
            connections=self.connections,
            start_worker=start_worker,
            show_toast=self.show_toast,
            parent=self.parent if isinstance(self.parent, QObject) else None,
        )
        self.message_view = MessageViewFeature(
            message_surface or HostMessageViewSurface(host), chats=self.chats,
            connections=self.connections, requests=self.requests,
            event_expansion=self.event_expansion, reveal=self.reveal,
            settings=self.settings)
        self._view_cache: OrderedDict[str, dict] = OrderedDict()
        self._main_session_binding = None

    def _sync_session_view(self):
        """Keep main's active chat registered as one session subscriber."""
        host = self.host
        if getattr(host, "is_mirror", False):
            return
        registry = getattr(host, "session_registry", None)
        if registry is None:
            window = getattr(host, "window", None)
            registry = getattr(window, "session_registry", None)
        if registry is None:
            return
        chat_id = getattr(host, "active_chat_id", None)
        if self._main_session_binding is None:
            from skynet.ui.chat.mirror import MainChatViewBinding
            self._main_session_binding = MainChatViewBinding(self)
        binding = self._main_session_binding
        if (binding.chat_id == chat_id
                and (not chat_id or any(
                    view is binding for view in registry.views_for(chat_id)))):
            return
        if binding.chat_id is not None:
            registry.unregister_view(binding)
        binding.chat_id = chat_id
        if chat_id:
            registry.register_view(chat_id, binding)

    def _chat_surface_setting_changed(self, domain, key):
        if key in CHAT_SURFACE_KEYS:
            self._apply_chat_surface_settings(changed_key=key)
        if key in CHAT_TRANSCRIPT_KEYS and getattr(
                self, "chat_scroll", None) is not None:
            overlay = getattr(self, "subagent_overlay", None)
            if overlay is not None:
                overlay.set_settings(self.settings)
            self._render_chat()
        if key in CHAT_MEMORY_KEYS:
            self._apply_memory_setting(key)
        if key in SPEECH_KEYS:
            self.speech.sync_enabled()

    def _toggle_speech(self):
        """Toggle dictation from the composer button or shortcut."""
        self.speech.toggle()

    def _toggle_mirror_glyph(self, *_args):
        chat_id = getattr(self.host, "active_chat_id", None)
        handler = getattr(self.actions, "toggle_mirror", None)
        if callable(handler):
            handler(chat_id)
        self._refresh_mirror_glyph()

    def _refresh_mirror_glyph(self):
        glyph = getattr(self, "mirror_glyph", None)
        if glyph is None:
            return
        chat_id = getattr(self.host, "active_chat_id", None)
        state = None
        handler = getattr(self.actions, "mirror_state", None)
        if callable(handler):
            try:
                state = handler(chat_id)
            except (AttributeError, RuntimeError):
                state = None
        if isinstance(state, tuple) and len(state) == 2:
            visible, active = state
        elif state is not None:
            visible, active = bool(state), bool(state)
        else:
            visible, active = False, False
        shell = getattr(self.host, "shell_feature", None)
        on_chat_page = getattr(shell, "current_page", "Chat") == "Chat"
        glyph.set_state(
            visible=bool(visible and chat_id and on_chat_page),
            has_mirror=bool(active))

    def set_speech_page_active(self, active):
        """Enable dictation shortcut only while the Chat page is active."""
        self.speech.set_page_active(bool(active))

    def prepare_local_speech_model(
        self,
        model,
        *,
        on_status=None,
        on_progress=None,
        on_done=None,
        on_cancelled=None,
    ):
        """Public API for the Settings page to prepare a local Whisper model."""
        return self.speech.prepare_local_model(
            model,
            on_status=on_status,
            on_progress=on_progress,
            on_done=on_done,
            on_cancelled=on_cancelled,
        )

    def cancel_local_speech_model(self):
        """Public API for the Settings page to interrupt a model download."""
        return self.speech.cancel_local_model()

    def delete_local_speech_model(self, model, *, on_done=None):
        """Public API for the Settings page to delete a cached Whisper model."""
        return self.speech.delete_local_model(model, on_done=on_done)

    def _apply_memory_setting(self, key):
        """Apply a memory preference changed outside the Settings widgets."""
        if key == "chat_view_cache_size":
            self.trim_view_cache()
        elif key == "chat_transcript_cache_size":
            self.schedule_transcript_trim()

    def _discard_collapsed_written_files_overrides(self):
        """Drop per-chat collapse choices when the default is expanded."""
        if self.settings.get("chat_written_files_start_collapsed", False):
            return False
        preferences = self.settings.get("written_files_panels")
        if not isinstance(preferences, dict):
            return False
        collapsed = [chat_id for chat_id, expanded in preferences.items()
                     if expanded is False]
        for chat_id in collapsed:
            preferences.pop(chat_id, None)
        return bool(collapsed)

    def _apply_chat_surface_settings(self, changed_key=None):
        """Apply the chat margin preferences to the live overlay widgets."""
        host = self.host
        if changed_key == "chat_written_files_start_collapsed":
            self._discard_collapsed_written_files_overrides()
        if changed_key == "composer_context_placement":
            self._apply_composer_context_placement()
        if changed_key is None or changed_key in COMPOSER_GLOW_KEYS:
            self._apply_composer_glow_settings()
        minimap = getattr(self, "turn_minimap", None)
        if minimap is not None:
            minimap.set_surface_enabled(
                bool(self.settings.get("chat_show_turn_minimap", True)))
            minimap.set_style(normalize_turn_minimap_style(
                self.settings.get("chat_turn_minimap_style", "spine")))
            self._sync_turn_minimap_inset()
        overlay = getattr(self, "subagent_overlay", None)
        if overlay is not None:
            overlay.set_surface_enabled(
                bool(self.settings.get("chat_show_subagents", True)))
            overlay.set_settings(self.settings)
        runtime = getattr(host, "chat_runtime_feature", None)
        sync_overlay = getattr(self.actions, "sync_subagent_overlay", None)
        if callable(sync_overlay):
            sync_overlay()
        elif runtime is not None:
            runtime._sync_subagent_overlay()
        sync_files = getattr(self.actions, "sync_written_files_feed", None)
        if callable(sync_files):
            sync_files()
        elif runtime is not None:
            runtime._sync_written_files_feed()
        if changed_key == "chat_written_files_start_collapsed":
            self._apply_written_files_start_collapsed(runtime)

    def _apply_composer_glow_settings(self):
        """Apply the selected typing and submit glow to the live composer."""
        shell = getattr(self, "composer_shell", None)
        if shell is None:
            return
        enabled = bool(self.settings.get("composer_typing_glow", True))
        style = str(
            self.settings.get("composer_glow_style", "perimeter") or "perimeter"
        ).lower()
        shell.set_glow_style(style if enabled else "off")

    def _apply_written_files_start_collapsed(self, runtime):
        """Preview a start-collapsed change on the live files panel."""
        panel = getattr(self, "written_files_panel", None)
        if panel is None:
            return
        chat_id = getattr(self.host, "active_chat_id", "")
        preferences = self.settings.get("written_files_panels")
        preferences = preferences if isinstance(preferences, dict) else {}
        if chat_id in preferences:
            # A manual choice for this chat still takes precedence.
            return
        collapsed = bool(self.settings.get(
            "chat_written_files_start_collapsed", False))
        expanded = bool(panel.entries()) and not collapsed
        has_room = getattr(runtime, "_written_files_has_room", None)
        if expanded and callable(has_room):
            expanded = bool(has_room())
        panel.set_expanded(expanded)
        panel.reposition()

    def _pending_inbox_queue(self):
        host = self.host
        chat = next((item for item in self.chats
                     if item.get('id') == host.active_chat_id), None)
        if not chat:
            return []
        return [message for message in self._recent_messages(
                    chat.get('messages', ()))
                if is_pending_queue_message(message)]

    def _refresh_queue(self):
        host = self.host
        panel = getattr(host, 'queue_panel', None)
        if panel is None:
            return
        chat_id = host.active_chat_id
        local_rows = [
            {
                'text': str(item.get('text', '')),
                'meta': self._queue_item_meta(item),
            }
            for item in self.queue.items(chat_id)
        ]
        inbox_rows = [
            {
                'text': str(message.get('content', '')),
                'meta': ('steer' if message.get('inbox_delivery') == 'steer'
                         else 'queue'),
                'message': message,
            }
            for message in self._pending_inbox_queue()
        ]
        running = bool(self.request_for_chat(chat_id)[0])
        panel.set_items(
            chat_id, local_rows, inbox_rows, running=running)

    def _queue_item_meta(self, item):
        """Return the quiet target hint shown beside a queued prompt."""
        parts = []
        model = str(item.get('model') or '').strip()
        if model:
            parts.append(model)
        project = str(item.get('project_root') or '').strip()
        if project:
            parts.append(Path(project).name or project)
        files = item.get('files') or ()
        if files:
            count = len(files)
            parts.append(f"{count} file{'s' if count != 1 else ''}")
        return ' · '.join(parts)

    def _remove_queued_item(self, index):
        chat_id = self.host.active_chat_id
        if self.queue.remove_at(chat_id, index) is None:
            return
        remaining = len(self.queue.items(chat_id))
        self.queue_panel.focus_local(min(index, remaining - 1) if remaining else None)
        self._refresh_queue()
        self.save()

    def _move_queued_item(self, source, target):
        chat_id = self.host.active_chat_id
        if target >= len(self.queue.items(chat_id)):
            return
        moved = self.queue.move_to(chat_id, source, target)
        if moved == source:
            return
        self.queue_panel.focus_local(moved)
        self._refresh_queue()
        self.save()

    def _edit_queued_item(self, index):
        host = self.host
        chat_id = host.active_chat_id
        queue = self.queue.items(chat_id)
        if not 0 <= index < len(queue):
            return
        item = queue[index]
        text = str(item.get('text', ''))
        files = [dict(file) for file in (item.get('files') or ())
                 if isinstance(file, dict)]
        self.queue.remove_at(chat_id, index)
        self.speech.stop(final=False)
        current = self.composer.toPlainText()
        merged = current.rstrip() + "\n\n" + text if current.strip() else text
        self.composer.setPlainText(merged)
        self.composer.moveCursor(QTextCursor.MoveOperation.End)
        self.drafts[chat_id] = merged
        if files:
            existing = [dict(file) for file in self.context_drafts.get(chat_id, ())
                        if isinstance(file, dict)]
            known = {file.get('path') for file in existing}
            self.context_drafts[chat_id] = existing + [
                file for file in files if file.get('path') not in known]
            self._refresh_attachment_chips(
                active=bool(self.request_for_chat(chat_id)[0]))
        self._update_composer_meta()
        self._refresh_queue()
        self.save()
        self.composer.setFocus()
        self.show_toast("Queued message moved to the composer.")

    def _resume_queue(self):
        self.actions.dispatch_queued(self.host.active_chat_id)

    def _clear_search_highlights(self, *args, **kwargs):
        return self.search._clear_search_highlights(*args, **kwargs)


    def _reset_conversation_search(self, *args, **kwargs):
        self._drop_all_chat_views()
        return self.search._reset_conversation_search(*args, **kwargs)


    def _close_conversation_search(self, *args, **kwargs):
        self._drop_all_chat_views()
        return self.search._close_conversation_search(*args, **kwargs)


    def _open_conversation_search(self, *args, **kwargs):
        self._drop_all_chat_views()
        return self.search._open_conversation_search(*args, **kwargs)


    def _search_conversation(self, *args, **kwargs):
        return self.search._search_conversation(*args, **kwargs)


    def _size_search_results(self, *args, **kwargs):
        return self.search._size_search_results(*args, **kwargs)


    def _move_search(self, *args, **kwargs):
        return self.search._move_search(*args, **kwargs)


    def _jump_search_result(self, *args, **kwargs):
        return self.search._jump_search_result(*args, **kwargs)


    def _chat_window(self, chat):
        return self.pagination._chat_window(chat)


    def _load_older_messages(self):
        return self.pagination._load_older_messages()


    def _show_older_loading(self):
        return self.pagination._show_older_loading()


    def _finish_older_loading(self, chat_id=None):
        return self.pagination._finish_older_loading(chat_id=chat_id)


    def _update_older_messages_button(self):
        return self.pagination._update_older_messages_button()


    def _older_insert_index(self):
        return self.pagination._older_insert_index()


    def _load_older_batch(self):
        return self.pagination._load_older_batch()


    def _refresh_attachment_chips(self, active=False):
        return self.composer_view._refresh_attachment_chips(active=active)


    def _remove_attachment(self, path):
        return self.composer_view._remove_attachment(path)


    def _clear_context_files(self):
        return self.composer_view._clear_context_files()


    def _update_composer_meta(self, *_args):
        return self.composer_view._update_composer_meta(*_args)


    def _composer_focus_changed(self, focused):
        return self.composer_view._composer_focus_changed(focused)


    def _composer_drop_state_changed(self, active):
        return self.composer_view._composer_drop_state_changed(active)


    def _insert_prompt(self, text):
        self.speech.stop(final=False)
        return self.composer_view._insert_prompt(text)


    def _start_prompt(self, text):
        self.speech.stop(final=False)
        return self.composer_view._start_prompt(text)


    def _submit_prompt(self, text, delivery="steer"):
        self.speech.stop(final=False)
        return self.composer_view._submit_prompt(text, delivery)


    def _use_starter(self, text):
        self.speech.stop(final=False)
        return self.composer_view._use_starter(text)


    def _choose_context_files(self):
        return self.composer_view._choose_context_files()


    def _attach_dropped_files(self, paths):
        return self.composer_view._attach_dropped_files(paths)


    def _toggle_saved_prompts(self):
        return self.composer_view._toggle_saved_prompts()


    def _populate_saved_prompts(self):
        return self.composer_view._populate_saved_prompts()


    def _add_saved_prompt(self, entry):
        return self.composer_view._add_saved_prompt(entry)


    def _remove_saved_prompt(self, text):
        return self.composer_view._remove_saved_prompt(text)


    def _copy_saved_prompt(self, text):
        return self.composer_view._copy_saved_prompt(text)


    def _submit_saved_prompt(self, text, delivery="steer"):
        return self.composer_view._submit_saved_prompt(text, delivery)


    def _view_attached_files(self, files):
        return self.composer_view._view_attached_files(files)


    def _show_subagent_transcript(self, session_id):
        overlay = getattr(self, 'subagent_overlay', None)
        if overlay is not None and overlay.show_child(session_id):
            return
        self.show_toast(
            "Subagent transcript is not available for this chat.", timeout=5000)

    def _new_chat(self):
        host = self.host
        self.speech.stop(final=False)
        self._remember_current_chat_scroll()
        self.drafts[host.active_chat_id] = self.composer.toPlainText()
        self._reset_conversation_search()
        host.active_chat_id = None
        self.actions.sync_subagent_overlay()
        self.actions.sync_written_files_feed()
        self._reset_chat_scroll_anchor()
        self.context_drafts.pop(None, None)
        connection_id, model = self.actions.default_chat_model()
        self.actions.preset_chat_model(connection_id, model)
        host.pending_project_root = self.settings.get("default_project_root", "")
        history_list = getattr(host.history_feature, "history_list", None)
        if history_list is not None:
            history_list.clearSelection()
        self._render_chat(force_bottom=True)
        self._refresh_queue()
        self.actions.navigate("Chat")
        self._restore_composer_draft(None)
        self.composer.setFocus()
        self.actions.update_window_title()
        self.actions.inspector_chat_changed()

    def _restore_composer_draft(self, chat_id):
        """Restore a saved draft without treating it as a user edit."""
        self.speech.stop(final=False)
        text = self.drafts.get(chat_id, "")
        self.composer.blockSignals(True)
        try:
            self.composer.setPlainText(text)
            self.composer.moveCursor(QTextCursor.MoveOperation.End)
        finally:
            self.composer.blockSignals(False)
        self._update_composer_meta()

    def _remember_current_chat_scroll(self):
        host = self.host
        if self.active_chat() and hasattr(host, 'chat_scroll'):
            bar = self.chat_scroll.verticalScrollBar()
            current = self._scroll_state_value()
            request = current.restore
            pending = bool(request is not None and current.restore_valid())
            anchor = (
                (request.anchor.message_index, request.anchor.top)
                if pending and request is not None and request.anchor is not None
                else self._capture_chat_scroll_anchor())
            self._scroll_positions[host.active_chat_id] = {
                'value': (request.value
                          if pending and request is not None
                          and request.value is not None else bar.value()),
                'anchor': anchor,
                'follow': current.follow,
            }

    def _open_recent_chat(self, chat_id):
        host = self.host
        if not chat_id:
            return
        if chat_id == host.active_chat_id and self.active_chat():
            # The conversation is already rendered; just bring it forward
            # instead of rebuilding every message (which feels like a reload).
            if host.shell_feature.current_page != "Chat":
                self.actions.navigate("Chat")
            self.composer.setFocus()
            self.actions.update_window_title()
            return
        self._load_chat(chat_id)

    def _open_current_chat(self):
        host = self.host
        if not host.chat_workspace_opened:
            self._new_chat()
        elif self.active_chat():
            self._load_chat(host.active_chat_id)
            self.composer.setFocus()
        else:
            self.actions.navigate("Chat")
            self.composer.setFocus()

    def _load_chat(self, chat_id, mark_recent=True, *, position=None,
                   force_bottom=False):
        host = self.host
        target = next((chat for chat in self.chats if chat["id"] == chat_id), None)
        if target is None:
            return
        try:
            messages = target.get("messages", [])
            window = getattr(messages, "window", None)
            if callable(window):
                total = len(messages)
                if total:
                    window(max(0, total - 1), total)
            else:
                len(messages)
        except StorageError as exc:
            self.show_toast(str(exc), timeout=8000)
            return
        self.note_transcript_access(chat_id)
        self._reset_conversation_search()
        self._remember_current_chat_scroll()
        bottom = bool(
            force_bottom
            or str(position or "").strip().lower() in ("bottom", "latest", "end"))
        if bottom:
            # A deliberate jump to an activity target must not restore an old
            # reading position for this conversation.
            self._scroll_positions.pop(chat_id, None)
        self.speech.stop(final=False)
        self.drafts[host.active_chat_id] = self.composer.toPlainText()
        host.active_chat_id = chat_id
        self._reset_chat_scroll_anchor()
        # Loading a draft is not a user edit. Blocking the editor signal avoids
        # starting the delayed full-history save on every chat switch.
        self.composer.blockSignals(True)
        try:
            self.composer.setPlainText(self.drafts.get(chat_id, ""))
        finally:
            self.composer.blockSignals(False)
        self._update_composer_meta()
        chat = self.active_chat()
        if mark_recent and chat is not None and not chat.get("archived"):
            # Opening a conversation only records it in this session. Recents
            # ordering changes when the user actually submits a prompt, not
            # when an entry is selected.
            host.session_chat_ids.add(chat_id)
        if chat:
            host.pending_project_root = chat.get("project_root", "")
            connection_id, model = self.chat_context(chat)
            if connection_id:
                if any(p["id"] == connection_id for p in self.connections):
                    self.actions.refresh_connection_choices(select=connection_id, save=False)
                else:
                    host.shell_feature.connection_combo.blockSignals(True)
                    host.shell_feature.connection_combo.setCurrentIndex(-1)
                    host.shell_feature.connection_combo.blockSignals(False)
                    self.actions.set_selected_connection("")
            if model:
                host.shell_feature.model_combo.blockSignals(True)
                self.actions.set_model_picker_selection(connection_id, model)
                host.shell_feature.model_combo.blockSignals(False)
            self.actions.sync_agent_to_model(connection_id, model)
        saved_scroll = None if bottom else self._scroll_positions.get(chat_id)
        restore_scroll = bool(saved_scroll and not saved_scroll['follow'])
        self._reset_scroll_for_chat(chat_id, follow=not restore_scroll)
        already_rendered = bool(
            chat
            and getattr(self, '_rendered_chat_id', None) == chat_id
            and getattr(self, '_rendered_chat_signature', None) == self._chat_view_signature(chat)
        )
        if already_rendered:
            if restore_scroll:
                self._restore_chat_scroll(saved_scroll['value'], saved_scroll['anchor'])
            else:
                self._schedule_scroll_to_bottom(True)
        else:
            self._render_chat(force_bottom=not restore_scroll, allow_cache=True)
            if restore_scroll:
                self._restore_chat_scroll(saved_scroll['value'], saved_scroll['anchor'])
        self._refresh_queue()
        self.actions.sync_subagent_overlay()
        self.actions.sync_written_files_feed()
        self.actions.navigate("Chat")
        self.chat_scroll.setFocus(Qt.FocusReason.OtherFocusReason)
        self.actions.update_window_title()
        self.actions.inspector_chat_changed()
        self._refresh_mirror_glyph()
        self._sync_session_view()
        self.schedule_transcript_trim()

    def _restore_chat_scroll(self, value, anchor=None):
        self._schedule_scroll_to_bottom(False, value, False, anchor)

