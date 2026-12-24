"""Theme-colored glyph labels and attachment dialog button glyphs."""

from __future__ import annotations

import pytest


def _opaque_colors(pixmap):
    image = pixmap.toImage()
    colors = set()
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                colors.add(color.name())
    return colors


def _opaque_pixels(pixmap):
    image = pixmap.toImage()
    return frozenset(
        (x, y, image.pixelColor(x, y).rgba())
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() >= 200
    )


def test_brain_mark_is_isolated_from_functional_icons(qtbot):
    """The fixed brain mark must not replace app-wide icon glyphs."""
    from skynet.ui.shared import theme

    assert "brain" not in theme._ICON_PATHS
    assert "brain" not in theme._PROVIDER_ICONS.values()
    pixmap = theme.brain_icon_pixmap(24, "#ffffff")
    assert not pixmap.isNull()
    assert _opaque_pixels(pixmap)
    # The brain is not the functional 'chat' or 'agent' glyph.
    assert pixmap.toImage() != theme.icon_pixmap("chat", 24, "#ffffff").toImage()


def test_retired_brand_icon_setting_is_dropped():
    from skynet.settings import normalize_config
    from skynet.settings.schema import SETTING_SPECS

    assert "brand_icon" not in SETTING_SPECS
    settings = normalize_config({
        "settings": {"brand_icon": "skull", "appearance": "harbor"},
    })["settings"]
    assert "brand_icon" not in settings
    assert settings["appearance"] == "harbor"


