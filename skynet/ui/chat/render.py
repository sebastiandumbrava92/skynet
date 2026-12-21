"""Chat transcript cache, rendering, and deferred batches."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QPushButton

from skynet.chat import (
    is_cancelled_queue_message,
    is_pending_queue_message,
    is_queue_message,
)
from skynet.domain.chat_data import transcript_display_policy
from skynet.platform.perf import perf_span
from skynet.ui.chat.machines.scroll import RememberValue, RestartRestoreTimer
from skynet.ui.shared.widgets.components import release_focus_before_removal

DEFERRED_VISIBLE_CARDS = 2
DEFERRED_CONTENT_BATCH = 1
DEFAULT_CHAT_VIEW_CACHE_SIZE = 1
DEFAULT_CHAT_INITIAL_MESSAGES = 12


class ChatRenderMixin:
    def _initial_message_count(self):
        """Return the configured number of cards materialized on open."""
        try:
            value = int(self.settings.get(
                "chat_initial_messages", DEFAULT_CHAT_INITIAL_MESSAGES))
        except (TypeError, ValueError, AttributeError):
            value = DEFAULT_CHAT_INITIAL_MESSAGES
        return max(6, min(48, value))

    def _chat_view_cache_limit(self):
        """Return the configured number of detached rendered views."""
        try:
            value = int(self.settings.get(
                "chat_view_cache_size", DEFAULT_CHAT_VIEW_CACHE_SIZE))
        except (TypeError, ValueError, AttributeError):
            value = DEFAULT_CHAT_VIEW_CACHE_SIZE
        return max(0, min(3, value))

    def trim_view_cache(self):
        """Drop detached views beyond the configured limit."""
        limit = self._chat_view_cache_limit()
        while len(self._view_cache) > limit:
            _old_id, old = self._view_cache.popitem(last=False)
            self._delete_cached_widgets(old)


    def _cancel_chat_motion(self):
        """Drop snapshot reveals when transcript widgets are hidden or removed."""
        motion = getattr(self, "motion", None)
        cancel = getattr(motion, "cancel_reveals", None)
        if callable(cancel):
            cancel()

    def _chat_view_signature(self, chat):
        messages = chat.get('messages') or []
        last = messages[-1] if messages and isinstance(messages[-1], dict) else {}
        return (
            len(messages), chat.get('updated'), chat.get('title'), chat.get('model'),
            chat.get('connection_id'), chat.get('project_root'),
            chat.get('opencode_session_id'), chat.get('compact_iteration'),
            bool(chat.get('archived')), last.get('status'),
            len(last.get('content') or ''),
            # Transcript policy changes collapse or reveal rows that are already
            # rendered. Include it so cached views are not reused after a
            # Settings -> Chat output toggle.
            tuple(transcript_display_policy(self.settings).values()),
        )

    def _cache_current_chat_view(self):
        """Detach the rendered chat so switching back can reuse its widgets."""
        host = self.host
        chat_id = getattr(self, '_rendered_chat_id', None)
        if not chat_id or chat_id == host.active_chat_id:
            return
        if self._chat_view_cache_limit() <= 0:
            return
        if self._older_pending is not None:
            return
        if getattr(self, '_theme_dirty_frames', None):
            return
        if getattr(self, '_search_chat_id', None):
            return
        if self.request_for_chat(chat_id)[0] is not None:
            return
        if self.queue.has(chat_id):
            return
        chat = next((item for item in self.chats if item.get('id') == chat_id), None)
        if chat is None:
            return
        rendered_signature = getattr(self, '_rendered_chat_signature', None)
        if rendered_signature is None or rendered_signature != self._chat_view_signature(chat):
            return
        self._cancel_chat_motion()
        deferred_queue = list(self._deferred_render_queue)
        deferred_token = self._deferred_render_token
        self._deferred_render_queue = []
        self._deferred_render_timer.stop()
        self._older_load_token += 1
        self._older_load_timer.stop()
        self._older_autoload_timer.stop()
        self._older_autoload_armed = True
        self._older_pending = None
        self._older_loading_label = None
        self._drop_chat_view(chat_id)
        layout = self.chat_scroll_layout
        widgets = []
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            widgets.append(widget)
            widget.hide()
        older_button = getattr(self, '_older_messages_button', None)
        entry = {
            'signature': rendered_signature,
            'widgets': widgets,
            'stretch_index': 1 if older_button is not None else 0,
            'frames': dict(self._message_frames),
            'older_button': older_button,
            'deferred_queue': deferred_queue,
            'deferred_token': deferred_token,
        }
        self._view_cache[chat_id] = entry
        self._view_cache.move_to_end(chat_id)
        self.trim_view_cache()
        self._rendered_chat_id = None
        self._rendered_chat_signature = None

    def _attach_chat_view(self, chat_id):
        entry = self._view_cache.get(chat_id)
        if entry is None:
            return False
        chat = next((item for item in self.chats if item.get('id') == chat_id), None)
        if chat is None or entry['signature'] != self._chat_view_signature(chat):
            self._drop_chat_view(chat_id)
            return False
        if self.request_for_chat(chat_id)[0] is not None or self.queue.has(chat_id):
            self._drop_chat_view(chat_id)
            return False
        if self.chat_scroll_layout.count():
            return False
        widgets = entry['widgets']
        stretch_index = entry['stretch_index']
        for index, widget in enumerate(widgets):
            if index == stretch_index:
                self.chat_scroll_layout.addStretch(1)
            self.chat_scroll_layout.addWidget(widget)
            widget.show()
        if stretch_index >= len(widgets):
            self.chat_scroll_layout.addStretch(1)
        self._message_frames = entry['frames']
        self._older_messages_button = entry['older_button']
        self._rendered_chat_id = chat_id
        self._rendered_chat_signature = entry['signature']
        queue = list(entry.get('deferred_queue') or ())
        self._deferred_render_queue = queue
        self._deferred_render_token = entry.get('deferred_token', self._deferred_render_token)
        if queue:
            self._deferred_render_timer.start(0)
        else:
            self._deferred_render_timer.stop()
        self._view_cache.pop(chat_id, None)
        return True

    def _drop_chat_view(self, chat_id):
        self._cancel_chat_motion()
        entry = self._view_cache.pop(chat_id, None)
        if entry is not None:
            self._delete_cached_widgets(entry)

    def _drop_all_chat_views(self):
        for chat_id in list(self._view_cache):
            self._drop_chat_view(chat_id)

    def _delete_cached_widgets(self, entry):
        for widget in entry.get('widgets', ()):
            try:
                release_focus_before_removal(widget, self.chat_scroll)
                widget.hide()
                widget.deleteLater()
            except RuntimeError:
                pass

    def _clear_chat_layout(self):
        self._cancel_chat_motion()
        self.actions.capture_form_drafts()
        self._older_load_token += 1
        self._older_load_timer.stop()
        self._older_autoload_timer.stop()
        self._older_autoload_armed = True
        self._older_pending = None
        self._older_loading_label = None
        self._older_messages_button = None
        self._deferred_render_token += 1
        self._deferred_render_timer.stop()
        self._deferred_render_queue = []
        # A chat switch or full render invalidates an in-flight theme refresh.
        self._theme_content_token = getattr(self, "_theme_content_token", 0) + 1
        self._theme_dirty_frames = set()
        self._rendered_chat_signature = None
        self._hide_pinned_header()
        while self.chat_scroll_layout.count():
            item = self.chat_scroll_layout.takeAt(0)
            if item.widget():
                release_focus_before_removal(item.widget(), self.chat_scroll)
                item.widget().hide()
                item.widget().deleteLater()

    def _prepare_chat_render(self, host, force_bottom):
        self._hide_pinned_header()
        if force_bottom:
            self._message_window_end.pop(host.active_chat_id, None)
        state = self._scroll_state_value()
        request = state.restore
        preserve_pending = bool(
            request is not None and state.restore_valid()
            and not request.follow)
        self._begin_scroll_render(force_bottom=force_bottom)
        bar = self.chat_scroll.verticalScrollBar()
        previous_value = (
            request.value if preserve_pending and request is not None
            else bar.value())
        follow_output = bool(force_bottom or state.follow)
        if preserve_pending and request is not None and request.anchor is not None:
            anchor = (request.anchor.message_index, request.anchor.top)
        elif getattr(self, '_rendered_chat_id', None) == host.active_chat_id:
            anchor = self._capture_chat_scroll_anchor()
        else:
            anchor = None
        # Widget removal and insertion must not change the reader's follow intent.
        self._set_scroll_follow(follow_output)
        return bar, previous_value, follow_output, anchor

    def _finish_cached_render(self, host, bar, force_bottom):
        self._older_load_token += 1
        self._older_load_timer.stop()
        self._older_autoload_timer.stop()
        self._older_autoload_armed = True
        self._older_pending = None
        self._older_loading_label = None
        self._theme_content_token = getattr(self, "_theme_content_token", 0) + 1
        self._theme_dirty_frames = set()
        self.actions.set_generation_active()
        if self._search_chat_id != host.active_chat_id:
            self.search_results.clear()
            self.search_count.setText("Search this conversation")
        self._dispatch_scroll(RememberValue(bar.value()))
        if force_bottom:
            self._schedule_scroll_to_bottom(True)
        self._sync_empty_chat_mark()
        self._sync_turn_minimap()

    def _rebuild_chat_messages(self, host, bar):
        deferred = []
        self._clear_chat_layout()
        self._message_frames = {}
        self.welcome_selection = None
        chat = self.active_chat()
        if chat:
            messages = chat.get("messages", [])
            end = min(len(messages), self._message_window_end.get(chat["id"], len(messages)))
            start = max(0, end - self._visible_message_counts.get(
                chat["id"], self._initial_message_count()))
            if start:
                older = QPushButton(f"Load older messages ({start} remaining)")
                older.clicked.connect(self._load_older_messages)
                self._older_messages_button = older
                self.chat_scroll_layout.addWidget(older)
            # Keep the latest message adjacent to the composer when a short
            # conversation does not fill the scroll viewport.
            self.chat_scroll_layout.addStretch(1)
            self._message_frames = {}
            defer_before = end - DEFERRED_VISIBLE_CARDS
            active_requests = [
                (request_id, request)
                for request_id, request in self.requests.items()
                if request.get("chat_id") == chat["id"] and end == len(messages)]
            # A queued prompt that has not started belongs behind the
            # assistant work it is waiting on. It is shown in the queue panel
            # while pending; delivered prompts are moved into place by
            # InboxController before rendering.
            last_assistant = max(
                (index for index in range(start, end)
                 if messages[index].get("role") == "assistant"), default=-1)
            deferred_messages = []
            with perf_span("chat.render", messages=end - start):
                for index in range(start, end):
                    message = messages[index]
                    if (is_pending_queue_message(message)
                            or is_cancelled_queue_message(message)):
                        continue
                    if (active_requests and index > last_assistant
                            and is_queue_message(message)):
                        deferred_messages.append(index)
                        continue
                    frame = self._message_card(
                        message, chat_id=chat["id"], message_index=index,
                        defer_content=index < defer_before)
                    self._message_frames[index] = frame
                    self.chat_scroll_layout.addWidget(frame)
                    deferred.extend(self._deferred_callables(frame, index))
            for request_id, request in active_requests:
                live_message = {
                    "role": "assistant", "content": self.actions.request_text(request),
                    "thinking": self.actions.request_text(request, "thinking"),
                    "model": request.get("model", ""),
                    "connection_name": request.get("connection_name", ""),
                    "tool_events": request.get("tool_events", []),
                    "execution_steps": request.get("execution_steps", []),
                }
                card = self._message_card(live_message, live_id=request_id)
                host.live_views.set(request_id, "card", card)
                self.chat_scroll_layout.addWidget(card)
            for index in deferred_messages:
                frame = self._message_card(
                    messages[index], chat_id=chat["id"], message_index=index,
                    defer_content=False)
                self._message_frames[index] = frame
                self.chat_scroll_layout.addWidget(frame)
        self.actions.set_generation_active()
        if self._search_chat_id != host.active_chat_id:
            self.search_results.clear()
            self.search_count.setText("Search this conversation")
        self._rendered_chat_id = host.active_chat_id
        self._rendered_chat_signature = self._chat_view_signature(chat) if chat else None
        self._sync_empty_chat_mark(empty=not chat or not chat.get("messages"))
        self._dispatch_scroll(RememberValue(bar.value()))
        return chat, deferred

    def _render_chat(self, force_bottom=False, allow_cache=False):
        host = self.host
        bar, previous_value, follow_output, anchor = self._prepare_chat_render(
            host, force_bottom)
        # Widget removal and insertion must not change the reader's follow intent.
        self._cache_current_chat_view()
        if self.chat_scroll_layout.count():
            # The old chat could not be cached (active request, search, queue,
            # or an in-progress theme refresh). Detach it so a cached target can
            # still be attached without a rebuild.
            self._clear_chat_layout()
            self._message_frames = {}
        attached = False
        if allow_cache:
            with self._suspend_chat_repaint(), self._suspend_chat_scroll_tracking():
                attached = self._attach_chat_view(host.active_chat_id)
                if attached and force_bottom:
                    self.chat_scroll_layout.activate()
                    self._set_chat_scroll_value(bar.maximum())
        if attached:
            self._finish_cached_render(host, bar, force_bottom)
            self._refresh_message_geometry()
            return
        self._drop_chat_view(host.active_chat_id)
        with self._suspend_chat_repaint(), self._suspend_chat_scroll_tracking():
            chat, deferred = self._rebuild_chat_messages(host, bar)
            if chat and chat.get("messages") and (force_bottom or follow_output):
                self.chat_scroll_layout.activate()
                self._set_chat_scroll_value(bar.maximum())
        self._start_deferred_renders(deferred)
        if not chat or not chat.get("messages"):
            self._reveal_chat_scroll(force=True)
            self._set_scroll_follow(False)
            self._schedule_scroll_to_bottom(False, 0, False)
        else:
            if deferred and (force_bottom or follow_output):
                self._reveal_scroll_on_settle = True
                self.chat_scroll.setUpdatesEnabled(False)
                overlay = getattr(self, "chat_loading_overlay", None)
                if overlay is not None:
                    overlay.show()
                    overlay.raise_()
            self._schedule_scroll_to_bottom(force_bottom, previous_value, follow_output, anchor)
        self._sync_turn_minimap()
        self._refresh_message_geometry()
        refresh_mirror = getattr(self, "_refresh_mirror_glyph", None)
        if callable(refresh_mirror):
            refresh_mirror()
        sync_view = getattr(self, "_sync_session_view", None)
        if callable(sync_view):
            sync_view()

    def _refresh_message_geometry(self):
        """Settle message-card layouts after the transcript is assembled."""
        self._settle_message_geometry()
        QTimer.singleShot(0, self._settle_message_geometry)
        self._schedule_pinned_header_update()

    def _settle_message_geometry(self):
        for frame in getattr(self, "_message_frames", {}).values():
            try:
                layout = frame.layout()
                if layout is not None:
                    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
                    layout.activate()
                frame.updateGeometry()
            except RuntimeError:
                continue
        self.chat_scroll_layout.activate()

    @staticmethod
    def _deferred_callables(frame, index):
        callables = getattr(frame, "_deferred_render_callables", None)
        return [(index, frame, callable_) for callable_ in callables or ()]

    def _start_deferred_renders(self, items):
        if not items:
            return
        self._deferred_render_token += 1
        # Format the cards nearest the viewport first.
        self._deferred_render_queue = list(reversed(items))
        self._deferred_render_timer.start(0)

    def _enqueue_deferred(self, items):
        if not items:
            return
        self._deferred_render_queue.extend(reversed(items))
        if not self._deferred_render_timer.isActive():
            self._deferred_render_timer.start(0)

    def _render_deferred_batch(self):
        token = self._deferred_render_token
        bar = self.chat_scroll.verticalScrollBar()
        state = self._scroll_state_value()
        user_revision = state.user_revision
        request = state.restore
        use_pending = bool(
            request is not None and state.restore_valid()
            and not request.follow and request.anchor is not None)
        if use_pending:
            anchor = (request.anchor.message_index, request.anchor.top)
            value = request.value
        else:
            anchor = (self._capture_chat_scroll_anchor()
                      if not state.follow and self._deferred_render_queue else None)
            value = bar.value()
        processed = 0
        while self._deferred_render_queue and processed < DEFERRED_CONTENT_BATCH:
            index, frame, callable_ = self._deferred_render_queue.pop(0)
            processed += 1
            if self._message_frames.get(index) is not frame:
                continue
            try:
                callable_()
            except RuntimeError:
                continue
        if token != self._deferred_render_token:
            return
        if (anchor is not None and not state.follow
                and user_revision == self._scroll_state_value().user_revision):
            self._schedule_scroll_to_bottom(False, value, False, anchor)
        self.actions.refresh_visible_dirty_frames()
        self._update_turn_minimap_viewport()
        self._schedule_pinned_header_update()
        if self._deferred_render_queue:
            self._deferred_render_timer.start(0)
        elif self._scroll_state_value().restore is not None:
            self._dispatch_scroll(RestartRestoreTimer())
        else:
            self._reveal_chat_scroll(force=True)

