"""Quantum hover warp for the large New-chat brain mark."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest


def _render_mark_image(mark):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QPainter, QRegion
    from PySide6.QtWidgets import QWidget

    image = QImage(
        mark.width(), mark.height(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    mark.render(
        painter, QPoint(0, 0), QRegion(),
        QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def _alpha_bounds(image):
    left, top, right, bottom = image.width(), image.height(), -1, -1
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 8:
                left = min(left, x)
                right = max(right, x)
                top = min(top, y)
                bottom = max(bottom, y)
    return left, top, right, bottom


def _sample_source():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    image = QImage(
        320, 320, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(232, 232, 232))
    painter.drawEllipse(QRectF(62, 62, 196, 196))
    painter.end()
    return image


def test_quantum_warp_requires_numpy():
    from skynet.ui.shared.widgets import quantum_warp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    assert quantum_warp.QuantumHoverWarp.available
    assert quantum_warp.BUFFER_WORLD_HALF > 1.0
    assert quantum_warp.WARP_EXTENT_SCALE > 1.3


def test_quantum_solver_localizes_and_returns_to_ground_state():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    rest_peak = warp.rho_peak
    rest_energy = warp.energy
    assert abs(rest_energy - 4.0) < 0.2
    assert not warp.active
    assert not warp.should_animate
    assert abs(warp.warp_gain - 1.0) < 0.02

    warp.set_pointer(0.16, -0.11, True)
    steps = 0
    while steps < 60 and warp.hw < 0.99:
        warp.advance(1.0 / 30.0)
        steps += 1
    assert warp.hw > 0.99
    assert warp.active and warp.should_animate
    assert warp.rho_peak > rest_peak * 1.4
    assert abs(warp.unitary_norm - 1.0) < 1e-9
    assert math.isfinite(warp.energy)
    assert warp.warp_gain > 1.5
    assert abs(warp.center_x) <= 0.32
    assert abs(warp.center_y) <= 0.32

    # Moving the well around the glyph centre drags the coordinate map.
    for x, y in ((0.30, -0.10), (0.22, 0.20), (-0.10, 0.24)):
        warp.set_pointer(x, y, True)
        for _ in range(6):
            warp.advance(1.0 / 30.0)
    assert abs(warp.frame_drag) > 0.01 or abs(warp.twist_signal) > 0.0
    assert 0.0 <= warp.detail_level <= 1.0
    assert 0.0 < warp.glow_level <= 1.0

    warp.clear_hover()
    for _ in range(80):
        warp.advance(1.0 / 30.0)
        if not warp.should_animate:
            break
    assert not warp.should_animate
    assert not warp.active
    assert warp.hw == 0.0
    assert abs(warp.rho_peak - rest_peak) < 0.01
    assert abs(warp.energy - rest_energy) < 0.02
    assert abs(warp.warp_gain - 1.0) < 0.02


def test_interaction_energy_ramps_with_hover_and_motion():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.12, -0.08, True)
    for _ in range(30):
        warp.advance(1.0 / 30.0)
    early = warp.energy_charge
    for step in range(60):
        warp.set_pointer(0.12 + 0.002 * step, -0.08, True)
        warp.advance(1.0 / 30.0)
    later = warp.energy_charge
    assert 0.0 < early < later <= 1.0
    assert warp.interaction_time > 2.9

    # Moving the pointer charges the effect faster than a static hover.
    static = QuantumHoverWarp()
    moving = QuantumHoverWarp()
    static.set_pointer(0.0, 0.0, True)
    moving.set_pointer(0.0, 0.0, True)
    for step in range(30):
        moving.set_pointer(0.12 * ((step % 10) / 10.0), 0.0, True)
        static.advance(1.0 / 30.0)
        moving.advance(1.0 / 30.0)
    assert moving.energy_charge > static.energy_charge

    # Higher charge makes the dispersion split wider at the same geometry.
    warp._map_stamp += 1
    warp._map_cache = None
    warp.charge = 0.0
    low_base = warp._coarse_map(96, 0.0)[0]
    low = warp._coarse_map(96, 1.0)
    warp._map_stamp += 1
    warp._map_cache = None
    warp.charge = 1.0
    high_base = warp._coarse_map(96, 0.0)[0]
    high = warp._coarse_map(96, 1.0)
    low_split = float(abs(low[0] - low_base).max())
    high_split = float(abs(high[0] - high_base).max())
    assert low_split > 0.0
    assert high_split > low_split * 1.8

    warp.clear_hover()
    for _ in range(50):
        warp.advance(1.0 / 30.0)
    assert warp.charge == 0.0
    assert warp.interaction_time == 0.0


def test_directional_velocity_and_acceleration_gestures():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    # Accelerating to the right: motion and acceleration both point +x.
    for step in range(24):
        warp.set_pointer(0.0006 * step * step, 0.0, True)
        warp.advance(1.0 / 30.0)
    motion = warp.motion_direction
    accel = warp.acceleration_direction
    assert motion[0] > 0.85 and abs(motion[1]) < 0.1
    assert accel[0] > 0.7 and abs(accel[1]) < 0.1
    assert warp.motion_magnitude > 0.2
    assert warp.acceleration_magnitude > 0.1
    assert any(pulse[6] > 0.05 for pulse in warp._pulses)

    # Directional fields measurably deform the coordinate map.
    import numpy as np

    warp._map_stamp += 1
    warp._map_cache = None
    with_gesture = warp._coarse_map(96)
    saved = (
        warp._motion_x, warp._motion_y,
        warp._motion_dir_x, warp._motion_dir_y, warp._motion_strength,
        warp._accel_x, warp._accel_y,
        warp._accel_dir_x, warp._accel_dir_y, warp._accel_strength,
        warp.turn_signal,
    )
    warp._motion_x = warp._motion_y = 0.0
    warp._motion_dir_x = warp._motion_dir_y = 0.0
    warp._motion_strength = 0.0
    warp._accel_x = warp._accel_y = 0.0
    warp._accel_dir_x = warp._accel_dir_y = 0.0
    warp._accel_strength = 0.0
    warp.turn_signal = 0.0
    warp._map_stamp += 1
    warp._map_cache = None
    without_gesture = warp._coarse_map(96)
    delta = max(
        float(np.max(np.abs(with_gesture[0] - without_gesture[0]))),
        float(np.max(np.abs(with_gesture[1] - without_gesture[1]))),
    )
    assert delta > 0.01
    (
        warp._motion_x, warp._motion_y,
        warp._motion_dir_x, warp._motion_dir_y, warp._motion_strength,
        warp._accel_x, warp._accel_y,
        warp._accel_dir_x, warp._accel_dir_y, warp._accel_strength,
        warp.turn_signal,
    ) = saved

    # A curved path produces a nonzero second-order turn signal.
    curved = QuantumHoverWarp()
    for step in range(45):
        angle = (step / 30.0) * 3.0
        curved.set_pointer(
            0.16 * math.cos(angle), 0.16 * math.sin(angle), True)
        curved.advance(1.0 / 30.0)
    assert abs(curved.turn_signal) > 0.01
    assert curved.motion_magnitude > 0.1
    assert curved.acceleration_magnitude > 0.1
    assert abs(curved.twist_signal) > 0.1


def test_theme_dispersion_palette_stays_on_theme():
    from skynet.ui.shared.widgets.brain_mark import _theme_dispersion_palette

    neutral = _theme_dispersion_palette(
        '#d7d7d7', '#a4a4a4', '#e8e8e8')
    assert len(neutral) == 5
    for red, green, blue in neutral:
        assert abs(red - green) < 1e-6
        assert abs(green - blue) < 1e-6

    colored = _theme_dispersion_palette(
        '#3b82f6', '#a4a4a4', '#e8e8e8')
    center = colored[2]
    assert abs(center[0] - 0x3b / 255.0) < 1e-4
    assert abs(center[1] - 0x82 / 255.0) < 1e-4
    assert abs(center[2] - 0xf6 / 255.0) < 1e-4
    # Side bands stay near the accent hue instead of raw RGB primaries.
    for red, green, blue in (colored[0], colored[-1]):
        assert blue > red
        assert abs(blue - center[2]) < 0.35
        assert abs(green - center[1]) < 0.35


def test_hover_warp_displays_wavefronts_and_spectral_dispersion():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    warp.set_pointer(0.18, -0.12, True)
    peak_hw = 0.0
    for index in range(18):
        if index in (6, 12):
            warp.set_pointer(0.26, -0.06, True)
        warp.advance(1.0 / 30.0)
        peak_hw = max(peak_hw, warp.hw)
    # Under-damped attack overshoots the resting hover weight.
    assert peak_hw > 1.02
    assert warp.hw > 0.9
    # Pumping emits outgoing wavefront pulses.
    assert warp._pulses

    with_pulses = warp._coarse_map(96, 0.0)
    saved_pulses = warp._pulses
    warp._pulses = []
    warp._map_stamp += 1
    warp._map_cache = None
    without_pulses = warp._coarse_map(96, 0.0)
    wave_shift = max(
        float(np.max(np.abs(with_pulses[0] - without_pulses[0]))),
        float(np.max(np.abs(with_pulses[1] - without_pulses[1]))),
    )
    assert wave_shift > 0.002
    warp._pulses = saved_pulses

    blue = warp._coarse_map(96, -1.0)
    green = warp._coarse_map(96, 0.0)
    red = warp._coarse_map(96, 1.0)
    blue_green = max(
        float(np.max(np.abs(blue[0] - green[0]))),
        float(np.max(np.abs(blue[1] - green[1]))),
    )
    green_red = max(
        float(np.max(np.abs(green[0] - red[0]))),
        float(np.max(np.abs(green[1] - red[1]))),
    )
    assert blue_green > 0.002
    assert green_red > 0.002


def test_quantum_warp_map_stays_fold_free_during_qdl_motion():
    from skynet.ui.shared.widgets import quantum_warp

    warp = quantum_warp.QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    def determinant(warp, mres=112):
        src_x, src_y = warp._coarse_map(mres, 0.0)
        spacing = float(mres)
        dxx = np.gradient(src_x, axis=1) * spacing
        dxy = np.gradient(src_x, axis=0) * spacing
        dyx = np.gradient(src_y, axis=1) * spacing
        dyy = np.gradient(src_y, axis=0) * spacing
        return dxx * dyy - dxy * dyx

    # Rapid orbiting and reversals stack QDL wavefront pulses, Bohmian shear
    # and gesture kicks while the seven QDL Energy stages ramp in.  The QDL
    # map must stay fold-free; the companion image belongs to GDL later.
    for step in range(66):
        if step < 22:
            angle = step / 30.0 * math.tau
            x = 0.25 * math.cos(angle)
            y = 0.20 * math.sin(angle)
        elif step < 44:
            x = 0.26 * (-1.0 if (step // 4) % 2 else 1.0)
            y = 0.18 * (-1.0 if (step // 8) % 2 else 1.0)
        else:
            angle = step / 30.0 * 0.9
            x = 0.18 * math.cos(angle)
            y = 0.14 * math.sin(angle)
        warp.set_pointer(x, y, True)
        warp.advance(1.0 / 30.0)
        if step % 10 == 9:
            det = determinant(warp)
            assert float(det.min()) >= quantum_warp.WARP_JACOBIAN_MIN - 1e-3
            assert float(det.max()) <= quantum_warp.WARP_JACOBIAN_MAX + 1e-3
            assert warp._map_fold_scale > 0.0
        assert warp.gdl_level == 0.0
        assert warp.qgdl_level == 0.0

    # Blending toward identity keeps the QDL lens responsive rather than
    # killing the whole warp on capped frames.
    assert warp._map_fold_scale > 0.1
    assert warp.qdl_tier == 7
    assert warp.qdl_level > 0.85


def test_qdl_energy_timeline_and_stage_pulses():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    assert quantum_warp._EFFECT_STAGE_DURATION == 3.0
    assert quantum_warp._MORPH_STAGE_DURATION == 3.0
    assert quantum_warp._LENSING_STAGE_RAMP == pytest.approx(3.0 / 7.0)
    assert quantum_warp._QDL_TIER_THRESHOLDS[0] == 0.0
    assert (
        quantum_warp._QDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP
    ) == pytest.approx(3.0)
    assert quantum_warp._GDL_TIER_THRESHOLDS[0] == pytest.approx(3.0)
    assert (
        quantum_warp._GDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP
    ) == pytest.approx(6.0)
    assert quantum_warp._MORPH_STAGE_START == pytest.approx(6.0)
    assert quantum_warp._QGDL_TIER_THRESHOLDS[0] == pytest.approx(9.0)
    assert (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP
    ) == pytest.approx(12.0)
    assert quantum_warp._LENSING_EFFECTS_TOTAL_TIME == 12.0
    assert quantum_warp._LENSING_TOTAL_TIME == 12.0
    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.18, -0.12, True)
    dt = 1.0 / 30.0
    qdl_events = []
    gdl_events = []
    qgdl_events = []
    last = (0, 0, 0)
    for _ in range(641):
        warp.advance(dt)
        current = (warp.qdl_tier, warp.gdl_tier, warp.qgdl_tier)
        if current != last:
            if current[0] != last[0]:
                qdl_events.append((current[0], warp._dwell_time))
            if current[1] != last[1]:
                gdl_events.append((current[1], warp._dwell_time))
            if current[2] != last[2]:
                qgdl_events.append((current[2], warp._dwell_time))
            last = current

    assert [tier for tier, _ in qdl_events] == [1, 2, 3, 4, 5, 6, 7]
    assert [tier for tier, _ in gdl_events] == [1, 2, 3, 4, 5, 6, 7]
    assert [tier for tier, _ in qgdl_events] == [1, 2, 3, 4, 5, 6, 7]
    for events, thresholds in (
            (gdl_events, quantum_warp._GDL_TIER_THRESHOLDS),
            (qgdl_events, quantum_warp._QGDL_TIER_THRESHOLDS)):
        for (_tier, dwell), threshold in zip(
                events, thresholds, strict=True):
            assert threshold <= dwell < threshold + dt + 1e-4

    assert warp.qdl_tier == 7
    assert warp.gdl_tier == 7
    assert warp.qgdl_tier == 7
    assert warp.qdl_level == pytest.approx(1.0)
    assert warp.gdl_level == pytest.approx(1.0)
    assert warp.qgdl_level == pytest.approx(1.0)
    assert warp.lensing_stage == 21
    assert warp.lensing_progress == pytest.approx(1.0)
    assert warp.lensing_effect == "QGDL"
    assert warp.morph_progress == pytest.approx(1.0)


def test_qdl_excitation_scales_and_subtle_delays():
    from skynet.ui.shared.widgets import quantum_warp

    full = quantum_warp.QuantumHoverWarp()
    subtle = quantum_warp.QuantumHoverWarp(subtle=True)
    if not full.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    def lz_about(warp, wx, wy):
        psi = warp._psi
        dx = warp._x - wx
        dy = warp._y - wy
        h = quantum_warp._H
        dpsi_dx = (
            np.roll(psi, -1, axis=1) - np.roll(psi, 1, axis=1)) / (2.0 * h)
        dpsi_dy = (
            np.roll(psi, -1, axis=0) - np.roll(psi, 1, axis=0)) / (2.0 * h)
        jx = np.imag(np.conj(psi) * dpsi_dx)
        jy = np.imag(np.conj(psi) * dpsi_dy)
        return float(np.sum(dx * jy - dy * jx) * (h * h))

    deltas = []
    for warp in (full, subtle):
        warp._well_x = 0.10
        warp._well_y = -0.06
        before = lz_about(warp, warp._well_x, warp._well_y)
        warp._excite_orbital(1)
        after = lz_about(warp, warp._well_x, warp._well_y)
        deltas.append(after - before)
        assert abs(float(np.sum(
            np.abs(warp._psi) ** 2) * (quantum_warp._H ** 2)) - 1.0) < 1e-9
    assert deltas[0] > 0.02
    assert 0.0 < deltas[1] < deltas[0] * 0.85

    # Subtle mode reaches the same QDL stages later and holds a lower level.
    dt = 1.0 / 30.0
    full.set_pointer(0.1, -0.05, True)
    subtle.set_pointer(0.1, -0.05, True)
    for _ in range(45):  # 1.5 seconds on the tightened timeline
        full._advance_lensing_stages(True, dt)
        subtle._advance_lensing_stages(True, dt)
    assert full.qdl_tier == 4
    assert subtle.qdl_tier == 3
    assert subtle.qdl_level < full.qdl_level * 0.92
    assert full.qgdl_tier == 0 and subtle.qgdl_tier == 0


def test_qdl_boost_map_dispersion_and_glow():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    warp.set_pointer(0.16, -0.10, True)
    dt = 1.0 / 30.0
    for _ in range(89):
        warp.advance(dt)
    assert warp.qdl_tier == 7
    assert warp.qdl_level > 0.95
    assert warp.gdl_level == 0.0

    saved = (warp._qdl_level, warp._qdl_flash)

    def composite(qdl, flash):
        warp._qdl_level = qdl
        warp._qdl_flash = flash
        warp._map_stamp += 1
        warp._map_cache = None
        base = warp._coarse_map(112, 0.0)
        red = warp._coarse_map(112, 1.0)
        return base, red

    base_on, red_on = composite(*saved)
    base_off, red_off = composite(0.0, 0.0)
    base_shift = max(
        float(np.max(np.abs(base_on[0] - base_off[0]))),
        float(np.max(np.abs(base_on[1] - base_off[1]))),
    )
    assert base_shift > 0.004

    disp_on = (red_on[0] - base_on[0], red_on[1] - base_on[1])
    disp_off = (red_off[0] - base_off[0], red_off[1] - base_off[1])
    orbital_shift = np.hypot(
        disp_on[0] - disp_off[0], disp_on[1] - disp_off[1])
    assert float(orbital_shift.max()) > 0.002
    assert float((orbital_shift > 1e-5).mean()) > 0.1

    warp._qdl_level, warp._qdl_flash = saved
    saved_energy = (warp.charge, warp._gdl_level, warp._qgdl_level)
    warp.charge = 0.0
    warp._gdl_level = 0.0
    warp._qgdl_level = 0.0
    warp._map_stamp += 1
    warp._map_cache = None
    glow_on = warp.glow_level
    warp._qdl_level = 0.0
    warp._qdl_flash = 0.0
    glow_off = warp.glow_level
    warp._qdl_level, warp._qdl_flash = saved
    warp.charge, warp._gdl_level, warp._qgdl_level = saved_energy
    assert glow_on > glow_off + 0.05


def test_qdl_collapse_wavefront_resets_on_release():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.16, -0.10, True)
    dt = 1.0 / 30.0
    for _ in range(20):
        warp.advance(dt)
    assert warp.qdl_tier == 2
    tier = warp.qdl_tier
    level = warp.qdl_level
    release_time = warp._sim_time
    expected = (0.88 + 0.22 * tier) * (0.70 + 0.30 * level)

    warp.clear_hover()
    warp.advance(dt)
    # Release starts a reverse rewind: the current stage is held while the
    # virtual interaction clock runs backwards through the Energy ladder.
    assert warp.qdl_tier == 2
    assert warp._dwell_time > 0.0
    assert warp._rewinding
    collapses = [
        pulse for pulse in warp._pulses
        if abs(pulse[2] - release_time) < 1e-9
        and abs(pulse[3] - expected) < 1e-3
    ]
    assert len(collapses) == 1
    assert warp.qdl_flash > 0.5
    assert warp.qdl_level > 0.5 * level

    seen_tiers = [warp.qdl_tier]
    for _ in range(5):
        warp.advance(dt)
        if warp.qdl_tier != seen_tiers[-1]:
            seen_tiers.append(warp.qdl_tier)
    assert len([
        pulse for pulse in warp._pulses
        if abs(pulse[2] - release_time) < 1e-9
    ]) == 1

    for _ in range(150):
        warp.advance(dt)
        if warp.qdl_tier != seen_tiers[-1]:
            seen_tiers.append(warp.qdl_tier)
        if not warp.should_animate:
            break
    assert seen_tiers == [2, 1, 0]
    assert not warp.should_animate
    assert warp.qdl_level == 0.0
    assert warp.qdl_flash == 0.0
    assert warp.qdl_tier == 0
    assert warp._dwell_time == 0.0


def test_quantum_warp_stabilizer_contracts_a_folded_map():
    from skynet.ui.shared.widgets import quantum_warp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    import numpy as np

    mres = 64
    axis = (np.arange(mres, dtype=np.float32) + 0.5) / mres
    grid_x, grid_y = np.meshgrid(axis, axis)
    folded_x = grid_x + 0.35 * np.sin(2.0 * math.pi * grid_x * 3.0)
    folded_y = grid_y.astype(np.float32)
    fixed_x, fixed_y, scale = quantum_warp._stabilize_coordinate_map(
        folded_x, folded_y, mres)
    assert scale < 1.0
    assert fixed_x.dtype == np.float32 and fixed_y.dtype == np.float32
    assert fixed_x.shape == (mres, mres)
    spacing = float(mres)
    dxx = np.gradient(fixed_x, axis=1) * spacing
    dxy = np.gradient(fixed_x, axis=0) * spacing
    dyx = np.gradient(fixed_y, axis=1) * spacing
    dyy = np.gradient(fixed_y, axis=0) * spacing
    det = dxx * dyy - dxy * dyx
    assert float(det.min()) >= quantum_warp.WARP_JACOBIAN_MIN - 1e-4
    assert float(det.max()) <= quantum_warp.WARP_JACOBIAN_MAX + 1e-4


def test_quantum_warp_resamples_glyph_pixels_and_preserves_size():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    source = _sample_source()
    warp.set_pointer(0.40, -0.25, True)
    for _ in range(15):
        warp.advance(1.0 / 30.0)
    warped = warp.warp(source)
    assert warped.size() == source.size()
    assert warped != source
    left, top, right, bottom = _alpha_bounds(warped)
    src_left, src_top, src_right, src_bottom = _alpha_bounds(source)
    # The pointer sits in the upper-right quadrant, so the nearby edges bulge
    # outward while the far-side edges stay pinned: a localized spacetime
    # lens rather than a global zoom of the whole glyph.
    assert right - src_right >= 8
    assert src_top - top >= 8
    assert abs(left - src_left) <= 2
    assert abs(bottom - src_bottom) <= 2
    # Transparent corners stay transparent: the effect never paints a frame.
    for x, y in ((0, 0), (warped.width() - 1, 0),
                 (0, warped.height() - 1),
                 (warped.width() - 1, warped.height() - 1)):
        assert warped.pixelColor(x, y).alpha() == 0

    # The pure-NumPy fallback must also work when OpenCV is unavailable.
    original_get_cv2 = quantum_warp._get_cv2
    quantum_warp._get_cv2 = lambda: None
    try:
        fallback = warp.warp(source)
    finally:
        quantum_warp._get_cv2 = original_get_cv2
    assert not fallback.isNull()
    assert fallback.width() > 1 and fallback.height() > 1
    assert _alpha_bounds(fallback)[2] > _alpha_bounds(fallback)[0]
    assert fallback != source


def test_empty_chat_mark_hover_drives_spacetime_warp(qtbot):
    from PySide6.QtCore import QEvent, QPoint, QPointF
    from PySide6.QtWidgets import QApplication

    from skynet.ui.chat.empty_mark import EmptyChatMark

    mark = EmptyChatMark(size=200, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(20)
    try:
        warp = mark.quantum_warp
        assert warp is not None and warp.available
        assert mark._hover_enabled() is False
        assert not mark._active_quantum_warp()
        rest = _render_mark_image(mark)
        rest_left, rest_top, rest_right, rest_bottom = _alpha_bounds(rest)
        rest_width = rest_right - rest_left + 1

        # Hovering anywhere in the transcript is not enough; the pointer must
        # sit on the glyph.
        qtbot.mouseMove(mark, QPoint(8, 8))
        qtbot.wait(10)
        assert not warp.should_animate

        center = QPoint(mark.width() // 2, mark.height() // 2)
        qtbot.mouseMove(mark, QPoint(center.x() + 28, center.y() - 18))
        qtbot.wait(10)
        assert warp.should_animate
        assert mark._ticker_running() or mark._fallback_timer.isActive()

        for _ in range(26):
            mark._tick(1.0 / 30.0)
        assert warp.active
        assert mark._active_quantum_warp() is warp
        assert 0.0 < mark._quantum_detail_level() <= 1.0
        assert mark._quantum_glow() > 0.0
        assert mark._active_quantum_warp() is not None
        hovered = _render_mark_image(mark)
        hover_left, hover_top, hover_right, hover_bottom = _alpha_bounds(hovered)
        hover_width = hover_right - hover_left + 1
        assert hovered != rest
        assert hover_width > rest_width + 24
        # The coordinate well pulls the glyph toward the pointer, so the
        # visual centre shifts slightly but stays safely inside the mark.
        assert abs((hover_left + hover_right) / 2 - center.x()) <= 24
        assert hover_left >= 0 and hover_right < mark.width()
        assert hover_top >= 0 and hover_bottom < mark.height()

        # Moving off the glyph starts a smooth decay back to the resting mark.
        QApplication.sendEvent(mark, QEvent(QEvent.Type.Leave))
        for _ in range(70):
            mark._tick(1.0 / 30.0)
            if not warp.should_animate:
                break
        assert not warp.should_animate
        assert not warp.active
        mark._sync_ticker()
        assert not mark._ticker_running()
        assert not mark._fallback_timer.isActive()
        settled = _render_mark_image(mark)
        settled_left, settled_top, settled_right, settled_bottom = _alpha_bounds(settled)
        assert settled_right - settled_left + 1 == rest_width
        assert abs(settled_left - rest_left) <= 1
        assert abs(settled_top - rest_top) <= 1
        assert abs(settled_bottom - rest_bottom) <= 1

        # Pointing at the glyph without moving must stay inert when motion is
        # disabled by the user's motion policy.
        blocked = EmptyChatMark(size=160, settings={"motion_level": "off"})
        blocked.resize(360, 320)
        qtbot.addWidget(blocked)
        blocked.show()
        qtbot.wait(10)
        try:
            assert blocked._active_quantum_warp() is None
            blocked._update_quantum_pointer(QPointF(20, 20))
            assert blocked._quantum_should_animate() is False
            blocked._tick(1.0 / 30.0)
            assert blocked._active_quantum_warp() is None
        finally:
            blocked.hide()
    finally:
        mark.hide()


def test_hover_warp_keeps_activity_chorus_and_acceleration_warp(qtbot):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QColor

    from skynet.ui.chat import empty_mark
    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme

    assert not hasattr(empty_mark, "_build_engraving_mask")

    mark = EmptyChatMark(size=200, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(20)
    try:
        assert not hasattr(mark, "_quantum_engraving")
        mark.set_activity_rate(10.0, active=True)
        for _ in range(60):
            mark._tick(1.0 / 30.0)
        assert abs(mark.distortion) < 0.01

        center = QPoint(mark.width() // 2, mark.height() // 2)
        mark._update_quantum_pointer(
            QPointF(center.x() + 28, center.y() - 18))
        for _ in range(24):
            mark._tick(1.0 / 30.0)
        warp = mark.quantum_warp
        assert warp is not None and warp.active
        assert mark._active_quantum_warp() is warp

        # Speeding the token rate up while the pointer is still on the glyph
        # must keep the chorus running and add the acceleration fisheye on top
        # of the pointer-driven quantum warp.
        mark.set_activity_rate(60.0, active=True)
        for _ in range(8):
            mark._tick(1.0 / 30.0)
        assert abs(mark.distortion) > 0.005
        assert mark.activity > 1.0
        assert mark._engine.waves

        first = _render_mark_image(mark)
        for _ in range(3):
            mark._tick(1.0 / 30.0)
        second = _render_mark_image(mark)
        assert first != second

        # The glyph keeps its natural ambient color while hovered and active;
        # activity and pointer distortion layer on top instead of washing it
        # out or shifting it on light themes.
        base_alpha = mark._base_glyph_alpha(
            mark.activity, mark._state_color(), 0.0, mark._time, True, False)
        rest_alpha = mark._base_glyph_alpha(
            0.0, mark._state_color(), 0.0, mark._time, True, False)
        assert base_alpha == rest_alpha
        signal = mark._signal_color()
        assert signal == QColor(theme.color("accent_text"))
        assert signal != mark._state_color()

        saved_distortion = mark._fisheye
        try:
            mark._fisheye = 0.0
            without_fisheye = _render_mark_image(mark)
        finally:
            mark._fisheye = saved_distortion
        assert without_fisheye != second
    finally:
        mark.hide()


def test_energy_stages_ramp_in_five_second_stages_and_morph_follows():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    assert len(quantum_warp._QDL_TIER_THRESHOLDS) == 7
    assert len(quantum_warp._GDL_TIER_THRESHOLDS) == 7
    assert len(quantum_warp._QGDL_TIER_THRESHOLDS) == 7
    assert quantum_warp._GDL_TIER_THRESHOLDS[0] - (
        quantum_warp._QDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP) == pytest.approx(0.0)
    assert quantum_warp._MORPH_STAGE_START - (
        quantum_warp._GDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP) == pytest.approx(0.0)
    assert quantum_warp._QGDL_TIER_THRESHOLDS[0] - (
        quantum_warp._MORPH_STAGE_START
        + quantum_warp._MORPH_STAGE_DURATION) == pytest.approx(0.0)
    assert (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP
    ) == pytest.approx(12.0)

    warp = QuantumHoverWarp()
    warp.set_pointer(0.12, -0.05, True)

    for index, threshold in enumerate(
            quantum_warp._QDL_TIER_THRESHOLDS, start=1):
        warp._dwell_time = max(0.0, threshold - 0.03)
        warp.advance(0.03)
        assert warp.qdl_tier >= index
        assert warp.qdl_flash > 0.9
        warp._dwell_time = (
            threshold + quantum_warp._LENSING_STAGE_RAMP - 0.03)
        warp.advance(0.03)
        assert warp.qdl_level == pytest.approx(index / 7.0, abs=1e-4)

    for index, threshold in enumerate(
            quantum_warp._GDL_TIER_THRESHOLDS, start=1):
        warp._dwell_time = threshold - 0.03
        warp.advance(0.03)
        assert warp.gdl_tier >= index
        assert warp.gdl_flash > 0.9
        assert warp.qdl_level == pytest.approx(1.0)
        warp._dwell_time = (
            threshold + quantum_warp._LENSING_STAGE_RAMP - 0.03)
        warp.advance(0.03)
        assert warp.gdl_level == pytest.approx(index / 7.0, abs=1e-4)

    # Stage 3 runs the brain -> accretion disk morph while QGDL is still off.
    assert warp.morph_progress == pytest.approx(0.0)
    assert warp.qgdl_level == 0.0
    warp._dwell_time = (
        warp._morph_stage_start() + warp._morph_stage_duration() - 0.03)
    warp.advance(0.03)
    assert warp.morph_progress == pytest.approx(1.0)
    assert warp.qgdl_level == 0.0

    for index, threshold in enumerate(
            quantum_warp._QGDL_TIER_THRESHOLDS, start=1):
        warp._dwell_time = threshold - 0.03
        warp.advance(0.03)
        assert warp.qgdl_tier >= index
        assert warp.qgdl_flash > 0.9
        assert warp.qdl_level == pytest.approx(1.0)
        assert warp.gdl_level == pytest.approx(1.0)
        assert warp.morph_progress == pytest.approx(1.0)
        warp._dwell_time = (
            threshold + quantum_warp._LENSING_STAGE_RAMP - 0.03)
        warp.advance(0.03)
        assert warp.qgdl_level == pytest.approx(index / 7.0, abs=1e-4)

    assert warp.gdl_tier == 7
    assert warp.gdl_level == 1.0
    assert warp.qgdl_level == 1.0
    assert warp.lensing_stage == 21
    assert warp.morph_progress == pytest.approx(1.0)

    subtle = QuantumHoverWarp(subtle=True)
    subtle.set_pointer(0.12, -0.05, True)
    subtle_threshold = (
        quantum_warp._GDL_TIER_THRESHOLDS[0]
        * quantum_warp._LENSING_SUBTLE_THRESHOLD_SCALE)
    subtle._dwell_time = subtle_threshold - 0.1
    subtle.advance(0.05)
    assert subtle.gdl_tier == 0
    subtle._dwell_time = subtle_threshold - 0.01
    subtle.advance(0.05)
    assert subtle.gdl_tier == 1


def test_slideshow_morphs_only_in_stage_three_before_qgdl_smoke():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    for dwell in (0.0, 2.99, 3.0, 5.99, 6.0):
        warp._dwell_time = dwell
        assert warp.morph_progress == 0.0
    warp._dwell_time = 7.5
    assert warp.morph_progress == pytest.approx(0.5)
    warp._dwell_time = 9.0
    assert warp.morph_progress == pytest.approx(1.0)
    warp._dwell_time = 12.0
    assert warp.morph_progress == pytest.approx(1.0)
    warp._dwell_time = 30.0
    assert warp.morph_progress == pytest.approx(1.0)

    subtle = QuantumHoverWarp(subtle=True)
    subtle._dwell_time = (
        subtle._morph_stage_start()
        + subtle._morph_stage_duration() * 0.5)
    assert subtle.morph_progress == pytest.approx(0.5)


def test_singularity_infinity_loop_frames_continue_brain_morph(qtbot):
    from skynet.ui.shared.widgets.brain_morph_frames import (
        BRAIN_INFINITY_FRAMES,
        BRAIN_INFINITY_FRAME_COUNT,
        BRAIN_MORPH_FRAME_COUNT,
        INFINITY_LOOP_BOUNCE_START,
        INFINITY_LOOP_FRAME_COUNT,
        INFINITY_LOOP_FRAMES,
        brain_infinity_blend_pixmap,
        brain_infinity_mask_pixmap,
        brain_morph_mask_pixmap,
    )

    assert BRAIN_MORPH_FRAME_COUNT == 21
    assert INFINITY_LOOP_FRAME_COUNT == 40
    assert INFINITY_LOOP_BOUNCE_START == 7
    assert BRAIN_INFINITY_FRAME_COUNT == 60
    last_brain = BRAIN_MORPH_FRAME_COUNT - 1
    sealed_index = last_brain + INFINITY_LOOP_BOUNCE_START
    assert BRAIN_INFINITY_FRAMES[last_brain] == INFINITY_LOOP_FRAMES[0]
    assert INFINITY_LOOP_FRAMES[INFINITY_LOOP_BOUNCE_START] == INFINITY_LOOP_FRAMES[-1]
    assert BRAIN_INFINITY_FRAMES[-1] == BRAIN_INFINITY_FRAMES[sealed_index]
    assert (
        brain_infinity_mask_pixmap(last_brain, 64, 1.0).toImage()
        == brain_morph_mask_pixmap(last_brain, 64, 1.0).toImage()
    )
    assert (
        brain_infinity_mask_pixmap(
            BRAIN_INFINITY_FRAME_COUNT - 1, 64, 1.0).toImage()
        == brain_infinity_mask_pixmap(sealed_index, 64, 1.0).toImage()
    )
    blended = brain_infinity_blend_pixmap(30, 31, 0.5, 64, 1.0)
    assert not blended.isNull()
    assert blended.toImage() != brain_infinity_mask_pixmap(30, 64, 1.0).toImage()


def test_infinity_loop_ping_pongs_after_final_stage_and_reverses_on_leave():
    from skynet.ui.shared.widgets.brain_morph_frames import (
        INFINITY_LOOP_BOUNCE_START,
        INFINITY_LOOP_FRAME_SPAN,
    )
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    span = float(INFINITY_LOOP_FRAME_SPAN)
    bounce_start = float(INFINITY_LOOP_BOUNCE_START)
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = warp._max_lensing_dwell() - dt
    warp.advance(dt)
    assert warp.morph_progress == pytest.approx(1.0)
    assert warp.lensing_stage == 21
    assert warp.infinity_loop_position == 0.0

    # The loop starts on the next hovered tick and advances forward through Seal Top.
    warp.advance(dt)
    assert 0.0 < warp.infinity_loop_position < bounce_start
    assert warp.infinity_loop_direction == 1
    assert warp.morph_progress == pytest.approx(1.0)
    assert warp.qgdl_level == pytest.approx(1.0)

    # Reaching the final Seal Top frame wraps seamlessly forward to the
    # post-Seal-Top disk (frame 7) without bouncing or repeating in reverse.
    warp._loop_position = span - 0.05
    warp._loop_direction = 1.0
    warp._advance_lensing_stages(True, dt)
    assert warp.infinity_loop_direction == 1
    assert bounce_start <= warp.infinity_loop_position < bounce_start + 1.0

    # Leaving mid-loop rapidly reverses the loop from its current frame back
    # to the unsealed open-top disk while the finale lensing stays full, then
    # runs the standard timeline rewind.
    warp._loop_position = 6.0
    warp._loop_direction = 1.0
    warp.clear_hover()
    warp.advance(dt)
    assert warp._rewinding and warp._rewind_loop_active
    assert warp.infinity_loop_direction == -1
    assert 0.0 < warp.infinity_loop_position < 6.0
    assert warp._rewind_loop_duration < (
        warp._infinity_loop_leg_duration() * 6.0 / span)
    assert warp.morph_progress == pytest.approx(1.0)
    assert warp.qgdl_level == pytest.approx(1.0)
    assert warp.should_animate

    # Re-entering mid-rewind resumes the loop from the same frame forward.
    paused = warp.infinity_loop_position
    warp.set_pointer(0.12, -0.05, True)
    warp.advance(dt)
    assert not warp._rewinding
    assert warp.infinity_loop_position > paused
    assert warp.infinity_loop_direction == 1
    assert warp.morph_progress == pytest.approx(1.0)

    warp.clear_hover()
    for _ in range(200):
        warp.advance(dt)
        if not warp._rewinding and not warp.should_animate:
            break
    assert not warp._rewinding
    assert warp.infinity_loop_position == 0.0
    assert warp.morph_progress == 0.0
    assert warp.qgdl_level == 0.0
    assert not warp.should_animate


def test_pointer_motion_accelerates_stage_clock():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    static = QuantumHoverWarp()
    moving = QuantumHoverWarp()
    if not static.available:
        pytest.skip("NumPy is not installed")
    static.set_pointer(0.0, 0.0, True)
    moving.set_pointer(0.0, 0.0, True)
    dt = 1.0 / 30.0
    static.advance(dt)
    moving.advance(dt)
    for step in range(45):
        angle = step * math.tau / 12.0
        moving.set_pointer(0.16 * math.sin(angle), 0.10 * math.cos(angle), True)
        static.advance(dt)
        moving.advance(dt)
        assert moving._stage_clock_speed() <= quantum_warp._STAGE_SPEED_MAX
    assert moving._dwell_time > static._dwell_time * 1.08
    assert moving._stage_clock_speed() > 1.05
    # Releasing settles the speed multiplier back to rest.
    moving.clear_hover()
    for _ in range(8):
        moving.advance(dt)
    assert moving._stage_clock_speed() == 1.0


def test_lensing_light_adds_themed_ring_without_changing_alpha():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage

    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import (
        BUFFER_WORLD_HALF,
        QuantumHoverWarp,
    )

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    size = 160
    source = QImage(
        size, size, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(QColor(40, 90, 200, 255))
    warp._hw = 1.0
    warp._gdl_level = 1.0
    warp._gdl_tier = 3
    warp._well_x = 0.0
    warp._well_y = 0.0
    warp._gdl_pockets = [
        quantum_warp._LensPocket(
            0.0, 0.0, activity=1.0, axis_x=1.0, axis_y=0.0,
            strength=1.0),
    ]

    before = np.frombuffer(
        source.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4).copy()
    lit = warp._apply_lensing_light(source.copy(), QColor(255, 255, 255))
    after = np.frombuffer(
        lit.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4)
    assert np.array_equal(before[..., 3], after[..., 3])
    # The elliptical photon ring sits at the pocket's shear-adjusted radius.
    center = (size - 1) / 2.0
    radius = (
        quantum_warp._GDL_THETA_E_MAX
        / (2.0 * BUFFER_WORLD_HALF) * (size - 1))
    shear = 1.0 + quantum_warp._GDL_POCKET_SHEAR * 1.0
    x = int(round(center + radius * math.sqrt(shear)))
    y = int(round(center))
    assert int(after[y, x, :3].astype(np.int16).sum()) > int(
        before[y, x, :3].astype(np.int16).sum()) + 20
    # Far corners stay untouched.
    assert np.array_equal(before[0, 0], after[0, 0])
    assert np.array_equal(before[-1, -1], after[-1, -1])

    # A themed dark contrast ink works on light palettes too.
    dark_before = np.frombuffer(
        source.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4).copy()
    dark = warp._apply_lensing_light(source.copy(), QColor(18, 18, 18))
    dark_after = np.frombuffer(
        dark.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4)
    assert dark_after[y, x, 0] < dark_before[y, x, 0]


def test_reversal_duration_is_independent_of_hover_duration():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp_probe = QuantumHoverWarp()
    if not warp_probe.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0

    def released(hover_seconds):
        warp = QuantumHoverWarp()
        warp.set_pointer(0.12, -0.05, True)
        warp._dwell_time = hover_seconds - dt
        warp.advance(dt)
        assert warp._was_active
        assert warp._dwell_time <= warp._max_lensing_dwell() + 1e-6
        warp.clear_hover()
        warp.advance(dt)
        return warp

    short = released(4.0)
    full = released(12.0)
    long = released(90.0)
    assert short._rewinding and full._rewinding and long._rewinding
    # Proportional rewind: brief hovers unwind snappily, while full and long
    # holds clamp at _REWIND_DURATION so a long hover never stretches rewind.
    assert quantum_warp._REWIND_MIN_DURATION <= short._rewind_duration < (
        quantum_warp._REWIND_DURATION)
    assert full._rewind_duration == pytest.approx(
        quantum_warp._REWIND_DURATION)
    assert long._rewind_duration == pytest.approx(full._rewind_duration)
    assert long._rewind_dwell_start == pytest.approx(
        long._max_lensing_dwell())
    assert short._rewind_dwell_start < long._rewind_dwell_start

    # Brief hover finishes rewinding before the clamped long hold, and both
    # settle cleanly within the 1.65s ceiling.
    steps = 0
    short_done = None
    while (short._rewinding or long._rewinding) and steps < 120:
        short.advance(dt)
        long.advance(dt)
        steps += 1
        if short_done is None and not short._rewinding:
            short_done = steps
    assert short_done is not None and short_done < steps
    assert steps <= 60
    assert not short._rewinding and not long._rewinding
    assert short.qdl_level == long.qdl_level == 0.0
    assert long.gdl_level == 0.0 and long.qgdl_level == 0.0


def test_lensing_timeline_rewinds_smoothly_after_release():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP - dt)
    for _ in range(20):
        warp.advance(dt)
    assert warp.qdl_level == 1.0
    assert warp.gdl_level == 1.0
    assert warp.qgdl_level == 1.0
    assert warp.lensing_stage == 21
    assert warp.hw > 0.7

    warp.clear_hover()
    levels = []
    elapsed = 0.0
    saw_active_rewind = False
    for _ in range(140):
        warp.advance(dt)
        elapsed += dt
        levels.append((warp.qdl_level, warp.gdl_level, warp.qgdl_level))
        if 0.7 <= elapsed < 1.2:
            saw_active_rewind = True
            assert warp._rewinding
            assert warp.active and warp.should_animate
        if (warp.qgdl_level == 0.0 and warp.gdl_level == 0.0
                and warp.qdl_level == 0.0 and not warp.should_animate):
            break
    assert saw_active_rewind
    assert all(
        later[0] <= earlier[0] + 1e-6
        and later[1] <= earlier[1] + 1e-6
        and later[2] <= earlier[2] + 1e-6
        for earlier, later in pairwise(levels))
    assert levels[0][2] > 0.9
    assert warp.qdl_level == 0.0
    assert warp.gdl_level == 0.0
    assert warp.qgdl_level == 0.0
    assert not warp._rewinding
    assert not warp.should_animate
    assert warp.hw == 0.0
    assert elapsed < 5.0


def test_hover_warp_emits_no_sparkles_or_glints():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.12, -0.06, True)
    for _ in range(45):
        warp.advance(1.0 / 30.0)
    assert warp._qdl_glints == []
    warp._dwell_time = (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP - 1.0 / 30.0)
    for _ in range(20):
        warp.advance(1.0 / 30.0)
    assert warp._qgdl_sparks == []


def test_quantum_finale_adds_fringes_and_ghosts():
    from PySide6.QtGui import QColor

    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    assert warp._finale_strength() == 0.0
    warp.set_pointer(0.16, -0.10, True)
    warp._dwell_time = (
        quantum_warp._QGDL_TIER_THRESHOLDS[-1]
        + quantum_warp._LENSING_STAGE_RAMP - 1.0 / 30.0)
    for _ in range(20):
        warp.advance(1.0 / 30.0)
    assert warp.qgdl_level == pytest.approx(1.0)
    assert warp._finale_strength() > 0.9
    assert warp._qgdl_sparks == []

    source = _sample_source()
    dim = warp.warp(
        source, signal_color=QColor(255, 255, 255), light_gain=0.0)
    finale = warp.warp(
        source, signal_color=QColor(255, 255, 255), light_gain=1.0)
    assert dim != finale


def test_schrodinger_fluid_is_divergence_free_vortical_and_deterministic():
    from skynet.ui.shared.widgets.schrodinger_fluid import SchrodingerFluid

    fluid = SchrodingerFluid()
    if not fluid.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    dt = 1.0 / 30.0
    for _ in range(8):
        fluid.drive(dt, 0.08, -0.04, 1.0)
        fluid.step(dt)
    density = np.abs(fluid.psi1) ** 2 + np.abs(fluid.psi2) ** 2
    assert float(np.max(np.abs(density - 1.0))) < 1e-6
    ux_hat = fluid._fft2(fluid.vel_x)
    uy_hat = fluid._fft2(fluid.vel_y)
    divergence = fluid._fft2(
        fluid._ikx * ux_hat + fluid._iky * uy_hat,
        inverse=True).real
    assert float(np.max(np.abs(divergence))) < 1e-3
    assert float(np.mean(np.abs(fluid.vorticity))) > 0.1

    mask = fluid.coherence_mask(96, 96)
    assert mask is not None
    assert mask.shape == (96, 96)
    assert float(mask.min()) <= 0.02
    assert float(mask.max()) >= 0.95
    assert 0.1 < float(mask.mean()) < 0.9

    # Identical drive/step histories reproduce the same fluid state.
    other = SchrodingerFluid()
    for _ in range(8):
        other.drive(dt, 0.08, -0.04, 1.0)
        other.step(dt)
    assert np.allclose(fluid.psi1, other.psi1)
    assert np.allclose(fluid.vel_x, other.vel_x)
    assert fluid.ink is not None
    ink_before = fluid.ink.copy()
    fluid.drive(dt, 0.08, -0.04, 1.0)
    fluid.step(dt)
    assert np.abs(fluid.ink - ink_before).max() > 1e-3


def test_qgdl_blur_uses_live_schrodinger_fluid_and_clears_on_reset():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.10, -0.05, True)
    warp._dwell_time = 16.0
    for _ in range(12):
        warp.advance(1.0 / 30.0)
    assert warp.qgdl_level > 0.0
    assert warp._fluid is not None
    first_mask = quantum_warp._qgdl_coherence_mask(96, 96, warp)
    assert float(first_mask.min()) <= 0.02
    assert float(first_mask.max()) >= 0.95
    for _ in range(4):
        warp.advance(1.0 / 30.0)
    second_mask = quantum_warp._qgdl_coherence_mask(96, 96, warp)
    assert not (first_mask == second_mask).all()
    # Clearing/resetting releases the fluid and returns to the analytic mask.
    warp.reset()
    assert warp._fluid is None
    fallback = quantum_warp._qgdl_coherence_mask(64, 64, warp)
    assert fallback.shape == (64, 64)


def test_final_stage_map_stays_elastic_and_fluid():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp._dwell_time = 20.9
    previous = None
    min_fold = 1.0
    max_delta = 0.0
    for index in range(90):
        t = index * dt
        warp.set_pointer(
            0.10 + 0.04 * math.cos(t * 0.8),
            -0.05 + 0.03 * math.sin(t * 0.9),
            True,
        )
        warp.advance(dt)
        if index >= 60:
            sx, sy = warp._coarse_map(96, 0.0)
            min_fold = min(min_fold, warp._map_fold_scale)
            if previous is not None:
                delta = float(
                    math.sqrt(
                        float(
                            (
                                (sx - previous[0]) ** 2
                                + (sy - previous[1]) ** 2
                            ).mean()
                        )
                    )
                )
                max_delta = max(max_delta, delta)
            previous = (sx.copy(), sy.copy())
    assert warp.qgdl_level == 1.0
    assert warp._finale_strength() > 0.9
    assert min_fold > 0.5
    assert max_delta > 0.0005


def test_lensing_light_gain_scales_pocket_highlights():
    from PySide6.QtGui import QColor

    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.18, -0.10, True)
    warp._dwell_time = 5.0
    for _ in range(12):
        warp.advance(1.0 / 30.0)
    assert warp._gdl_pockets
    source = _sample_source()
    dim = warp.warp(
        source, signal_color=QColor(255, 255, 255), light_gain=0.0)
    bright = warp.warp(
        source, signal_color=QColor(255, 255, 255), light_gain=1.0)
    assert dim != bright
    assert _alpha_bounds(dim) == _alpha_bounds(bright)


def test_gdl_lensing_forms_wave_coupled_pockets_not_pointer_lens():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    pointer = (0.18, -0.10)
    warp.set_pointer(*pointer, True)
    warp._dwell_time = (
        quantum_warp._QGDL_TIER_THRESHOLDS[0] - 0.03)
    warp.advance(0.03)
    assert warp.gdl_tier == 7
    pockets = warp._gdl_pockets
    assert len(pockets) >= 2
    assert any(
        math.hypot(p.x - pointer[0], p.y - pointer[1]) > 0.25
        for p in pockets
    )
    assert all(
        (p.x / quantum_warp._GDL_POCKET_RX) ** 2
        + (p.y / quantum_warp._GDL_POCKET_RY) ** 2
        <= 1.0 + 1e-6
        for p in pockets
    )
    # Pockets are sourced by the wave-acceleration field, not by the pointer:
    # removing the pockets relaxes the lens map.
    import numpy as np

    assert 0.15 < float(warp._wave_accel_field.max()) <= 1.0
    assert any(p.flash > 0.5 for p in pockets)
    assert len({round(p.size, 2) for p in pockets}) >= 2
    folded = warp._coarse_map(96, 0.0)
    saved = warp._gdl_pockets
    warp._gdl_pockets = []
    warp._map_stamp += 1
    warp._map_cache = None
    unfolded = warp._coarse_map(96, 0.0)
    assert folded[0].shape == unfolded[0].shape
    diff = max(
        float(np.max(np.abs(folded[0] - unfolded[0]))),
        float(np.max(np.abs(folded[1] - unfolded[1]))),
    )
    assert diff > 0.005
    warp._gdl_pockets = saved


def test_gdl_lensing_reacts_to_pointer_position_and_motion():
    from skynet.ui.shared.widgets import quantum_warp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    import numpy as np

    def prepared():
        warp = quantum_warp.QuantumHoverWarp()
        warp.set_pointer(0.18, -0.10, True)
        warp._dwell_time = 5.5
        for _ in range(12):
            warp.advance(1.0 / 30.0)
        return warp

    dt = 1.0 / 30.0
    static = prepared()
    moving = prepared()
    assert static.gdl_tier == 7
    assert static.gdl_level > 0.9
    assert static.qgdl_level == 0.0
    static_map = static._coarse_map(96, 0.0)
    for index in range(24):
        static.advance(dt)
        moving.set_pointer(-0.16 + 0.015 * index, -0.06, True)
        moving.advance(dt)
    moving_map = moving._coarse_map(96, 0.0)
    diff = max(
        float(np.max(np.abs(moving_map[0] - static_map[0]))),
        float(np.max(np.abs(moving_map[1] - static_map[1]))),
    )
    assert diff > 0.01

    # Pointer motion stretches the lens along the direction of travel.
    motion_map = moving._coarse_map(96, 0.0)
    saved = (
        moving._motion_x, moving._motion_y,
        moving._motion_dir_x, moving._motion_dir_y,
        moving._motion_strength,
    )
    moving._motion_x = moving._motion_y = 0.0
    moving._motion_dir_x = moving._motion_dir_y = 0.0
    moving._motion_strength = 0.0
    moving._map_stamp += 1
    moving._map_cache = None
    isotropic_map = moving._coarse_map(96, 0.0)
    moving._motion_x, moving._motion_y, moving._motion_dir_x, moving._motion_dir_y, moving._motion_strength = saved
    gesture_diff = max(
        float(np.max(np.abs(motion_map[0] - isotropic_map[0]))),
        float(np.max(np.abs(motion_map[1] - isotropic_map[1]))),
    )
    assert gesture_diff > 0.002

    upper = prepared()
    lower = prepared()
    for _ in range(20):
        upper.set_pointer(0.0, -0.30, True)
        lower.set_pointer(0.0, 0.30, True)
        upper.advance(dt)
        lower.advance(dt)
    upper_map = upper._coarse_map(96, 0.0)
    lower_map = lower._coarse_map(96, 0.0)
    assert upper_map[1][48, 48] != pytest.approx(lower_map[1][48, 48], abs=1e-4)


def test_accretion_disk_renderer_theme_shape_and_motion():
    from skynet.ui.shared.widgets import accretion_disk

    if not accretion_disk.available():
        pytest.skip("NumPy is not installed")
    neutral = accretion_disk.theme_accretion_palette(
        "#e8e8e8", "#b7b7b7", "#f5f5f5")
    assert len(neutral) == 5
    for stop in neutral:
        assert abs(stop[0] - stop[1]) < 1e-6
        assert abs(stop[1] - stop[2]) < 1e-6
    luminance = [
        0.2126 * r + 0.7152 * g + 0.0722 * b
        for r, g, b in neutral
    ]
    assert luminance[-1] > luminance[0] + 0.2
    colored = accretion_disk.theme_accretion_palette(
        "#f03a52", "#7c93b0", "#ff5268")
    assert colored[2][0] > colored[2][2]

    palette = colored

    def bounds(image):
        xs = []
        ys = []
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 12:
                    xs.append(x)
                    ys.append(y)
        assert xs and ys
        return min(xs), min(ys), max(xs), max(ys)

    full = accretion_disk.render_accretion_disk(
        96, level=1.0, cos_tilt=0.74, palette=palette)
    assert full is not None and full.size().width() == 96
    assert accretion_disk.render_accretion_disk(
        96, level=1.0, cos_tilt=0.74, palette=palette) == full
    for x, y in ((0, 0), (95, 0), (0, 95), (95, 95)):
        assert full.pixelColor(x, y).alpha() == 0
    # The band crosses the centre (no opaque black hole object is painted),
    # while the cavity above/below the band stays transparent.
    assert full.pixelColor(48, 48).alpha() > 80
    assert full.pixelColor(48, 40).alpha() < 8
    assert full.pixelColor(48, 55).alpha() < 8
    # It is an edge-on lensed silhouette: wide band + upper arch + lower arch.
    left, top, right, bottom = bounds(full)
    assert right - left > (bottom - top) * 1.25
    assert full.pixelColor(48, 27).alpha() > 40
    assert full.pixelColor(48, 63).alpha() > 30
    assert full.pixelColor(20, 48).alpha() > 30
    # No movement or rotation is baked into the renderer: identical input
    # produces identical pixels (the pattern is static).
    assert accretion_disk.render_accretion_disk(
        96, level=1.0, cos_tilt=0.74, palette=palette) == full

    moved = accretion_disk.render_accretion_disk(
        96, level=1.0, cos_tilt=0.74,
        pointer_x=-0.28, pointer_y=0.22, motion_strength=0.9,
        motion_x=0.8, roll=0.12, beam_angle=0.4, flash=0.4,
        palette=palette,
    )
    assert moved != full

    emerging = accretion_disk.render_accretion_disk(
        96, level=0.5, cos_tilt=0.74, palette=palette)
    assert emerging is not None and emerging != full
    assert accretion_disk.render_accretion_disk(
        96, level=0.0, palette=palette) is None


def test_empty_chat_mark_lensing_stages_and_smooth_return(qtbot):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets import brain_mark as brain_mark_module
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.brain_morph_frames import (
        BRAIN_MORPH_FRAME_COUNT,
    )

    assert not hasattr(brain_mark_module, "render_accretion_disk")
    assert not hasattr(brain_mark_module, "warp_glyph_geometry")

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(20)
    try:
        warp = mark.quantum_warp
        assert warp is not None and warp.available
        assert mark.morph_frame_index() == 0
        rest = _render_mark_image(mark)
        center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
        mark._update_quantum_pointer(
            QPointF(center.x() + 26.0, center.y() - 18.0))
        warp._dwell_time = warp._morph_stage_start() - 0.5
        for _ in range(16):
            mark._tick(1.0 / 30.0)
        assert warp.qdl_level == 1.0
        assert warp.gdl_level == 1.0
        assert warp.qgdl_level == 0.0
        assert mark.qdl_level == 1.0
        assert mark.gdl_level == 1.0
        assert mark.qgdl_level == 0.0
        assert mark.lensing_effect == "GDL"
        # QDL and GDL complete on the crisp brain before Stage 3 morph begins.
        assert mark.morph_frame_index() == 0
        assert mark._active_quantum_warp() is warp
        assert warp.hw > 0.5
        assert warp.should_animate
        # Finish Stage 3 morph + Stage 4 QGDL accretion smoke.
        warp._dwell_time = warp._max_lensing_dwell() - 1.0 / 30.0
        mark._tick(1.0 / 30.0)
        assert warp.lensing_stage == 21
        assert warp.qgdl_level == 1.0
        assert mark.qgdl_level == 1.0
        assert mark.lensing_effect == "QGDL"
        assert mark.morph_frame_index() == BRAIN_MORPH_FRAME_COUNT - 1
        lensed_frame = _render_mark_image(mark)
        assert lensed_frame != rest

        # The lensing warp applies to the base glyph pixels themselves.
        sample = QImage(
            160, 160, QImage.Format.Format_ARGB32_Premultiplied)
        sample.fill(0)
        painter = QPainter(sample)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(210, 210, 210))
        painter.setPen(QColor(0, 0, 0, 0))
        painter.drawEllipse(35, 35, 90, 90)
        painter.end()
        accent = QColor(theme.color("accent"))
        warped = warp.warp(
            sample, accent,
            dispersion_palette=mark._dispersion_palette_for(accent),
            dispersion_scale=1.0,
        )
        assert warped != sample

        for step in range(10):
            mark._update_quantum_pointer(QPointF(
                center.x() + 40.0 - step * 8.0,
                center.y() - 28.0 + step * 5.0,
            ))
            mark._tick(1.0 / 30.0)
        moved_frame = _render_mark_image(mark)
        assert moved_frame != lensed_frame

        # Leaving plays the Singularity Infinity loop backwards from its
        # current frame before rewinding Stage 4/3 back toward the brain.
        loop_at_leave = mark.loop_position()
        assert loop_at_leave > 0.0
        mark._clear_quantum_pointer()
        for _ in range(2):
            mark._tick(1.0 / 30.0)
        assert warp._rewinding
        assert warp._rewind_loop_active
        assert warp.morph_progress == 1.0
        assert warp.qgdl_level == 1.0
        assert 0.0 < mark.loop_position() < loop_at_leave
        assert mark._active_quantum_warp() is warp
        assert warp.hw > 0.05

        for _ in range(60):
            mark._tick(1.0 / 30.0)
            if 0.0 < warp.morph_progress < 0.95:
                break
        assert warp._rewinding
        assert 0.0 < warp.morph_progress < 0.95
        assert 0 < mark.morph_frame_index() < BRAIN_MORPH_FRAME_COUNT - 1
        mid_frame = _render_mark_image(mark)
        assert mid_frame != lensed_frame
        assert mid_frame != rest

        for _ in range(150):
            mark._tick(1.0 / 30.0)
            if not warp.should_animate:
                break
        assert warp.qgdl_level == 0.0
        assert warp.gdl_level == 0.0
        assert warp.qdl_level == 0.0
        assert warp.morph_progress == 0.0
        assert not warp.should_animate
        assert mark._active_quantum_warp() is None
        settled = _render_mark_image(mark)
        rest_bounds = _alpha_bounds(rest)
        settled_bounds = _alpha_bounds(settled)
        assert settled_bounds == rest_bounds
        delta = 0
        for y in range(0, rest.height(), 2):
            for x in range(0, rest.width(), 2):
                a = rest.pixelColor(x, y)
                b = settled.pixelColor(x, y)
                delta += (
                    abs(a.red() - b.red()) + abs(a.green() - b.green())
                    + abs(a.blue() - b.blue()) + abs(a.alpha() - b.alpha())
                )
        assert delta < 600
    finally:
        mark.hide()


def test_attraction_warp_keeps_base_glyph_image_and_colors():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import accretion_disk

    if not accretion_disk.available():
        pytest.skip("NumPy is not installed")
    size = 128
    source = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(185, 105, 45, 170))
    painter.setPen(Qt.PenStyle.NoPen)
    cx = size / 2.0
    radius = 0.44 * size / 2.0
    painter.drawEllipse(
        int(cx - radius), int(cx - radius),
        int(radius * 2), int(radius * 2))
    painter.end()
    assert accretion_disk.attract_image_to_disk(
        source, level=0.0) is source
    warped = accretion_disk.attract_image_to_disk(source, level=1.0)
    assert warped is not None and warped.size() == source.size()
    assert warped != source
    nonzero = 0
    for y in range(warped.height()):
        for x in range(warped.width()):
            color = warped.pixelColor(x, y)
            if color.alpha() > 24:
                nonzero += 1
                # Attraction only moves the existing glyph pixels; it never
                # recolors them, so the source's warm ordering is preserved.
                assert color.red() >= color.green() >= color.blue()
    assert nonzero > 20
    assert warped.pixelColor(0, 0).alpha() == 0
    mid = accretion_disk.attract_image_to_disk(source, level=0.5)
    assert mid is not None and mid != warped and mid != source


def test_glyph_collapses_physically_into_disk_ring():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import accretion_disk

    if not accretion_disk.available():
        pytest.skip("NumPy is not installed")
    size = 160
    source = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(235, 235, 235))
    painter.setPen(Qt.PenStyle.NoPen)
    # A glyph-sized disc centred in the buffer, matching the mark layout.
    radius = 0.46 * source.width() / 2.0
    cx = source.width() / 2.0
    painter.drawEllipse(
        int(cx - radius), int(cx - radius),
        int(radius * 2), int(radius * 2))
    painter.end()

    def bounds(image):
        xs, ys = [], []
        for y in range(image.height()):
            for x in range(image.width()):
                if image.pixelColor(x, y).alpha() > 16:
                    xs.append(x)
                    ys.append(y)
        assert xs and ys
        return min(xs), min(ys), max(xs), max(ys)

    source_bounds = bounds(source)
    # At full collapse the glyph is a band across the middle plus the upper
    # and lower lensed arches; the centre cavity is left transparent (no dark
    # singularity object), and the band maps the glyph's horizontal slice.
    collapsed = accretion_disk.collapse_glyph_to_disk(
        source, level=0.8)
    assert collapsed is not None
    assert collapsed.size() == source.size()
    assert collapsed.pixelColor(80, 70).alpha() == 0
    assert collapsed.pixelColor(80, 95).alpha() == 0
    assert collapsed.pixelColor(80, 80).alpha() > 80
    # The attraction condenses the glyph along the anchor outlines: it stays
    # visible (with upper/lower arch regions populated) while covering far
    # fewer pixels than the source glyph.
    counts = {"top": 0, "bottom": 0, "total": 0, "alpha": 0}
    for y in range(collapsed.height()):
        for x in range(collapsed.width()):
            alpha = collapsed.pixelColor(x, y).alpha()
            if alpha > 16:
                counts["total"] += 1
                counts["alpha"] += alpha
                if y < 75:
                    counts["top"] += 1
                elif y > 85:
                    counts["bottom"] += 1
    source_alpha = 0
    for y in range(source.height()):
        for x in range(source.width()):
            source_alpha += source.pixelColor(x, y).alpha()
    assert counts["top"] > 100 and counts["bottom"] > 100
    assert counts["alpha"] < source_alpha * 0.8
    collapsed_bounds = bounds(collapsed)
    assert (collapsed_bounds[2] - collapsed_bounds[0]) > (
        source_bounds[2] - source_bounds[0] + 10)
    # The warp is deterministic and has no rotation/spin phase; pixels outside
    # the silhouette are pulled inward/fade instead of leaving a ghost copy.
    again = accretion_disk.collapse_glyph_to_disk(
        source, level=0.8)
    assert again == collapsed
    mid = accretion_disk.collapse_glyph_to_disk(source, level=0.40)
    assert mid is not None and mid != collapsed
    # At the endpoints the glyph is untouched or fully warped.
    assert accretion_disk.collapse_glyph_to_disk(
        source, level=0.0) is None
    assert accretion_disk.collapse_glyph_to_disk(
        source, level=1.0) is not None


def test_geometric_separation_pinches_continuously_without_cuts():
    from collections import deque

    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import accretion_disk

    if not accretion_disk.available():
        pytest.skip("NumPy is not installed")
    import numpy as np

    size = 192
    source = QImage(
        size, size, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(200, 120, 40, 230))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QRectF(24, 24, 144, 144))
    painter.end()

    def channels(image):
        return np.frombuffer(
            image.constBits(), dtype=np.uint8,
            count=size * size * 4,
        ).reshape(size, size, 4)

    def components(alpha):
        mask = alpha > 8
        seen = np.zeros_like(mask)
        sizes = []
        for y, x in zip(*np.where(mask), strict=False):
            if seen[y, x]:
                continue
            queue = deque([(int(y), int(x))])
            seen[y, x] = True
            count = 0
            while queue:
                cy, cx = queue.popleft()
                count += 1
                for dy, dx in (
                        (1, 0), (-1, 0), (0, 1), (0, -1),
                        (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    ny, nx = cy + dy, cx + dx
                    if (0 <= ny < size and 0 <= nx < size
                            and mask[ny, nx] and not seen[ny, nx]):
                        seen[ny, nx] = True
                        queue.append((ny, nx))
            sizes.append(count)
        return sizes

    def pinch(x, y):
        return accretion_disk._separation_pinch(
            np.array([[x]], dtype=np.float32),
            np.array([[y]], dtype=np.float32),
            1.0,
        )

    # Strain mapping stays continuous across both pinch curves: neighbouring
    # coordinates never jump across a cut/seam.
    eps = 1e-3
    for y in (-0.45, -0.30, 0.35, 0.50):
        seam_x = accretion_disk._SEPARATION_LEAD * math.sin(5.5 * y)
        left = pinch(seam_x - eps, y)
        right = pinch(seam_x + eps, y)
        jump = math.hypot(
            float((left[0] - right[0])[0, 0]),
            float((left[1] - right[1])[0, 0]),
        )
        assert jump < 0.02
    for x in (-0.35, -0.15, 0.25, 0.40):
        seam_y = 0.075 + 0.16 * x + 0.04 * math.sin(7.0 * x)
        below = pinch(x, seam_y - eps)
        above = pinch(x, seam_y + eps)
        jump = math.hypot(
            float((below[0] - above[0])[0, 0]),
            float((below[1] - above[1])[0, 0]),
        )
        assert jump < 0.02

    separated = accretion_disk.warp_glyph_geometry(
        source, separation_level=1.0)
    assert separated != source
    src = channels(source)
    sep = channels(separated)
    # The pinched glyph is deformed/stretched into narrow waists, never
    # sliced: every emitted pixel remains in one connected geometric piece.
    assert len(components(sep[..., 3])) == 1

    def hue_ratios(data):
        mask = data[..., 3] > 32
        alpha = data[mask, 3:4].astype(np.float32)
        return data[mask, :3].astype(np.float32) / alpha

    baseline = hue_ratios(src).mean(axis=0)
    full = accretion_disk.warp_glyph_geometry(
        source, accretion_level=1.0, separation_level=1.0)
    assert len(components(channels(full)[..., 3])) == 1
    for image in (separated, full):
        data = channels(image)
        assert np.all(
            data[..., :3].astype(np.int16)
            <= data[..., 3:4].astype(np.int16) + 1)
        ratios = hue_ratios(data).mean(axis=0)
        assert np.allclose(ratios, baseline, atol=0.02)


def test_qdl_to_gdl_handoff_is_continuous_and_opens_lens():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp.set_pointer(0.18, -0.10, True)
    warp._dwell_time = (
        quantum_warp._GDL_TIER_THRESHOLDS[0] - 0.5)
    for _ in range(14):
        warp.advance(dt)
    assert warp.qdl_level > 0.99
    assert warp.gdl_level == 0.0
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_QUANTUM
    previous_gdl = 0.0
    previous_qdl = warp.qdl_level
    for _ in range(40):
        warp.advance(dt)
        assert warp.qdl_level >= previous_qdl - 1e-6
        assert warp.qdl_level > 0.99
        assert abs(warp.gdl_level - previous_gdl) < 0.06
        previous_gdl = warp.gdl_level
        previous_qdl = warp.qdl_level
    assert warp.qdl_level == pytest.approx(1.0)
    assert warp.gdl_tier >= 1
    assert 0.0 < warp.gdl_level < 0.5
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_GRAVITY
    assert warp.qdl_tier == 7


def test_gdl_point_mass_lens_creates_fold_and_companion_image():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    def determinant(field, mres=112):
        src_x, src_y = field._coarse_map(mres, 0.0)
        spacing = float(mres)
        dxx = np.gradient(src_x, axis=1) * spacing
        dxy = np.gradient(src_x, axis=0) * spacing
        dyx = np.gradient(src_y, axis=1) * spacing
        dyy = np.gradient(src_y, axis=0) * spacing
        return dxx * dyy - dxy * dyx

    warp.set_pointer(0.26, -0.14, True)
    warp._dwell_time = quantum_warp._GDL_TIER_THRESHOLDS[0] - 0.03
    warp.advance(0.03)
    assert warp.gdl_tier == 1
    early_det = determinant(warp)
    warp._dwell_time = (
        quantum_warp._MORPH_STAGE_START - 0.03)
    warp.advance(0.03)
    assert warp.gdl_tier == 7
    assert warp.gdl_level == pytest.approx(1.0)
    assert warp.qgdl_level == 0.0
    # The base QDL map is stabilized, but the GDL lens fold is intentional:
    # the critical curve inverts the companion image (negative Jacobian).
    strong_det = determinant(warp)
    assert warp._map_fold_scale > 0.25
    assert float(early_det.min()) > -0.05
    assert float(strong_det.min()) < -0.25
    assert float((strong_det < 0.0).mean()) > 0.05
    assert float(strong_det.max()) > 0.2

    # Render a sharp source shifted so the lens produces arcs + companion.
    source = _sample_source()
    warped = warp.warp(source)
    assert warped.size() == source.size()
    assert warped != source
    left, top, right, bottom = _alpha_bounds(warped)
    assert right > left and bottom > top


def test_three_lensing_effects_and_qgdl_wave_blur_quantization():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    assert warp.energy_stage == 0
    warp.set_pointer(0.18, -0.10, True)
    dt = 1.0 / 30.0
    for target_sec, expected_stage in ((1.5, 1), (4.5, 2), (10.5, 3)):
        warp._dwell_time = target_sec - dt
        warp.advance(dt)
        assert warp.energy_stage == expected_stage
        warp._dwell_time = target_sec - dt
        warp.advance(dt)

    # QGDL modulates blur unevenly: coherent islands stay crisp while
    # decoherent traveling wave bands are blurred, and the pattern moves.
    size = 160
    source = QImage(
        size, size, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(220, 220, 220))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRect(QRectF(48, 48, 64, 64))
    painter.drawEllipse(QRectF(30, 30, 100, 100))
    painter.end()

    warp._qgdl_level = 1.0
    warp._qgdl_tier = 7
    warp._qgdl_flash = 0.0
    warp._sim_time = 1.2
    blurred_a = warp._apply_qgdl_wave(source)
    assert blurred_a != source
    warp._sim_time = 2.1
    blurred_b = warp._apply_qgdl_wave(source)
    assert blurred_b != blurred_a
    mask = quantum_warp._qgdl_coherence_mask(
        size, size, warp)
    assert float(mask.min()) < 0.01
    assert float(mask.max()) > 0.95
    assert 0.1 < float((mask > 0.5).mean()) < 0.9

    original = np.frombuffer(
        source.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4)
    result = np.frombuffer(
        blurred_a.constBits(), dtype=np.uint8,
        count=size * size * 4).reshape(size, size, 4)
    changed = (result[..., 3] != original[..., 3])
    assert changed.any()
    assert not changed.all()
    # The pure-NumPy blur fallback also works without OpenCV.
    saved_get_cv2 = quantum_warp._get_cv2
    quantum_warp._get_cv2 = lambda: None
    try:
        warp._sim_time = 1.2
        fallback = warp._apply_qgdl_wave(source)
    finally:
        quantum_warp._get_cv2 = saved_get_cv2
    assert fallback != source


def test_release_rewinds_all_energy_ladders_in_reverse():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.12, -0.05, True)
    dt = 1.0 / 30.0
    warp._dwell_time = 21.0
    warp._advance_lensing_stages(True, dt)
    assert warp.lensing_stage == 21
    assert warp.qdl_level == 1.0
    assert warp.gdl_level == 1.0
    assert warp.qgdl_level == 1.0
    warp.charge = 1.0
    warp.hw = 1.0
    warp._was_active = True
    warp._reset_done = False
    warp.clear_hover()

    stages = []
    qdl_levels = []
    gdl_levels = []
    qgdl_levels = []
    elapsed = 0.0
    for _ in range(150):
        warp.advance(dt)
        elapsed += dt
        if not warp._rewinding:
            break
        assert warp.qdl_level == pytest.approx(
            warp._effect_level_for_dwell(
                warp._dwell_time, quantum_warp._QDL_TIER_THRESHOLDS),
            abs=1e-6)
        assert warp.gdl_level == pytest.approx(
            warp._effect_level_for_dwell(
                warp._dwell_time, quantum_warp._GDL_TIER_THRESHOLDS),
            abs=1e-6)
        assert warp.qgdl_level == pytest.approx(
            warp._effect_level_for_dwell(
                warp._dwell_time, quantum_warp._QGDL_TIER_THRESHOLDS),
            abs=1e-6)
        if not stages or warp.energy_stage != stages[-1]:
            stages.append(warp.energy_stage)
        qdl_levels.append(warp.qdl_level)
        gdl_levels.append(warp.gdl_level)
        qgdl_levels.append(warp.qgdl_level)

    assert stages == [
        quantum_warp._ENERGY_STAGE_QUANTUM_GRAVITY,
        quantum_warp._ENERGY_STAGE_GRAVITY,
        quantum_warp._ENERGY_STAGE_QUANTUM,
    ]
    assert all(
        later <= earlier + 1e-6
        for values in (qdl_levels, gdl_levels, qgdl_levels)
        for earlier, later in pairwise(values))
    assert warp.qdl_level == 0.0
    assert warp.gdl_level == 0.0
    assert warp.qgdl_level == 0.0
    assert warp.lensing_stage == 0
    assert warp._dwell_time < 0.5
    assert elapsed < 3.2


def test_four_act_choreography_beats_and_mid_rewind_reentry():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0

    # Act 0 -> 1 entry phase-lock emits a ripple without sparkles/glints.
    warp.set_pointer(0.10, -0.06, True)
    warp.advance(dt)
    assert len(warp._pulses) >= 1
    assert warp._qdl_glints == []

    # Stage 3 -> 4 lock-in triggers a ring shimmer flash without sparks.
    warp._dwell_time = 8.95
    warp._lockin_triggered = False
    warp.advance(0.08)
    assert warp.morph_progress == pytest.approx(1.0)
    assert warp._lockin_triggered
    assert warp._lockin_flash > 0.5
    assert warp._qgdl_sparks == []

    # Leaving starts a rewind; re-entering mid-rewind resumes smoothly from
    # the current virtual dwell instead of snapping back to 0 or 12.
    warp.clear_hover()
    for _ in range(15):
        warp.advance(dt)
    assert warp._rewinding
    mid_dwell = warp._virtual_dwell()
    assert 1.0 < mid_dwell < 11.5
    warp.set_pointer(0.14, 0.04, True)
    warp.advance(dt)
    assert not warp._rewinding
    assert warp._dwell_time >= mid_dwell - 0.05


def test_finale_nonsquare_bbox_lighting_beaming_and_ghost_buffer_reuse():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    # Build a horizontal (non-square bbox) silhouette like the accretion disk.
    source = QImage(240, 240, QImage.Format.Format_ARGB32_Premultiplied)
    source.fill(Qt.GlobalColor.transparent)
    painter = QPainter(source)
    painter.setBrush(QColor(180, 195, 220))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(30, 96, 180, 48), 18, 18)
    painter.end()

    warp.set_pointer(0.28, -0.05, True)
    warp._dwell_time = 12.0
    for _ in range(4):
        warp.advance(1.0 / 30.0)
    warp.set_dispersion_palette((
        (0.35, 0.55, 0.95),
        (0.50, 0.65, 0.90),
        (0.65, 0.75, 0.85),
        (0.82, 0.72, 0.65),
        (0.95, 0.65, 0.45),
    ))
    signal = QColor(245, 248, 255)
    first = warp.warp(source, QColor(180, 195, 220), signal_color=signal)
    ghost_buf_id = id(warp._ghost_buffer)
    echo_buf_id = id(warp._ghost_echo_buffer)
    assert warp._ghost_buffer is not None
    assert warp._ghost_echo_buffer is not None
    assert first != source

    # Second paint tick reuses the exact same offscreen ghost buffers.
    warp.set_pointer(-0.28, 0.08, True)
    warp.advance(1.0 / 30.0)
    second = warp.warp(source, QColor(180, 195, 220), signal_color=signal)
    assert id(warp._ghost_buffer) == ghost_buf_id
    assert id(warp._ghost_echo_buffer) == echo_buf_id
    assert second != first


def test_liquid_morph_blend_pixmap_and_empty_chat_hover_events(qtbot):
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QHoverEvent

    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared.widgets.brain_morph_frames import (
        brain_morph_blend_pixmap,
    )

    blended = brain_morph_blend_pixmap(4, 5, 0.5, size=128, dpr=1.0)
    assert not blended.isNull()
    img = blended.toImage()
    non_empty = sum(
        1 for y in range(0, img.height(), 2)
        for x in range(0, img.width(), 2)
        if img.pixelColor(x, y).alpha() > 200
    )
    assert non_empty > 40

    mark = EmptyChatMark(size=160, settings={"motion_level": "full"})
    mark.resize(260, 260)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(10)
    try:
        center = QPointF(mark.width() * 0.5, mark.height() * 0.5)
        mark.event(QHoverEvent(QEvent.Type.HoverEnter, center, center, center))
        assert mark._quantum_hovered
        assert mark._quantum_should_animate()
        mark.event(QHoverEvent(QEvent.Type.HoverLeave, center, center, center))
        assert not mark._quantum_hovered
    finally:
        mark.hide()


def test_finale_outward_quantum_wave_blur_propagates_radially():
    import numpy as np

    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.08, -0.04, True)
    warp._dwell_time = 12.0
    warp.advance(1.0 / 30.0)

    # Sample the outward probability-wave mask at two consecutive instants and
    # confirm the peak crest radius shifts outward (larger radius) as time
    # advances.
    size = 160
    mid = size // 2
    warp._sim_time = 0.20
    m0 = warp._outward_quantum_wave_mask(size, size, 0, 0, size, size)
    warp._sim_time = 0.28
    m1 = warp._outward_quantum_wave_mask(size, size, 0, 0, size, size)
    assert float(m0.max()) > 0.5 and float(m1.max()) > 0.5
    assert not np.allclose(m0, m1)
    # Inspect the radial profile along +x from the inner rim outward.
    prof0 = m0[mid, mid + 18:mid + 52]
    prof1 = m1[mid, mid + 18:mid + 52]
    peak0 = int(np.argmax(prof0))
    peak1 = int(np.argmax(prof1))
    assert peak1 > peak0
