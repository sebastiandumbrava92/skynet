"""Dashboard empty-state large brain mark tests."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QEnterEvent


def _enter(widget, x, y):
    point = QPointF(x, y)
    widget.enterEvent(QEnterEvent(point, point, point))


def test_dashboard_empty_mark_uses_glyph_hover_morph_without_quantum(qtbot):
    from skynet.ui.dashboard.empty_mark import DashboardEmptyMark
    from skynet.ui.shared.widgets.brain_morph_frames import (
        BRAIN_MORPH_FRAME_COUNT,
    )

    mark = DashboardEmptyMark(size=200, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        assert not hasattr(mark, "quantum_warp")
        assert mark.mark_size == 200
        assert mark.morph_progress() == 0.0
        assert mark.morph_frame_index() == 0
        assert mark.toolTip() == ""

        # Entering the wide empty-state widget outside the glyph is inert.
        _enter(mark, 6, 6)
        assert mark._hovered is False
        assert mark._should_animate() is False

        # Hovering the glyph plays the sidebar brain's morph transition.
        _enter(mark, mark.width() / 2.0, mark.height() / 2.0)
        assert mark._hovered is True
        assert mark._should_animate() is True
        mark._tick(0.30)
        assert 0.2 < mark.morph_progress() < 0.8
        assert 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1

        mark._tick(0.60)
        assert mark.morph_progress() == 1.0
        assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
        assert 0.2 < mark.easter_hold_elapsed() < 0.3
        assert mark.easter_progress() == 0.0
        assert mark._should_animate() is True

        # Holding on the accretion disk for 5s keeps it on the accretion disk.
        mark._tick(4.65)
        assert mark.morph_progress() == 1.0
        assert 4.85 <= mark.easter_hold_elapsed() < 5.0
        assert mark.easter_progress() == 0.0
        assert mark._should_animate() is True

        # Passing 5s carries the animation into Superinfinity Brain -> Inverted Brain.
        mark._tick(4.60)
        assert mark.easter_hold_elapsed() == 5.0
        assert 0.4 < mark.easter_progress() < 0.6
        assert mark._should_animate() is True

        mark._tick(5.0)
        assert mark.easter_progress() == 1.0
        assert mark._should_animate() is False

        mark.leaveEvent(QEvent(QEvent.Type.Leave))
        assert mark._hovered is False
        assert mark._should_animate() is True
        mark._tick(1.45)
        assert mark.easter_progress() == 0.0
        assert 0.0 <= mark.morph_progress() < 1.0
        mark._tick(0.75)
        assert mark.morph_progress() == 0.0
        assert mark._should_animate() is False
    finally:
        mark.hide()


def test_dashboard_empty_mark_respects_motion_off(qtbot):
    from skynet.ui.dashboard.empty_mark import DashboardEmptyMark

    mark = DashboardEmptyMark(size=160, settings={"motion_level": "off"})
    mark.resize(360, 320)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        _enter(mark, mark.width() / 2.0, mark.height() / 2.0)
        assert mark._should_animate() is False
        mark._tick(0.30)
        assert mark.morph_progress() == 0.0
        assert not mark._fallback_timer.isActive()
    finally:
        mark.hide()
