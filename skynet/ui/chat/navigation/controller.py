"""Turn minimap controller: navigation state, placement, timers, and input."""

from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QWidget

from skynet.platform.constants import TURN_MINIMAP_GUTTER, TURN_MINIMAP_LEFT
from skynet.settings import DEFAULT_TURN_MINIMAP_STYLE
from skynet.ui.chat.navigation.easing import frame_alpha
from skynet.ui.chat.navigation.interaction import NavigatorInteractionMixin
from skynet.ui.chat.navigation.model import (
    NavigationSnapshot,
    normalize_turns,
)
from skynet.ui.chat.navigation.style import NavigationFrame, StyleLayout
from skynet.ui.chat.navigation.styles import create_style, get_style_spec
from skynet.ui.chat.navigation.support import (
    _ANIMATION_INTERVAL_MS,
    _DRAFT_STEP,
    _EMPHASIS_STEP,
    _HIT_RADIUS,
    _MARKER_MIN_LENGTH,
    _MARKER_STEP,
    _SPIN_INTERVAL_MS,
    _SPIN_STEP,
)


class TurnMinimap(NavigatorInteractionMixin, QWidget):
    """Styleable turn navigation strip pinned beside the reading column."""

    turn_activated = Signal(int)
    latest_activated = Signal()
    style_changed = Signal(str)

    def __init__(self, parent=None, motion=None, style_id=None):
        super().__init__(parent)
        self.motion = motion
        self.setObjectName('turnMinimap')
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoFillBackground(False)
        # No widget-level tooltip: Qt's delayed tooltip would replace the
        # per-vertex content preview. The shortcut hint lives inside that
        # preview instead (see NavigatorInteractionMixin._tooltip_text).
        self._chat_id = None
        self._column_widget = None
        self._overlay = None
        self._surface_enabled = True
        self._desired_visible = False
        self._turns = ()
        self._turn_by_index = {}
        self._order_by_index = {}
        self._all_positions = []
        self._all_indices = []
        self._all_ys = []
        self._dot_positions = []
        self._draft_y = 0.0
        self._draft_active = False
        self._focused_index = None
        # The bottom terminal (latest reply/draft slot) is a keyboard stop of
        # its own, after the final turn. It has no message index, so track it
        # separately from the turn focus.
        self._latest_focused = False
        self._active_index = None
        self._hover_index = None
        # Per-turn emphasis amounts so hover and focus can fade in and out
        # instead of switching state in a single frame.
        self._hover_amounts = {}
        self._focus_amounts = {}
        self._draft_fill = 0.0
        self._draft_fill_target = 0.0
        self._draft_visibility = 1.0
        # Cumulative activity for the live turn. Kept outside the style so a
        # style switch mid-stream can carry the measured reply across.
        self._live_characters = 0
        # The bottom terminal acts as the latest-reply target: the draft slot
        # when it is visible, otherwise the newest turn while a reply streams.
        self._latest_hover = 0.0
        self._latest_hover_target = 0.0
        self._ignore_next_running_transition = False
        self._ignore_next_entrance = False
        # Animated viewport marker along the spine.
        self._marker_center = None
        self._marker_target_center = None
        self._marker_length = 0.0
        self._marker_target_length = 0.0
        self._marker_opacity = 0.0
        self._marker_opacity_target = 0.0
        self._search_turns = set()
        self._search_active = None
        self._viewport = (None, None)
        self._viewport_fractions = (0.0, 0.0)
        self._scroll_bar = None
        self._last_anim_time = None
        self._spin_phase = 0
        self._style = create_style(style_id or DEFAULT_TURN_MINIMAP_STYLE)
        self._style_id = self._style.spec.id
        self.setFixedWidth(self._style.spec.width)
        self._layout = StyleLayout(
            width=float(max(1, self.width())),
            turn_positions=(), sampled_positions=(),
            draft_y=0.0, latest_y=None,
            hit_targets=(), turn_by_index={},
        )
        self._apply_style_accessibility()
        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(_ANIMATION_INTERVAL_MS)
        self._anim_timer.timeout.connect(self._animate)
        # Parent layout changes (window maximize/restore, panel toggles) can
        # arrive before the reading column has finished resizing. Coalesce a
        # follow-up pass so the strip lands beside the final column geometry.
        self._reposition_timer = QTimer(self)
        self._reposition_timer.setSingleShot(True)
        self._reposition_timer.setInterval(0)
        self._reposition_timer.timeout.connect(self.reposition)
        # The running-turn ring rotates independently of the easing timer so
        # it keeps moving after the timeline has settled mid-response.
        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(_SPIN_INTERVAL_MS)
        self._spin_timer.timeout.connect(self._advance_spin)
        self._layout_positions()
        self.hide()

    # -- state -------------------------------------------------------

    def set_scroll_bar(self, scroll_bar):
        self._scroll_bar = scroll_bar

    def set_column_widget(self, widget):
        """Track the reading column so the strip can sit just to its right."""
        old = getattr(self, '_column_widget', None)
        if old is not None and old is not widget:
            try:
                old.removeEventFilter(self)
            except RuntimeError:
                pass
        self._column_widget = widget
        if widget is not None:
            widget.installEventFilter(self)
            self.schedule_reposition()

    def set_surface_enabled(self, enabled):
        """Show or hide the strip without discarding its turn state."""
        enabled = bool(enabled)
        if enabled == self._surface_enabled:
            return
        self._surface_enabled = enabled
        if enabled:
            self.reposition()
            return
        self._anim_timer.stop()
        self._spin_timer.stop()
        self._desired_visible = False
        self.hide()

    def surface_enabled(self):
        return self._surface_enabled

    def set_style(self, style_id):
        spec = get_style_spec(style_id)
        if spec.id == self._style_id:
            return spec.id
        now = time.monotonic()
        self._style_id = spec.id
        self._style = create_style(spec.id)
        self._style.reset(now)
        self._style.set_turns(
            self._snapshot(), previous_last=self._previous_last(),
            ignore_running_transition=True, ignore_next_entrance=True,
            now=now)
        if self._running and self._turns:
            # Carry the measured part of the live reply into the new style so
            # switching mid-stream does not collapse its edge to the floor.
            self._style.note_activity(self._live_characters, now)
        self._style.snap(now, reduced_motion=True)
        self._apply_style_accessibility()
        if self.width() != spec.width:
            self.setFixedWidth(spec.width)
        self._layout_positions()
        self._sync_spin_timer()
        self._start_animation()
        self.updateGeometry()
        self.style_changed.emit(spec.id)
        self.reposition()
        self.update()
        return spec.id

    def style_id(self):
        return self._style_id

    def reserved_width(self):
        """Total horizontal space the navigator reserves beside the column."""
        return TURN_MINIMAP_LEFT + self._style.spec.width + TURN_MINIMAP_GUTTER

    def _apply_style_accessibility(self):
        spec = self._style.spec
        self.setAccessibleName(spec.accessible_name)
        self.setAccessibleDescription(spec.accessible_description)

    def visual_state(self):
        getter = getattr(self._style, 'visual_state', None)
        return getter() if callable(getter) else None

    def set_chat_id(self, chat_id):
        if chat_id == self._chat_id:
            return
        self._chat_id = chat_id
        # The first turn snapshot for a chat describes existing state. In
        # particular, a persisted running turn must not replay the submit pulse.
        self._ignore_next_running_transition = True
        self._focused_index = None
        self._latest_focused = False
        self._active_index = None
        self._hover_index = None
        self._viewport = (None, None)
        self._viewport_fractions = (0.0, 0.0)
        self._search_turns = set()
        self._search_active = None
        self._style.reset(time.monotonic())
        self._hover_amounts = {}
        self._focus_amounts = {}
        self._draft_fill = 0.0
        self._draft_fill_target = 1.0 if self._draft_active else 0.0
        self._draft_visibility = 1.0
        self._latest_hover = 0.0
        self._latest_hover_target = 0.0
        self._ignore_next_entrance = True
        self._marker_center = None
        self._marker_target_center = None
        self._marker_length = 0.0
        self._marker_target_length = 0.0
        self._marker_opacity = 0.0
        self._marker_opacity_target = 0.0
        self._spin_phase = 0
        self._last_anim_time = None
        self._live_characters = 0
        self._anim_timer.stop()
        self._spin_timer.stop()
        self._layout_positions()
        self.update()

    def set_draft_active(self, active):
        active = bool(active)
        if active == self._draft_active:
            return
        self._draft_active = active
        self._draft_fill_target = 1.0 if active else 0.0
        self._start_animation()
        self.update()

    def focus_turn(self, index):
        if index in self._turn_by_index:
            self._focused_index = index
            self._latest_focused = False
            self._start_animation()
            self.update()

    def focused_turn(self):
        return self._focused_index

    def focus_latest(self):
        """Mark the bottom terminal as the keyboard traversal cursor."""
        if self._latest_focused and self._focused_index is None:
            return
        self._focused_index = None
        self._latest_focused = True
        self._start_animation()
        self.update()

    def latest_focused(self):
        return self._latest_focused

    def clear_focus(self):
        if self._focused_index is not None or self._latest_focused:
            self._focused_index = None
            self._latest_focused = False
            self._start_animation()
            self.update()

    def set_turns(self, turns):
        ignore_running_transition = self._ignore_next_running_transition
        self._ignore_next_running_transition = False
        previous_last = self._previous_last()
        self._turns = tuple(normalize_turns(turns))
        self._turn_by_index = {turn.index: turn for turn in self._turns}
        self._order_by_index = {
            turn.index: order for order, turn in enumerate(self._turns)}
        new_last = self._turns[-1].index if self._turns else None
        if not self._running or new_last != previous_last:
            self._live_characters = 0
        self._prune_turn_state()
        self._style.set_turns(
            self._snapshot(), previous_last=previous_last,
            ignore_running_transition=ignore_running_transition,
            ignore_next_entrance=self._ignore_next_entrance,
            now=time.monotonic())
        self._ignore_next_entrance = False
        self._layout_positions()
        self._sync_spin_timer()
        self._start_animation()
        self.update()

    def _previous_last(self):
        return self._turns[-1].index if self._turns else None

    def _snapshot(self):
        return NavigationSnapshot(
            turns=self._turns,
            draft_visible=self.draft_visible(),
            active_index=self._active_index,
            focused_index=self._focused_index,
            search_turns=frozenset(self._search_turns),
            search_active=self._search_active,
        )

    def _prune_turn_state(self):
        indices = set(self._turn_by_index)
        if self._active_index not in indices:
            self._active_index = None
        if self._hover_index not in indices:
            self._hover_index = None
        if self._focused_index not in indices:
            self._focused_index = None
        if not indices:
            self._latest_focused = False
        first_view, last_view = self._viewport
        if ((first_view is not None and first_view not in indices)
                or (last_view is not None and last_view not in indices)):
            self._viewport = (None, None)
            self._viewport_fractions = (0.0, 0.0)
        self._search_turns &= indices
        if self._search_active not in indices:
            self._search_active = None
        self._hover_amounts = {
            index: value for index, value in self._hover_amounts.items()
            if index in indices}
        self._focus_amounts = {
            index: value for index, value in self._focus_amounts.items()
            if index in indices}

    def set_viewport(self, first_index, last_index, active_index=None,
                     fractions=None):
        self._viewport = (first_index, last_index)
        self._viewport_fractions = (
            fractions if fractions is not None else (0.0, 0.0))
        if active_index is not None:
            self._active_index = active_index
        self._sync_viewport_marker()
        self._start_animation()
        self.update()

    def set_search_matches(self, turns, active=None):
        """Mark turns containing conversation-search matches."""
        indices = set(self._turn_by_index)
        self._search_turns = {
            index for index in turns or () if index in indices}
        self._search_active = active if active in self._search_turns else None
        self._layout_positions()
        self._start_animation()
        self.update()

    def note_response_activity(self, characters=0):
        """Grow the live edge as assistant activity arrives."""
        if not self._running or not self._turns:
            return
        characters = max(0, int(characters or 0))
        self._live_characters = max(self._live_characters, characters)
        self._style.note_activity(self._live_characters, time.monotonic())
        self._start_animation()
        self.update()

    def live_started(self):
        getter = getattr(self._style, 'live_started', None)
        return bool(getter()) if callable(getter) else False

    def search_active(self):
        return self._search_active

    def turn_indices(self):
        return [turn.index for turn in self._turns]

    def active_turn(self):
        return self._active_index

    def draft_visible(self):
        return not self._turns or self._style.draft_visible()

    @property
    def _running(self):
        return bool(self._turns and self._turns[-1].running)

    # -- animation ---------------------------------------------------

    def _reduced_motion(self):
        if self.motion is not None:
            return not self.motion.resolved.interface_enabled
        app = QApplication.instance()
        return bool(app is not None
                    and app.property('skynet_reduced_motion'))

    @staticmethod
    def _snap_amounts(amounts, target_index):
        amounts.clear()
        if target_index is not None:
            amounts[target_index] = 1.0

    @staticmethod
    def _amounts_pending(amounts, target_index):
        for index, value in amounts.items():
            if index != target_index and value > 0.01:
                return True
        return (target_index is not None
                and amounts.get(target_index, 0.0) < 0.99)

    @staticmethod
    def _step_amounts(amounts, target_index, alpha):
        changed = False
        indices = set(amounts)
        if target_index is not None:
            indices.add(target_index)
        for index in indices:
            target = 1.0 if index == target_index else 0.0
            value = amounts.get(index, 0.0)
            if abs(target - value) > 0.01:
                value += (target - value) * alpha
                changed = True
            else:
                value = target
            if value <= 0.001 and target == 0.0:
                amounts.pop(index, None)
            else:
                amounts[index] = value
        return changed

    def _style_pending(self):
        return self._style.pending(time.monotonic())

    def _marker_pending(self):
        if abs(self._marker_opacity_target - self._marker_opacity) > 0.01:
            return True
        return (self._marker_center is not None
                and self._marker_target_center is not None
                and (abs(self._marker_target_center
                         - self._marker_center) > 0.25
                     or abs(self._marker_target_length
                            - self._marker_length) > 0.25))

    def _draft_visibility_target(self):
        return 1.0 if self.draft_visible() else 0.0

    def _marker_span(self):
        first, last = self._viewport
        top_fraction, bottom_fraction = self._viewport_fractions
        if first is None or last is None:
            return None
        y_first = self._layout.y_for_index(first, top_fraction)
        y_last = self._layout.y_for_index(last, bottom_fraction)
        if y_first is None or y_last is None:
            return None
        top, bottom = sorted((y_first, y_last))
        return top, max(_MARKER_MIN_LENGTH, bottom - top)

    def _sync_viewport_marker(self, follow_layout=False):
        span = self._marker_span()
        if span is None:
            # Keep the last geometry so the marker can fade out in place.
            self._marker_target_center = None
            self._marker_target_length = 0.0
            self._marker_opacity_target = 0.0
            return
        top, length = span
        center = top + length / 2.0
        if self._marker_center is None or self._reduced_motion():
            self._marker_center = center
            self._marker_length = length
        elif follow_layout and self._marker_target_center is not None:
            # A live/settle reflow moves both the target and the currently
            # displayed marker by the same delta, so in-flight scroll easing
            # keeps its lag instead of snapping to the new anchor.
            self._marker_center += center - self._marker_target_center
            self._marker_length = max(
                _MARKER_MIN_LENGTH,
                self._marker_length + length - self._marker_target_length)
        self._marker_target_center = center
        self._marker_target_length = length
        self._marker_opacity_target = 1.0

    def _snap_to_targets(self):
        """Land on the target state without easing (reduced-motion mode)."""
        self._style.snap(
            time.monotonic(), reduced_motion=self._reduced_motion())
        self._draft_fill = self._draft_fill_target
        self._draft_visibility = self._draft_visibility_target()
        self._latest_hover = self._latest_hover_target
        self._snap_amounts(self._hover_amounts, self._hover_index)
        self._snap_amounts(self._focus_amounts, self._focused_index)
        if self._marker_target_center is not None:
            self._marker_center = self._marker_target_center
            self._marker_length = self._marker_target_length
            self._marker_opacity = 1.0
        else:
            self._marker_center = None
            self._marker_length = 0.0
            self._marker_opacity = 0.0
        self._marker_opacity_target = self._marker_opacity
        self._last_anim_time = None
        self._anim_timer.stop()

    def _common_pending(self):
        return (abs(self._draft_fill_target - self._draft_fill) > 0.01
                or abs(self._draft_visibility_target()
                       - self._draft_visibility) > 0.01
                or abs(self._latest_hover_target
                       - self._latest_hover) > 0.01
                or self._amounts_pending(
                    self._hover_amounts, self._hover_index)
                or self._amounts_pending(
                    self._focus_amounts, self._focused_index)
                or self._marker_pending())

    def _start_animation(self):
        pending = self._style_pending() or self._common_pending()
        if self._reduced_motion():
            if pending:
                self._snap_to_targets()
                self._layout_positions()
                self.update()
            else:
                self._anim_timer.stop()
            return
        if pending and self.isVisible() and not self._anim_timer.isActive():
            self._last_anim_time = None
            self._anim_timer.start()

    def _advance_spin(self):
        if (self._reduced_motion() or not self._style.requires_spin()
                or not self.isVisible()):
            self._spin_timer.stop()
            return
        self._spin_phase = (self._spin_phase + _SPIN_STEP) % 360
        self.update()

    def _sync_spin_timer(self):
        timer = getattr(self, '_spin_timer', None)
        if timer is None:
            return
        if (self._style.requires_spin() and self.isVisible()
                and not self._reduced_motion()):
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()

    def _step_emphasis(self, dt_ms):
        alpha = frame_alpha(_EMPHASIS_STEP, dt_ms)
        draft_alpha = frame_alpha(_DRAFT_STEP, dt_ms)
        if abs(self._draft_fill_target - self._draft_fill) > 0.01:
            self._draft_fill += (
                self._draft_fill_target - self._draft_fill) * draft_alpha
        elif self._draft_fill != self._draft_fill_target:
            self._draft_fill = self._draft_fill_target
        target_visibility = self._draft_visibility_target()
        if abs(target_visibility - self._draft_visibility) > 0.01:
            self._draft_visibility += (
                target_visibility - self._draft_visibility) * draft_alpha
        elif self._draft_visibility != target_visibility:
            self._draft_visibility = target_visibility
        if abs(self._latest_hover_target - self._latest_hover) > 0.01:
            self._latest_hover += (
                self._latest_hover_target - self._latest_hover) * alpha
        elif self._latest_hover != self._latest_hover_target:
            self._latest_hover = self._latest_hover_target
        self._step_amounts(
            self._hover_amounts, self._hover_index, alpha)
        self._step_amounts(
            self._focus_amounts, self._focused_index, alpha)

    def _step_marker(self, dt_ms):
        alpha = frame_alpha(_MARKER_STEP, dt_ms)
        if (self._marker_center is not None
                and self._marker_target_center is not None):
            if abs(self._marker_target_center
                   - self._marker_center) > 0.25:
                self._marker_center += (
                    self._marker_target_center
                    - self._marker_center) * alpha
            else:
                self._marker_center = self._marker_target_center
            if abs(self._marker_target_length
                   - self._marker_length) > 0.25:
                self._marker_length += (
                    self._marker_target_length
                    - self._marker_length) * alpha
            else:
                self._marker_length = self._marker_target_length
        if abs(self._marker_opacity_target
               - self._marker_opacity) > 0.01:
            self._marker_opacity += (
                self._marker_opacity_target
                - self._marker_opacity) * alpha
        else:
            self._marker_opacity = self._marker_opacity_target
        if (self._marker_opacity_target <= 0.001
                and self._marker_opacity <= 0.001):
            self._marker_center = None
            self._marker_length = 0.0
            self._marker_opacity = 0.0

    def _animation_finished(self):
        return not self._style_pending() and not self._common_pending()

    def _animate(self):
        if self._reduced_motion():
            self._snap_to_targets()
            self._layout_positions(follow_layout=True)
            self.update()
            return
        now = time.monotonic()
        if self._last_anim_time is None:
            dt_ms = float(_ANIMATION_INTERVAL_MS)
        else:
            dt_ms = (now - self._last_anim_time) * 1000.0
        self._last_anim_time = now
        if dt_ms > 200.0:
            # A long modal/IO stall should not replay a slow catch-up. Land on
            # the current targets instead.
            self._snap_to_targets()
            self._layout_positions(follow_layout=True)
            self.update()
            # A future glow hold is still pending after the snap; restart so
            # its deadline is observed instead of leaving the pulse stuck on.
            self._start_animation()
            return
        dt_ms = max(1.0, min(dt_ms, 64.0))
        layout_changed = self._style.advance(dt_ms, now)
        self._step_emphasis(dt_ms)
        # Layout first: live/reference motion can move the marker's anchors.
        if layout_changed:
            # Reflow follows the dots directly; only viewport scrolling eases.
            self._layout_positions(follow_layout=True)
        self._step_marker(dt_ms)
        finished = self._animation_finished()
        if finished:
            # Land exactly on the targets so later layouts are stable.
            self._snap_to_targets()
            self._layout_positions(follow_layout=True)
        self.update()
        if finished:
            self._anim_timer.stop()

    # -- geometry ----------------------------------------------------

    def reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        self._track_overlay(parent)
        self._track_layout(parent)
        width = self._style.spec.width
        reserved = self.reserved_width()
        height = max(40, parent.height() - 16)
        column_right = 0.0
        column = self._column_widget
        if column is not None:
            try:
                left = column.mapTo(parent, QPoint(0, 0)).x()
                column_right = float(left + column.width())
            except RuntimeError:
                column_right = 0.0
        if column_right <= 0:
            column_width = min(800, max(0, parent.width() - 2 * reserved))
            column_right = (parent.width() + column_width) / 2.0
        x = round(column_right + TURN_MINIMAP_GUTTER)
        limit = parent.width()
        overlay = self._overlay
        if overlay is not None:
            try:
                occupies = getattr(overlay, 'occupies_right_rail', None)
                blocks = (bool(occupies()) if callable(occupies)
                          else overlay.isVisible())
                if blocks:
                    limit = min(limit, overlay.x() - TURN_MINIMAP_GUTTER)
            except RuntimeError:
                self._overlay = None
        fits = (self._surface_enabled and x >= 0
                and x + width + TURN_MINIMAP_GUTTER <= limit)
        geometry_changed = (
            self.x() != x or self.y() != 8
            or self.width() != width or self.height() != height)
        visible_changed = fits != self._desired_visible
        if self.width() != width:
            self.setFixedWidth(width)
        if self.height() != height:
            self.setFixedHeight(height)
        if self.x() != x or self.y() != 8:
            self.move(x, 8)
        self._desired_visible = fits
        if visible_changed:
            self.setVisible(fits)
        self._sync_spin_timer()
        if geometry_changed or visible_changed:
            self._layout_positions()
            self._start_animation()
            self.raise_()

    def schedule_reposition(self):
        """Reposition after the current layout pass has settled."""
        timer = getattr(self, '_reposition_timer', None)
        if timer is not None:
            timer.start()

    def _track_overlay(self, parent):
        """Follow the subagent overlay so the strip updates when it opens or closes."""
        try:
            overlay = parent.findChild(QWidget, 'subagentOverlay')
        except RuntimeError:
            overlay = None
        if overlay is self._overlay:
            return
        if self._overlay is not None:
            try:
                self._overlay.removeEventFilter(self)
            except RuntimeError:
                pass
        self._overlay = overlay
        if overlay is not None:
            overlay.installEventFilter(self)

    def _track_layout(self, parent):
        """Watch the parent and reading column for move/resize-only changes."""
        watched = getattr(self, '_layout_watched', None)
        targets = (parent, self._column_widget)
        if watched == targets:
            return
        if watched is not None:
            for widget in watched:
                if widget is None:
                    continue
                try:
                    widget.removeEventFilter(self)
                except RuntimeError:
                    pass
        self._layout_watched = targets
        for widget in targets:
            if widget is not None:
                widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize,
                            QEvent.Type.Show, QEvent.Type.Hide):
            parent = self.parentWidget()
            if (watched is self._overlay or watched is parent
                    or watched is self._column_widget):
                self.schedule_reposition()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        self._layout_positions()
        self._start_animation()
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # Resume any motion that was paused while the strip was offscreen.
        self._sync_spin_timer()
        self._start_animation()

    def hideEvent(self, event):
        reposition = getattr(self, '_reposition_timer', None)
        if reposition is not None:
            reposition.stop()
        timer = getattr(self, '_anim_timer', None)
        if timer is not None:
            timer.stop()
        spin = getattr(self, '_spin_timer', None)
        if spin is not None:
            spin.stop()
        super().hideEvent(event)

    def _layout_positions(self, follow_layout=True):
        self._layout = self._style.layout(
            self._snapshot(), float(max(1, self.width())),
            float(max(1, self.height())))
        self._all_positions = list(self._layout.turn_positions)
        self._all_indices = [index for index, _y in self._all_positions]
        self._all_ys = [y for _index, y in self._all_positions]
        self._dot_positions = list(self._layout.sampled_positions)
        self._draft_y = (self._layout.draft_y
                         if self._layout.draft_y is not None
                         else float(self.height()))
        self._sync_viewport_marker(follow_layout=follow_layout)

    def _y_for_index(self, index, fraction=0.0):
        return self._layout.y_for_index(index, fraction)

    def _nearest_turn(self, y, radius=None):
        return self._layout.nearest_turn(y, radius)

    def _latest_y(self):
        """Return the bottom terminal that opens the latest reply."""
        return self._layout.latest_y

    def _over_latest(self, y):
        latest_y = self._latest_y()
        return latest_y is not None and abs(y - latest_y) <= _HIT_RADIUS

    def _set_latest_hover(self, active):
        target = 1.0 if active else 0.0
        if abs(target - self._latest_hover_target) <= 0.001:
            return
        self._latest_hover_target = target
        self._start_animation()
        self.update()

    def _frame(self):
        span = None
        if (self._marker_center is not None and self._marker_length > 0
                and self._marker_opacity > 0.01):
            span = (
                self._marker_center - self._marker_length / 2.0,
                self._marker_center + self._marker_length / 2.0,
            )
        return NavigationFrame(
            snapshot=self._snapshot(),
            hover=dict(self._hover_amounts),
            focus=dict(self._focus_amounts),
            latest_hover=self._latest_hover,
            draft_fill=self._draft_fill,
            draft_visibility=self._draft_visibility,
            marker_span=span,
            marker_opacity=self._marker_opacity,
            spin_phase=self._spin_phase,
        )

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._style.paint(painter, self._frame(), self._layout)
        finally:
            painter.end()
