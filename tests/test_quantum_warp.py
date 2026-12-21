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
    assert high_split > low_split * 3.0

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


def test_quantum_warp_map_stays_fold_free_during_motion():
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

    # Rapid orbiting and reversals stack wavefront pulses, Bohmian shear and
    # gesture kicks; after that, sustained dwell climbs the orbital ladder to
    # peak resonance.  The resulting map must never invert or tear the glyph.
    for step in range(320):
        if step < 45:
            angle = step / 30.0 * math.tau
            x = 0.25 * math.cos(angle)
            y = 0.20 * math.sin(angle)
        elif step < 90:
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

    # Blending toward identity keeps the lens responsive rather than killing
    # the whole warp on the capped frames.
    assert warp._map_fold_scale > 0.25
    assert warp.orbital_tier == 4
    assert warp.resonance_level > 0.75


def test_orbital_resonance_climbs_with_dwell_and_injects_signature_pulses():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.18, -0.12, True)
    dt = 1.0 / 30.0
    transitions = []
    last_tier = 0
    for _ in range(410):
        warp.advance(dt)
        if warp.orbital_tier != last_tier:
            tier = warp.orbital_tier
            assert tier == last_tier + 1
            expected_pulse = 0.96 + 0.18 * tier
            assert any(
                abs(pulse[3] - expected_pulse) < 1e-3
                for pulse in warp._pulses
            )
            transitions.append((
                tier,
                warp._dwell_time,
                warp.orbital_flash,
                warp._orbital_chirality,
            ))
            last_tier = tier

    expected_tiers = list(
        range(1, len(quantum_warp._ORBITAL_TIER_THRESHOLDS) + 1))
    assert [item[0] for item in transitions] == expected_tiers
    for (_tier, dwell, flash, _), threshold in zip(
            transitions, quantum_warp._ORBITAL_TIER_THRESHOLDS,
            strict=True):
        assert threshold <= dwell < threshold + dt + 1e-6
        assert flash > 0.9
    # Alternating chirality/order gives each tier a distinct orbital mode.
    assert [item[3] for item in transitions] == [
        1.0 if mode >= 0 else -1.0 for mode in quantum_warp._ORBITAL_MODES]
    assert warp.resonance_level > 0.95
    assert warp.orbital_flash < 0.2


def test_orbital_resonance_excitation_scales_and_subtle_delays():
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

    # Subtle mode reaches the same tiers later and holds a lower resonance.
    dt = 1.0 / 30.0
    for _ in range(276):  # 9.2 seconds
        full._advance_resonance(True, dt)
        subtle._advance_resonance(True, dt)
    assert full.orbital_tier == 3
    assert subtle.orbital_tier == 2
    assert subtle.resonance_level < full.resonance_level * 0.8


def test_orbital_resonance_boosts_map_dispersion_and_glow():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    import numpy as np

    warp.set_pointer(0.16, -0.10, True)
    dt = 1.0 / 30.0
    for _ in range(30):
        warp.advance(dt)
    for _ in range(390):
        warp._advance_resonance(True, dt)
    warp.advance(dt)
    assert warp.orbital_tier == len(quantum_warp._ORBITAL_TIER_THRESHOLDS)
    assert warp.resonance_level > 0.9

    saved = (warp._resonance_level, warp._orbital_flash)

    def composite(resonance, flash):
        warp._resonance_level = resonance
        warp._orbital_flash = flash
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

    warp._resonance_level, warp._orbital_flash = saved
    # Isolate the orbital-resonance contribution from the later accretion
    # energy scales and the saturated charge baseline.
    saved_energy = (
        warp.charge, warp._accretion_level, warp._separation_level)
    warp.charge = 0.0
    warp._accretion_level = 0.0
    warp._separation_level = 0.0
    warp._map_stamp += 1
    warp._map_cache = None
    glow_on = warp.glow_level
    warp._resonance_level = 0.0
    warp._orbital_flash = 0.0
    glow_off = warp.glow_level
    warp._resonance_level, warp._orbital_flash = saved
    warp.charge, warp._accretion_level, warp._separation_level = (
        saved_energy)
    assert glow_on > glow_off + 0.05


