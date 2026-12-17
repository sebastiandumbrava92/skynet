"""Compact uniform rail minimap style."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from skynet.ui.chat.navigation.model import MARKED_STATUSES
from skynet.ui.chat.navigation.style import (
    HitTarget,
    StyleLayout,
    StyleSpec,
)
from skynet.ui.chat.navigation.support import paint_viewport_marker
from skynet.ui.shared.theme import color

_PAD_TOP = 12
_PAD_BOTTOM = 12
# Dense conversations cannot paint or target every turn on a compact rail.
# Keep a comfortable minimum gap and always include meaningful turns so the
# rail stays readable and clickable.
_MIN_TICK_GAP = 6.0


class RailStyle:
    """Uniform tick rail; reply length does not change turn spacing."""

    spec = StyleSpec(
        id='rail',
        label='Rail',
        description=(
            'Compact uniform rail with one tick per prompt and a slim viewport '
            'marker.'),
        width=14,
        accessible_description=(
            'One tick per user prompt, newest at the bottom. Click a tick, use '
            'Alt+Up or Alt+Down, or open the context menu to jump to a turn.'),
    )

    def reset(self, now=0.0):
        return None

    def set_turns(self, snapshot, *, previous_last=None,
                  ignore_running_transition=False,
                  ignore_next_entrance=False, now=0.0):
        return None

    def note_activity(self, characters, now):
        return None

    def advance(self, dt_ms, now):
        return False

    def snap(self, now, *, reduced_motion=False):
        return None

    def pending(self, now):
        return False

    def requires_spin(self):
        return False

    def draft_visible(self):
        return True

    def layout(self, snapshot, width, height):
        turns = snapshot.turns
        count = len(turns)
        top = float(_PAD_TOP)
        bottom = float(max(_PAD_TOP, height - _PAD_BOTTOM))
        draft_y = bottom
        if count == 0:
            return StyleLayout(
                width=float(width),
                turn_positions=(), sampled_positions=(),
                draft_y=draft_y, latest_y=draft_y,
                hit_targets=(HitTarget('latest', None, draft_y),),
                turn_by_index={},
            )
        span = max(0.0, bottom - top)
        gap = span / (count + 1)
        positions = [
            (turn.index, bottom - (count - order) * gap)
            for order, turn in enumerate(turns)]
        picked = set()
        last_y = None
        for order, (_index, y) in enumerate(positions):
            if last_y is None or y - last_y >= _MIN_TICK_GAP:
                picked.add(order)
                last_y = y
        # The newest prompt and any meaningful markers stay visible even when
        # the uniform spacing is too dense for every turn.
        picked.add(count - 1)
        order_by_index = {
            turn.index: order for order, turn in enumerate(turns)}
        for index in (snapshot.active_index, snapshot.focused_index):
            order = order_by_index.get(index)
            if order is not None:
                picked.add(order)
        for order, turn in enumerate(turns):
            if (turn.index in snapshot.search_turns
                    or turn.status in MARKED_STATUSES
                    or turn.running):
                picked.add(order)
        sampled_positions = tuple(
            positions[order] for order in sorted(picked))
        latest_y = draft_y if snapshot.draft_visible else positions[-1][1]
        hit_targets = tuple(
            HitTarget('turn', index, y)
            for index, y in sampled_positions)
        hit_targets += (HitTarget('latest', None, latest_y),)
        return StyleLayout(
            width=float(width),
            turn_positions=tuple(positions),
            sampled_positions=sampled_positions,
            draft_y=draft_y,
            latest_y=latest_y,
            hit_targets=hit_targets,
            turn_by_index={turn.index: turn for turn in turns},
        )

    def paint(self, painter, frame, layout):
        snapshot = frame.snapshot
        if layout.draft_y is None:
            return
        x = layout.width / 2.0
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rail = QColor(color('border_strong'))
            pen = QPen(rail, 1.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            if layout.turn_positions:
                painter.drawLine(
                    QPointF(x, layout.turn_positions[0][1]),
                    QPointF(x, layout.draft_y))
            paint_viewport_marker(
                painter, layout.width, frame.marker_span,
                frame.marker_opacity)
            for index, y in layout.sampled_positions:
                turn = layout.turn_by_index.get(index)
                if turn is None:
                    continue
                emphasis = max(
                    frame.hover.get(index, 0.0),
                    frame.focus.get(index, 0.0))
                if turn.index == snapshot.active_index:
                    emphasis = max(emphasis, 0.55)
                ink = self._tick_color(turn, snapshot, emphasis)
                pen = QPen(ink, 1.0 + 1.7 * emphasis)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                half = 2.2 + 2.8 * emphasis
                painter.drawLine(
                    QPointF(x - half, y), QPointF(x + half, y))
            self._paint_draft(painter, frame, layout)
        finally:
            painter.restore()

    @staticmethod
    def _tick_color(turn, snapshot, emphasis):
        if turn.status == 'failed':
            ink = QColor(color('danger'))
        elif turn.status == 'stopped':
            ink = QColor(color('warning'))
        elif turn.index == snapshot.search_active:
            ink = QColor(color('info'))
        elif turn.index in snapshot.search_turns:
            ink = QColor(color('info'))
            ink.setAlpha(190)
        elif turn.running or turn.index == snapshot.active_index:
            ink = QColor(color('accent'))
        else:
            ink = QColor(color('text_faint'))
            ink.setAlpha(150 + int(90 * emphasis))
        if emphasis > 0.01 and turn.status not in MARKED_STATUSES:
            ink = QColor(ink)
            ink.setAlpha(255)
        return ink

    @staticmethod
    def _paint_draft(painter, frame, layout):
        visibility = max(0.0, min(1.0, frame.draft_visibility))
        if visibility <= 0.01 or layout.draft_y is None:
            return
        x = layout.width / 2.0
        y = layout.draft_y
        hover = frame.latest_hover
        fill_amount = max(0.0, min(1.0, frame.draft_fill))
        painter.save()
        painter.setOpacity(visibility)
        try:
            if hover > 0.01:
                halo = QColor(color('accent_hover'))
                halo.setAlpha(int(26 + 54 * hover))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo)
                painter.drawEllipse(QRectF(x - 5.5, y - 5.5, 11.0, 11.0))
            if fill_amount > 0.01:
                fill = QColor(color('text_faint'))
                fill.setAlpha(int(255 * fill_amount))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawEllipse(QRectF(x - 2.0, y - 2.0, 4.0, 4.0))
            if fill_amount < 0.99 or hover > 0.01:
                ring = QColor(color('text_faint'))
                ring.setAlpha(int(255 * max(1.0 - fill_amount, hover)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring, 1.0 + 0.4 * hover))
                painter.drawEllipse(QRectF(x - 2.4, y - 2.4, 4.8, 4.8))
        finally:
            painter.restore()
