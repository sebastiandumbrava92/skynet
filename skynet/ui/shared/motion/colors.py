"""Resolve symbolic motion colors against the active theme."""

from __future__ import annotations

from PySide6.QtGui import QColor

from skynet.settings import (
    ACCENT_COLOR,
    BLACK_COLOR,
    OFF_COLOR,
    WHITE_COLOR,
    normalize_motion_color,
)
from skynet.ui.shared.theme import color as theme_color


def motion_qcolor(value) -> QColor:
    normalized = normalize_motion_color(value)
    if normalized in (ACCENT_COLOR, OFF_COLOR):
        return QColor(theme_color("accent"))
    if normalized == WHITE_COLOR:
        return QColor(255, 255, 255)
    if normalized == BLACK_COLOR:
        return QColor(0, 0, 0)
    return QColor(normalized)