def test_orbital_resonance_collapse_wavefront_resets_on_release():
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.16, -0.10, True)
    dt = 1.0 / 30.0
    for _ in range(170):
        warp.advance(dt)
    assert warp.orbital_tier == 2
    tier = warp.orbital_tier
    level = warp.resonance_level
    release_time = warp._sim_time
    expected = (0.88 + 0.22 * tier) * (0.70 + 0.30 * level)

    warp.clear_hover()
    warp.advance(dt)
    # Release begins a reverse rewind: the current tier is held while the
    # virtual interaction clock runs backwards through the ladder.
    assert warp.orbital_tier == 2
    assert warp._dwell_time > 0.0
    assert warp._rewinding
    collapses = [
        pulse for pulse in warp._pulses
        if abs(pulse[2] - release_time) < 1e-9
        and abs(pulse[3] - expected) < 1e-3
    ]
    assert len(collapses) == 1
    assert warp.orbital_flash > 0.5
    assert warp.resonance_level > 0.5 * level

    seen_tiers = [warp.orbital_tier]
    for _ in range(5):
        warp.advance(dt)
        if warp.orbital_tier != seen_tiers[-1]:
            seen_tiers.append(warp.orbital_tier)
    assert len([
        pulse for pulse in warp._pulses
        if abs(pulse[2] - release_time) < 1e-9
    ]) == 1

    for _ in range(150):
        warp.advance(dt)
        if warp.orbital_tier != seen_tiers[-1]:
            seen_tiers.append(warp.orbital_tier)
        if not warp.should_animate:
            break
    assert seen_tiers == [2, 1, 0]
    assert not warp.should_animate
    assert warp.resonance_level == 0.0
    assert warp.orbital_flash == 0.0
    assert warp.orbital_tier == 0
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
    for _ in range(24):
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


def test_accretion_extension_keeps_existing_timeline_and_ramps_beyond():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    # The final orbital tier is the geometric separation threshold and the
    # accretion phase has the same number of energy scales.
    assert len(quantum_warp._ORBITAL_TIER_THRESHOLDS) == 5
    assert len(quantum_warp._ACCRETION_STAGE_TIMES) == len(
        quantum_warp._ORBITAL_TIER_THRESHOLDS)
    assert quantum_warp._ACCRETION_STAGE_TIMES[0] > (
        quantum_warp._ORBITAL_TIER_THRESHOLDS[-1] + 0.8)
    assert quantum_warp._ACCRETION_STAGE_TIMES == tuple(
        sorted(quantum_warp._ACCRETION_STAGE_TIMES))
    assert (
        quantum_warp._ACCRETION_STAGE_TIMES[-1]
        + quantum_warp._ACCRETION_STAGE_RAMP
    ) == pytest.approx(30.0)

    warp = QuantumHoverWarp()
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = quantum_warp._ORBITAL_TIER_THRESHOLDS[-1] - 0.03
    warp.advance(0.03)
    assert warp.resonance_tier == 5
    assert warp.separation_level > 0.0
    assert warp.accretion_tier == 0
    assert warp.accretion_level == 0.0
    assert not warp.accretion_complete

    for index, (threshold, level) in enumerate(zip(
            quantum_warp._ACCRETION_STAGE_TIMES,
            quantum_warp._ACCRETION_STAGE_LEVELS,
            strict=True), start=1):
        warp._dwell_time = threshold - 0.03
        warp.advance(0.03)
        assert warp.accretion_tier == index
        assert warp.accretion_flash > 0.9
        warp._dwell_time = (
            threshold + quantum_warp._ACCRETION_STAGE_RAMP - 0.03)
        warp.advance(0.03)
        assert abs(warp.accretion_level - level) < 1e-4

    assert warp.accretion_complete
    assert warp.accretion_level == 1.0

    subtle = QuantumHoverWarp(subtle=True)
    subtle.set_pointer(0.12, -0.05, True)
    subtle._dwell_time = 12.0 - 0.03
    subtle.advance(0.03)
    assert subtle.accretion_tier == 0
    subtle._dwell_time = (
        quantum_warp._ACCRETION_STAGE_TIMES[0]
        * quantum_warp._ACCRETION_SUBTLE_THRESHOLD_SCALE - 0.03)
    subtle.advance(0.03)
    assert subtle.accretion_tier == 1


