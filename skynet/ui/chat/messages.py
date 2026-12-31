"""Chat message card and trace-row helpers."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QMenu, QPlainTextEdit, QTextBrowser

from skynet.domain.chat_data import (
    final_message_text,
    thinking_for_message,
    tool_events_for_message,
    transcript_display_steps,
)
from skynet.ui.chat.expansion import scoped_key
from skynet.ui.shared.widgets.context_menu import standardize_context_menu


class ChatMessagesMixin:
    @classmethod
    def _flatten_tool_steps(cls, steps):
        flat = []
        for step in steps if isinstance(steps, list) else ():
            if not isinstance(step, dict):
                continue
            kind = step.get("kind")
            if kind in ("aggregate", "work") and isinstance(step.get("children"), list):
                flat.extend(cls._flatten_tool_steps(step["children"]))
            elif kind == "tools":
                flat.append(step)
        return flat

    def _message_tool_events(self, message, steps=None):
        """Return every tool event for the turn summary.

        Transcript visibility is represented by each execution step's
        ``hidden`` flag. The summary must keep those events available, as the
        Settings -> Chat copy promises.
        """
        values = dict(message) if isinstance(message, dict) else {}
        if isinstance(steps, list):
            values["execution_steps"] = self._flatten_tool_steps(steps)
        return tool_events_for_message(values)

    def _message_time_text(self, timestamp):
        try:
            value = datetime.fromtimestamp(float(timestamp))
        except (TypeError, ValueError, OSError, OverflowError):
            return ""
        now = datetime.now()
        if value.date() == now.date():
            return value.strftime("%H:%M")
        if value.year == now.year:
            return value.strftime("%b %d, %H:%M")
        return value.strftime("%Y-%m-%d %H:%M")

    def _visible_saved_steps(self, message, steps):
        """Apply the transcript presentation policy to chat rows."""
        closed_at = message.get("content_started_at") \
            if isinstance(message, dict) else None
        return transcript_display_steps(
            steps, self.settings, closed_at=closed_at)

    def _message_execution_steps(self, message):
        """Return the ordered trace, falling back to legacy thinking/tools."""
        steps = message.get("execution_steps") if isinstance(message, dict) else None
        clean = []
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict):
                    continue
                kind = step.get("kind")
                if kind in ("thinking", "text"):
                    text = step.get("text")
                    if not isinstance(text, str) or not text:
                        continue
                    clean.append({
                        "kind": kind, "text": text,
                        "started": step.get("started"),
                        "finished": step.get("finished"),
                    })
                elif kind == "tools":
                    events = step.get("events")
                    events = [event for event in events if isinstance(event, dict)] \
                        if isinstance(events, list) else []
                    if events:
                        clean.append({
                            "kind": "tools", "events": events,
                            "started": step.get("started"),
                            "finished": step.get("finished"),
                            "approval_tracked": step.get("approval_tracked") is True,
                        })
        if clean:
            # A trailing text step can be the actual final answer when a
            # question tool ended the turn. Render it in the response area,
            # not inside the execution trace.
            _content, clean = final_message_text({
                "content": message.get("content", "") if isinstance(message, dict) else "",
                "execution_steps": clean,
            })
            return self._visible_saved_steps(message, clean)
        legacy = []
        thinking = thinking_for_message(message)
        if thinking:
            legacy.append({"kind": "thinking", "text": thinking})
        events = tool_events_for_message(message)
        if events:
            legacy.append({"kind": "tools", "events": events})
        return self._visible_saved_steps(message, legacy)

    def _message_card(self, *args, **kwargs):
        return self.message_view.build_card(*args, **kwargs)

    def _on_trace_row_toggled(self, chat_id, key, expanded, trace,
                              scope=None):
        """Pause auto-follow when the reader opens a reasoning or tool row.

        Expanding a completed thought while the agent is already streaming
        tool output would otherwise let the next follow-to-bottom update pull
        the reasoning out of view, making the first expansion look inert.
        """
        if expanded:
            was_following = bool(self.scroll_following())
            if was_following:
                self._pause_chat_follow()
                row = next((widget for _, widget in getattr(trace, "rows", ())
                            if getattr(widget, "key", None) == key), None)
                if row is not None:
                    QTimer.singleShot(0, self.parent, lambda widget=row: self._reveal_transcript_widget(widget))
        self._remember_event_expansion(chat_id, key, expanded, scope)
        self._note_row_toggled(chat_id, key, expanded, trace, scope)
        self._schedule_pinned_header_update()

    def _on_turn_summary_toggled(self, chat_id, expanded, widget=None):
        """Pause auto-follow when the reader opens a turn summary.

        Mirrors the trace-row path, minus expansion bookkeeping: a summary
        is not a pinned row and its expansion stays on the widget.
        """
        if expanded and self.scroll_following():
            self._pause_chat_follow()
            if widget is not None:
                QTimer.singleShot(0, self.parent,
                                  lambda w=widget: self._reveal_transcript_widget(w))
        self._schedule_pinned_header_update()

    def _on_prompt_toggled(self, expanded, widget=None):
        """Pause auto-follow while a long prompt is expanded for reading."""
        if expanded and self.scroll_following():
            self._pause_chat_follow()
        if expanded and widget is not None:
            QTimer.singleShot(
                0, self.parent,
                lambda w=widget: self._reveal_transcript_top(w))

    def _reveal_transcript_top(self, widget):
        """Bring an oversized expanded prompt's header back into view."""
        try:
            scroll = self.host.chat_scroll
            viewport = scroll.viewport()
            top = widget.mapTo(viewport, widget.rect().topLeft()).y()
            if 0 <= top <= viewport.height() - 48:
                return
            bar = scroll.verticalScrollBar()
            bar.setValue(max(
                bar.minimum(),
                min(bar.maximum(), bar.value() + top - 16)))
        except RuntimeError:
            pass

    def _reveal_transcript_widget(self, widget):
        try:
            scroll = self.host.chat_scroll
            viewport = scroll.viewport()
            top = widget.mapTo(viewport, widget.rect().topLeft()).y()
            bottom = top + widget.height()
            if top >= 0 and bottom <= viewport.height():
                return
            scroll.ensureWidgetVisible(widget, 0, 16)
        except RuntimeError:
            pass

    def _remember_event_expansion(self, chat_id, key, expanded, scope=None):
        if not chat_id:
            return
        values = self.event_expansion.setdefault(chat_id, set())
        stored = scoped_key(scope, key)
        if expanded:
            values.add(stored)
        else:
            values.discard(stored)

    def _build_message_context_menu(self, widget, chat_id, message_index):
        menu = QMenu(self.parent)
        add = lambda text, callback: self.actions.context_action(
            menu, text, callback)
        selected_text = ""
        if isinstance(widget, (QTextBrowser, QPlainTextEdit)):
            selected_text = widget.textCursor().selectedText()
        elif isinstance(widget, QLabel):
            selected_text = widget.selectedText()
        if selected_text:
            add("Copy selection",
                lambda: self.actions.copy_text(selected_text))
        chat = next(
            (chat for chat in self.chats
             if isinstance(chat, dict) and chat.get("id") == chat_id),
            None)
        messages = chat.get("messages", []) if chat else []
        has_message = (
            isinstance(message_index, int) and not isinstance(message_index, bool)
            and 0 <= message_index < len(messages))
        if has_message:
            message = messages[message_index]
            if selected_text:
                menu.addSeparator()
            text = final_message_text(message)[0] or message.get("content", "")
            add("Copy message",
                lambda: self.actions.copy_text(text, "Message copied."))
            files = [
                dict(file) if isinstance(file, dict) else file
                for file in message.get("context_files", [])
            ]
            if files:
                add("Preview attached files",
                    lambda: self._view_attached_files(files))
            add("Inspect graph for this turn",
                lambda: self.actions.open_inspector(
                    "Graph", focus_message_index=message_index))
            if message.get("role") == "assistant":
                add("Retry response",
                    lambda: self.actions.retry_response(chat_id, message_index))
                menu.addSeparator()
                add("Inspect activity for this turn",
                    lambda: self.actions.open_inspector(
                        "Activity", focus_message_index=message_index))
                add("Inspect request",
                    lambda: self.actions.open_inspector(
                        "Request", focus_message_index=message_index))
                add("Inspect changes",
                    lambda: self.actions.open_inspector(
                        "Files", focus_message_index=message_index))
        if chat is not None:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()
            add("Copy conversation as Markdown",
                lambda: self.actions.copy_chat_markdown(chat_id))
        return standardize_context_menu(menu)

    def _message_context_menu(self, widget, chat_id, message_index, position):
        menu = self._build_message_context_menu(
            widget, chat_id, message_index)
        try:
            menu.exec(widget.mapToGlobal(position))
        finally:
            menu.deleteLater()

