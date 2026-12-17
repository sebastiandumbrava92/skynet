"""Chat scroll anchoring, follow, and jump-to-bottom behavior."""

from __future__ import annotations

from contextlib import contextmanager

from PySide6.QtCore import QPoint

from skynet.ui.chat.machines.scroll import (
    ChatChanged,
    JumpToBottom,
    Pause,
    RangeChanged,
    RememberValue,
    RenderStarted,
    RestoreInvalidated,
    RestoreSettled,
    ScheduleFollow,
    ScheduleRestore,
    ScrollAnchor,
    ScrollEffectKind,
    ScrollState,
    SetFollow,
    SetSuspended,
    SetUnread,
    UserScrolled,
    ViewportResized,
    follow_after_scroll,
    reduce_scroll,
)


class ChatScrollMixin:
    # -- scroll intent machine ---------------------------------------

    def _scroll_state_value(self):
        state = getattr(self, '_scroll_state', None)
        if state is None:
            state = self._scroll_state = ScrollState(
                chat_id=getattr(self.host, 'active_chat_id', None))
        return state

    def _dispatch_scroll(self, event):
        transition = reduce_scroll(self._scroll_state_value(), event)
        self._scroll_state = transition.state
        self._apply_scroll_effects(transition.effects)
        return transition

    def _apply_scroll_effects(self, effects):
        for effect in effects:
            kind = effect.kind
            if kind is ScrollEffectKind.START_SCROLL_TIMER:
                self._chat_scroll_timer.start(0)
            elif kind is ScrollEffectKind.START_SETTLE_TIMER:
                self._chat_scroll_settle_timer.start(40)
            elif kind is ScrollEffectKind.START_VERIFY_TIMER:
                self._chat_scroll_verify_timer.start(effect.delay_ms)
            elif kind is ScrollEffectKind.CANCEL_TIMERS:
                self._chat_scroll_timer.stop()
                self._chat_scroll_settle_timer.stop()
                self._chat_scroll_verify_timer.stop()
            elif kind is ScrollEffectKind.SCROLL_TO_MAX:
                bar = self.chat_scroll.verticalScrollBar()
                self._set_chat_scroll_value(bar.maximum())
            elif kind is ScrollEffectKind.UPDATE_PILL:
                self._update_jump_bottom_button()
            elif kind is ScrollEffectKind.UPDATE_MINIMAP:
                self._update_turn_minimap_viewport()
            elif kind is ScrollEffectKind.CLEAR_FOCUS:
                if not getattr(self, '_minimap_focus_guard', False):
                    self._clear_turn_focus()
            elif kind is ScrollEffectKind.SCHEDULE_OLDER_AUTOLOAD:
                self.pagination._schedule_older_autoload()

    def scroll_following(self):
        return self._scroll_state_value().follow

    def scroll_unread(self):
        return self._scroll_state_value().unread

    def scroll_render_revision(self):
        return self._scroll_state_value().render_revision

    def scroll_user_revision(self):
        return self._scroll_state_value().user_revision

    def _set_scroll_follow(self, value):
        self._dispatch_scroll(SetFollow(bool(value)))

    def _mark_scroll_unread(self):
        self._dispatch_scroll(SetUnread(True))

    def _begin_scroll_render(self, force_bottom=False):
        self._dispatch_scroll(RenderStarted(force_bottom=force_bottom))

    def _reset_scroll_for_chat(self, chat_id, follow=True):
        self._dispatch_scroll(ChatChanged(chat_id, follow=follow))

    @staticmethod
    def _coerce_scroll_anchor(anchor):
        if anchor is None or isinstance(anchor, ScrollAnchor):
            return anchor
        try:
            return ScrollAnchor(int(anchor[0]), int(anchor[1]))
        except (TypeError, ValueError, IndexError):
            return None

    # -- measurement helpers -----------------------------------------

    def _capture_chat_scroll_anchor(self):
        host = self.host
        viewport = self.chat_scroll.viewport()
        for index in range(self.chat_scroll_layout.count()):
            widget = self.chat_scroll_layout.itemAt(index).widget()
            if widget is None or widget.property('scrollMessageIndex') is None:
                continue
            top = widget.mapTo(viewport, QPoint(0, 0)).y()
            if top + widget.height() > 0:
                anchor = (widget.property('scrollMessageIndex'), top)
                self._last_chat_scroll_anchor = anchor
                self._last_chat_scroll_chat_id = host.active_chat_id
                return anchor
        # A render can clear and rebuild the layout faster than Qt performs its
        # geometry pass. Reuse the last valid anchor for the same conversation
        # instead of silently losing the reader's position.
        if self._last_chat_scroll_chat_id == host.active_chat_id:
            return self._last_chat_scroll_anchor
        return None

    def _reset_chat_scroll_anchor(self):
        self._last_chat_scroll_anchor = None
        self._last_chat_scroll_chat_id = self.host.active_chat_id

    @contextmanager
    def _suspend_chat_scroll_tracking(self):
        previous = getattr(self, '_scroll_tracking_suspended', False)
        self._scroll_tracking_suspended = True
        self._dispatch_scroll(SetSuspended(True))
        try:
            yield
        finally:
            self._scroll_tracking_suspended = previous
            self._dispatch_scroll(SetSuspended(bool(previous)))

    @contextmanager
    def _suspend_chat_repaint(self):
        """Hide layout churn while a conversation is rebuilt in one pass."""
        scroll = self.chat_scroll
        enabled = scroll.updatesEnabled()
        scroll.setUpdatesEnabled(False)
        try:
            yield
        finally:
            scroll.setUpdatesEnabled(enabled)

    def _set_chat_scroll_value(self, value):
        bar = self.chat_scroll.verticalScrollBar()
        with self._suspend_chat_scroll_tracking():
            bar.setValue(max(bar.minimum(), min(int(value), bar.maximum())))
            self._dispatch_scroll(RememberValue(bar.value()))

    def _schedule_scroll_to_bottom(self, force=False, restore_value=None,
                                   follow_output=None, anchor=None):
        state = self._scroll_state_value()
        should_follow = bool(
            force or (state.follow if follow_output is None else follow_output))
        if not should_follow and restore_value is None:
            return
        anchor = self._coerce_scroll_anchor(anchor)
        if should_follow:
            self._dispatch_scroll(ScheduleFollow(
                value=restore_value, anchor=anchor, force=True))
        else:
            self._dispatch_scroll(ScheduleRestore(
                value=restore_value, anchor=anchor))

    def _reveal_chat_scroll(self, force=False):
        if not force and getattr(self, '_deferred_render_queue', None):
            return
        if getattr(self, '_reveal_scroll_on_settle', False):
            self._reveal_scroll_on_settle = False
            overlay = getattr(self, 'chat_loading_overlay', None)
            if overlay is not None:
                overlay.hide()
            self.chat_scroll.setUpdatesEnabled(True)

    def _settle_chat_scroll(self):
        state = self._scroll_state_value()
        request = state.restore
        if request is None:
            self._reveal_chat_scroll()
            return
        if not state.restore_valid():
            self._dispatch_scroll(RestoreInvalidated())
            self._reveal_chat_scroll()
            return
        bar = self.chat_scroll.verticalScrollBar()
        target = bar.maximum() if request.follow else request.value
        if not request.follow and request.anchor is not None:
            message_index, old_top = (
                request.anchor.message_index, request.anchor.top)
            for index in range(self.chat_scroll_layout.count()):
                widget = self.chat_scroll_layout.itemAt(index).widget()
                if (widget is not None
                        and widget.property('scrollMessageIndex') == message_index):
                    target = (bar.value()
                              + widget.mapTo(
                                  self.chat_scroll.viewport(), QPoint(0, 0)).y()
                              - old_top)
                    break
        if target is not None:
            self._set_chat_scroll_value(target)
        self._dispatch_scroll(RestoreSettled())
        self._reveal_chat_scroll()
        self.actions.refresh_visible_dirty_frames()
        self._schedule_pinned_header_update()

    def _scroll_to_bottom(self):
        host = self.host
        self._clear_turn_focus()
        if host.active_chat_id in self._message_window_end:
            self._message_window_end.pop(host.active_chat_id, None)
            self._visible_message_counts[host.active_chat_id] = (
                self._initial_message_count())
            self._render_chat(force_bottom=True)
            return
        bar = self.chat_scroll.verticalScrollBar()
        self._dispatch_scroll(JumpToBottom(bar.maximum()))
        self._update_jump_bottom_button()
        self._schedule_pinned_header_update()

    def _chat_viewport_resized(self):
        state = self._scroll_state_value()
        request = state.restore if state.restore_valid() else None
        anchor = request.anchor if request is not None else None
        if anchor is None:
            anchor = self._coerce_scroll_anchor(
                self._capture_chat_scroll_anchor())
        bar = self.chat_scroll.verticalScrollBar()
        self._dispatch_scroll(ViewportResized(bar.value(), anchor))
        minimap = getattr(self, 'turn_minimap', None)
        if minimap is not None:
            minimap.schedule_reposition()
        self._update_turn_minimap_viewport()
        self._schedule_pinned_header_update()

    def _pause_chat_follow(self):
        self._dispatch_scroll(Pause())

    def _chat_scroll_released(self):
        bar = self.chat_scroll.verticalScrollBar()
        if bar.maximum() - bar.value() <= 24:
            self._scroll_to_bottom()

    def _chat_scroll_changed(self, value):
        if getattr(self, '_scroll_tracking_suspended', False):
            return
        state = self._scroll_state_value()
        if value == state.last_value:
            return
        bar = self.chat_scroll.verticalScrollBar()
        moving_down = value > state.last_value
        follow = follow_after_scroll(
            value, bar.maximum(), moving_down, bar.isSliderDown())
        anchor = None if follow else self._coerce_scroll_anchor(
            self._capture_chat_scroll_anchor())
        self._dispatch_scroll(UserScrolled(
            value=value, maximum=bar.maximum(), moving_down=moving_down,
            slider_down=bar.isSliderDown(), anchor=anchor))
        self._schedule_pinned_header_update()

    def _chat_range_changed(self, minimum, maximum):
        host = self.host
        if getattr(self, '_scroll_tracking_suspended', False):
            return
        if host.shell_feature.current_page != "Chat":
            self._dispatch_scroll(RememberValue(
                max(minimum, min(self._scroll_state_value().last_value, maximum))))
            self._schedule_pinned_header_update()
            return
        # Qt still has to update content geometry and clamp its value after
        # emitting rangeChanged. Restore only on the next event-loop turn.
        self._dispatch_scroll(RangeChanged(minimum, maximum))
        self._schedule_pinned_header_update()

    def _update_jump_bottom_button(self):
        host = self.host
        if not hasattr(host, "jump_bottom_button"):
            return
        bar = self.chat_scroll.verticalScrollBar()
        chat = self.active_chat()
        state = self._scroll_state_value()
        has_messages = bool(chat and chat.get("messages"))
        # Follow mode is the intent to stay at the bottom. Do not flash the
        # jump control while deferred Markdown reflow is still growing the
        # document and the scrollbar has not caught up yet.
        away_from_bottom = (has_messages and bar.maximum() > 0
                            and not state.follow
                            and bar.maximum() - bar.value() > 24)
        unread = state.unread
        self.jump_bottom_button.setText("New reply" if unread else "Latest reply")
        self.jump_bottom_button.setProperty("unread", "true" if unread else "false")
        self.jump_bottom_button.style().unpolish(self.jump_bottom_button)
        self.jump_bottom_button.style().polish(self.jump_bottom_button)
        older_section = bool(chat and self._message_window_end.get(
            chat["id"], len(chat["messages"])) < len(chat["messages"]))
        self.jump_bottom_button.setVisible(away_from_bottom or older_section)