def test_accretion_disk_collapses_smoothly_after_release():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = (
        quantum_warp._ACCRETION_STAGE_TIMES[-1]
        + quantum_warp._ACCRETION_STAGE_RAMP - dt)
    for _ in range(20):
        warp.advance(dt)
    assert warp.accretion_complete
    assert warp.accretion_level == 1.0
    assert warp.hw > 0.7

    warp.clear_hover()
    levels = []
    elapsed = 0.0
    for _ in range(120):
        warp.advance(dt)
        elapsed += dt
        levels.append(warp.accretion_level)
        if 1.015 <= elapsed < 1.2:
            # Long after the original .95s idle snap, the disk is still
            # collapsing and the quantum warp remains active on it.
            assert warp.accretion_collapsing
            assert 0.0 < warp.accretion_level < 1.0
            assert warp.active and warp.should_animate
            assert warp.hw > 0.6
        if warp.accretion_level == 0.0 and not warp.should_animate:
            break
    assert all(
        later <= earlier + 1e-6
        for earlier, later in pairwise(levels))
    assert levels[0] > 0.9
    assert warp.accretion_level == 0.0
    assert not warp.accretion_collapsing
    assert not warp.should_animate
    assert warp.hw == 0.0
    assert elapsed < 3.8


def test_accretion_disk_motion_follows_pointer_movement():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    if quantum_warp.np is None:
        pytest.skip("NumPy is not installed")
    common_dwell = (
        quantum_warp._ACCRETION_STAGE_TIMES[-1]
        + quantum_warp._ACCRETION_STAGE_RAMP + 5.0)

    def prepared(step):
        warp = QuantumHoverWarp()
        warp.set_pointer(0.0, 0.0, True)
        warp._dwell_time = common_dwell
        for _ in range(12):
            warp.advance(step)
        return warp

    dt = 1.0 / 30.0
    static = prepared(dt)
    moving = prepared(dt)
    assert not hasattr(static, "disk_spin")
    for index in range(24):
        static.advance(dt)
        moving.set_pointer(-0.20 + 0.02 * index, -0.04, True)
        moving.advance(dt)
    assert abs(moving.disk_roll) > abs(static.disk_roll) + 0.01
    assert abs(moving.disk_beam) > abs(static.disk_beam)
    assert moving.disk_tilt != static.disk_tilt

    upper = prepared(dt)
    lower = prepared(dt)
    for _ in range(25):
        upper.set_pointer(0.0, -0.30, True)
        lower.set_pointer(0.0, 0.30, True)
        upper.advance(dt)
        lower.advance(dt)
    assert lower.disk_tilt > upper.disk_tilt + 0.05

    left = prepared(dt)
    right = prepared(dt)
    for _ in range(15):
        left.set_pointer(-0.30, 0.0, True)
        right.set_pointer(0.30, 0.0, True)
        left.advance(dt)
        right.advance(dt)
    assert right.disk_roll > left.disk_roll + 0.01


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


