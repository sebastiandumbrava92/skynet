"""Mirror and main view session bindings."""

from __future__ import annotations

from PySide6.QtCore import QTimer

from skynet.ui.chat.mirror_adapters import _chat_record
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch


class MainChatViewBinding:
    """Lightweight main-view subscriber registered with the shared sessions."""

    def __init__(self, page):
        self.page = page
        self.chat_id = None

    def on_session_event(self, event):
        page = self.page
        host = page.host
        if str(event.chat_id) != str(getattr(host, "active_chat_id", None)):
            return
        if event.kind == "queue_changed":
            try:
                page.refresh_queue()
            except (AttributeError, RuntimeError):
                pass
        elif event.kind == "chat_metadata_changed":
            title = event.payload.get("title")
            if isinstance(title, str) and title:
                shell = getattr(host, "shell_feature", None)
                page_title = getattr(shell, "page_title", None)
                if page_title is not None:
                    page_title.setText(title)
                    page_title.setToolTip(title)
                try:
                    page.actions.update_window_title()
                except (AttributeError, RuntimeError):
                    pass


class MirrorViewBinding:
    """Bridge between session/runtime state and one Mirror widget view."""

    def __init__(self, host, page):
        self.host = host
        self.page = page
        self.window = host.mirror_window
        self.chat_id = host.chat_id
        self._pending_live: dict[str, bool] = {}
        self._pending_approvals: dict[str, list[str]] = {}
        self._pending_full = False
        self._refresh_pending = False

    def is_visible_active(self):
        window = self.window
        if window is None:
            return False
        try:
            return bool(window.isVisible() and not window.isMinimized())
        except RuntimeError:
            return False

    def _schedule_refresh(self):
        if self._refresh_pending or self.window is None:
            return
        self._refresh_pending = True
        QTimer.singleShot(0, self.window, self._flush_scheduled)

    def _flush_scheduled(self):
        self._refresh_pending = False
        if not self.is_visible_active():
            self._pending_full = True
            return
        self.page._render_chat(force_bottom=False)
        self.host.update_generation_controls()
        self.host.refresh_header()

    def on_session_event(self, event):
        if str(event.chat_id) != self.chat_id:
            return
        kind = event.kind
        payload = event.payload
        if kind == "chat_deleted":
            window = self.window
            if window is not None:
                window.close()
            return
        if kind == "turn_updated":
            return
        if kind == "approval_changed":
            request_id = payload.get("request_id")
            if request_id:
                request_id = str(request_id)
                call_id = payload.get("call_id")
                awaiting = bool(payload.get("awaiting"))
                if not self.is_visible_active():
                    self._pending_live[request_id] = True
                    if awaiting and call_id:
                        pending = self._pending_approvals.setdefault(request_id, [])
                        if str(call_id) not in pending:
                            pending.append(str(call_id))
                    return
                self._refresh_live_request(
                    request_id, call_id=call_id, awaiting=awaiting)
            return
        if kind == "turn_finalized":
            # The generation surface calls finish_turn directly; this event is
            # for headless subscribers and to refresh secondary controls.
            if self.is_visible_active():
                self.host.update_generation_controls()
            return
        if kind == "queue_changed":
            if self.is_visible_active():
                try:
                    self.page.refresh_queue()
                    self.host.update_generation_controls()
                except (AttributeError, RuntimeError):
                    pass
            return
        if kind == "chat_metadata_changed":
            if self.is_visible_active():
                self.host.refresh_header()
            return
        if kind in ("message_added", "message_removed", "form_changed",
                    "compaction_changed"):
            if not self.is_visible_active():
                self._pending_full = True
                return
            # Prompt/user-message/form/compaction changes are structural:
            # rebuild only this view's transcript with its own scroll state.
            try:
                self.page._render_chat(force_bottom=False)
                self.host.sync_subagent_overlay()
                self.host.sync_written_files_feed()
            except (AttributeError, RuntimeError):
                pass

    def _refresh_live_request(self, request_id, *, call_id=None, awaiting=False):
        runtime = self.host.chat_runtime_feature
        request = runtime.requests.get(request_id)
        if request is None:
            return False
        rendered = runtime.render_request_to_view(self, request_id, force=True)
        if call_id:
            trace = self.host.live_views.get(request_id, "trace_widget")
            if trace is not None and awaiting:
                try:
                    trace.show_approval(call_id)
                except RuntimeError:
                    pass
        return rendered

    def on_response_activity(self, request_id, request):
        if not self.is_visible_active():
            return
        self.host.refresh_response_activity(request, request_id)

    def render_stream(self, request_id, request, text, steps, trace_dirty):
        if not self.is_visible_active():
            self._pending_live[request_id] = (
                self._pending_live.get(request_id, False) or bool(trace_dirty))
            return False
        answer_widget = self.host.live_views.get(request_id, "answer_widget")
        trace = self.host.live_views.get(request_id, "trace_widget")
        if answer_widget is None and trace is None:
            return False
        touched = False
        try:
            with scroll_repaint_batch(answer_widget or trace):
                if answer_widget is not None:
                    answer_widget.set_markdown(text)
                    touched = True
                if trace is not None:
                    if trace_dirty:
                        trace.set_steps(steps, live=True)
                    else:
                        trace.refresh_live(steps)
                    touched = True
        except RuntimeError:
            return False
        if touched:
            try:
                if not self.page.scroll_following():
                    self.page._mark_scroll_unread()
                    self.host.update_mirror_glyph()
                else:
                    self.page.schedule_scroll_to_bottom()
            except (AttributeError, RuntimeError):
                pass
        return touched

    def on_turn_started(self, request_id, request, *, force_bottom=True):
        if request is None:
            return
        if not self.is_visible_active():
            self._pending_full = True
            self._pending_live[request_id] = True
            return
        page = self.page
        chat = _chat_record(self.host, self.chat_id)
        if chat is None:
            return
        if page.rendered_chat_id != self.chat_id or not page.message_frames:
            page._render_chat(force_bottom=force_bottom)
            self.host.update_generation_controls()
            return
        messages = chat.get("messages", [])
        last_index = len(messages) - 1
        if last_index >= 0 and last_index not in page.message_frames:
            frame = page.message_card(
                messages[last_index], chat_id=self.chat_id,
                message_index=last_index, defer_content=False)
            page.message_frames[last_index] = frame
            page.chat_scroll_layout.addWidget(frame)
        live_message = {
            "role": "assistant",
            "content": self.host.chat_runtime_feature.request_text(request),
            "thinking": self.host.chat_runtime_feature.request_text(
                request, "thinking"),
            "model": request.get("model", ""),
            "connection_name": request.get("connection_name", ""),
            "tool_events": request.get("tool_events", []),
            "execution_steps": request.get("execution_steps", []),
        }
        card = page.message_card(live_message, live_id=request_id)
        self.host.live_views.set(request_id, "card", card)
        page.chat_scroll_layout.addWidget(card)
        try:
            page.schedule_scroll_to_bottom(force_bottom)
            page.sync_turn_minimap()
        except (AttributeError, RuntimeError):
            pass
        self.host.update_generation_controls()

    def on_stop_requested(self, _request_id):
        page = self.page
        try:
            page.stop_button.setEnabled(False)
            page.stop_button.setToolTip("Stopping…")
        except (AttributeError, RuntimeError):
            pass

    def finish_turn(self, request_id, chat, message, *, queued_after_assistant=False):
        if str((chat or {}).get("id")) != self.chat_id:
            return
        if not self.is_visible_active():
            self._pending_full = True
            self.host.live_views.pop(request_id)
            self.host.update_generation_controls()
            return
        page = self.page
        replaced = False
        card = self.host.live_views.get(request_id, "card")
        if (not queued_after_assistant and card is not None
                and page.rendered_chat_id == self.chat_id
                and not message.get("status") and not message.get("form_results")):
            messages = chat.get("messages", [])
            index = next(
                (position for position, item in enumerate(messages)
                 if item is message), len(messages) - 1)
            if not page.message_frames or max(page.message_frames) >= index - 1:
                try:
                    replaced = page.message_view.finalize_live_card(
                        card, message, self.chat_id, index)
                    if replaced:
                        page.message_frames[index] = card
                        if self.chat_id in page.message_window_end:
                            page.message_window_end[self.chat_id] = len(messages)
                except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
                    replaced = False
        if not replaced:
            self.host.live_views.pop(request_id)
            page._render_chat(force_bottom=False)
        else:
            self.host.live_views.pop(request_id)
        try:
            page.refresh_queue()
            page.sync_turn_minimap()
        except (AttributeError, RuntimeError):
            pass
        self.host.sync_subagent_overlay()
        self.host.sync_written_files_feed()
        self.host.update_generation_controls()

    def catch_up(self):
        if not self.is_visible_active():
            return
        page = self.page
        if self._pending_full or page.rendered_chat_id != self.chat_id:
            self._pending_full = False
            page._render_chat(force_bottom=False)
        runtime = self.host.chat_runtime_feature
        for request_id, _trace_dirty in list(self._pending_live.items()):
            self._pending_live.pop(request_id, None)
            if request_id in runtime.requests:
                runtime.render_request_to_view(self, request_id, force=True)
                request = runtime.requests.get(request_id)
                awaiting = bool(getattr(request, "get", lambda _k, _d=None: None)(
                    "awaiting_approval", False))
                if awaiting:
                    trace = self.host.live_views.get(request_id, "trace_widget")
                    for call_id in self._pending_approvals.get(request_id, ()):
                        if trace is not None:
                            try:
                                trace.show_approval(call_id)
                            except RuntimeError:
                                pass
        self._pending_approvals.clear()
        try:
            page.refresh_queue()
        except (AttributeError, RuntimeError):
            pass
        self.host.sync_subagent_overlay()
        self.host.sync_written_files_feed()
        self.host.refresh_header()
        self.host.update_generation_controls()