def _render_mark_image(mark):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QPainter, QRegion
    from PySide6.QtWidgets import QWidget

    image = QImage(mark.width(), mark.height(),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    mark.render(painter, QPoint(0, 0), QRegion(),
                QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def _image_delta_sum(first, second):
    total = 0
    for y in range(first.height()):
        for x in range(first.width()):
            a = first.pixelColor(x, y)
            b = second.pixelColor(x, y)
            total += (
                abs(a.red() - b.red())
                + abs(a.green() - b.green())
                + abs(a.blue() - b.blue())
                + abs(a.alpha() - b.alpha())
            )
    return total


def test_animated_brain_mark_renders_and_uses_theme_colors(qtbot):
    from PySide6.QtGui import QColor

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BRAIN_STATES, BrainMark

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        accent = QColor(theme.color("accent"))
        mark.set_activity_rate(42.0)
        assert mark.state == "active"
        assert mark.animation_enabled
        assert mark._state_color() == accent
        for state in BRAIN_STATES:
            mark.set_state(state)
            assert mark._state_color() == accent
        mark.set_activity_rate(42.0)
        for _ in range(12):
            mark._tick(1 / 30)
        mark.show()
        qtbot.wait(20)
        image = mark.grab().toImage()
        assert image.width() == 36
        assert any(
            image.pixelColor(x, y).alpha() > 0
            for x in range(image.width())
            for y in range(image.height())
        )
    finally:
        theme.set_theme_name(original)


def test_brain_mark_keeps_transparent_background_and_shows_static_mark(qtbot):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from skynet.ui.shared import theme
    from skynet.ui.shared.motion import NullMotionDirector
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    parent = QWidget()
    parent.resize(36, 36)
    parent.setAutoFillBackground(True)
    palette = parent.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#101010"))
    parent.setPalette(palette)
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    mark = BrainMark(
        motion=NullMotionDirector(),
        settings={"motion_level": "full"},
    )
    mark.setFixedSize(36, 36)
    layout.addWidget(mark)
    layout.addWidget(mark)
    qtbot.addWidget(parent)
    try:
        theme.set_theme_name("harbor")
        mark.set_activity_rate(30.0)
        parent.show()
        qtbot.wait(20)
        image = parent.grab().toImage()
        # Corners stay transparent over the parent surface (no tile fill).
        assert image.pixelColor(0, 0).name() == "#101010"
        assert image.pixelColor(35, 35).name() == "#101010"
        # Motion-off still paints the theme-accented silhouette, not just pulses.
        accent = QColor(theme.color("accent"))
        colors = [
            image.pixelColor(x, y)
            for y in range(image.height())
            for x in range(image.width())
        ]
        assert max(pixel.blue() for pixel in colors) > 180
        assert max(pixel.red() for pixel in colors) <= accent.red() + 4
        assert not mark.animation_enabled
    finally:
        theme.set_theme_name(original)


def test_brain_mark_motion_level_off_without_director(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "off"})
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        mark.set_activity_rate(40.0)
        assert not mark.animation_enabled
        assert not mark._fallback_timer.isActive()
    finally:
        mark.hide()


def test_brain_mark_is_static_at_rest_and_animates_while_running(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        assert not mark._fallback_timer.isActive()
        before = mark.grab().toImage()
        qtbot.wait(80)
        assert before == mark.grab().toImage()

        mark.set_activity_rate(40.0)
        assert mark._fallback_timer.isActive()
        for _ in range(24):
            mark._tick(1 / 30)
        mark.update()
        qtbot.wait(10)
        assert before != mark.grab().toImage()
        assert mark._time > 0.0

        mark.set_activity_rate(0.0)
        for _ in range(180):
            mark._tick(0.05)
        mark._sync_ticker()
        assert not mark._should_animate()
        assert not mark._fallback_timer.isActive()
        assert mark.state == "idle"
        idle_frame = mark.grab().toImage()
        qtbot.wait(80)
        assert idle_frame == mark.grab().toImage()
    finally:
        mark.hide()


def test_brain_mark_does_not_replay_hidden_activity_when_shown(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        mark.hide()
        mark.set_activity_rate(60.0, active=True)
        for _ in range(30):
            mark._tick(1 / 30)
        assert mark.activity > 0.0
        assert mark._engine.has_visuals()

        mark.set_activity_rate(0.0, active=False)
        assert mark.activity == 0.0
        assert not mark._engine.has_visuals()
        assert mark.state == "idle"

        # A completion transient raised while hidden must not play later on an
        # empty New chat with no live request.
        mark.finish_activity()
        mark.show()
        qtbot.wait(20)
        assert mark.state == "idle"
        assert not mark._should_animate()
        assert not mark._fallback_timer.isActive()
    finally:
        mark.hide()


def test_animated_brain_mark_respects_motion_policy(qtbot):
    from skynet.ui.shared.motion import NullMotionDirector
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(
        motion=NullMotionDirector(),
        settings={"motion_level": "off"},
    )
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        mark.set_activity_rate(40.0)
        mark.pulse()
        assert not mark.animation_enabled
        assert not mark._fallback_timer.isActive()
        assert mark._ticker is None
        assert mark.state == "active"
    finally:
        mark.hide()


def test_animated_brain_mark_uses_shared_motion_ticker(qtbot):
    from skynet.ui.shared.motion import MotionDirector
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    settings = {"motion_level": "full", "reduced_motion": False}
    director = MotionDirector(settings=settings)
    mark = BrainMark(motion=director, settings=settings)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        assert mark._ticker is None
        assert not director.ticker.is_active()
        mark.set_activity_rate(40.0)
        assert mark._ticker is director.ticker
        assert director.ticker.is_active()
        assert not mark._fallback_timer.isActive()
        mark.set_activity_rate(0.0)
        for _ in range(180):
            mark._tick(0.05)
        mark._sync_ticker()
        assert mark._ticker is None
        assert not director.ticker.is_active()
    finally:
        mark.hide()
    assert mark._ticker is None


def test_brain_mark_effects_stay_inside_widget_bounds(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        theme.set_theme_name("harbor")
        mark.set_activity_rate(60.0)
        mark.refresh_theme()
        for _ in range(30):
            mark._tick(1 / 30)
        frames = [_render_mark_image(mark)]
        mark.finish_activity()
        for delay in (0.05, 0.2, 0.45, 0.9):
            mark._tick(delay)
            frames.append(_render_mark_image(mark))
        for image in frames:
            border = [
                image.pixelColor(x, y).alpha()
                for x in range(image.width()) for y in (0, image.height() - 1)
            ] + [
                image.pixelColor(x, y).alpha()
                for y in range(image.height()) for x in (0, image.width() - 1)
            ]
            assert max(border) <= 4
    finally:
        theme.set_theme_name(original)


def test_brain_mark_back_routes_follow_glyph_mask(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import (
        _BACK_ROUTES,
        _FOLD_GRAPH,
    )

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    try:
        mask = theme.brain_mask_pixmap(240, 1.0).toImage()

        def alpha_at(x, y):
            px = min(239, max(0, int(x / 24.0 * 240)))
            py = min(239, max(0, int(y / 24.0 * 240)))
            return mask.pixelColor(px, py).alpha()

        assert any(route.name == "back-fold" for route in _BACK_ROUTES)
        for route in _BACK_ROUTES:
            for index in range(41):
                x, y = route.path.point_at(index / 40.0)
                assert alpha_at(x, y) > 20, (route.name, x, y)
        assert any(
            node.x > 21.5 and node.y > 11.0 for node in _FOLD_GRAPH.nodes)
    finally:
        theme.set_theme_name(original)


def test_brain_mark_frontal_fold_is_covered_by_activation(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import (
        _FRONTAL_ROUTES,
        BrainMark,
    )

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    try:
        mask = theme.brain_mask_pixmap(240, 1.0).toImage()

        def alpha_at(x, y):
            px = min(239, max(0, int(x / 24.0 * 240)))
            py = min(239, max(0, int(y / 24.0 * 240)))
            return mask.pixelColor(px, py).alpha()

        assert any(route.name == "frontal-fold"
                   for route in _FRONTAL_ROUTES)
        for route in _FRONTAL_ROUTES:
            for index in range(41):
                x, y = route.path.point_at(index / 40.0)
                assert alpha_at(x, y) > 150, (x, y)

        mark = BrainMark(settings={"motion_level": "full"})
        qtbot.addWidget(mark)
        mark.refresh_theme()
        rest = _render_mark_image(mark)

        def sample(image, wx, wy):
            extent = mark._paint_size()
            x = int(mark.width() / 2 + (wx - 12.0) * extent / 24.0)
            y = int(mark.height() / 2 + (wy - 12.0) * extent / 24.0)
            return image.pixelColor(x, y)

        def delta(first, second):
            return (
                abs(first.red() - second.red())
                + abs(first.green() - second.green())
                + abs(first.blue() - second.blue())
                + abs(first.alpha() - second.alpha())
            )

        point = (6.57, 12.16)
        mark.pulse(((6.2 - 12.0) / 24.0, (12.6 - 12.0) / 24.0))
        best = 0.0
        for _ in range(15):
            mark._tick(0.04)
            active = _render_mark_image(mark)
            best = max(best, delta(sample(rest, *point), sample(active, *point)))
        assert best > 12.0
    finally:
        theme.set_theme_name(original)


def test_brain_mark_glyph_activation_covers_back_pixels(qtbot):
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    mark = EmptyChatMark(size=200, settings={"motion_level": "full"})
    mark.resize(220, 220)
    qtbot.addWidget(mark)
    try:
        mark.show()
        qtbot.wait(10)
        rest = _render_mark_image(mark)
        mark.set_activity_rate(60.0, active=True)
        for _ in range(45):
            mark._tick(1 / 30)
        active = _render_mark_image(mark)

        def sample(image, wx, wy):
            extent = mark._paint_size()
            x = int(mark.width() / 2 + (wx - 12.0) * extent / 24.0)
            y = int(mark.height() / 2 + (wy - 12.0) * extent / 24.0)
            return image.pixelColor(x, y)

        def delta(first, second):
            return (abs(first.red() - second.red())
                    + abs(first.green() - second.green())
                    + abs(first.blue() - second.blue())
                    + abs(first.alpha() - second.alpha()))

        # The posterior outline and lobe are actual glyph pixels and must pick
        # up activation instead of staying at the resting color.
        for point in ((22.85, 13.5), (19.3, 18.2)):
            assert delta(sample(rest, *point), sample(active, *point)) > 12
        # Glow is clipped to the mask rather than filling transparent gaps.
        gap = sample(active, 11.5, 5.5)
        glyph = sample(active, 22.85, 13.5)
        assert gap.alpha() < glyph.alpha() * 0.25
    finally:
        mark.hide()
        theme.set_theme_name(original)


def test_brain_mark_fold_graph_has_junction_branches_and_links():
    from skynet.ui.shared.widgets.brain_mark import _FOLD_GRAPH, _ROUTES

    assert len(_ROUTES) == 6
    assert any(route.priority > 0 for route in _ROUTES)
    branches = [branch for route in _ROUTES for branch in route.branches]
    assert len(branches) == 6
    for route in _ROUTES:
        assert route.path.points[0] != route.path.points[-1]
        for branch in route.branches:
            parent_point = route.path.point_at(branch.at)
            assert branch.node == parent_point
            assert branch.path.points[0] == parent_point
            for x, y in branch.path.points:
                assert 0.0 <= x <= 24.0
                assert 0.0 <= y <= 24.0

    assert len(_FOLD_GRAPH.nodes) >= 45
    assert len(_FOLD_GRAPH.edges) >= 60
    kinds = {edge.kind for edge in _FOLD_GRAPH.edges}
    assert {"fold", "branch", "link"} <= kinds
    assert any(node.junction for node in _FOLD_GRAPH.nodes)
    for node in _FOLD_GRAPH.nodes:
        assert 0.0 <= node.x <= 24.0
        assert 0.0 <= node.y <= 24.0
    for edge in _FOLD_GRAPH.edges:
        assert edge.length > 0.0
        assert edge.path.points[0] != edge.path.points[-1]


def test_chorus_hubs_sit_on_glyph_pixels():
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import (
        _CHORUS_HUBS,
        _CHORUS_ORDER,
    )

    original = theme.theme_name()
    theme.set_theme_name("harbor")
    try:
        size = 384
        mask = theme.brain_mask_pixmap(size, 1.0).toImage()

        def alpha_at(x, y):
            px = min(size - 1, max(0, int(x / 24.0 * size)))
            py = min(size - 1, max(0, int(y / 24.0 * size)))
            return mask.pixelColor(px, py).alpha()

        assert len(_CHORUS_HUBS) == 9
        assert sorted(_CHORUS_ORDER) == list(range(len(_CHORUS_HUBS)))
        for x, y in _CHORUS_HUBS:
            assert 0.0 < x < 24.0
            assert 0.0 < y < 24.0
            assert alpha_at(x, y) > 180, (x, y)
        # Hubs spread across all quadrants instead of clustering mid-brain.
        assert any(x < 6.0 for x, _ in _CHORUS_HUBS)
        assert any(x > 18.0 for x, _ in _CHORUS_HUBS)
        assert any(y < 4.0 for _, y in _CHORUS_HUBS)
        assert any(y > 18.0 for _, y in _CHORUS_HUBS)
    finally:
        theme.set_theme_name(original)


def test_chorus_chords_scale_with_activity_and_rotate_hubs():
    from skynet.ui.shared.widgets.brain_mark import (
        _CHORUS_HUBS,
        _CHORUS_ORDER,
        _MAX_ACTIVITY,
        _ChorusEngine,
    )

    engine = _ChorusEngine()
    baseline = engine.fire_chord(_MAX_ACTIVITY * 0.128)
    assert len(baseline) == 1
    assert baseline[0].hub == _CHORUS_ORDER[0]
    assert (baseline[0].x, baseline[0].y) == _CHORUS_HUBS[baseline[0].hub]
    assert baseline[0].delay == 0.0
    assert baseline[0].star and not baseline[0].finish

    stream = engine.fire_chord(_MAX_ACTIVITY * 0.50)
    assert len(stream) == 2
    assert len({wave.hub for wave in stream}) == 2

    burst = engine.fire_chord(_MAX_ACTIVITY * 0.72)
    assert len(burst) == 3
    assert [wave.delay for wave in burst] == sorted(
        wave.delay for wave in burst)
    assert burst[0].delay == 0.0 < burst[-1].delay

    peak = engine.fire_chord(_MAX_ACTIVITY * 0.98)
    assert len(peak) == 4
    assert len({wave.hub for wave in peak}) == 4
    assert all(wave.strength > 1.0 for wave in peak)
    assert all(wave.max_radius > 16.0 for wave in peak)
    assert _ChorusEngine.period(0.98) < _ChorusEngine.period(0.5)
    assert _ChorusEngine.period(0.5) < _ChorusEngine.period(0.128)


def test_chorus_sources_spread_across_brain_without_repeating_regions():
    from itertools import pairwise

    from skynet.ui.shared.widgets.brain_mark import (
        _CHORUS_SOURCES,
        _MAX_ACTIVITY,
        _ChorusEngine,
    )

    engine = _ChorusEngine()
    origins = []
    for _ in range(14):
        for wave in engine.fire_chord(_MAX_ACTIVITY * 0.72):
            origins.append((round(wave.x, 2), round(wave.y, 2)))
    first_cycle = origins[:len(_CHORUS_SOURCES)]
    assert len(set(first_cycle)) == len(_CHORUS_SOURCES)
    xs = [x for x, _ in first_cycle]
    ys = [y for _, y in first_cycle]
    assert any(x < 7.0 for x in xs) and any(x > 17.0 for x in xs)
    assert any(y < 7.0 for y in ys) and any(y > 15.0 for y in ys)
    # Successive emitted origins avoid clustering in one corner or edge.
    for (ax, ay), (bx, by) in pairwise(origins):
        assert abs(ax - bx) + abs(ay - by) >= 1.8


def test_chorus_waves_vary_shape_and_throw_spike_bursts():
    from skynet.ui.shared.widgets.brain_mark import (
        _MAX_ACTIVITY,
        _ChorusEngine,
    )

    engine = _ChorusEngine()
    waves = []
    for _ in range(12):
        waves.extend(engine.fire_chord(_MAX_ACTIVITY * 0.72))
    for attribute in (
        "delay", "life", "max_radius", "strength", "curve",
        "sigma_scale", "trail_scale", "fade_power", "star_scale",
        "star_life", "spin",
    ):
        assert len({round(getattr(wave, attribute), 4) for wave in waves}) > 1
    burst_waves = [wave for wave in waves if wave.spikes]
    assert burst_waves
    assert len({round(wave.spikes[0].delay, 4) for wave in burst_waves}) > 1
    assert any(
        spike.radius != burst_waves[0].spikes[0].radius
        for wave in burst_waves
        for spike in wave.spikes
    )


def test_chorus_engine_tempo_baseline_peak_and_subtle():
    import math

    from skynet.ui.shared.widgets.brain_mark import _ChorusEngine

    def run(activity, seconds, subtle=False, working=True, done_age=math.inf):
        engine = _ChorusEngine()
        engine._fire_timer = 0.0
        events = []
        original = engine.fire_chord

        def record(act):
            waves = original(act)
            events.append(waves)
            return waves

        engine.fire_chord = record
        step = 1.0 / 60.0
        for _ in range(round(seconds / step)):
            engine.update(
                step, activity, working, done_age, subtle=subtle)
        return engine, events

    _, low_events = run(0.32, 6.0)
    assert low_events
    assert all(len(event) == 1 for event in low_events)

    high_engine, high_events = run(2.5, 6.0)
    assert high_events
    assert all(len(event) == 4 for event in high_events)
    assert len(high_events) > len(low_events) * 1.8
    assert len(high_engine.waves) <= 48

    _, subtle_events = run(2.5, 6.0, subtle=True)
    assert 0 < len(subtle_events) < len(high_events)

    idle_engine, idle_events = run(2.5, 1.0, working=False)
    assert not idle_events
    assert not idle_engine.waves

    finish_engine, finish_events = run(2.5, 1.0, done_age=0.1)
    assert not finish_events
    assert not finish_engine.waves


def test_activation_fields_follow_fold_network_and_branch():
    from skynet.ui.shared.widgets.brain_mark import (
        _ACTIVATION_NETWORK,
        _CHORUS_HUBS,
        _FOLD_GRAPH,
        _build_activation_field,
    )

    for x, y in _CHORUS_HUBS:
        field = _build_activation_field(x, y)
        assert len(field.segment_dists) == len(_ACTIVATION_NETWORK.segments)
        assert len(field.node_dists) == len(_FOLD_GRAPH.nodes)
        assert field.anchor_offset < 0.25
        assert min(field.segment_dists) < 1.0
        assert field.max_distance > 20.0
        # Activation leaves the hub along several incident fold branches.
        assert sum(distance < 3.0 for distance in field.segment_dists) >= 8
        assert all(distance >= 0.0 for distance in field.segment_dists)
        assert all(distance >= 0.0 for distance in field.node_dists)
        assert max(field.segment_dists) <= field.max_distance + 1e-6

    # Network distances trace folds instead of Euclidean straight lines: the
    # farthest reachable fold span is longer than the mark's diagonal.
    center = _build_activation_field(12.0, 12.0)
    assert center.max_distance > 30.0


def test_brain_mark_neural_cascade_caches_bounded_fields(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import (
        _MAX_ACTIVITY,
        _NETWORK_FIELD_CACHE_LIMIT,
        BrainMark,
    )

    original = theme.theme_name()
    try:
        theme.set_theme_name("harbor")
        mark = BrainMark(settings={"motion_level": "full"})
        qtbot.addWidget(mark)
        mark.show()
        mark.refresh_theme()
        mark.set_activity_rate(_MAX_ACTIVITY * 20.0, active=True)
        for _ in range(20):
            mark._tick(1 / 30)
            _render_mark_image(mark)
        assert mark._engine.waves
        assert mark._activation_fields
        assert all(
            key[0] in ("hub", "point")
            for key in mark._activation_fields
        )
        # Distinct pointer pulses stay bounded instead of growing the cache.
        for index in range(30):
            mark.pulse((((index % 7) - 3) / 5.0, ((index % 5) - 2) / 5.0))
            mark._tick(0.04)
            _render_mark_image(mark)
        assert len(mark._activation_fields) <= _NETWORK_FIELD_CACHE_LIMIT
    finally:
        theme.set_theme_name(original)


def test_ring_gradient_keeps_peak_on_true_wave_radius():
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor

    from skynet.ui.shared.widgets.brain_mark import _ring_gradient

    radius = 0.6
    sigma = 0.8
    gradient, outer = _ring_gradient(
        12.0, 12.0, radius, sigma, QColor("#ffffff"), 0.8)
    assert gradient.center() == QPointF(12.0, 12.0)
    assert outer == pytest.approx(radius + sigma * 2.3)
    stops = gradient.stops()
    peak_position, peak_color = max(
        stops, key=lambda stop: stop[1].alphaF())
    # Young waves must still peak at the ring radius, not at half the
    # gradient extent.
    assert peak_position == pytest.approx(radius / outer)
    assert peak_color.alphaF() == pytest.approx(0.8, abs=1e-3)
    assert stops[0][1].alphaF() == pytest.approx(0.0, abs=1e-3)
    assert stops[-1][1].alphaF() == pytest.approx(0.0, abs=1e-3)


def test_chorus_click_and_finish_queue_stars_and_wavefronts():
    from skynet.ui.shared.widgets.brain_mark import _ChorusEngine

    engine = _ChorusEngine()
    click = engine.trigger_pulse((0.25, -0.1))
    assert click.click and click.star
    assert click.x == pytest.approx(12.0 + 0.25 * 24.0)
    assert click.y == pytest.approx(12.0 - 0.1 * 24.0)
    assert engine.has_visuals()

    centered = engine.trigger_pulse(None)
    assert (centered.x, centered.y) == (12.0, 12.0)

    engine.reset()
    engine.trigger_finish(1.0)
    hub_waves = [wave for wave in engine.waves
                 if wave.finish and wave.hub >= 0]
    center_waves = [wave for wave in engine.waves
                    if wave.finish and wave.hub == -1]
    assert len(hub_waves) == 9
    assert len(center_waves) == 1
    assert all(wave.star for wave in hub_waves)
    assert not center_waves[0].star
    assert center_waves[0].max_radius > max(
        wave.max_radius for wave in hub_waves)
    hub_delays = [wave.delay for wave in hub_waves]
    assert min(hub_delays) >= 0.06
    assert max(hub_delays) > min(hub_delays) + 0.08
    assert len({round(delay, 3) for delay in hub_delays}) == 9
    assert len({wave.hub for wave in hub_waves}) == 9

    for _ in range(80):
        engine.update(0.05, 0.0, False, float("inf"))
    assert not engine.waves


def test_brain_mark_click_burst_uses_pointer_origin(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    try:
        theme.set_theme_name("harbor")
        marks = []
        for origin in ((-0.28, 0.0), (0.28, 0.0)):
            mark = BrainMark(settings={"motion_level": "full"})
            qtbot.addWidget(mark)
            mark.refresh_theme()
            marks.append(mark)
            mark.pulse(origin)
            mark._tick(0.10)
            mark.update()
        left = _render_mark_image(marks[0])
        right = _render_mark_image(marks[1])
        assert left != right
        assert any(
            left.pixelColor(x, y) != right.pixelColor(x, y)
            for y in range(left.height())
            for x in range(left.width() // 2)
        )
    finally:
        theme.set_theme_name(original)


def test_small_brain_mark_shows_visible_chorus_activity(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    try:
        theme.set_theme_name("harbor")
        mark = BrainMark(settings={"motion_level": "full"})
        qtbot.addWidget(mark)
        mark.refresh_theme()
        rest = _render_mark_image(mark)
        mark.set_activity_rate(55.0)
        for _ in range(60):
            mark._tick(1 / 30)
        active = _render_mark_image(mark)
        assert mark.state == "active"
        assert _image_delta_sum(rest, active) > 500
    finally:
        theme.set_theme_name(original)


def test_brain_mark_light_theme_highlights_deepen_accent(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark, _luminance

    original = theme.theme_name()
    try:
        for name in ("fog", "matcha"):
            theme.set_theme_name(name)
            mark = BrainMark(settings={"motion_level": "full"})
            qtbot.addWidget(mark)
            mark.refresh_theme()
            accent = mark._state_color()
            halo, core = mark._pulse_colors(accent)
            assert 0.0 < _luminance(core) < _luminance(halo)
            assert _luminance(core) < _luminance(accent)
        theme.set_theme_name("harbor")
        dark = BrainMark(settings={"motion_level": "full"})
        qtbot.addWidget(dark)
        dark.refresh_theme()
        accent = dark._state_color()
        halo, core = dark._pulse_colors(accent)
        assert _luminance(core) > _luminance(halo) > _luminance(accent)
    finally:
        theme.set_theme_name(original)


def test_brain_mark_state_colors_follow_active_theme_without_semantic_hues(qtbot):
    from PySide6.QtGui import QColor

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BRAIN_STATES, BrainMark

    original = theme.theme_name()
    try:
        derived_by_theme = {}
        for name in ("harbor", "matcha", "alien"):
            theme.set_theme_name(name)
            accent = QColor(theme.color("accent"))
            mark = BrainMark(settings={"motion_level": "full"})
            qtbot.addWidget(mark)
            mark.refresh_theme()
            for state in BRAIN_STATES:
                mark.set_state(state)
                assert mark._state_color() == accent, (name, state)
            pulse_halo, pulse_core = mark._pulse_colors(accent)
            derived = (pulse_halo, pulse_core)
            for color_value in derived:
                assert color_value.isValid()
                assert color_value not in (
                    QColor("#ffffff"), QColor("#000000"))
            derived_by_theme[name] = tuple(c.rgb() for c in derived)
        assert len(set(derived_by_theme.values())) == len(derived_by_theme)
    finally:
        theme.set_theme_name(original)


def test_brain_mark_animation_does_not_grow_icon_cache(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.refresh_theme()
    before = len(theme._ICON_PIXMAP_CACHE)
    mark.set_activity_rate(55.0)
    for _ in range(24):
        mark._tick(1 / 30)
        _render_mark_image(mark)
    mark.finish_activity()
    for _ in range(24):
        mark._tick(1 / 30)
        _render_mark_image(mark)
    assert len(theme._ICON_PIXMAP_CACHE) == before


def test_brain_mark_stops_ticker_while_window_minimized(qtbot):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from skynet.ui.shared.motion import MotionDirector
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    settings = {"motion_level": "full", "reduced_motion": False}
    director = MotionDirector(settings=settings)
    window = QWidget()
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    mark = BrainMark(motion=director, settings=settings)
    layout.addWidget(mark)
    qtbot.addWidget(window)
    try:
        window.show()
        qtbot.wait(10)
        mark.set_activity_rate(50.0)
        assert mark._ticker is director.ticker
        assert director.ticker.is_active()

        window.showMinimized()
        qtbot.wait(20)
        assert mark._ticker is None
        assert not director.ticker.is_active()

        window.showNormal()
        qtbot.wait(20)
        assert mark._ticker is director.ticker
        assert director.ticker.is_active()
    finally:
        window.close()


def test_brain_mark_finish_wave_and_click_pulse(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    try:
        theme.set_theme_name("harbor")
        mark = BrainMark(settings={"motion_level": "full"})
        qtbot.addWidget(mark)
        mark.set_activity_rate(45.0)
        for _ in range(30):
            mark._tick(1 / 30)
        mark.update()
        active_frame = _render_mark_image(mark)
        mark.finish_activity()
        assert mark.state == "done"
        mark._tick(0.18)
        finish_frame = _render_mark_image(mark)
        assert finish_frame != active_frame
        assert mark._done_age > 0.0

        mark.pulse()
        mark._tick(0.05)
        assert mark._boop_phase < 1.0
        mark._tick(0.1)
        assert mark._boop != 0.0

        mark._tick(2.0)
        assert mark._done_age == float("inf")
        assert mark.state != "done"
    finally:
        theme.set_theme_name(original)


def test_brain_mark_error_flash_is_transient(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.finish_activity()
    assert any(wave.finish for wave in mark._engine.waves)
    mark.error_activity()
    assert mark.state == "error"
    assert not any(wave.finish for wave in mark._engine.waves)
    assert mark._error_flash == 1.0
    mark._tick(0.1)
    assert 0.0 < mark._error_flash < 1.0
    for _ in range(120):
        mark._tick(0.05)
    assert mark._error_flash == 0.0
    assert mark.state == "idle"


def test_brain_mark_subtle_mode_scales_click_transients(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    original = theme.theme_name()
    try:
        theme.set_theme_name("harbor")
        frames = {}
        for level in ("full", "subtle"):
            mark = BrainMark(settings={"motion_level": level})
            qtbot.addWidget(mark)
            mark.refresh_theme()
            rest = _render_mark_image(mark)
            mark.pulse()
            mark._tick(0.3)
            active = _render_mark_image(mark)
            frames[level] = _image_delta_sum(rest, active)
        assert 0 < frames["subtle"] < frames["full"]
    finally:
        theme.set_theme_name(original)


def test_brain_mark_metadata_tracks_activity_and_finish(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    assert mark.accessibleName() == "Skynet"
    assert "Idle" in mark.toolTip()
    mark.set_activity_rate(35.0)
    assert mark.state == "active"
    assert "Active" in mark.toolTip()
    assert "Active" in mark.accessibleDescription()
    mark.finish_activity()
    assert mark.state == "done"
    assert "Done" in mark.toolTip()
    assert "Done" in mark.accessibleDescription()
    mark.error_activity()
    assert mark.state == "error"
    assert "Error" in mark.toolTip()


def test_brain_mark_activity_averages_across_timescales(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.set_activity_rate(10.0, active=True)
    for _ in range(120):
        mark._tick(0.05)
    low = mark.activity
    low_seed = mark._seed_rate
    assert 0.45 <= low <= 0.68
    assert low_seed > 4.0
    assert mark._ceiling == pytest.approx(
        max(4.0, mark._reference) * 1.15 + 2.0, rel=1e-3)

    mark.set_activity_rate(50.0, active=True)
    for _ in range(120):
        mark._tick(0.05)
    high = mark.activity
    high_seed = mark._seed_rate
    assert high > low + 0.15
    assert high_seed > low_seed * 1.5

    mark.set_activity_rate(100.0, active=True)
    for _ in range(12):
        mark._tick(0.05)
    burst = mark.activity
    assert burst > high

    mark.set_activity_rate(0.0, active=False)
    for _ in range(30):
        mark._tick(0.05)
    assert mark.activity < burst * 0.5


def test_brain_mark_peak_activity_ceiling_is_halved(qtbot):
    from skynet.ui.shared.widgets.brain_mark import (
        _MAX_ACTIVITY,
        _MAX_SEED_RATE,
        BrainMark,
    )

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.set_activity_rate(100.0, active=True)
    for _ in range(12):
        mark._tick(0.05)
    assert _MAX_ACTIVITY == pytest.approx(2.5)
    assert _MAX_SEED_RATE == pytest.approx(62.5)
    assert mark.activity == pytest.approx(2.5)


def test_brain_mark_keeps_baseline_activity_while_agents_run(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.show()
    try:
        mark.set_activity_rate(0.0, active=True)
        assert mark.state == "active"
        assert mark._should_animate()
        for _ in range(45):
            mark._tick(1 / 30)
        baseline = mark.activity
        assert 0.25 <= baseline <= 0.36
        assert mark._engine.waves
        assert len(mark._engine.waves) == 1
        assert mark._engine.waves[0].hub >= 0
        first = _render_mark_image(mark)
        for _ in range(8):
            mark._tick(1 / 30)
        assert first != _render_mark_image(mark)

        mark.set_activity_rate(60.0, active=True)
        for _ in range(80):
            mark._tick(0.05)
        assert mark.activity > baseline + 0.25

        # A token pause while the agent is still running falls back to the
        # resting baseline instead of going dark.
        mark.set_activity_rate(0.0, active=True)
        for _ in range(80):
            mark._tick(0.05)
        assert mark.activity == pytest.approx(baseline, abs=0.03)
        assert mark.state == "active"

        mark.set_activity_rate(0.0, active=False)
        for _ in range(90):
            mark._tick(0.05)
        assert mark.activity < 0.02
        assert not mark._should_animate()
    finally:
        mark.hide()


def test_brain_activity_aggregates_recent_tokens_across_requests(monkeypatch):
    import math

    from skynet.chat.stream import (
        BRAIN_RATE_RETENTION,
        BRAIN_RATE_TAU,
        ChatStreamMixin,
    )

    monkeypatch.setattr(
        "skynet.chat.stream.time.monotonic", lambda: 100.0)
    tau = BRAIN_RATE_TAU
    normalizer = 1.0 - math.exp(-BRAIN_RATE_RETENTION / tau)

    class Actions:
        def __init__(self):
            self.calls = []

        def set_brain_activity(self, rate, active=None):
            self.calls.append((rate, active))

    class Harness(ChatStreamMixin):
        def __init__(self):
            self.host = object()
            self.actions = Actions()
            self.requests = {
                "a": {"stream_rate_samples": [(99.8, 40), (96.0, 400)]},
                "b": {"stream_rate_samples": [(99.9, 80)]},
                "c": {},
            }

    harness = Harness()
    expected = (
        (40 / 4.0) / tau * math.exp(-0.2 / tau)
        + (80 / 4.0) / tau * math.exp(-0.1 / tau)
    ) / normalizer
    assert harness._aggregate_stream_rate() == pytest.approx(expected)
    harness._sync_brain_activity()
    assert harness.actions.calls[-1] == pytest.approx((expected, True))
    harness.requests.clear()
    harness._sync_brain_activity()
    assert harness.actions.calls[-1] == (0.0, False)
    harness._sync_brain_activity(
        request={"stream_rate_samples": [(99.8, 20)]})
    fallback_expected = (
        (20 / 4.0) / tau * math.exp(-0.2 / tau) / normalizer)
    assert harness.actions.calls[-1] == pytest.approx((
        fallback_expected, True))


def test_brain_activity_aggregates_canonical_turn_records(monkeypatch):
    import math

    from skynet.chat.lifecycle import TurnRecord, TurnStore
    from skynet.chat.stream import (
        BRAIN_RATE_RETENTION,
        BRAIN_RATE_TAU,
        ChatStreamMixin,
    )

    monkeypatch.setattr(
        "skynet.chat.stream.time.monotonic", lambda: 100.0)
    tau = BRAIN_RATE_TAU
    normalizer = 1.0 - math.exp(-BRAIN_RATE_RETENTION / tau)

    class Actions:
        def __init__(self):
            self.calls = []

        def set_brain_activity(self, rate, active=None):
            self.calls.append((rate, active))

    store = TurnStore({
        "a": TurnRecord(
            request_id="a", stream_rate_samples=[(99.8, 40), (96.0, 400)]),
        "b": {"stream_rate_samples": [(99.9, 80)]},
    })

    class Harness(ChatStreamMixin):
        def __init__(self):
            self.host = object()
            self.actions = Actions()
            self.requests = store

    harness = Harness()
    expected = (
        (40 / 4.0) / tau * math.exp(-0.2 / tau)
        + (80 / 4.0) / tau * math.exp(-0.1 / tau)
    ) / normalizer
    assert harness._aggregate_stream_rate() == pytest.approx(expected)
    harness._sync_brain_activity()
    assert harness.actions.calls[-1] == pytest.approx((expected, True))


def test_brain_activity_finalization_triggers_finish_only_when_idle():
    from skynet.chat.finalization import ChatFinalizationMixin
    from skynet.chat.stream import ChatStreamMixin

    class Actions:
        def __init__(self):
            self.calls = []
            self.finishes = 0
            self.errors = 0

        def set_brain_activity(self, rate, active=None):
            self.calls.append((rate, active))

        def finish_brain_activity(self):
            self.finishes += 1

        def error_brain_activity(self):
            self.errors += 1

    class Harness(ChatStreamMixin, ChatFinalizationMixin):
        def __init__(self, requests):
            self.requests = requests
            self.host = object()
            self.actions = Actions()

        def finish_generation(self, request_id, _outcome):
            self.requests.pop(request_id, None)

        def _publish_session(self, *args, **kwargs):
            return None

    requests = {
        "first": {},
        "second": {},
    }
    harness = Harness(requests)
    harness._finalize_generation("first", status="completed")
    assert harness.actions.finishes == 0
    assert harness.actions.calls[-1] == (0.0, True)
    harness._finalize_generation("second", status="completed")
    assert harness.actions.finishes == 1
    assert harness.actions.calls[-1] == (0.0, False)

    stopped = Harness({"stopped": {}})
    stopped._finalize_generation("stopped", status="stopped")
    assert stopped.actions.finishes == 0
    assert stopped.actions.errors == 0
    assert stopped.actions.calls[-1] == (0.0, False)

    failed = Harness({"failed": {}})
    failed._finalize_generation("failed", status="failed", error="boom")
    assert failed.actions.finishes == 0
    assert failed.actions.errors == 1
    assert failed.actions.calls[-1] == (0.0, False)

    # Intentional watch detachment is not a failure, even with an
    # informational error message.
    detached = Harness({"watch": {}})
    detached._finalize_generation(
        "watch", status="disconnected",
        error="Stopped following; server work may continue.")
    assert detached.actions.finishes == 0
    assert detached.actions.errors == 0
    assert detached.actions.calls[-1] == (0.0, False)


def test_brain_mark_returns_to_idle_after_done_and_clears_transients(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        mark.set_activity_rate(50.0, active=True)
        for _ in range(60):
            mark._tick(0.05)
        mark.finish_activity()
        mark.set_activity_rate(0.0, active=False)
        assert mark.state == "done"
        for _ in range(35):
            mark._tick(0.05)
        assert mark.state == "idle"

        # New work supersedes a still-playing completion transient.
        mark.finish_activity()
        assert mark.state == "done"
        assert any(wave.finish for wave in mark._engine.waves)
        mark.set_activity_rate(10.0, active=True)
        assert mark.state == "active"
        assert mark._done_age == float("inf")
        assert not any(wave.finish for wave in mark._engine.waves)
    finally:
        mark.hide()


def test_brain_mark_settle_rest_clears_hidden_click_pulse(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        mark.pulse((0.2, 0.0))
        assert mark._boop_phase == 0.0
        mark.show()
        qtbot.wait(10)
        assert mark._boop_phase == 1.0
        assert mark._should_animate() is False
    finally:
        mark.hide()


def test_brain_mark_hidden_gap_decay_is_not_reapplied_per_update(
        qtbot, monkeypatch):
    import math

    from skynet.ui.shared.widgets.brain_mark import BrainMark

    now = [101.0]
    monkeypatch.setattr(
        "skynet.ui.shared.widgets.brain_mark.time.monotonic",
        lambda: now[0])
    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    mark._last_tick_wall = 100.0
    mark._fast = 50.0
    mark._medium = 20.0
    mark._reference = 40.0
    mark.set_activity_rate(50.0, active=True)
    after_first = mark._fast
    assert after_first == pytest.approx(50.0 * math.exp(-1.0 / 0.70))
    now[0] = 101.1
    mark.set_activity_rate(50.0, active=True)
    now[0] = 101.2
    mark.set_activity_rate(50.0, active=True)
    assert mark._fast == pytest.approx(after_first)


def test_brain_mark_fisheye_follows_smoothed_acceleration(qtbot):
    from skynet.ui.shared.widgets.brain_mark import BrainMark

    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        mark.set_activity_rate(10.0, active=True)
        for _ in range(120):
            mark._tick(0.05)
        assert abs(mark.distortion) < 0.001

        mark.set_activity_rate(60.0, active=True)
        peak = 0.0
        for _ in range(30):
            mark._tick(1 / 30)
            peak = max(peak, mark.distortion)
        assert peak > 0.01

        for _ in range(180):
            mark._tick(0.05)
        assert abs(mark.distortion) < 0.001

        mark.set_activity_rate(0.0, active=True)
        trough = 0.0
        for _ in range(30):
            mark._tick(1 / 30)
            trough = min(trough, mark.distortion)
        assert trough < -0.01

        for _ in range(180):
            mark._tick(0.05)
        assert abs(mark.distortion) < 0.001
    finally:
        mark.hide()


def test_fisheye_warp_is_neutral_or_bounded_without_blank_edges():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets.brain_mark import (
        _FISHEYE_MAX,
        BrainMark,
        _fisheye_overscale,
        _warp_fisheye_qimage,
    )

    # Small marks get a pixel-aware boost so the warp stays visible at 24px.
    assert (BrainMark._display_distortion(24.0, _FISHEYE_MAX)
            > _FISHEYE_MAX)
    assert (BrainMark._display_distortion(320.0, _FISHEYE_MAX)
            == _FISHEYE_MAX)

    source = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(QColor("#ffffff"))
    for strength in (0.0, _FISHEYE_MAX, -_FISHEYE_MAX):
        warped = _warp_fisheye_qimage(source, strength)
        assert warped.size() == source.size()
        for x in range(warped.width()):
            assert warped.pixelColor(x, 0).alpha() == 255
            assert warped.pixelColor(x, warped.height() - 1).alpha() == 255
        for y in range(warped.height()):
            assert warped.pixelColor(0, y).alpha() == 255
            assert warped.pixelColor(warped.width() - 1, y).alpha() == 255
    assert _fisheye_overscale(_FISHEYE_MAX) == 1.0
    assert _fisheye_overscale(-_FISHEYE_MAX) > 1.0

    # A feature left of center moves outward for barrel and inward for
    # pincushion.
    dot = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
    dot.fill(QColor("#000000"))
    painter = QPainter(dot)
    painter.setBrush(QColor("#ffffff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(12.0, 32.0), 2.2, 2.2)
    painter.end()

    def centroid(image):
        total = 0.0
        weight = 0.0
        for y in range(image.height()):
            for x in range(image.width()):
                value = image.pixelColor(x, y).red()
                total += x * value
                weight += value
        return total / weight

    neutral = centroid(dot)
    barrel = centroid(_warp_fisheye_qimage(dot, _FISHEYE_MAX))
    pincushion = centroid(_warp_fisheye_qimage(dot, -_FISHEYE_MAX))
    assert barrel < neutral - 0.4
    assert pincushion > neutral + 0.4


def test_usage_button_uses_the_statistics_window_glyph(qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        button = window.shell_feature.usage_button
        expected = theme.icon("chart", theme.color("text_muted"), 17)
        assert button.icon().cacheKey() == expected.cacheKey()
        assert "statistics" not in theme._ICON_PATHS
    finally:
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_theme_icon_labels_recolor_when_the_theme_changes(qtbot):
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.components import (
        refresh_theme_icons,
        theme_icon_label,
    )

    original = theme.theme_name()
    root = QWidget()
    qtbot.addWidget(root)
    try:
        theme.set_theme_name("imperial")
        label = theme_icon_label("folder", 16, "accent", 1.5)
        label.setParent(root)
        old_accent = theme.color("accent")
        assert old_accent in _opaque_colors(label.pixmap())

        theme.set_theme_name("graphite")
        refresh_theme_icons(root)

        new_accent = theme.color("accent")
        assert old_accent != new_accent
        colors = _opaque_colors(label.pixmap())
        assert new_accent in colors
        assert old_accent not in colors
    finally:
        theme.set_theme_name(original)


@pytest.mark.slow
def test_settings_glyphs_follow_the_theme_after_a_switch(qtbot, profile_home):
    from PySide6.QtWidgets import QLabel

    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    original = theme.theme_name()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        window.shell_feature.navigate("Settings")
        qtbot.wait(20)
        window.shell_feature.apply_theme("imperial")

        old_accent = theme.color("accent")
        labels = [
            widget for widget in window.findChildren(QLabel)
            if widget.property("skynetIconName")
        ]
        assert labels
        assert any(
            old_accent in _opaque_colors(widget.pixmap())
            for widget in labels
        )

        window.shell_feature.apply_theme("graphite")

        assert theme.color("accent") != old_accent
        assert all(
            old_accent not in _opaque_colors(widget.pixmap())
            for widget in labels
        )
    finally:
        window.shell_feature.apply_theme(original)
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_recents_and_history_have_dedicated_glyphs(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.recents import RecentChatsPanel

    names = ("recents", "history", "clock", "chat", "message", "refresh", "file")
    assert all(name in theme._ICON_PATHS for name in names)
    # Recent Chats and History must not reuse each other, the generic clock,
    # the chat bubbles, or the reload/truncated file glyphs.
    others = {theme._ICON_PATHS[name]
              for name in ("clock", "chat", "message", "refresh", "file")}
    assert theme._ICON_PATHS["recents"] not in others
    assert theme._ICON_PATHS["history"] not in others
    assert theme._ICON_PATHS["recents"] != theme._ICON_PATHS["history"]
    for name in ("recents", "history"):
        assert _opaque_pixels(theme.icon_pixmap(name, 24, "#ffffff"))

    panel = RecentChatsPanel()
    qtbot.addWidget(panel)
    assert panel.empty_icon.property("skynetIconName") == "recents"


def test_attach_dialog_buttons_have_no_icons(qtbot, tmp_path):
    from PySide6.QtWidgets import QDialogButtonBox

    from skynet.ui.shared.widgets.context_dialog import ContextDialog

    dialog = ContextDialog(str(tmp_path), [])
    qtbot.addWidget(dialog)
    boxes = dialog.findChildren(QDialogButtonBox)

    assert boxes
    assert dialog.ok_button.text() == "Clear attachments"
    assert all(
        button.icon().isNull()
        for box in boxes
        for button in box.buttons()
    )


def test_export_dialog_buttons_have_no_icons(qtbot):
    from PySide6.QtWidgets import QDialogButtonBox

    from skynet.ui.history.export_dialog import HistoryExportDialog

    dialog = HistoryExportDialog(
        None,
        scopes=[("All conversations", "all", [])],
        default_scope="all",
    )
    qtbot.addWidget(dialog)
    boxes = dialog.findChildren(QDialogButtonBox)

    assert boxes
    assert all(
        button.icon().isNull()
        for box in boxes
        for button in box.buttons()
    )


def test_skynet_style_suppresses_platform_dialog_button_icons(qtbot):
    from PySide6.QtWidgets import QStyle

    from skynet.ui.shared.theme import SkynetStyle

    style = SkynetStyle("Fusion")
    for pixmap in (
        QStyle.StandardPixmap.SP_DialogOkButton,
        QStyle.StandardPixmap.SP_DialogCancelButton,
        QStyle.StandardPixmap.SP_DialogSaveButton,
        QStyle.StandardPixmap.SP_DialogCloseButton,
    ):
        assert style.standardIcon(pixmap).isNull()


def test_clear_dialog_button_icons_strips_platform_glyphs(qtbot):
    from PySide6.QtGui import QColor, QIcon, QPixmap
    from PySide6.QtWidgets import QDialogButtonBox

    from skynet.ui.shared.widgets.components import clear_dialog_button_icons

    box = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    qtbot.addWidget(box)
    pixmap = QPixmap(12, 12)
    pixmap.fill(QColor("#ff0000"))
    for button in box.buttons():
        button.setIcon(QIcon(pixmap))
    assert all(not button.icon().isNull() for button in box.buttons())

    clear_dialog_button_icons(box)

    assert all(button.icon().isNull() for button in box.buttons())
