"""Hover-driven brain-to-accretion-disk morph tests for the sidebar BrainMark."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QImage, QPainter, QRegion
from PySide6.QtWidgets import QWidget

from skynet.ui.shared.widgets.brain_mark import BrainMark
from skynet.ui.shared.widgets.brain_morph_frames import (
    BRAIN_MORPH_FRAME_COUNT,
    brain_morph_mask_pixmap,
)


def _render_widget(widget: QWidget) -> QImage:
    image = QImage(
        widget.width(),
        widget.height(),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    widget.render(
        painter,
        QPoint(0, 0),
        QRegion(),
        QWidget.RenderFlag.DrawChildren,
    )
    painter.end()
    return image


def _enter(widget: QWidget) -> None:
    pt = QPointF(widget.width() / 2.0, widget.height() / 2.0)
    widget.enterEvent(QEnterEvent(pt, pt, pt))


def _leave(widget: QWidget) -> None:
    widget.leaveEvent(QEvent(QEvent.Type.Leave))


def test_brain_mark_morphs_forward_on_hover_and_backward_on_leave(qtbot):
    mark = BrainMark()
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)

    assert mark.morph_progress() == 0.0
    assert mark.morph_frame_index() == 0
    rest_img = _render_widget(mark)

    # Hover starts forward morph
    _enter(mark)
    assert mark._should_animate() is True

    # Step midway forward
    mark._tick(0.30)
    mid_progress = mark.morph_progress()
    assert 0.2 < mid_progress < 0.8
    assert 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1

    # Finish forward morph and verify it holds on the accretion disk while hovered
    mark._tick(0.60)
    assert mark.morph_progress() == 1.0
    assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
    assert mark._should_animate() is False
    mark._settle_rest()
    assert mark.morph_progress() == 1.0
    disk_img = _render_widget(mark)
    assert rest_img != disk_img

    # Leave starts reverse morph back to brain
    _leave(mark)
    assert mark._should_animate() is True
    mark._tick(0.25)
    assert 0.0 < mark.morph_progress() < 1.0

    mark._tick(0.50)
    assert mark.morph_progress() == 0.0
    assert mark.morph_frame_index() == 0
    assert mark._should_animate() is False


def test_brain_mark_preserves_synaptic_pulses_during_hover_morph(qtbot):
    mark = BrainMark()
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)

    mark.set_activity_rate(45.0, active=True)
    _enter(mark)

    for _ in range(10):
        mark._tick(0.05)

    assert mark.morph_progress() > 0.5
    assert mark._engine.waves  # synaptic pulse waves remain active
    img = _render_widget(mark)
    non_empty = sum(
        1
        for y in range(img.height())
        for x in range(img.width())
        if img.pixelColor(x, y).alpha() > 0
    )
    assert non_empty > 40


def test_brain_morph_mask_pixmap_renders_all_frames(qtbot):
    assert BRAIN_MORPH_FRAME_COUNT == 21
    for idx in (0, 10, BRAIN_MORPH_FRAME_COUNT - 1):
        pm = brain_morph_mask_pixmap(idx, size=24, dpr=2.0)
        assert not pm.isNull()
        assert pm.width() == 48
        assert pm.height() == 48


def test_empty_chat_mark_uses_morph_slideshow_with_quantum_energy_ramp(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared.widgets import quantum_warp

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    mark.resize(360, 320)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)

    warp = mark.quantum_warp
    assert warp is not None and warp.available
    assert mark.morph_frame_index() == 0

    # Hover into Energy II/III ramp -> drives morph frames while keeping quantum warp active
    center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
    mark._update_quantum_pointer(QPointF(center.x() + 20.0, center.y() - 12.0))
    warp._dwell_time = (
        quantum_warp._ACCRETION_STAGE_TIMES[-1]
        + quantum_warp._ACCRETION_STAGE_RAMP
        - 0.5
    )
    for _ in range(15):
        mark._tick(1.0 / 30.0)

    assert mark.accretion_level == 1.0
    assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
    assert mark._quantum_accretion_pre_morphed("glyph") is True
    assert warp.hw > 0.5  # Schrödinger spacetime warp & energy remain active

    # Render succeeds and produces crisp accretion disk with quantum warp
    disk_img = _render_widget(mark)
    non_empty = sum(
        1
        for y in range(0, disk_img.height(), 2)
        for x in range(0, disk_img.width(), 2)
        if disk_img.pixelColor(x, y).alpha() > 0
    )
    assert non_empty > 500
    mark.hide()


def test_brain_mark_recovers_from_hover_move_and_cleared_ticker(qtbot):
    from types import SimpleNamespace

    from PySide6.QtGui import QHoverEvent

    from skynet.ui.shared.motion.ticker import MotionTicker

    ticker = MotionTicker()
    motion = SimpleNamespace(enabled=True, subtle=False, ticker=ticker)
    mark = BrainMark(motion=motion)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)

    # HoverMove alone (without prior enterEvent) activates hover morph & ticker
    pt = QPointF(mark.width() / 2.0, mark.height() / 2.0)
    mark.event(QHoverEvent(QEvent.Type.HoverMove, pt, pt))
    assert mark._hovered is True
    assert ticker.has(mark)

    # Clearing the shared ticker externally must not wedge subsequent hover ticks
    ticker.clear()
    assert not ticker.has(mark)
    mark.event(QHoverEvent(QEvent.Type.HoverMove, pt, pt))
    assert ticker.has(mark)
    assert ticker.is_active()

    # HoverLeave cleanly triggers reverse morph
    mark._tick(0.4)
    assert mark.morph_progress() > 0.0
    mark.event(QHoverEvent(QEvent.Type.HoverLeave, pt, pt))
    assert mark._hovered is False
    assert mark._should_animate() is True
    mark.hide()


def test_brain_mark_clears_hover_when_crossing_top_edge_and_restarts(qtbot):
    from PySide6.QtGui import QHoverEvent

    mark = BrainMark()
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)

    # First hover completes the forward morph.
    _enter(mark)
    mark._tick(0.70)
    assert mark.morph_progress() == 1.0

    # Moving away through the top edge can deliver a HoverMove just outside
    # the widget. It must count as leaving so the reverse morph runs.
    mark.event(QHoverEvent(
        QEvent.Type.HoverMove, QPointF(18.0, -1.0), QPointF(18.0, 0.0)))
    assert mark._hovered is False
    assert mark._should_animate() is True
    mark._tick(0.60)
    assert mark.morph_progress() == 0.0

    # Re-entering across the top edge must restart the forward morph.
    mark.event(QHoverEvent(
        QEvent.Type.HoverEnter, QPointF(18.0, 0.0), QPointF(18.0, -1.0)))
    assert mark._hovered is True
    assert mark._should_animate() is True
    mark._tick(0.30)
    assert 0.0 < mark.morph_progress() < 1.0
    mark._tick(0.40)
    assert mark.morph_progress() == 1.0
    mark.hide()
