"""Hover-driven brain-to-accretion-disk morph tests for the sidebar BrainMark."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QImage, QPainter, QRegion
from PySide6.QtWidgets import QWidget

import pytest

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


def test_empty_chat_mark_runs_qdl_gdl_qgdl_lensing_with_slideshow(qtbot):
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
    assert mark.lensing_stage == 0

    center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
    mark._update_quantum_pointer(QPointF(center.x() + 20.0, center.y() - 12.0))
    # During Stage 2 (GDL) the slideshow stays on the crisp brain frame with no QGDL blur.
    warp._dwell_time = 5.5
    mark._tick(1.0 / 30.0)
    assert warp.lensing_stage >= 13
    assert warp.qgdl_level == 0.0
    assert mark.morph_frame_index() == 0

    # Stage 3 runs the brain -> accretion disk slideshow before QGDL smoke starts.
    warp._dwell_time = 7.5
    mark._tick(1.0 / 30.0)
    assert 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1
    assert warp.qgdl_level == 0.0

    # Stage 4 ignites QGDL accretion smoke on the formed accretion disk.
    warp._dwell_time = (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP - 0.5
    )
    for _ in range(16):
        mark._tick(1.0 / 30.0)

    assert warp.qdl_level == 1.0
    assert warp.gdl_level == 1.0
    assert warp.qgdl_level == 1.0
    assert mark.qdl_level == 1.0
    assert mark.gdl_level == 1.0
    assert mark.qgdl_level == 1.0
    assert mark.lensing_stage == 21
    assert mark.lensing_effect == "QGDL"
    assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
    assert warp.hw > 0.5

    # Render succeeds and produces the lensed/coherence-blurred accretion disk.
    img = _render_widget(mark)
    non_empty = sum(
        1
        for y in range(0, img.height(), 2)
        for x in range(0, img.width(), 2)
        if img.pixelColor(x, y).alpha() > 0
    )
    assert non_empty > 500

    # Leaving plays the loop backward first and then rewinds the Stage 4/3
    # slideshow back toward the brain.
    mark._clear_quantum_pointer()
    mark._tick(1.0 / 30.0)
    assert warp._rewinding
    for _ in range(60):
        mark._tick(1.0 / 30.0)
        if 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1:
            break
    assert 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1
    mark.hide()


def test_empty_chat_mark_renders_singularity_loop_after_stage_four(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared.widgets.brain_morph_frames import (
        BRAIN_MORPH_FRAME_COUNT,
        INFINITY_LOOP_FRAME_SPAN,
        brain_infinity_mask_pixmap,
    )

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    mark.resize(360, 320)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        warp = mark.quantum_warp
        assert warp is not None and warp.available
        center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
        mark._update_quantum_pointer(center)
        warp._dwell_time = warp._max_lensing_dwell() - 1.0 / 30.0
        mark._tick(1.0 / 30.0)
        assert mark.loop_position() == 0.0
        assert mark.animation_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1

        # The 40-frame Infinity Brain loop continues from the accretion-disk frame.
        warp._loop_position = 12.0
        assert mark.loop_frame_index() == 12
        assert mark.loop_progress() == pytest.approx(
            12.0 / INFINITY_LOOP_FRAME_SPAN)
        assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
        active_index = BRAIN_MORPH_FRAME_COUNT - 1 + 12
        assert mark.animation_frame_index() == active_index
        assert mark._glow_variant_key() == active_index
        assert (
            mark._brain_mask(96, 1.0).toImage()
            == brain_infinity_mask_pixmap(active_index, 96, 1.0).toImage()
        )
        loop_img = _render_widget(mark)

        warp._loop_position = 34.0
        assert mark.animation_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1 + 34
        assert mark.loop_frame_index() == 34
        assert _render_widget(mark) != loop_img

        warp._loop_position = 0.0
        assert mark.animation_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
    finally:
        mark.hide()


def test_empty_chat_mark_bloom_follows_slideshow_frame(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared.theme import brain_mask_pixmap
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.brain_morph_frames import (
        brain_morph_mask_pixmap,
    )

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    mark.resize(360, 320)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        warp = mark.quantum_warp
        center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
        mark._update_quantum_pointer(
            QPointF(center.x() + 20.0, center.y() - 12.0))
        warp._dwell_time = warp._max_lensing_dwell() - 1.0 / 30.0
        mark._tick(1.0 / 30.0)

        assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
        inner = max(12, round(96 / float(warp.extent_scale)))
        source = mark._glow_source_pixmap(inner)
        expected = brain_morph_mask_pixmap(
            BRAIN_MORPH_FRAME_COUNT - 1, inner, 1.0)
        assert source.toImage() == expected.toImage()
        # The bloom silhouette must no longer be an unrelated brain ghost.
        assert source.toImage() != brain_mask_pixmap(inner, 1.0).toImage()
        # Glow masks are cached per slideshow frame.
        assert mark._glow_variant_key() == BRAIN_MORPH_FRAME_COUNT - 1
        tight, _wide, _kp, _wp = mark._glow_masks(
            mark._paint_size(), warp.extent_scale)
        assert not tight.isNull()
    finally:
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


def test_brain_morph_frames_crossfade_linearly():
    from skynet.ui.shared.widgets.brain_morph_frames import (
        brain_morph_blend_pixmap,
        brain_morph_mask_pixmap,
    )

    first = brain_morph_mask_pixmap(3, 64, 1.0).toImage()
    second = brain_morph_mask_pixmap(4, 64, 1.0).toImage()
    blended = brain_morph_blend_pixmap(3, 4, 0.5, 64, 1.0).toImage()
    assert blended != first and blended != second
    checked = 0
    for y in range(0, 64, 2):
        for x in range(0, 64, 2):
            a = first.pixelColor(x, y).alpha()
            b = second.pixelColor(x, y).alpha()
            mid = blended.pixelColor(x, y).alpha()
            # Overlapping solid pixels stay solid and transparent background
            # stays transparent under the liquid soft-threshold morph.
            if a == 255 and b == 255:
                assert mid >= 245
            elif a == 0 and b == 0:
                assert mid <= 12
            checked += 1
    assert checked > 100


def test_empty_chat_mark_crossfades_morph_frames_smoothly(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared.widgets.brain_morph_frames import (
        brain_morph_mask_pixmap,
    )

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        warp = mark.quantum_warp
        assert warp is not None
        morph_start = warp._morph_stage_start()
        morph_duration = warp._morph_stage_duration()

        def dwell_for_progress(target):
            low, high = 0.0, 1.0
            for _ in range(40):
                middle = (low + high) * 0.5
                smooth = middle * middle * (3.0 - 2.0 * middle)
                if smooth < target:
                    low = middle
                else:
                    high = middle
            return morph_start + morph_duration * (low + high) * 0.5

        # Slideshow position just past 3.5 => frames 3+4 at ~50%.
        target = 3.5001 / (BRAIN_MORPH_FRAME_COUNT - 1)
        warp._dwell_time = dwell_for_progress(target)
        assert mark.morph_progress() == pytest.approx(target, abs=1e-6)
        assert mark.morph_frame_index() == 4
        index, blend = mark._morph_frame_state()
        assert index == 3 and abs(blend - 0.5) < 1e-3
        layers = mark._mask_layers(96, 1.0)
        assert len(layers) == 1
        mid_image = layers[0][0].toImage()
        first = brain_morph_mask_pixmap(3, 96, 1.0).toImage()
        second = brain_morph_mask_pixmap(4, 96, 1.0).toImage()
        assert mid_image != first and mid_image != second
        assert mark._glow_variant_key() == (3, 1)
        # Just after the frame boundary the blend is still gentle, not snapped.
        warp._dwell_time = dwell_for_progress(
            (3.0 + 0.02) / (BRAIN_MORPH_FRAME_COUNT - 1))
        index, blend = mark._morph_frame_state()
        assert index == 3 and 0.0 < blend < 0.08
    finally:
        mark.hide()


def test_empty_chat_mark_hover_hysteresis_holds_through_edge_graze(qtbot):
    from PySide6.QtCore import QPointF

    from skynet.ui.chat.empty_mark import EmptyChatMark

    mark = EmptyChatMark(size=200, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        warp = mark.quantum_warp
        assert warp is not None
        center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
        half = mark._paint_size() / 2.0
        mark._update_quantum_pointer(center)
        assert mark._quantum_hovered and warp._requested
        # Just outside the entry ellipse, but inside the exit margin: stays on.
        mark._update_quantum_pointer(
            QPointF(center.x() + half * 1.06, center.y()))
        assert mark._quantum_hovered and warp._requested
        # Past the exit margin: hover releases.
        mark._update_quantum_pointer(
            QPointF(center.x() + half * 1.16, center.y()))
        assert not mark._quantum_hovered and not warp._requested
    finally:
        mark.hide()


def test_empty_chat_mark_finale_hold_breathes_and_respects_subtle(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        warp = mark.quantum_warp
        assert warp is not None
        rest_pose = mark._mark_pose(
            180, 1.0, 0.0, 0.0, 0.0, True, False)
        warp._qdl_level = 1.0
        warp._gdl_level = 1.0
        warp._qgdl_level = 1.0
        warp._dwell_time = warp._max_lensing_dwell()
        first = mark._mark_pose(
            180, 1.0, 0.0, 0.0, 0.0, True, False)
        later = mark._mark_pose(
            180, 2.5, 0.0, 0.0, 0.0, True, False)
        assert first != rest_pose
        assert abs(first[0] - later[0]) > 1e-4
        assert abs(first[1] - later[1]) > 1e-5
        subtle = mark._mark_pose(
            180, 1.0, 0.0, 0.0, 0.0, True, True)
        assert abs(subtle[0] - rest_pose[0]) < (
            abs(first[0] - rest_pose[0]) + 1e-9)
    finally:
        mark.hide()


def test_empty_chat_mark_renders_polish_on_light_and_dark_themes(qtbot):
    from PySide6.QtCore import QPointF

    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets import quantum_warp

    original_theme = theme.theme_name()
    renders = {}
    try:
        for theme_name in ("graphite", "paper"):
            theme.set_theme_name(theme_name)
            mark = EmptyChatMark(
                size=160, settings={"motion_level": "full"})
            mark.resize(360, 320)
            qtbot.addWidget(mark)
            mark.show()
            qtbot.wait(5)
            try:
                warp = mark.quantum_warp
                assert warp is not None
                center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
                mark._update_quantum_pointer(center)
                warp._dwell_time = warp._max_lensing_dwell() - 1.0 / 30.0
                for _ in range(12):
                    mark._tick(1.0 / 30.0)
                image = _render_widget(mark)
                non_empty = sum(
                    1
                    for y in range(0, image.height(), 2)
                    for x in range(0, image.width(), 2)
                    if image.pixelColor(x, y).alpha() > 0
                )
                assert non_empty > 500
                renders[theme_name] = image
            finally:
                mark.hide()
        assert renders["graphite"] != renders["paper"]
    finally:
        theme.set_theme_name(original_theme)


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