def test_empty_chat_mark_accretion_disk_and_smooth_return(qtbot):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor

    from skynet.ui.chat.empty_mark import EmptyChatMark
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets import brain_mark as brain_mark_module
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.accretion_disk import (
        render_accretion_disk,
        theme_accretion_palette,
    )

    assert not hasattr(brain_mark_module, "render_accretion_disk")

    mark = EmptyChatMark(size=180, settings={"motion_level": "full"})
    mark.resize(420, 360)
    qtbot.addWidget(mark)
    mark.show()
    qtbot.wait(20)
    try:
        warp = mark.quantum_warp
        assert warp is not None and warp.available
        rest = _render_mark_image(mark)
        center = QPointF(mark.width() / 2.0, mark.height() / 2.0)
        mark._update_quantum_pointer(
            QPointF(center.x() + 26.0, center.y() - 18.0))
        warp._dwell_time = (
            quantum_warp._ACCRETION_STAGE_TIMES[-1]
            + quantum_warp._ACCRETION_STAGE_RAMP - 1.0 / 30.0)
        for _ in range(18):
            mark._tick(1.0 / 30.0)
        assert warp.accretion_complete
        assert mark.accretion_level == 1.0
        assert mark._active_quantum_warp() is warp
        assert warp.hw > 0.5
        assert warp.should_animate
        disk_frame = _render_mark_image(mark)
        assert disk_frame != rest

        # The accretion disk is rendered through the quantum warp, not beside
        # it: a warped disk layer differs from the source layer and the active
        # warp is the hover controller.
        accent = QColor(theme.color("accent"))
        palette = theme_accretion_palette(
            accent.name(),
            QColor(theme.color("accent_alt")).name(),
            QColor(theme.color("accent_hover")).name(),
        )
        sample = render_accretion_disk(
            96, level=1.0, cos_tilt=0.4, palette=palette)
        warped = warp.warp(
            sample, accent,
            dispersion_palette=mark._dispersion_palette_for(accent),
            dispersion_scale=1.0,
        )
        assert warped != sample

        # Moving the pointer changes the disk's pose and the frame (there is
        # no spin animation).
        tilt_before = warp.disk_tilt
        roll_before = warp.disk_roll
        for step in range(10):
            mark._update_quantum_pointer(QPointF(
                center.x() + 40.0 - step * 8.0,
                center.y() - 28.0 + step * 5.0,
            ))
            mark._tick(1.0 / 30.0)
        assert warp.disk_tilt != tilt_before or warp.disk_roll != roll_before
        moved_frame = _render_mark_image(mark)
        assert moved_frame != disk_frame

        # Leaving starts a smooth collapse back to the glyph that outlives the
        # old .95s idle reset and keeps the quantum warp on the disk.
        mark._clear_quantum_pointer()
        for _ in range(40):
            mark._tick(1.0 / 30.0)
        assert 0.0 < warp.accretion_level < 0.9
        assert warp.accretion_collapsing
        assert mark._active_quantum_warp() is warp
        assert warp.hw > 0.05
        mid_frame = _render_mark_image(mark)
        assert mid_frame != disk_frame
        assert mid_frame != rest

        for _ in range(85):
            mark._tick(1.0 / 30.0)
        assert warp.accretion_level == 0.0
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


def test_orbital_separation_hands_off_to_gravitational_pull_without_a_cut():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = (
        quantum_warp._ORBITAL_TIER_THRESHOLDS[-1] - 0.001)
    previous_sep = warp.separation_level
    previous_acc = warp.accretion_level
    max_sep_step = 0.0
    for _ in range(70):
        warp.advance(dt)
        max_sep_step = max(
            max_sep_step,
            abs(warp.separation_level - previous_sep),
            abs(warp.accretion_level - previous_acc),
        )
        previous_sep = warp.separation_level
        previous_acc = warp.accretion_level

    assert warp.resonance_tier == len(quantum_warp._ORBITAL_TIER_THRESHOLDS)
    assert warp.accretion_tier == 1
    # Separation ramps in continuously, reaches most of its strength early,
    # and only then hands the already-pinched geometry to a slowly rising
    # gravitational pull (Energy II).
    assert max_sep_step < 0.08
    assert warp.separation_level > 0.60
    assert 0.0 < warp.accretion_level < 0.16
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_GRAVITY


