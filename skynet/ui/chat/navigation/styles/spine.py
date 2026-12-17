"""Weighted Timeline minimap style."""

from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from skynet.ui.chat.navigation.model import MARKED_STATUSES
from skynet.ui.chat.navigation.style import (
    HitTarget,
    StyleLayout,
    StyleSpec,
)
from skynet.ui.chat.navigation.styles.spine_visual import (
    AnimationTick,
    OutputActivity,
    TurnsChanged,
    TurnVisualState,
    animation_pending,
    glow_hold_pending,
    reduce_turn_visual,
    snap_turn_visual,
)
from skynet.ui.chat.navigation.styles.spine_visual_constants import (
    DEFAULT_REPLY_REFERENCE,
)
from skynet.ui.chat.navigation.support import (
    _SPIN_SPAN,
    mix,
    paint_viewport_marker,
)
from skynet.ui.shared.theme import color

_PAD_TOP = 12
_PAD_BOTTOM = 12
_MIN_DOT_GAP = 9.0
_MIN_DOT_GAP_RELEASE = 7.0
_MIN_EDGE = 10.0
_MAX_EDGE = 64.0
# A newly launched turn is a placeholder rather than a measured reply, so it
# lifts to a larger edge than an empty completed turn. The floor keeps that
# split visible after the timeline scales a long conversation to fit.
_LAUNCH_EDGE = 24.0
_LAUNCH_FLOOR = 14.0
_LIVE_RAMP_CHARS = 32.0
# Soft-knee multiplier: at the reference length a reply uses ~95% of the edge
# range, and longer replies keep approaching the maximum asymptotically. The
# knee keeps live growth non-zero past the reference while limiting the small
# re-normalization when a long reply completes.
_EDGE_KNEE = 3.0


def _edge_ratio(size, reference):
    """Map reply size onto the edge range without a hard upper clamp."""
    size = max(0.0, float(size or 0.0))
    reference = float(reference or 0.0)
    if reference <= 0:
        return 0.0
    return 1.0 - math.exp(-_EDGE_KNEE * size / reference)


def _fit_edges(edges, span, floors=None):
    """Scale measured edges into the available span, preserving launch floors."""
    values = [max(0.0, float(edge)) for edge in edges]
    span = max(0.0, float(span))
    total = sum(values)
    if total <= 0:
        return values
    scale = min(1.0, span / total) if span > 0 else 0.0
    values = [edge * scale for edge in values]
    if not floors:
        return values
    for order, floor in floors.items():
        if not 0 <= order < len(values):
            continue
        target = min(max(0.0, float(floor)), span)
        if values[order] >= target:
            continue
        others = sum(values) - values[order]
        if others <= 0:
            continue
        remaining = max(0.0, sum(values) - target)
        factor = remaining / others
        values = [
            target if index == order else edge * factor
            for index, edge in enumerate(values)]
    return values


def _sample_orders(positions, previous_indices):
    """Pick comfortable dot targets, keeping previous picks with hysteresis."""
    picked = set()
    previous_indices = previous_indices or ()
    last_y = None
    for order, (index, y) in enumerate(positions):
        gap = (_MIN_DOT_GAP_RELEASE if index in previous_indices
               else _MIN_DOT_GAP)
        if last_y is None or y - last_y >= gap:
            picked.add(order)
            last_y = y
    if positions:
        picked.add(len(positions) - 1)
    return picked


def _emphasized_fill(fill, hover, glow, semantic=False):
    """Lighten an emphasized dot without erasing status/search meaning."""
    cap = 0.45 if semantic else 1.0
    if hover > 0.01:
        fill = mix(fill, QColor(color('text')), hover * cap)
    if glow > 0.01:
        fill = mix(fill, QColor(color('accent_hover')),
                   glow * (0.55 if semantic else 1.0))
    return fill


