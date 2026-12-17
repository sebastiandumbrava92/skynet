"""Chat pagination: older-message loading and scroll-window bookkeeping."""

from skynet.platform.perf import perf_span
from skynet.ui.shared.widgets.components import label

# A chat switch should only build enough cards to fill the viewport comfortably.
# Every additional card costs widget construction and a full transcript layout,
# so the initial window is deliberately small; older messages are materialized
# on demand in small batches as the reader scrolls up.
INITIAL_VISIBLE_MESSAGES = 12
OLDER_MESSAGE_LOAD = 24
OLDER_MESSAGE_BATCH = 12
# Jumping to a search result or an older turn still needs context on both
# sides of the target, but not the old fixed window of sixty cards.
from skynet.ui.shared.pagination import JUMP_CONTEXT_AFTER as JUMP_CONTEXT_AFTER

# Materialize the next older batch when a reader pauses near the top, so the
# smaller initial window stays invisible during normal scroll-back reading.
AUTOLOAD_TOP_MARGIN = 64
AUTOLOAD_DELAY_MS = 150


class PaginationFeature:
    """Own the older-message window and loading state.

    ``surface`` supplies the transcript layout, scroll state, and render
    callbacks; see ``HostPaginationSurface`` for the composed adapter.
    """

    def __init__(self, surface, *, active_chat=None):
        self.surface = surface
        self.active_chat = active_chat if active_chat is not None else (lambda: None)

    def _chat_window(self, chat):
        surface = self.surface
        messages = chat.get("messages", [])
        end = min(len(messages), surface.window_end.get(chat["id"], len(messages)))
        count = surface.visible_counts.get(
            chat["id"],
            getattr(surface, "initial_visible_messages", INITIAL_VISIBLE_MESSAGES))
        return messages, end, max(0, end - count), count

    def _schedule_older_autoload(self):
        surface = self.surface
        timer = surface.autoload_timer
        if timer is None:
            return
        bar = surface.scroll.verticalScrollBar()
        if bar.value() > AUTOLOAD_TOP_MARGIN:
            surface.autoload_armed = True
            return
        if (not surface.autoload_armed
                or surface.older_pending is not None
                or surface.follow_output
                or surface.current_page != "Chat"):
            return
        chat = self.active_chat()
        if not chat:
            return
        _messages, _end, start, _count = self._chat_window(chat)
        if start > 0:
            timer.start(AUTOLOAD_DELAY_MS)

    def _autoload_older_messages(self):
        surface = self.surface
        if (surface.older_pending is not None or surface.follow_output
                or surface.current_page != "Chat"):
            return
        chat = self.active_chat()
        if not chat:
            return
        _messages, _end, start, _count = self._chat_window(chat)
        if start <= 0:
            return
        bar = surface.scroll.verticalScrollBar()
        if bar.value() <= AUTOLOAD_TOP_MARGIN:
            surface.autoload_armed = False
            self._load_older_messages()

    def _load_older_messages(self):
        surface = self.surface
        if surface.older_pending is not None:
            return
        chat = self.active_chat()
        if not chat:
            return
        _messages, end, old_start, old_count = self._chat_window(chat)
        if old_start <= 0:
            return
        new_count = min(old_count + OLDER_MESSAGE_LOAD, end)

        new_start = max(0, end - new_count)
        if new_start >= old_start:
            return
        anchor = surface.capture_scroll_anchor()
        bar = surface.scroll.verticalScrollBar()
        surface.follow_output = False
        surface.visible_counts[chat["id"]] = new_count
        surface.older_load_token += 1
        surface.older_pending = {
            "chat_id": chat["id"],
            "next_index": new_start,
            "stop_index": old_start,
            "inserted": 0,
            "anchor": anchor,
            "value": bar.value(),
            "token": surface.older_load_token,
        }
        self._show_older_loading()
        surface.older_load_timer.start(0)

    def _show_older_loading(self):
        surface = self.surface
        if surface.loading_label is None:
            surface.loading_label = label("Loading older messages…", muted=True)
            surface.loading_label.setAccessibleName("Loading older messages")
            surface.layout.insertWidget(0, surface.loading_label)
        if surface.older_button is not None:
            surface.older_button.setEnabled(False)

    def _finish_older_loading(self, chat_id=None):
        surface = self.surface
        pending = surface.older_pending
        surface.older_pending = None
        surface.older_load_timer.stop()
        label_widget = surface.loading_label
        surface.loading_label = None
        if label_widget is not None:
            label_widget.hide()
            label_widget.deleteLater()
        if surface.older_button is not None:
            surface.older_button.setEnabled(True)
        self._update_older_messages_button()
        if (pending is not None and surface.active_chat_id == pending["chat_id"]
                and (chat_id is None or pending["chat_id"] == chat_id)):
            surface.schedule_scroll_to_bottom(
                False, pending["value"], False, pending["anchor"])
        surface.update_jump_bottom_button()

    def _update_older_messages_button(self):
        surface = self.surface
        chat = self.active_chat()
        if chat is None or surface.older_button is None:
            return
        _messages, _end, start, _count = self._chat_window(chat)
        if start <= 0:
            surface.older_button.hide()
        else:
            surface.older_button.setText(f"Load older messages ({start} remaining)")
            surface.older_button.show()

    def _older_insert_index(self):
        surface = self.surface
        for index in sorted(surface.frames):
            widget = surface.frames.get(index)
            position = surface.layout.indexOf(widget)
            if position >= 0:
                return position
        return surface.layout.count()

    def _load_older_batch(self):
        surface = self.surface
        pending = surface.older_pending
        if pending is None:
            return
        if (pending["token"] != surface.older_load_token
                or pending["chat_id"] != surface.active_chat_id):
            self._finish_older_loading(pending["chat_id"])
            return
        chat = self.active_chat()
        if chat is None or chat["id"] != pending["chat_id"]:
            self._finish_older_loading(pending["chat_id"])
            return
        messages = chat.get("messages", [])
        start = pending["next_index"]
        stop = min(pending["stop_index"], len(messages))
        if start >= stop:
            self._finish_older_loading(pending["chat_id"])
            return
        high = min(stop, start + OLDER_MESSAGE_BATCH)
        insert_at = self._older_insert_index()
        deferred = []
        with perf_span("chat.older_batch", count=high - start):
            for offset, index in enumerate(range(start, high)):
                frame = surface.message_card(
                    messages[index], chat_id=chat["id"], message_index=index,
                    defer_content=True)
                surface.frames[index] = frame
                surface.layout.insertWidget(insert_at + offset, frame)
                deferred.extend(surface.deferred_callables(frame, index))
        pending["next_index"] = high
        pending["inserted"] += high - start
        surface.enqueue_deferred(deferred)
        surface.schedule_scroll_to_bottom(
            False, pending["value"], False, pending["anchor"])
        self._update_older_messages_button()
        if high < stop:
            surface.older_load_timer.start(0)
        else:
            self._finish_older_loading(pending["chat_id"])