def test_three_energy_stages_and_singularity_strengthen_final_pull():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import accretion_disk, quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    if not accretion_disk.available():
        pytest.skip("NumPy is not installed")
    import numpy as np

    warp = QuantumHoverWarp()
    assert warp.energy_stage == 0
    warp.set_pointer(0.12, -0.05, True)
    dt = 1.0 / 30.0
    warp._dwell_time = quantum_warp._GRAVITY_PHASE_START - 2.0 * dt
    warp.advance(dt)
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_QUANTUM
    assert warp.accretion_tier == 0

    warp._dwell_time = quantum_warp._GRAVITY_PHASE_START - 0.001
    warp.advance(0.03)
    assert warp.accretion_tier == 1
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_GRAVITY
    assert warp.singularity_level == 0.0

    warp._dwell_time = quantum_warp._SINGULARITY_PHASE_START + 1.0
    warp.advance(dt)
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_SINGULARITY
    assert 0.0 < warp.singularity_level < 1.0
    warp._dwell_time = quantum_warp._SINGULARITY_FULL_TIME + 0.1
    warp.advance(dt)
    assert warp.singularity_level > 0.99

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

    def alpha_count(image):
        data = np.frombuffer(
            image.constBits(), dtype=np.uint8,
            count=size * size * 4,
        ).reshape(size, size, 4)
        return int((data[..., 3] > 8).sum())

    pre = accretion_disk.warp_glyph_geometry(
        source,
        accretion_level=0.6,
        separation_level=1.0,
        singularity_level=0.0,
    )
    post = accretion_disk.warp_glyph_geometry(
        source,
        accretion_level=0.6,
        separation_level=1.0,
        singularity_level=1.0,
    )
    assert post != pre
    # The singularity lens pulls the same source pixels into a tighter,
    # stronger-condensed disk form without cutting any away.
    assert alpha_count(post) < alpha_count(pre)
    assert accretion_disk._SINGULARITY_MAX_PULL > 0.97


def test_energy_one_to_two_transition_morphs_gradually():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    dt = 1.0 / 30.0
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = quantum_warp._ORBITAL_TIER_THRESHOLDS[-1] - 0.001
    previous_sep = 0.0
    while warp._dwell_time < quantum_warp._GRAVITY_PHASE_START + 0.5:
        warp.advance(dt)
        assert warp.separation_level - previous_sep < 0.04
        previous_sep = warp.separation_level

    # At the start of Energy II the pinch is still only partially open and
    # the first gravity scale has barely begun, so the image morphs over the
    # transition instead of collapsing at the boundary.
    assert warp.energy_stage in (
        quantum_warp._ENERGY_STAGE_GRAVITY,
        quantum_warp._ENERGY_STAGE_QUANTUM,
    )
    assert 0.50 < warp.separation_level < 0.72
    assert warp.accretion_level < 0.05
    assert quantum_warp._ACCRETION_STAGE_LEVELS[0] <= 0.15


def test_release_rewinds_the_energy_ladder_in_reverse():
    from skynet.ui.shared.widgets import quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")
    warp.set_pointer(0.12, -0.05, True)
    warp._dwell_time = 30.0
    warp.resonance_tier = len(quantum_warp._ORBITAL_TIER_THRESHOLDS)
    warp._resonance_level = 1.0
    warp._separation_level = 1.0
    warp.accretion_tier = len(quantum_warp._ACCRETION_STAGE_TIMES)
    warp._accretion_level = 1.0
    warp._singularity_level = 1.0
    warp.charge = 1.0
    warp.hw = 1.0
    warp._was_active = True
    warp._reset_done = False
    warp.clear_hover()

    dt = 1.0 / 30.0
    stages = []
    acc_levels = []
    sep_levels = []
    singularity_levels = []
    elapsed = 0.0
    for _ in range(150):
        warp.advance(dt)
        elapsed += dt
        if not warp._rewinding:
            break
        assert warp.singularity_level <= singularity_levels[-1] + 1e-6 if singularity_levels else True
        assert warp.accretion_level <= acc_levels[-1] + 1e-6 if acc_levels else True
        assert warp.separation_level <= sep_levels[-1] + 1e-6 if sep_levels else True
        # During rewind the levels are exact functions of the backward
        # virtual dwell clock, i.e. the forward morph traversed in reverse.
        assert warp.accretion_level == pytest.approx(
            warp._accretion_level_for_dwell(warp._dwell_time), abs=1e-6)
        assert warp.singularity_level == pytest.approx(
            warp._singularity_level_for_dwell(warp._dwell_time), abs=1e-6)
        if not stages or warp.energy_stage != stages[-1]:
            stages.append(warp.energy_stage)
        acc_levels.append(warp.accretion_level)
        sep_levels.append(warp.separation_level)
        singularity_levels.append(warp.singularity_level)

    assert stages == [
        quantum_warp._ENERGY_STAGE_SINGULARITY,
        quantum_warp._ENERGY_STAGE_GRAVITY,
        quantum_warp._ENERGY_STAGE_QUANTUM,
    ]
    assert acc_levels[-1] == 0.0
    assert sep_levels[-1] == 0.0
    assert singularity_levels[-1] == 0.0
    assert warp._dwell_time < 0.5
    assert elapsed < 3.2


