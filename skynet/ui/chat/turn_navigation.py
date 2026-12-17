"""Turn minimap viewport sync and turn-to-turn jump navigation."""

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QFrame

from skynet.ui.chat.pagination import JUMP_CONTEXT_AFTER


class ChatTurnNavigationMixin:
    """Turn minimap tracking and relative/direct turn jumps for ChatPageFeature."""

    def _visible_turn_span(self, turns):
        """Return the visible turn range plus progress through its replies.

        Message frames give the real content extent, so scrolling through a
        long reply advances the minimap viewport continuously instead of
        waiting for the next prompt to enter the viewport.
        """
        content = self.chat_scroll_content
        viewport = self.chat_scroll.viewport()
        try:
            offset = float(content.mapTo(viewport, QPoint(0, 0)).y())
            top = -offset
            bottom = top + float(viewport.height())
            content_height = float(max(1, content.height()))
        except RuntimeError:
            return None
        starts = {}
        for index in turns:
            frame = self._message_frames.get(index)
            if frame is None:
                continue
            try:
                starts[index] = float(
                    frame.mapTo(content, QPoint(0, 0)).y())
            except RuntimeError:
                continue
        if not starts:
            return None
        bounds = {}
        for position, index in enumerate(turns):
            if index not in starts:
                continue
            next_index = (turns[position + 1]
                          if position + 1 < len(turns) else None)
            end = starts.get(next_index, content_height)
            bounds[index] = (starts[index], max(starts[index], end))

        def locate(y):
            chosen = None
            for index in turns:
                span = bounds.get(index)
                if span is None:
                    continue
                if y >= span[0]:
                    chosen = index
                else:
                    break
            if chosen is None:
                chosen = next(
                    (index for index in turns if index in bounds), None)
            span = bounds.get(chosen)
            if span is None:
                return None, 0.0
            start, end = span
            fraction = 0.0 if end <= start else (y - start) / (end - start)
            return chosen, max(0.0, min(1.0, fraction))

        first, top_fraction = locate(top)
        last, bottom_fraction = locate(bottom)
        if first is None or last is None:
            return None
        return first, top_fraction, last, bottom_fraction

    @staticmethod
    def _turn_at_or_before(turns, index):
        chosen = turns[0]
        for turn in turns:
            if turn <= index:
                chosen = turn
            else:
                break
        return chosen

    def _update_turn_minimap_viewport(self):
        minimap = getattr(self, 'turn_minimap', None)
        if minimap is None:
            return
        turns = minimap.turn_indices()
        if not turns:
            return
        span = self._visible_turn_span(turns)
        if span is not None:
            first, _top_fraction, last, bottom_fraction = span
            # Anchor the marker at the current turn's vertex and let its
            # bottom edge advance as the reader scrolls through the reply.
            minimap.set_viewport(
                first, last, first, (0.0, bottom_fraction))
            return
        first, last = self._visible_message_range()
        if first is None:
            minimap.set_viewport(None, None, minimap.active_turn())
            return
        active = self._turn_at_or_before(turns, first)
        last_turn = (self._turn_at_or_before(turns, last)
                     if last is not None else active)
        minimap.set_viewport(active, last_turn, active)

    def _at_latest_reply(self):
        """Return whether the transcript is resting at its bottom terminal."""
        bar = self.chat_scroll.verticalScrollBar()
        if bar.maximum() <= 0:
            # Everything fits, so the top of the transcript is also its bottom.
            return True
        return (self.scroll_following()
                or bar.maximum() - bar.value() <= 24)

    def _jump_turn_relative(self, step):
        minimap = getattr(self.host, 'turn_minimap', None)
        if minimap is None:
            return
        turns = minimap.turn_indices()
        if not turns:
            return
        # The viewport's active turn can lag behind the turn just jumped to:
        # a short reply cannot always align its prompt with the viewport top, so
        # the previous turn can remain "visible". Anchor repeated traversal to
        # the focused turn instead, or Alt+Up/Down would repeat or skip nodes.
        #
        # The bottom terminal is a traversal stop of its own, after the final
        # turn. Without it, moving up from latest reply lands on the last prompt
        # with no way to return, so Alt+Down is a one-way trip.
        bottom = len(turns)
        focused = minimap.focused_turn()
        if minimap.latest_focused():
            position = bottom
        elif focused in turns:
            position = turns.index(focused)
        elif self._at_latest_reply():
            position = bottom
        elif minimap.active_turn() in turns:
            position = turns.index(minimap.active_turn())
        else:
            position = bottom - 1
        target = max(0, min(bottom, position + int(step)))
        if target == bottom:
            if position == bottom:
                return
            self._scroll_to_bottom()
            minimap.focus_latest()
            return
        self._jump_to_turn(turns[target])

    def _clear_turn_focus(self, *_args):
        minimap = getattr(self.host, 'turn_minimap', None)
        if minimap is not None:
            minimap.clear_focus()

    def _reveal_message(self, chat_id, message_index):
        """Open a chat and scroll to one specific message.

        Notifications use this to land on the response that just arrived,
        rather than only loading the conversation at its latest position.
        """
        host = self.host
        chat = next((item for item in self.chats if item.get('id') == chat_id), None)
        messages = chat.get('messages', []) if chat else []
        if not 0 <= message_index < len(messages):
            return
        self.actions.navigate('Chat')
        if message_index == len(messages) - 1:
            # The newest response belongs at the live bottom. Rendering with
            # follow enabled keeps it there while older deferred cards settle.
            self._set_scroll_follow(True)
            self._render_chat(force_bottom=True)
            return
        end = min(len(messages), message_index + JUMP_CONTEXT_AFTER)
        self._message_window_end[chat_id] = end
        # Keep the target inside the rendered window even when the configured
        # initial count is smaller than the context we ask for.
        self._visible_message_counts[chat_id] = max(
            12, self._initial_message_count(), JUMP_CONTEXT_AFTER + 1)
        self._set_scroll_follow(False)
        self._render_chat()
        revision = self.scroll_render_revision()

        def reveal():
            if revision != self.scroll_render_revision() or chat_id != host.active_chat_id:
                return
            frame = self._message_frames.get(message_index)
            if frame is not None:
                self.chat_scroll.ensureWidgetVisible(frame, 0, 24)

        QTimer.singleShot(0, self.parent, reveal)

    def _jump_to_turn(self, message_index):
        host = self.host
        chat = self.active_chat()
        if not chat or not isinstance(message_index, int) or isinstance(message_index, bool):
            return
        messages = chat.get('messages', [])
        if not 0 <= message_index < len(messages):
            return
        if messages[message_index].get('role') != 'user':
            return
        end = min(len(messages), self._message_window_end.get(chat['id'], len(messages)))
        start = max(0, end - self._visible_message_counts.get(
            chat['id'], self._initial_message_count()))
        if message_index < start or message_index >= end:
            # Rebuild a window that keeps the target near its lower edge, the
            # same approach search uses for messages outside the rendered set.
            self._message_window_end[chat['id']] = min(
                len(messages), message_index + JUMP_CONTEXT_AFTER)
            # The window starts ``visible_count`` messages before its end, so
            # the requested turn must fit inside that count. With the default
            # 12-message window it would otherwise be the one message cut off
            # the top, leaving the jump with no frame to reveal.
            self._visible_message_counts[chat['id']] = max(
                12, self._initial_message_count(), JUMP_CONTEXT_AFTER + 1)
            self._set_scroll_follow(False)
            self._render_chat()
        else:
            self._pause_chat_follow()
        revision = self.scroll_render_revision()
        chat_id = chat['id']

        def reveal():
            if revision != self.scroll_render_revision() or chat_id != host.active_chat_id:
                return
            frame = self._message_frames.get(message_index)
            if frame is None:
                return
            self.chat_scroll.ensureWidgetVisible(frame, 0, 24)
            self._update_turn_minimap_viewport()
            minimap = getattr(self, 'turn_minimap', None)
            if minimap is not None:
                minimap.focus_turn(message_index)
            self._minimap_focus_token += 1
            token = self._minimap_focus_token
            self._minimap_focus_guard = True

            def release_focus_guard():
                # A newer jump owns the guard; only the latest timer clears it.
                if token == self._minimap_focus_token:
                    self._minimap_focus_guard = False

            QTimer.singleShot(500, self.parent, release_focus_guard)
            self._flash_turn_frame(frame)

        QTimer.singleShot(0, self.parent, reveal)

    @staticmethod
    def _flash_turn_frame(wrapper):
        target = wrapper
        if target is None:
            return
        if target.objectName() != 'userMessage':
            target = target.findChild(QFrame, 'userMessage') or target
        try:
            target.setProperty('turnFocus', 'true')
            target.style().unpolish(target)
            target.style().polish(target)
            target.update()
        except RuntimeError:
            return

        def clear():
            try:
                target.setProperty('turnFocus', 'false')
                target.style().unpolish(target)
                target.style().polish(target)
                target.update()
            except RuntimeError:
                pass

        QTimer.singleShot(900, target, clear)