class SpineStyle:
    """The original weighted prompt timeline."""

    spec = StyleSpec(
        id='spine',
        label='Timeline',
        description=(
            'Weighted prompt spine with dots, a draft leaf, and a growing '
            'live reply edge.'),
        width=22,
        accessible_description=(
            'One dot per user prompt, newest at the bottom. The bottom circle '
            'reflects the composer and jumps to the latest reply. Click a dot, '
            'use Alt+Up or Alt+Down, or open the context menu to jump to a '
            'turn.'),
    )

    def __init__(self):
        self._visual = TurnVisualState()
        self._sampled_indices = set()

    def reset(self, now=0.0):
        self._visual = TurnVisualState()
        self._sampled_indices = set()

    def set_turns(self, snapshot, *, previous_last=None,
                  ignore_running_transition=False,
                  ignore_next_entrance=False, now=0.0):
        transition = reduce_turn_visual(
            self._visual,
            TurnsChanged(
                turns=tuple(turn.as_dict() for turn in snapshot.turns),
                previous_last=previous_last,
                ignore_running_transition=ignore_running_transition,
                ignore_next_entrance=ignore_next_entrance,
                now=now,
            ),
        )
        self._visual = transition.state
        indices = {turn.index for turn in snapshot.turns}
        self._sampled_indices &= indices

    def note_activity(self, characters, now):
        transition = reduce_turn_visual(
            self._visual,
            OutputActivity(characters=max(0, int(characters or 0)), now=now),
        )
        self._visual = transition.state

    def advance(self, dt_ms, now):
        transition = reduce_turn_visual(
            self._visual, AnimationTick(now=now, dt_ms=dt_ms))
        self._visual = transition.state
        return transition.layout_changed

    def snap(self, now, *, reduced_motion=False):
        self._visual = snap_turn_visual(self._visual, now)
        if reduced_motion:
            self._visual = replace(
                self._visual,
                glow=0.0,
                glow_target=0.0,
                glow_deadline=None,
                glow_release_pending=False,
            )

    def pending(self, now):
        return animation_pending(self._visual) or glow_hold_pending(
            self._visual, now)

    def requires_spin(self):
        return self._visual.running

    def visual_state(self):
        return self._visual

    def live_started(self):
        return self._visual.live_started

    def draft_visible(self):
        return self._visual.draft_visible

    def layout(self, snapshot, width, height):
        turns = snapshot.turns
        count = len(turns)
        top = float(_PAD_TOP)
        bottom = float(max(_PAD_TOP, height - _PAD_BOTTOM))
        draft_y = bottom
        span = max(0.0, bottom - top)
        if count == 0:
            self._sampled_indices = set()
            return StyleLayout(
                width=float(width),
                turn_positions=(), sampled_positions=(),
                draft_y=draft_y, latest_y=draft_y,
                hit_targets=(HitTarget('latest', None, draft_y),),
                turn_by_index={},
            )
        sizes = []
        for order, turn in enumerate(turns):
            live = self._visual.running and order == count - 1
            if live:
                size = (self._visual.live_progress
                        if self._visual.live_started else 0.0)
            elif turn.index == self._visual.settle_index:
                size = self._visual.settle_progress
            else:
                size = float(turn.weight or turn.reply_chars or 0)
            sizes.append(size)
        reference = self._visual.reference
        if not reference or reference <= 0:
            reference = DEFAULT_REPLY_REFERENCE
        lift_floor = _LAUNCH_EDGE * self._visual.live_lift
        edges = []
        for order, turn in enumerate(turns):
            live = self._visual.running and order == count - 1
            size = sizes[order]
            ratio = _edge_ratio(size, reference)
            edge = _MIN_EDGE + ratio * (_MAX_EDGE - _MIN_EDGE)
            if live:
                if self._visual.live_started:
                    edge *= min(1.0, size / _LIVE_RAMP_CHARS)
                else:
                    edge = 0.0
                edge = max(edge, lift_floor)
            elif turn.index == self._visual.settle_index:
                live_edge = edge * min(1.0, size / _LIVE_RAMP_CHARS)
                live_edge = max(live_edge, lift_floor)
                edge = live_edge + (edge - live_edge) * self._visual.settle_blend
            edges.append(edge)
        floors = {}
        if self._visual.running:
            floors[count - 1] = _LAUNCH_FLOOR
        elif self._visual.settle_index is not None:
            order = next(
                (order for order, turn in enumerate(turns)
                 if turn.index == self._visual.settle_index), None)
            if order is not None:
                floors[order] = (
                    _LAUNCH_FLOOR * max(0.0, 1.0 - self._visual.settle_blend))
        edges = _fit_edges(edges, span, floors)
        cursor = bottom
        positions = [0.0] * count
        for order in range(count - 1, -1, -1):
            cursor -= edges[order]
            positions[order] = cursor
        order_by_index = {
            turn.index: order for order, turn in enumerate(turns)}
        picked = _sample_orders(
            [(turn.index, positions[order])
             for order, turn in enumerate(turns)],
            self._sampled_indices)
        for index in (snapshot.active_index, snapshot.focused_index):
            if index in order_by_index:
                picked.add(order_by_index[index])
        for order, turn in enumerate(turns):
            if (turn.index in snapshot.search_turns
                    or turn.status in MARKED_STATUSES
                    or turn.running):
                picked.add(order)
        self._sampled_indices = {
            turns[order].index for order in picked}
        turn_positions = tuple(
            (turn.index, positions[order])
            for order, turn in enumerate(turns))
        sampled_positions = tuple(
            (turns[order].index, positions[order]) for order in sorted(picked))
        latest_y = draft_y if snapshot.draft_visible else positions[-1]
        hit_targets = tuple(
            HitTarget('turn', index, y) for index, y in turn_positions)
        hit_targets += (HitTarget('latest', None, latest_y),)
        return StyleLayout(
            width=float(width),
            turn_positions=turn_positions,
            sampled_positions=sampled_positions,
            draft_y=draft_y,
            latest_y=latest_y,
            hit_targets=hit_targets,
            turn_by_index={turn.index: turn for turn in turns},
        )

    def paint(self, painter, frame, layout):
        self._paint_spine(painter, frame, layout)
        paint_viewport_marker(
            painter, layout.width, frame.marker_span, frame.marker_opacity)
        self._paint_dots(painter, frame, layout)
        self._paint_draft(painter, frame, layout)

    def _paint_spine(self, painter, frame, layout):
        if not layout.turn_positions:
            return
        x = layout.width / 2.0
        end_y = (layout.draft_y if frame.snapshot.draft_visible
                 else layout.turn_positions[-1][1])
        pen = QPen(QColor(color('border_strong')), 1.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(
            QPoint(int(x), int(layout.turn_positions[0][1])),
            QPoint(int(x), int(end_y)))
        if self._visual.running:
            live = QColor(color('text_muted'))
            live.setAlpha(170)
            pen = QPen(live, 1.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(
                QPoint(int(x), int(layout.turn_positions[-1][1])),
                QPoint(int(x), int(layout.draft_y)))

    def _paint_dots(self, painter, frame, layout):
        x = layout.width / 2.0
        sampled = {index for index, _y in layout.sampled_positions}
        emphasized = {
            index for index, value in frame.hover.items() if value > 0.01}
        emphasized |= {
            index for index, value in frame.focus.items() if value > 0.01}
        faint = QColor(color('text_faint'))
        faint.setAlpha(120)
        painter.setPen(Qt.PenStyle.NoPen)

        # Dense conversations keep a tick for every turn even when only a
        # subset is large enough to be a comfortable click target.
        for index, y in layout.turn_positions:
            if index in sampled or index in emphasized:
                continue
            painter.setBrush(faint)
            painter.drawEllipse(QRectF(x - 1.2, y - 1.2, 2.4, 2.4))

        # Emphasized turns stay visible while their hover/focus fades out even
        # if they are too dense to have a permanent marker.
        for index in sorted(emphasized):
            if index in sampled:
                continue
            y = layout.y_for_index(index)
            if y is not None:
                self._paint_turn_marker(painter, frame, layout, x, y, index)

        for index, y in layout.sampled_positions:
            self._paint_turn_marker(painter, frame, layout, x, y, index)

    def _paint_turn_marker(self, painter, frame, layout, x, y, index):
        snapshot = frame.snapshot
        turn = layout.turn_by_index.get(index)
        if turn is None:
            return
        active = index == snapshot.active_index
        is_last = bool(snapshot.turns and index == snapshot.turns[-1].index)
        hover = frame.hover.get(index, 0.0)
        if is_last and not snapshot.draft_visible:
            hover = max(hover, frame.latest_hover)
        focus = frame.focus.get(index, 0.0)
        status = turn.status
        running = bool(turn.running)
        search = index in snapshot.search_turns
        search_active = search and index == snapshot.search_active
        submitted = bool(is_last and index == self._visual.glow_index
                         and self._visual.glow > 0.01)
        glow = max(focus, self._visual.glow if submitted else 0.0)
        entry = 1.0
        if index == self._visual.enter_index:
            entry = max(0.0, min(1.0, self._visual.enter_progress))
        scale = 0.55 + 0.45 * entry

        painter.save()
        painter.setOpacity(entry)
        try:
            if glow > 0.01:
                halo = QColor(color('accent_hover'))
                halo.setAlpha(int(26 + 54 * glow))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo)
                radius = 7.5 * scale
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))
            elif active:
                halo = QColor(color('accent'))
                halo.setAlpha(30)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo)
                radius = 6.5 * scale
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))
            if running and glow < 0.99:
                ring = QColor(color('accent'))
                ring.setAlpha(int(130 * (1.0 - glow)))
                pen = QPen(ring, 1.5)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(pen)
                radius = 6.0 * scale
                painter.drawArc(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2),
                    int(frame.spin_phase * 16), _SPIN_SPAN)
            if search:
                ring = QColor(color('info'))
                if not search_active:
                    ring.setAlpha(170)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring, 1.6 if search_active else 1.0))
                radius = 4.6 * scale
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))
            if status in MARKED_STATUSES:
                ring = QColor(
                    color('danger' if status == 'failed' else 'warning'))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring, 1.4))
                radius = 4.2 * scale
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))

            painter.setPen(Qt.PenStyle.NoPen)
            if status == 'failed':
                fill = QColor(color('danger'))
            elif status == 'stopped':
                fill = QColor(color('warning'))
            elif search_active:
                fill = QColor(color('info'))
            else:
                fill = QColor(color('text_faint'))
            semantic = status in MARKED_STATUSES or search_active
            fill = _emphasized_fill(fill, hover, glow, semantic)
            radius = 2.6 + 1.4 * max(hover, glow)
            if search_active and hover <= 0.01 and glow <= 0.01:
                radius = 3.2
            radius *= scale
            painter.setBrush(fill)
            painter.drawEllipse(QRectF(
                x - radius, y - radius, radius * 2, radius * 2))
        finally:
            painter.restore()

    def _paint_draft(self, painter, frame, layout):
        visibility = max(0.0, min(1.0, frame.draft_visibility))
        if visibility <= 0.01 or layout.draft_y is None:
            return
        x = layout.width / 2.0
        y = layout.draft_y
        hover = frame.latest_hover
        fill_amount = max(0.0, min(1.0, frame.draft_fill))
        scale = 0.82 + 0.18 * visibility
        painter.save()
        painter.setOpacity(visibility)
        try:
            if hover > 0.01:
                halo = QColor(color('accent_hover'))
                halo.setAlpha(int(26 + 54 * hover))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo)
                painter.drawEllipse(QRectF(x - 7.5, y - 7.5, 15.0, 15.0))
            if fill_amount > 0.01:
                fill = QColor(color('text_faint'))
                if hover > 0.01:
                    fill = mix(fill, QColor(color('text')), hover * 0.6)
                fill.setAlpha(int(255 * fill_amount))
                radius = (3.2 - 0.6 * fill_amount) * scale
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))
            if fill_amount < 0.99 or hover > 0.01:
                ring = QColor(color('text_faint'))
                if hover > 0.01:
                    ring = mix(ring, QColor(color('text')), hover)
                ring.setAlpha(int(255 * max(1.0 - fill_amount, hover)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(ring, 1.2 + 0.4 * hover))
                radius = 3.2 * scale
                painter.drawEllipse(QRectF(
                    x - radius, y - radius, radius * 2, radius * 2))
        finally:
            painter.restore()