def test_rebirth_cycles_count_and_rewind_through_white_holes():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from skynet.ui.shared.widgets import accretion_disk, quantum_warp
    from skynet.ui.shared.widgets.quantum_warp import QuantumHoverWarp

    warp = QuantumHoverWarp()
    if not warp.available:
        pytest.skip("NumPy is not installed")

    state = warp._rebirth_state_for_dwell
    assert state(quantum_warp._REBIRTH_START) == (0.0, 0.0, 0.0, 0.0)
    count, phase, level, elapsed = state(
        quantum_warp._REBIRTH_START
        + quantum_warp._REBIRTH_CYCLE_DURATION * 0.5)
    assert count == 0
    assert phase == pytest.approx(0.5)
    assert level == pytest.approx(1.0)
    assert elapsed == pytest.approx(
        quantum_warp._REBIRTH_CYCLE_DURATION * 0.5)
    for cycles in (1, 2, 5):
        dwell = (
            quantum_warp._REBIRTH_START
            + quantum_warp._REBIRTH_CYCLE_DURATION * cycles)
        assert state(dwell)[0] == cycles

    warp._dwell_time = (
        quantum_warp._REBIRTH_START
        + 2.0 * quantum_warp._REBIRTH_CYCLE_DURATION)
    warp._requested = True
    assert warp.rebirth_count == 2
    assert warp.energy_stage == quantum_warp._ENERGY_STAGE_REBIRTH

    if accretion_disk.available():
        size = 160
        source = QImage(
            size, size, QImage.Format.Format_ARGB32_Premultiplied)
        source.fill(Qt.GlobalColor.transparent)
        painter = QPainter(source)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(200, 120, 40, 230))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QRectF(20, 20, 120, 120))
        painter.end()
        disk = accretion_disk.warp_glyph_geometry(
            source,
            accretion_level=1.0,
            separation_level=1.0,
            singularity_level=1.0,
            rebirth_level=0.0,
        )
        reborn = accretion_disk.warp_glyph_geometry(
            source,
            accretion_level=1.0,
            separation_level=1.0,
            singularity_level=1.0,
            rebirth_level=1.0,
        )
        mid = accretion_disk.warp_glyph_geometry(
            source,
            accretion_level=1.0,
            separation_level=1.0,
            singularity_level=1.0,
            rebirth_level=0.5,
        )
        assert disk != source
        assert reborn == source
        assert mid != disk and mid != source

    # Rewinding from two accumulated rebirths crosses two white-hole peaks.
    warp2 = QuantumHoverWarp()
    warp2._well_x = 0.12
    warp2._well_y = -0.05
    warp2._rewinding = True
    warp2._rewind_dwell_start = (
        quantum_warp._REBIRTH_START
        + 2.0 * quantum_warp._REBIRTH_CYCLE_DURATION)
    warp2._rewind_duration = 4.0
    warp2._rewind_time = 0.0
    warp2._rebirth_prev_elapsed = (
        2.0 * quantum_warp._REBIRTH_CYCLE_DURATION)
    warp2._pulses = []
    dt = 1.0 / 30.0
    white_hole_pulses = []
    while warp2._rewind_time < warp2._rewind_duration:
        warp2._rewind_time = min(
            warp2._rewind_duration, warp2._rewind_time + dt)
        before = len(warp2._pulses)
        warp2._advance_rebirth(False, dt)
        for pulse in warp2._pulses[before:]:
            if abs(pulse[0]) < 1e-9 and abs(pulse[1]) < 1e-9:
                white_hole_pulses.append(pulse)
    assert len(white_hole_pulses) == 2
