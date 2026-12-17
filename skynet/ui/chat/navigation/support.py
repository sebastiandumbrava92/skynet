"""Shared constants, helpers, and chrome painting for turn minimaps."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen

from skynet.ui.shared.theme import color

_HIT_RADIUS = 8.0
_PROMPT_LIMIT = 110
_SHORTCUT_HINT = 'Alt+↑ / Alt+↓ to jump between turns'
_MENU_NEARBY = 6
_MENU_GROUP_SIZE = 40
_ANIMATION_INTERVAL_MS = 16
_EMPHASIS_STEP = 0.28
_DRAFT_STEP = 0.24
_MARKER_STEP = 0.26
_MARKER_MIN_LENGTH = 14.0
_MARKER_WIDTH = 2.4
# Keep the running-turn ring in step with BusySpinner: a 255-degree arc that
# advances 30 degrees every 80 ms, leaving a visible break in the circle.
_SPIN_INTERVAL_MS = 80
_SPIN_STEP = 30
_SPIN_SPAN = 255 * 16


def prompt_text(turn):
    prompt = str(turn.prompt or '').strip().splitlines()
    value = prompt[0].strip() if prompt else ''
    if len(value) <= _PROMPT_LIMIT:
        return value
    return value[:_PROMPT_LIMIT].rstrip() + '…'


def mix(start, end, amount):
    amount = max(0.0, min(1.0, amount))
    return QColor(
        round(start.red() + (end.red() - start.red()) * amount),
        round(start.green() + (end.green() - start.green()) * amount),
        round(start.blue() + (end.blue() - start.blue()) * amount),
        round(start.alpha() + (end.alpha() - start.alpha()) * amount),
    )


def paint_viewport_marker(painter, width, span, opacity):
    """Paint the shared scroll-position marker for the active style."""
    if span is None or opacity <= 0.01:
        return
    top, bottom = span
    marker = QColor(color('accent'))
    marker.setAlpha(int(120 * opacity))
    pen = QPen(marker, _MARKER_WIDTH)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    x = width / 2.0
    painter.drawLine(QPointF(x, top), QPointF(x, bottom))
