"""Hover-driven quantum spacetime warp for the large New-chat brain glyph.

The effect is a pure coordinate warp of the rendered glyph pixels.  A 2-D
time-dependent Schrödinger equation is evolved with a split-step Fourier
method on a 64x64 grid:

    i dψ/dt = [ -1/2 ∇² + V(x, y, t) ] ψ        (ħ = m = 1)

``V`` is a harmonic background trap plus an attractive Gaussian well that
follows the pointer while it hovers the glyph.  The resulting probability
density ``|ψ|²`` (smoothed), its curvature, Bohmian current
``j = Im(ψ* ∇ψ)`` and the frame-dragging of the moving well are folded into
the coordinate map that resamples the glyph layer.  Pointer motion and the
well's pumping also emit outgoing wavefront pulses that ripple across the
mark.  Sustained dwell climbs a five-tier Orbital Resonance ladder: each
tier injects a normalized orbital-angular-momentum wavepacket around the
pointer well and emits a signature wavefront, while a smooth resonance level
boosts density/curvature/shear structure and adds a slowly orbiting spectral
dispersion coherence.  The final orbital tier starts geometric separation:
the coordinate field opens continuous pinch-off fissures in the glyph instead
of cutting to a new form.  Leaving after reaching a tier emits one collapse
wavefront.  Sustained dwell then enters a gravitational-pull phase with five
matching accretion energy scales that pull the already-pinched pixels into an
edge-on, lensed accretion disk form (anchor geometry in
:mod:`skynet.ui.shared.widgets.accretion_disk`): a thin band across the middle
with a tall upper arch and smaller lower arch around an empty, invisible
centre.  Separation and attraction are one continuous forward mapping of the
same glyph pixels, reaching completion at 30 seconds, with no spin animation;
pointer movement still drives roll, beaming and local vortex/hotspot.  Leaving
collapses the unified field backward to reform the glyph.  Spectral dispersion
samples the warped coverage through cool, centre and warm wavelength offsets
and re-tints the fringes with a continuous palette derived from the active
Skynet theme.  Apart from the accretion-disk layer itself, nothing is painted
on top: output pixels are warped rendered pixels only.

NumPy is used when available (it is optional for Skynet); without it the
controller disables itself and the mark keeps its normal painted appearance.
"""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from skynet.ui.shared.widgets.accretion_disk import (
    accretion_glyph_retention,
    warp_glyph_geometry,
)

try:  # NumPy is optional in Skynet; the effect simply stays off without it.
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without NumPy
    np = None

_cv2 = None
_cv2_checked = False
_CV2_ERRORS = ()
_WARP_ERRORS = (
    ValueError, TypeError, RuntimeError, MemoryError, OverflowError, IndexError)


def _get_cv2():
    """Return OpenCV when installed (optional fast resampling backend)."""
    global _cv2, _cv2_checked, _CV2_ERRORS
    if not _cv2_checked:
        _cv2_checked = True
        try:
            import cv2 as _cv2_module
        except (ImportError, OSError):  # pragma: no cover - optional
            _cv2_module = None
        _cv2 = _cv2_module
        if _cv2_module is not None:
            _CV2_ERRORS = (_cv2_module.error,)
    return _cv2


GRID_N = 64
DT = 0.004
MAX_STEPS_PER_TICK = 10

# The glyph layer is rendered into a larger transparent buffer while the warp
# is active, giving curved glyph pixels room to expand without clipping.
# The buffer half-width is ``extent_scale`` half-glyph units, and each
# half-glyph unit maps to ``NORM_TO_WORLD`` world units (tuned to match the
# standalone prototype's curvature relative to the glyph).
WARP_EXTENT_SCALE = 1.90
NORM_TO_WORLD = 0.609
BUFFER_WORLD_HALF = WARP_EXTENT_SCALE * NORM_TO_WORLD

# Curvature / flow tuning shared with the prototype.  The lens gain is kept
# well below 1 so the coordinate map stays fold-free (``stay >= 0.68``) and the
# brain silhouette remains recognizable while it ripples.
WARP_POWER = 0.30
# The warp falls off over roughly one glyph radius (the glyph spans about
# +-0.61 world units) so the distortion stays local to the pointer instead of
# zooming the whole mark uniformly.
WARP_RADIUS = 0.80
QUANTUM_COUPLING = 0.40
# Density and density-curvature contributions to the local magnification.
# These drive visible wavepacket ripples and interference fringes inside the
# lens instead of only shifting the overall zoom.
DENSITY_COUPLING = 0.028
CURVATURE_COUPLING = 0.10
BOHMIAN_SHEAR = 0.35
TWIST_GAIN = 0.70
# Hard bounds on the radial lens gain and twist angle.  Keeping ``stay``
# positive and the rotation modest prevents caustic fold-over and the torn,
# marbled look that flattening the glyph produces.
WARP_GAIN_MIN = -0.15
WARP_GAIN_MAX = 0.32
WARP_TWIST_MAX = 0.42
# Allowed range for the Jacobian determinant of the final coordinate map.
# The lens itself has det >= (1 - WARP_GAIN_MAX)^2 ~ 0.46; the lower bound
# leaves room for curvature and wavefront ripples while still preventing the
# map from folding over itself (which produces torn, aliased glyph shards).
WARP_JACOBIAN_MIN = 0.28
WARP_JACOBIAN_MAX = 2.40
SUBTLE_SCALE = 0.72
WARP_SNAP = 0.0025
# How much the coordinate-map centre follows the wavepacket centre of mass
# instead of the pointer well.  A small value keeps the lens pointer-locked.
CENTER_FOLLOW = 0.16

# Spectral dispersion samples the glyph coverage at cool, centre and warm
# wavelength offsets and interpolates through a five-point theme ramp.  The
# offset vector is derived from the base warp displacement, so bands stay
# parallel and vanish where the glyph is undistorted.  Fringe colours come
# from a theme-supplied palette (see ``set_dispersion_palette``).
CHROMATIC_SPREAD = 0.18
_BAND_POSITIONS = (-1.0, -0.5, 0.0, 0.5, 1.0)
_SAMPLE_POSITIONS = (-1.0, 0.0, 1.0)
_SAMPLE_SIDE_WEIGHT = 0.30

# Per-layer dispersion strengths: the crisp glyph body stays readable while
# the soft bloom carries a wider prismatic halo.
GLYPH_DISPERSION_SCALE = 0.55
BLOOM_DISPERSION_SCALE = 1.35
ECHO_DISPERSION_SCALE = 0.75

# Outgoing wavefront pulses emitted by the pumped well.  They travel across
# the glyph and radially displace glyph pixels as each ring passes.
_PULSE_INTERVAL = 0.30
_PULSE_MAX = 6
_PULSE_LIFE = 1.45
_PULSE_SPEED = 1.15
_PULSE_WIDTH = 0.105
_PULSE_WAVENUMBER = 20.0
_PULSE_DECAY = 0.85
_PULSE_DISPLACEMENT = 0.012

# Orbital Resonance ladder.  Continuous dwell on the glyph climbs five
# quantized energy tiers.  Each tier injects a normalized
# orbital-angular-momentum wavepacket around the pointer well (alternating
# chirality and order) and emits a signature wavefront.  The final tier is the
# geometric separation threshold: the quantum field starts opening real
# pinch-offs in the glyph, handing the already-distorted geometry into the
# gravitational pull phase instead of cutting to a new form.
_ORBITAL_TIER_THRESHOLDS = (2.4, 4.8, 7.2, 9.6, 12.0)
_ORBITAL_SUBTLE_THRESHOLD_SCALE = 1.35
_ORBITAL_MODES = (1, -2, 3, -4, 5)
_ORBITAL_SIGMA = 0.29
_ORBITAL_INJECT_GAIN = 0.38
_ORBITAL_TIER_GAIN = (0.90, 1.00, 1.12, 1.22, 1.34)
_ORBITAL_ATTACK_RATE = 2.0
_ORBITAL_RELEASE_RATE = 0.80
_ORBITAL_FLASH_DECAY = 1.30
_ORBITAL_DISPERSION = 0.11
_ORBITAL_DISPERSION_OMEGA = 1.15
_SEPARATION_TIER = len(_ORBITAL_TIER_THRESHOLDS)

# Geometric separation (quantum pinch-off) envelope.  Separation opens after
# the final orbital energy tier and stays engaged while the gravitational
# pull draws the pinched lobes into the accretion form.  It collapses with
# the disk on release so there is never a hard swap between geometries.
_SEPARATION_ATTACK_RATE = 0.55
_SEPARATION_RELEASE_RATE = 1.2
_SEPARATION_RELEASE_DURATION = 1.4
# Leaving the glyph rewinds the interaction clock through the same energy
# ladder in reverse: singularity/high accretion scales first, then gravity and
# pinch-off, finally the orbital tiers.  Longer interactions rewind longer,
# capped at the accretion collapse duration.
_REWIND_MIN_DURATION = 0.95
_REWIND_SPEED = 10.7
_REWIND_MAX_DURATION = 9.0

# Three macro energy phases:
#   Energy I  (full quantum)              -> orbital ladder + pinch-off
#   Energy II (quantum + gravity)         -> smooth gravitational handoff
#   Energy III (quantum + gravity + singularity) -> singularity lens pull
_ENERGY_STAGE_QUANTUM = 1
_ENERGY_STAGE_GRAVITY = 2
_ENERGY_STAGE_SINGULARITY = 3
_GRAVITY_PHASE_START = 13.6
_SINGULARITY_PHASE_START = 20.6
_SINGULARITY_FULL_TIME = 27.6

# Longer-term gravitational-pull / accretion phase.  The accretion phase has
# the same number of energy scales as the orbital resonance ladder.  The first
# two scales belong to Energy II (quantum + gravity); the final three ramp the
# singularity lens and stronger pull for Energy III.  The final stage
# completes the extreme-distortion accretion form at 30 seconds.
_ACCRETION_STAGE_TIMES = (13.6, 17.1, 20.6, 24.1, 27.6)
_ACCRETION_STAGE_LEVELS = (0.12, 0.28, 0.50, 0.76, 1.0)
_ACCRETION_STAGE_RAMP = 2.4
_ACCRETION_SUBTLE_THRESHOLD_SCALE = 1.35
_ACCRETION_SUBTLE_RAMP_SCALE = 1.15
# Leaving after any accretion stage collapses smoothly back to the glyph
# instead of using the short .95s orbital reset.
_ACCRETION_COLLAPSE_DURATION = 2.8
_ACCRETION_FLASH_DECAY = 1.15
_ACCRETION_QUANTUM_BOOST = 0.38
_SEPARATION_QUANTUM_BOOST = 0.24
_SINGULARITY_QUANTUM_BOOST = 0.30
_SINGULARITY_DISPERSION_BOOST = 0.25

# Accretion-disk pose follows the pointer without any global spin animation:
# tilt/inclination, in-plane roll, beaming direction and the local
# pointer vortex/hotspot all respond to cursor position and movement.
_ACCRETION_TILT_BASE = 0.74
_ACCRETION_TILT_BREATH = 0.06
_ACCRETION_TILT_BREATH_RATE = 0.85
_ACCRETION_TILT_POINTER = 0.12
_ACCRETION_TILT_MOTION_Y = 0.08
_ACCRETION_TILT_ACCEL_Y = 0.04
_ACCRETION_TILT_MIN = 0.45
_ACCRETION_TILT_SMOOTH = 4.6
_ACCRETION_ROLL_POINTER = 0.16
_ACCRETION_ROLL_TURN = 0.10
_ACCRETION_ROLL_SMOOTH = 5.5
_ACCRETION_BEAM_MOTION_X = 0.55
_ACCRETION_BEAM_SMOOTH = 5.0

# Pointer momentum injected into the pump wavepacket.
_MOMENTUM_GAIN = 0.55
_MOMENTUM_MAX = 2.4

# Directional kinematics: velocity drives a trailing elongated wake and beam
# pulses; acceleration drives a second-order directional kick, prompt wave
# bursts, a stronger pump momentum kick and turning swirl (v x a).
_VELOCITY_REFERENCE = 1.4
_ACCEL_REFERENCE = 7.0
_ACCEL_SMOOTH = 10.0
_MOTION_WAKE = 0.085
_MOTION_STRETCH = 0.16
_MOTION_SQUEEZE = 0.06
_MOTION_DRAG = 0.035
_ACCEL_WARP_KICK = 0.11
_ACCEL_WARP_FOCUS = 0.17
_ACCEL_MOMENTUM_MAX = 2.2
_ACCEL_PUMP_BOOST = 0.45
_ACCEL_BURST_THRESHOLD = 0.16
_ACCEL_BURST_COOLDOWN = 0.14
_PULSE_BEAM_SHIFT = 0.085
_PULSE_BEAM_GAIN = 0.75
_TURN_TAU = 0.09
_ENERGY_ACCEL_RATE = 0.12
_ENERGY_ACCEL_CAP = 0.30

# Progressive interaction-time energy ramp.  ``charge`` builds while the
# pointer stays on the glyph and builds faster with pointer motion; it then
# feeds the well depth, pump, warp curvature, wavefronts, dispersion and glow.
# Each subsystem interpolates from a restrained baseline at charge zero to a
# noticeably higher ceiling at full interaction energy.
_ENERGY_RAMP_RATE = 0.24
_ENERGY_MOTION_RATE = 0.20
_ENERGY_MOTION_CAP = 0.55
_ENERGY_DECAY_RATE = 1.8
_ENERGY_MAP_BASELINE = 0.64
_ENERGY_MAP_CEILING = 1.25
_ENERGY_WELL_BASELINE = 0.82
_ENERGY_WELL_CEILING = 2.10
_ENERGY_PUMP_BASELINE = 0.78
_ENERGY_PUMP_CEILING = 2.15
_ENERGY_DISPERSION_BASELINE = 0.82
_ENERGY_DISPERSION_CEILING = 1.90

# Warp work-buffer resolution cap (per side, in pixels).  Larger glyph
# buffers are warped at this resolution and smoothly scaled back.  Capping at
# 448 trades some edge/fringe softness on the large New chat mark for a
# noticeably smaller remap/composite footprint, especially on HiDPI displays.
WARP_WORK_MAX = 448
# Render-time spectral dispersion toggle.  When False the glyph is resampled
# through the base coordinate map only: the chromatic band-alpha remaps and
# dispersion compositor are skipped.  Set True to restore the full prismatic
# fringe pipeline; the supporting maps and compositors remain intact.
SPECTRAL_DISPERSION_ENABLED = False
# The curvature field is smooth, so the coordinate map is evaluated on a
# smaller lattice and bilinearly upsampled before resampling the glyph.
# Lowered to 96 for speed; raise back to 128 to restore finer ripple detail.
WARP_MAP_RES = 96
# Pure-NumPy fallback work cap (smaller to stay within the 30 fps budget when
# OpenCV is not installed; chromatic resampling touches three maps).
WARP_NUMPY_WORK_MAX = 256

# Solver parameters.
_OMEGA0 = 4.0
_WELL_SIGMA = 0.34
_WELL_DEPTH = 9.0
_WALL = 6.0
_PUMP_RATE = 0.72
_PUMP_SIGMA = 0.265
_H = 2.0 / GRID_N

# Gently under-damped attack spring (visible overshoot) and lingering release.
# The softer attack lets the lens bloom in instead of snapping to full warp.
_HW_ATTACK_OMEGA = 12.0
_HW_ATTACK_ZETA = 0.62
_HW_RELEASE_OMEGA = 3.4
_HW_RELEASE_ZETA = 0.62
_HW_MAX = 1.18
_IDLE_RESET_S = 0.95
_SPIN_SCALE = 0.9
_DRAG_TAU = 0.85



def _smoothstep_array(start, end, value, out=None):
    t = np.subtract(value, start, out=out)
    t /= (end - start)
    np.clip(t, 0.0, 1.0, out=t)
    result = t * t
    t *= -2.0
    t += 3.0
    result *= t
    return result


_COARSE_LATTICE_CACHE = {}
_COARSE_LATTICE_LIMIT = 8


def _coarse_lattice(mres):
    """Return cached sampling geometry for an ``mres`` coordinate lattice.

    The warp map is evaluated on the same grid every frame; precomputing the
    lattice coordinates, bilinear indices and interpolation weights avoids
    rebuilding them for every paint tick.
    """
    mres = int(mres)
    cached = _COARSE_LATTICE_CACHE.get(mres)
    if cached is not None:
        return cached
    step = 2.0 / mres
    q1 = -1.0 + (np.arange(mres, dtype=np.float32) + 0.5) * step
    qx_1d = (q1 * BUFFER_WORLD_HALF).astype(np.float32)
    # Keep the axes as row/column views so geometry and wavefront fields
    # only allocate full 2-D arrays where x and y actually combine.
    qx = qx_1d[None, :]
    qy = qx_1d[:, None]

    gx = np.clip((qx + 1.0) * 0.5 * GRID_N - 0.5, 0.0, GRID_N - 1.0)
    gy = np.clip((qy + 1.0) * 0.5 * GRID_N - 0.5, 0.0, GRID_N - 1.0)
    gx = np.broadcast_to(gx, (mres, mres))
    gy = np.broadcast_to(gy, (mres, mres))
    ix0 = np.floor(gx).astype(np.int32)
    iy0 = np.floor(gy).astype(np.int32)
    ix1 = np.minimum(ix0 + 1, GRID_N - 1)
    iy1 = np.minimum(iy0 + 1, GRID_N - 1)
    tx = (gx - ix0).astype(np.float32)
    ty = (gy - iy0).astype(np.float32)
    w00 = ((1.0 - tx) * (1.0 - ty)).ravel()
    w10 = (tx * (1.0 - ty)).ravel()
    w01 = ((1.0 - tx) * ty).ravel()
    w11 = (tx * ty).ravel()
    idx00 = (iy0 * GRID_N + ix0).ravel()
    idx10 = (iy0 * GRID_N + ix1).ravel()
    idx01 = (iy1 * GRID_N + ix0).ravel()
    idx11 = (iy1 * GRID_N + ix1).ravel()
    sample_x = np.ascontiguousarray(gx, dtype=np.float32)
    sample_y = np.ascontiguousarray(gy, dtype=np.float32)
    unit = (np.arange(mres, dtype=np.float32) + np.float32(0.5)) / np.float32(mres)
    result = (
        qx, qy, idx00, idx10, idx01, idx11, w00, w10, w01, w11,
        sample_x, sample_y, unit,
    )
    if len(_COARSE_LATTICE_CACHE) >= _COARSE_LATTICE_LIMIT:
        _COARSE_LATTICE_CACHE.clear()
    _COARSE_LATTICE_CACHE[mres] = result
    return result


def _gradient_axis_x(values, spacing):
    out = np.empty_like(values)
    out[:, 0] = values[:, 1] - values[:, 0]
    out[:, -1] = values[:, -1] - values[:, -2]
    out[:, 1:-1] = (values[:, 2:] - values[:, :-2]) * np.float32(0.5)
    out *= spacing
    return out


def _gradient_axis_y(values, spacing):
    out = np.empty_like(values)
    out[0, :] = values[1, :] - values[0, :]
    out[-1, :] = values[-1, :] - values[-2, :]
    out[1:-1, :] = (values[2:, :] - values[:-2, :]) * np.float32(0.5)
    out *= spacing
    return out


def _stabilize_coordinate_map(src_x, src_y, mres, unit=None):
    """Bound ``src_x``/``src_y`` so the resampling map never folds over.

    Overlapping wavefront pulses, Bohmian shear, and curvature can combine to
    make the map locally invert (a negative Jacobian determinant), which shows
    up as torn, aliased shards in the warped glyph.  If the full displacement
    violates the allowed Jacobian range, uniformly contracting the
    displacement toward the identity lattice until the range holds keeps the
    map smooth and invertible.
    """
    if np is None:
        return src_x, src_y, 1.0
    mres = int(mres)
    if mres < 3:
        return src_x, src_y, 1.0
    if unit is None:
        q = (
            (np.arange(mres, dtype=np.float32) + np.float32(0.5))
            / np.float32(mres)
        )
    else:
        q = unit
    qx = q[None, :]
    qy = q[:, None]
    dx = src_x - qx
    dy = src_y - qy
    spacing = np.float32(mres)
    dxx = _gradient_axis_x(dx, spacing)
    dxy = _gradient_axis_y(dx, spacing)
    dyx = _gradient_axis_x(dy, spacing)
    dyy = _gradient_axis_y(dy, spacing)
    trace = dxx + dyy
    det_j = dxx * dyy - dxy * dyx

    det = 1.0 + trace + det_j
    if bool(
            np.all(det >= WARP_JACOBIAN_MIN)
            and np.all(det <= WARP_JACOBIAN_MAX)):
        return (
            np.ascontiguousarray(src_x, dtype=np.float32),
            np.ascontiguousarray(src_y, dtype=np.float32),
            1.0,
        )
    scratch = np.empty_like(trace)
    term = np.empty_like(trace)

    def valid(scale):
        np.multiply(trace, scale, out=scratch)
        np.add(scratch, 1.0, out=scratch)
        np.multiply(det_j, scale * scale, out=term)
        np.add(scratch, term, out=scratch)
        return bool(
            float(scratch.min()) >= WARP_JACOBIAN_MIN
            and float(scratch.max()) <= WARP_JACOBIAN_MAX
        )

    low = 0.0
    high = 1.0
    for _ in range(10):
        mid = 0.5 * (low + high)
        if valid(mid):
            low = mid
        else:
            high = mid
    if low <= 1e-4:
        fixed_x = np.ascontiguousarray(
            np.broadcast_to(qx, (mres, mres)), dtype=np.float32)
        fixed_y = np.ascontiguousarray(
            np.broadcast_to(qy, (mres, mres)), dtype=np.float32)
        return fixed_x, fixed_y, 0.0
    out_x = (qx + dx * np.float32(low)).astype(np.float32)
    out_y = (qy + dy * np.float32(low)).astype(np.float32)
    return out_x, out_y, float(low)


def _default_dispersion_palette(accent_bgr):
    """Return a neutral five-band palette around ``accent_bgr``.

    ``brain_mark`` supplies a full theme-aware palette during normal
    painting; this fallback keeps direct ``QuantumHoverWarp`` users (and
    headless tests) on the same luminance ladder instead of raw RGB fringes.
    """
    blue, green, red = (float(value) / 255.0 for value in accent_bgr)
    palette = []
    for position in _BAND_POSITIONS:
        if position < 0.0:
            factor = 1.0 - 0.38 * abs(position)
            color = (red * factor, green * factor, blue * factor)
        elif position > 0.0:
            amount = 0.38 * position
            color = (
                red + (1.0 - red) * amount,
                green + (1.0 - green) * amount,
                blue + (1.0 - blue) * amount,
            )
        else:
            color = (red, green, blue)
        palette.append(tuple(
            max(0.0, min(1.0, channel)) for channel in color))
    return tuple(palette)


class QuantumHoverWarp:
    """TDSE state and coordinate-warp parameters for one hovered glyph."""

    available = np is not None
    extent_scale = WARP_EXTENT_SCALE
    glyph_dispersion_scale = GLYPH_DISPERSION_SCALE
    bloom_dispersion_scale = BLOOM_DISPERSION_SCALE
    echo_dispersion_scale = ECHO_DISPERSION_SCALE

    def __init__(self, *, subtle=False):
        self._subtle = bool(subtle)
        self._scale = SUBTLE_SCALE if self._subtle else 1.0
        self._requested = False
        self._was_active = False
        self._target_x = 0.0
        self._target_y = 0.0
        self._well_x = 0.0
        self._well_y = 0.0
        self._prev_x = 0.0
        self._prev_y = 0.0
        self.hw = 0.0
        self._hw_vel = 0.0
        self.frame_drag = 0.0
        self.twist_signal = 0.0
        self.com_x = 0.0
        self.com_y = 0.0
        self.center_x = 0.0
        self.center_y = 0.0
        self.rho_peak = 0.0
        self.energy = 0.0
        self.unitary_norm = 1.0
        self.spin = 0.0
        self.lz = 0.0
        self._idle_time = 0.0
        self._reset_done = True
        self._sim_acc = 0.0
        self._sim_time = 0.0
        self._map_stamp = 0
        self._map_cache = None
        self._well_vx = 0.0
        self._well_vy = 0.0
        self._pulses = []
        self._pulse_timer = 0.0
        self._accel_burst_cd = 0.0
        self._well_ax = 0.0
        self._well_ay = 0.0
        self._motion_x = 0.0
        self._motion_y = 0.0
        self._accel_x = 0.0
        self._accel_y = 0.0
        self._motion_dir_x = 0.0
        self._motion_dir_y = 0.0
        self._accel_dir_x = 0.0
        self._accel_dir_y = 0.0
        self._motion_strength = 0.0
        self._accel_strength = 0.0
        self.turn_signal = 0.0
        self.charge = 0.0
        self._interaction_time = 0.0
        self._dwell_time = 0.0
        self.resonance_tier = 0
        self._resonance_level = 0.0
        self._orbital_flash = 0.0
        self._orbital_chirality = 1.0
        self._warp_maps_cache = None
        self._map_fold_scale = 1.0
        self.accretion_tier = 0
        self._accretion_level = 0.0
        self._accretion_flash = 0.0
        self._accretion_collapse = False
        self._accretion_collapse_level = 0.0
        self._accretion_collapse_time = 0.0
        self._separation_level = 0.0
        self._separation_collapse = False
        self._separation_collapse_level = 0.0
        self._separation_collapse_time = 0.0
        self._singularity_level = 0.0
        self._singularity_collapse = False
        self._singularity_collapse_level = 0.0
        self._singularity_collapse_time = 0.0
        self._rewinding = False
        self._rewind_time = 0.0
        self._rewind_duration = 0.0
        self._rewind_dwell_start = 0.0
        self._rewind_charge_start = 0.0
        self._disk_tilt = _ACCRETION_TILT_BASE
        self._disk_roll = 0.0
        self._disk_beam = 0.0
        # Accent hint and theme-derived spectral palette.  The fallback is a
        # neutral luminance triad; brain_mark overrides it with theme tokens.
        self._accent_bgr = (232, 232, 232)
        self._dispersion_palette_key = None
        self._dispersion_bgr_srgb = None
        self._dispersion_bgr_lin = None
        self._dispersion_factor_luts = None
        self._dispersion_anchor = None
        if self.available:
            self.set_dispersion_palette(
                _default_dispersion_palette(self._accent_bgr))
        if not self.available:
            return

        self.kinetic = 0.0
        coords = -1.0 + (np.arange(GRID_N, dtype=np.float64) + 0.5) * _H
        self._x = coords[None, :]
        self._y = coords[:, None]
        self._base_v = (
            0.5 * _OMEGA0 * _OMEGA0 * (self._x ** 2 + self._y ** 2)
            + _WALL * (
                np.abs(self._x) ** 10 + np.abs(self._y) ** 10)
        )

        # Kinetic phase e^{-i k² dt / 2} on the FFT grid.
        freq = np.fft.fftfreq(GRID_N, d=1.0 / GRID_N)
        k = math.pi * freq
        k2 = k[None, :] ** 2 + k[:, None] ** 2
        self._kinetic_phase = np.exp(-0.5j * k2 * DT)

        ground = math.sqrt(_OMEGA0 / math.pi) * np.exp(
            -0.5 * _OMEGA0 * (self._x ** 2 + self._y ** 2))
        ground = ground * math.sqrt(
            (GRID_N * GRID_N * 0.25) / np.sum(np.abs(ground) ** 2))
        self._rest = ground.astype(np.complex128)
        self._psi = self._rest.copy()
        self._rho = np.abs(self._psi) ** 2
        self._rho_s = self._rho.copy()
        self._flow_x = np.zeros_like(self._rho)
        self._flow_y = np.zeros_like(self._rho)
        self._flow_x_sat = self._flow_x
        self._flow_y_sat = self._flow_y
        self._curvature_s = np.zeros_like(self._rho)
        self._compute(self._well_x, self._well_y, 0.0)

    # -- public state -----------------------------------------------------

    @property
    def active(self):
        return self.available and (
            self.hw > WARP_SNAP or self._accretion_level > 0.001
            or self._separation_level > 0.001
            or self._singularity_level > 0.001)

    @property
    def should_animate(self):
        return self.available and (
            self._requested or self.hw > 0.001
            or self._accretion_level > 0.001
            or self._separation_level > 0.001
            or self._singularity_level > 0.001 or not self._reset_done)

    @property
    def hover_weight(self):
        return self.hw

    @property
    def interaction_time(self):
        return self._interaction_time

    @property
    def energy_charge(self):
        return max(0.0, min(1.0, self.charge))

    @property
    def resonance_level(self):
        return max(0.0, min(1.0, self._resonance_level))

    @property
    def orbital_tier(self):
        return self.resonance_tier

    @property
    def orbital_flash(self):
        return max(0.0, min(1.0, self._orbital_flash))

    @property
    def accretion_level(self):
        return max(0.0, min(1.0, self._accretion_level))

    @property
    def separation_level(self):
        return max(0.0, min(1.0, self._separation_level))

    @property
    def separation_active(self):
        return self._separation_level > 0.001

    @property
    def singularity_level(self):
        return max(0.0, min(1.0, self._singularity_level))

    @property
    def singularity_active(self):
        return self._singularity_level > 0.001

    @property
    def energy_stage(self):
        """Return the active macro energy stage (0 idle, 1, 2 or 3).

        Energy I is the full-quantum orbital ladder plus pinch-off separation;
        Energy II adds the gravitational pull handoff; Energy III adds the
        singularity lens and final strong condensation.
        """
        if not self.available:
            return 0
        scale = (
            _ACCRETION_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        if self._singularity_level > 0.001:
            return _ENERGY_STAGE_SINGULARITY
        if self._requested and (
                self._dwell_time >= _SINGULARITY_PHASE_START * scale):
            return _ENERGY_STAGE_SINGULARITY
        if self._accretion_level > 0.001:
            return _ENERGY_STAGE_GRAVITY
        if self._requested and (
                self._dwell_time >= _GRAVITY_PHASE_START * scale):
            return _ENERGY_STAGE_GRAVITY
        if not self._requested and not self.should_animate:
            return 0
        return _ENERGY_STAGE_QUANTUM

    @property
    def gravitational_pull(self):
        """Return the active gravitational-pull strength (0..1)."""
        return max(self.accretion_level, self.separation_level)

    @property
    def accretion_flash(self):
        return max(0.0, min(1.0, self._accretion_flash))

    @property
    def accretion_complete(self):
        return bool(
            self.accretion_tier >= len(_ACCRETION_STAGE_TIMES)
            and self._accretion_level >= 0.999)

    @property
    def accretion_collapsing(self):
        return bool(self._accretion_collapse)

    @property
    def accretion_release_progress(self):
        if not self._accretion_collapse:
            return 1.0
        return max(0.0, min(
            1.0, self._accretion_collapse_time / _ACCRETION_COLLAPSE_DURATION))

    @property
    def disk_tilt(self):
        return max(0.0, min(1.0, self._disk_tilt))

    @property
    def disk_roll(self):
        return self._disk_roll

    @property
    def disk_beam(self):
        return self._disk_beam

    @property
    def disk_pointer(self):
        inv_half = 1.0 / BUFFER_WORLD_HALF
        return (self._well_x * inv_half, self._well_y * inv_half)

    @property
    def simulation_time(self):
        return self._sim_time

    @property
    def motion_direction(self):
        return (self._motion_dir_x, self._motion_dir_y)

    @property
    def acceleration_direction(self):
        return (self._accel_dir_x, self._accel_dir_y)

    @property
    def motion_magnitude(self):
        return self._motion_strength

    @property
    def acceleration_magnitude(self):
        return self._accel_strength

    @property
    def detail_level(self):
        return max(0.0, min(1.0, self.hw / 0.85)) if self.active else 0.0

    @property
    def glow_level(self):
        if not self.active:
            return 0.0
        surge = max(0.0, min(1.0, (self.rho_peak * 4.0 - 5.2) / 5.0))
        excitation = max(0.0, min(1.0, (self.kinetic - 3.9) / 7.0))
        spin_surge = min(
            1.0, abs(self.lz) * 2.2 + abs(self.frame_drag) * 0.45)
        charge = self.energy_charge
        resonance = self.resonance_level
        resonance_flash = self.orbital_flash
        accretion = self.accretion_level
        accretion_flash = self.accretion_flash
        gesture = min(
            1.0, 0.60 * self._accel_strength
            + 0.35 * self._motion_strength
            + 0.50 * abs(self.turn_signal))
        beat = 0.86 + 0.14 * math.sin(
            self._sim_time * 7.4 + self.center_x * 3.0
            + self.center_y * 2.0)
        separation = self.separation_level
        singularity = self.singularity_level
        level = (
            0.30 + 0.18 * surge + 0.10 * excitation
            + 0.08 * spin_surge + 0.60 * charge + 0.07 * gesture
            + self._scale * (
                0.16 * resonance + 0.10 * resonance_flash
                + 0.12 * separation)
            + 0.45 * accretion + 0.25 * accretion_flash
            + 0.32 * singularity)
        return max(0.0, min(1.0, self.hw * level * beat))

    @property
    def warp_gain(self):
        if not self.available:
            return 1.0
        dens_c = self._sample(self._rho_s, self.center_x, self.center_y) * 4.0
        qm = max(-1.0, min(9.0, dens_c - 1.0))
        k = max(-0.16, min(
            0.90,
            WARP_POWER * self._scale * self.hw
            + DENSITY_COUPLING * QUANTUM_COUPLING * self._scale * qm * self.hw,
        ))
        return 1.0 / (1.0 - k)

    # -- input ------------------------------------------------------------

    def set_pointer(self, x, y, hovered):
        """Record the pointer position in world units and hover state."""
        self._target_x = float(x)
        self._target_y = float(y)
        self._requested = bool(hovered)

    def clear_hover(self):
        self._requested = False

    def set_subtle(self, subtle):
        subtle = bool(subtle)
        if subtle != self._subtle:
            self._map_cache = None
        self._subtle = subtle
        self._scale = SUBTLE_SCALE if self._subtle else 1.0

    def set_accent(self, qcolor):
        """Remember the accent hint and refresh the neutral fallback palette."""
        accent_bgr = (qcolor.blue(), qcolor.green(), qcolor.red())
        if accent_bgr != self._accent_bgr:
            self._accent_bgr = accent_bgr
            self.set_dispersion_palette(
                _default_dispersion_palette(accent_bgr))

    def set_dispersion_palette(self, palette):
        """Set the five wavelength colours (short to long, RGB floats 0..1).

        ``brain_mark`` derives these from the active theme's accent tokens so
        dispersion stays within the theme rather than introducing raw RGB
        primaries.  Colours are cached as both display and linear-light BGR.
        """
        try:
            colors = tuple(
                (float(band[0]), float(band[1]), float(band[2]))
                for band in palette
            )
        except (TypeError, IndexError, ValueError):
            return
        if len(colors) != len(_BAND_POSITIONS):
            return
        if colors == self._dispersion_palette_key:
            return
        self._dispersion_palette_key = colors
        if np is None:
            return
        rgb = np.clip(np.asarray(colors, dtype=np.float32), 0.0, 1.0)
        bgr = np.ascontiguousarray(rgb[:, ::-1])
        self._dispersion_bgr_srgb = bgr
        # Gamma-2 approximation of linear light is fast and sufficient for
        # mixing closely related theme bands.
        self._dispersion_bgr_lin = bgr * bgr
        # Build a smooth 255-position theme ramp.  A moment lookup then maps
        # per-pixel spectral balance to a relative colour factor in O(1).
        levels = np.linspace(-1.0, 1.0, 255, dtype=np.float32)
        positions = np.asarray(_BAND_POSITIONS, dtype=np.float32)
        ramp_lin = np.empty((255, 3), dtype=np.float32)
        for channel in range(3):
            ramp_lin[:, channel] = np.interp(
                levels, positions, self._dispersion_bgr_lin[:, channel])
        ramp_srgb = np.sqrt(np.clip(ramp_lin, 0.0, 1.0)).astype(np.float32)
        anchor = ramp_srgb[127].copy()
        factors = np.clip(
            ramp_srgb / np.maximum(anchor[None, :], 1e-4),
            0.0, 2.5).astype(np.float32)
        padded = np.empty((256, 3), dtype=np.float32)
        padded[:255] = factors
        padded[255] = factors[-1]
        luts = []
        for channel in range(3):
            lut = np.ascontiguousarray(
                padded[:, channel].reshape(1, 256), dtype=np.float32)
            luts.append(lut)
        self._dispersion_factor_luts = tuple(luts)
        self._dispersion_anchor = anchor

    def reset(self):
        """Return to the stationary harmonic ground state and idle state."""
        self._requested = False
        self._was_active = False
        self.hw = 0.0
        self._hw_vel = 0.0
        self.frame_drag = 0.0
        self.twist_signal = 0.0
        self._idle_time = 0.0
        self._reset_done = True
        self._sim_acc = 0.0
        self._well_vx = 0.0
        self._well_vy = 0.0
        self._well_ax = 0.0
        self._well_ay = 0.0
        self._motion_x = 0.0
        self._motion_y = 0.0
        self._accel_x = 0.0
        self._accel_y = 0.0
        self._motion_dir_x = 0.0
        self._motion_dir_y = 0.0
        self._accel_dir_x = 0.0
        self._accel_dir_y = 0.0
        self._motion_strength = 0.0
        self._accel_strength = 0.0
        self.turn_signal = 0.0
        self._pulses = []
        self._pulse_timer = 0.0
        self._accel_burst_cd = 0.0
        self.charge = 0.0
        self._interaction_time = 0.0
        self._dwell_time = 0.0
        self.resonance_tier = 0
        self._resonance_level = 0.0
        self._orbital_flash = 0.0
        self._orbital_chirality = 1.0
        self.accretion_tier = 0
        self._accretion_level = 0.0
        self._accretion_flash = 0.0
        self._accretion_collapse = False
        self._accretion_collapse_level = 0.0
        self._accretion_collapse_time = 0.0
        self._separation_level = 0.0
        self._separation_collapse = False
        self._separation_collapse_level = 0.0
        self._separation_collapse_time = 0.0
        self._singularity_level = 0.0
        self._singularity_collapse = False
        self._singularity_collapse_level = 0.0
        self._singularity_collapse_time = 0.0
        self._rewinding = False
        self._rewind_time = 0.0
        self._rewind_duration = 0.0
        self._rewind_dwell_start = 0.0
        self._rewind_charge_start = 0.0
        self._disk_tilt = _ACCRETION_TILT_BASE
        self._disk_roll = 0.0
        self._disk_beam = 0.0
        self._warp_maps_cache = None
        self._map_fold_scale = 1.0
        self._map_stamp += 1
        self._map_cache = None
        if not self.available:
            return
        self._psi = self._rest.copy()
        self._compute(self._well_x, self._well_y, 0.0)
        self._map_stamp += 1

    def _snap_to_rest(self):
        self._psi = self._rest.copy()
        self.hw = 0.0
        self._hw_vel = 0.0
        self.frame_drag = 0.0
        self.twist_signal = 0.0
        self._sim_acc = 0.0
        self._well_vx = 0.0
        self._well_vy = 0.0
        self._well_ax = 0.0
        self._well_ay = 0.0
        self._motion_x = 0.0
        self._motion_y = 0.0
        self._accel_x = 0.0
        self._accel_y = 0.0
        self._motion_dir_x = 0.0
        self._motion_dir_y = 0.0
        self._accel_dir_x = 0.0
        self._accel_dir_y = 0.0
        self._motion_strength = 0.0
        self._accel_strength = 0.0
        self.turn_signal = 0.0
        self._pulses = []
        self._pulse_timer = 0.0
        self._accel_burst_cd = 0.0
        self.charge = 0.0
        self._interaction_time = 0.0
        self._dwell_time = 0.0
        self.resonance_tier = 0
        self._resonance_level = 0.0
        self._orbital_flash = 0.0
        self._orbital_chirality = 1.0
        self.accretion_tier = 0
        self._accretion_level = 0.0
        self._accretion_flash = 0.0
        self._accretion_collapse = False
        self._accretion_collapse_level = 0.0
        self._accretion_collapse_time = 0.0
        self._separation_level = 0.0
        self._separation_collapse = False
        self._separation_collapse_level = 0.0
        self._separation_collapse_time = 0.0
        self._singularity_level = 0.0
        self._singularity_collapse = False
        self._singularity_collapse_level = 0.0
        self._singularity_collapse_time = 0.0
        self._rewinding = False
        self._rewind_time = 0.0
        self._rewind_duration = 0.0
        self._rewind_dwell_start = 0.0
        self._rewind_charge_start = 0.0
        self._disk_tilt = _ACCRETION_TILT_BASE
        self._disk_roll = 0.0
        self._disk_beam = 0.0
        self._warp_maps_cache = None
        self._map_fold_scale = 1.0
        self._compute(self._well_x, self._well_y, 0.0)
        self._map_stamp += 1

    # -- simulation -------------------------------------------------------

    def _begin_rewind(self):
        """Start rewinding the interaction clock from the current dwell."""
        start = max(0.0, float(self._dwell_time))
        self._rewinding = True
        self._rewind_time = 0.0
        self._rewind_dwell_start = start
        self._rewind_charge_start = max(0.0, float(self.charge))
        self._rewind_duration = max(
            _REWIND_MIN_DURATION,
            min(_REWIND_MAX_DURATION, start / _REWIND_SPEED),
        )
        if self._accretion_level > 0.001:
            self._accretion_collapse = True
            self._accretion_collapse_level = self._accretion_level
            self._accretion_collapse_time = 0.0
        if self._separation_level > 0.001:
            self._separation_collapse = True
            self._separation_collapse_level = self._separation_level
            self._separation_collapse_time = 0.0
        if self._singularity_level > 0.001:
            self._singularity_collapse = True
            self._singularity_collapse_level = self._singularity_level
            self._singularity_collapse_time = 0.0

    def _rewind_progress(self):
        if not self._rewinding or self._rewind_duration <= 0.0:
            return 1.0
        return max(0.0, min(
            1.0, self._rewind_time / self._rewind_duration))

    def _virtual_dwell(self):
        if not self._rewinding:
            return max(0.0, float(self._dwell_time))
        return max(
            0.0,
            self._rewind_dwell_start * (1.0 - self._rewind_progress()),
        )

    def _accretion_level_for_dwell(self, dwell):
        threshold_scale = (
            _ACCRETION_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        ramp = _ACCRETION_STAGE_RAMP * (
            _ACCRETION_SUBTLE_RAMP_SCALE if self._subtle else 1.0)
        target = 0.0
        previous = 0.0
        for threshold, level in zip(
                _ACCRETION_STAGE_TIMES, _ACCRETION_STAGE_LEVELS,
                strict=True):
            start = threshold * threshold_scale
            if dwell >= start:
                t = min(1.0, max(
                    0.0, (dwell - start) / max(ramp, 1e-6)))
                eased = t * t * (3.0 - 2.0 * t)
                target = previous + (level - previous) * eased
            previous = level
        return target

    def _singularity_level_for_dwell(self, dwell):
        scale = (
            _ACCRETION_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        start = _SINGULARITY_PHASE_START * scale
        full = _SINGULARITY_FULL_TIME * scale
        t = max(0.0, min(1.0, (dwell - start) / max(full - start, 1e-6)))
        return t * t * (3.0 - 2.0 * t)

    def _update_rewind_clock(self, active, dt):
        if active:
            if self._rewinding:
                self._rewinding = False
                self._rewind_time = 0.0
                self._rewind_duration = 0.0
            return
        if self._was_active:
            self._begin_rewind()
        if self._rewinding:
            self._rewind_time = min(
                self._rewind_duration, self._rewind_time + dt)

    def _finish_rewind_frame(self):
        if not (self._rewinding
                and self._rewind_time >= self._rewind_duration):
            return
        self._rewinding = False
        self._rewind_time = 0.0
        self._rewind_duration = 0.0
        self._rewind_dwell_start = 0.0
        self._rewind_charge_start = 0.0
        self._dwell_time = 0.0
        self._interaction_time = 0.0
        self.charge = 0.0
        self.resonance_tier = 0
        self.accretion_tier = 0
        self._accretion_collapse = False
        self._separation_collapse = False
        self._singularity_collapse = False

    def _advance_charge(self, active, speed, dt):
        if active:
            self._interaction_time += dt
            rate = (
                _ENERGY_RAMP_RATE
                + min(_ENERGY_MOTION_CAP, speed * _ENERGY_MOTION_RATE)
                + min(
                    _ENERGY_ACCEL_CAP,
                    self._accel_strength * _ENERGY_ACCEL_RATE))
            self.charge += (
                (1.0 - self.charge) * (1.0 - math.exp(-dt * rate)))
            self.charge = min(1.0, max(0.0, self.charge))
        elif self._rewinding:
            dwell = self._virtual_dwell()
            self._interaction_time = dwell
            if self._rewind_dwell_start > 1e-6:
                self.charge = self._rewind_charge_start * (
                    dwell / self._rewind_dwell_start)
            else:
                self.charge = 0.0
            if self.charge < 0.0005:
                self.charge = 0.0
        else:
            self.charge *= math.exp(-dt * _ENERGY_DECAY_RATE)
            if self.charge < 0.0005:
                self.charge = 0.0

    def advance(self, dt):
        """Advance hover envelopes, frame dragging and the TDSE by ``dt``."""
        if not self.available:
            return
        dt = max(0.0, min(0.08, float(dt)))
        if dt <= 0.0:
            return
        active = self._requested
        self._update_rewind_clock(active, dt)
        snapped = False
        if active and not self._was_active:
            self._well_x = self._target_x
            self._well_y = self._target_y
            self._prev_x = self._well_x
            self._prev_y = self._well_y
            self._idle_time = 0.0
            self._reset_done = False
            snapped = True
        elif active:
            k = 1.0 - math.exp(-dt * 17.0)
            self._well_x += (self._target_x - self._well_x) * k
            self._well_y += (self._target_y - self._well_y) * k

        drag_target = 0.0
        raw_vx = 0.0
        raw_vy = 0.0
        if active and not snapped:
            raw_vx = (self._well_x - self._prev_x) / dt
            raw_vy = (self._well_y - self._prev_y) / dt
            denom = self._well_x ** 2 + self._well_y ** 2 + 0.16
            omega = (self._well_x * raw_vy - self._well_y * raw_vx) / denom
            drag_target = math.tanh(omega * _DRAG_TAU)
        if not snapped:
            self._prev_x = self._well_x
            self._prev_y = self._well_y
        else:
            self._well_vx = 0.0
            self._well_vy = 0.0
            self._well_ax = 0.0
            self._well_ay = 0.0
        prev_vx = self._well_vx
        prev_vy = self._well_vy
        vel_alpha = 1.0 - math.exp(-dt * 11.0)
        new_vx = prev_vx + (raw_vx - prev_vx) * vel_alpha
        new_vy = prev_vy + (raw_vy - prev_vy) * vel_alpha
        if active and not snapped:
            raw_ax = (new_vx - prev_vx) / dt
            raw_ay = (new_vy - prev_vy) / dt
        else:
            raw_ax = 0.0
            raw_ay = 0.0
        self._well_vx = new_vx
        self._well_vy = new_vy
        acc_alpha = 1.0 - math.exp(-dt * _ACCEL_SMOOTH)
        self._well_ax += (raw_ax - self._well_ax) * acc_alpha
        self._well_ay += (raw_ay - self._well_ay) * acc_alpha
        if not active and abs(self._well_ax) < 0.004:
            self._well_ax = 0.0
        if not active and abs(self._well_ay) < 0.004:
            self._well_ay = 0.0
        self._update_direction_signals()

        cross = (
            self._well_vx * self._well_ay
            - self._well_vy * self._well_ax)
        turn_target = math.tanh(cross * _TURN_TAU)
        turn_alpha = 1.0 - math.exp(-dt * 7.0)
        self.turn_signal += (turn_target - self.turn_signal) * turn_alpha
        if not active and abs(self.turn_signal) < 0.0005:
            self.turn_signal = 0.0

        drag_alpha = 1.0 - math.exp(-dt * (5.2 if active else 2.8))
        self.frame_drag += (drag_target - self.frame_drag) * drag_alpha
        if not active and abs(self.frame_drag) < 0.0005:
            self.frame_drag = 0.0
        self._accel_burst_cd = max(0.0, self._accel_burst_cd - dt)

        if snapped:
            self._pulses = []
            self._pulse_timer = 0.0
            self._emit_pulse(0.68)

        self._advance_hover_weight(active, dt)

        speed = math.hypot(self._well_vx, self._well_vy)
        self._advance_charge(active, speed, dt)
        self._advance_resonance(active, dt)
        self._advance_accretion(active, dt)
        self._advance_separation(active, dt)
        self._advance_singularity(active, dt)
        self._finish_rewind_frame()
        self._was_active = active

        if active or self.hw > 0.001:
            self._sim_acc += dt
            steps = 0
            # The potential and pump envelope are constant for every substep
            # of one tick; prepare them once instead of recomputing full-grid
            # exponentials on each of the (up to ten) solver steps.
            half_phase = None
            pump_amp_g = None
            if self._sim_acc >= DT:
                half_phase = self._step_half_phase(
                    self._well_x, self._well_y, self.hw)
                if active and self.hw > 0.02:
                    pump_amp_g = self._pump_amp_g(
                        self._well_x, self._well_y, active, self.hw, speed)
            while self._sim_acc >= DT and steps < MAX_STEPS_PER_TICK:
                self._step(
                    self._well_x, self._well_y, active, self.hw,
                    half_phase=half_phase, pump_amp_g=pump_amp_g)
                self._sim_acc -= DT
                self._sim_time += DT
                steps += 1
            if self._sim_acc > DT * MAX_STEPS_PER_TICK:
                self._sim_acc = 0.0
            if self._pulses:
                cutoff = self._sim_time - _PULSE_LIFE
                self._pulses = [
                    pulse for pulse in self._pulses if pulse[2] > cutoff]
            self._compute(self._well_x, self._well_y, self.hw)
            if active:
                self._pulse_timer += dt * (
                    1.0 + min(2.2, speed * 0.85) + 0.9 * self.charge
                    + min(1.8, self._accel_strength * 1.6)
                    + 0.65 * self._accretion_level)
                if self._pulse_timer >= _PULSE_INTERVAL:
                    self._pulse_timer -= _PULSE_INTERVAL
                    strength = (
                        0.58 + 0.42 * min(1.0, speed * 0.60)
                        + 0.16 * self.charge
                        + 0.28 * self._accel_strength
                        + 0.22 * self._accretion_level)
                    pulse_dir_x = 0.0
                    pulse_dir_y = 0.0
                    pulse_bias = 0.0
                    if self._accel_strength > 0.05:
                        pulse_dir_x = self._accel_dir_x
                        pulse_dir_y = self._accel_dir_y
                        pulse_bias = self._accel_strength
                    elif self._motion_strength > 0.05:
                        pulse_dir_x = self._motion_dir_x
                        pulse_dir_y = self._motion_dir_y
                        pulse_bias = self._motion_strength * 0.75
                    self._emit_pulse(
                        strength, pulse_dir_x, pulse_dir_y, pulse_bias)
                if (self._accel_strength > _ACCEL_BURST_THRESHOLD
                        and self._accel_burst_cd <= 0.0):
                    self._emit_pulse(
                        0.72 + 0.35 * self._accel_strength,
                        self._accel_dir_x, self._accel_dir_y,
                        min(1.0, 0.45 + 0.55 * self._accel_strength))
                    self._accel_burst_cd = _ACCEL_BURST_COOLDOWN

        follow = CENTER_FOLLOW * max(0.0, min(1.0, self.hw * 1.25))
        self.center_x = self._well_x * (1.0 - follow) + self.com_x * follow
        self.center_y = self._well_y * (1.0 - follow) + self.com_y * follow
        self.twist_signal = max(-1.8, min(
            1.8, self.frame_drag * 0.95 + self.spin * 0.9
            + self.turn_signal * 0.85))
        self._map_stamp += 1

    def _advance_resonance(self, active, dt):
        """Climb the dwell-driven orbital ladder and emit its wavefronts."""
        leaving = self._was_active and not active
        if active:
            self._dwell_time += dt
            threshold_scale = (
                _ORBITAL_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
            target_tier = 0
            for threshold in _ORBITAL_TIER_THRESHOLDS:
                if self._dwell_time >= threshold * threshold_scale:
                    target_tier += 1
            while self.resonance_tier < target_tier:
                self.resonance_tier += 1
                self._excite_orbital(self.resonance_tier)
                tier_strength = 0.96 + 0.18 * self.resonance_tier
                self._emit_pulse(tier_strength)
                self._orbital_flash = 1.0
        elif self._rewinding:
            if leaving and self.resonance_tier > 0:
                collapse = (
                    (0.88 + 0.22 * self.resonance_tier)
                    * (0.70 + 0.30 * self.resonance_level))
                self._emit_pulse(collapse)
                self._orbital_flash = max(self._orbital_flash, 0.90)
            dwell = self._virtual_dwell()
            self._dwell_time = dwell
            threshold_scale = (
                _ORBITAL_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
            target_tier = 0
            for threshold in _ORBITAL_TIER_THRESHOLDS:
                if dwell >= threshold * threshold_scale:
                    target_tier += 1
            self.resonance_tier = min(self.resonance_tier, target_tier)
        else:
            if leaving and self.resonance_tier > 0:
                collapse = (
                    (0.88 + 0.22 * self.resonance_tier)
                    * (0.70 + 0.30 * self.resonance_level))
                self._emit_pulse(collapse)
                self._orbital_flash = max(self._orbital_flash, 0.90)
            self._dwell_time = 0.0
            self.resonance_tier = 0

        target = self.resonance_tier / float(len(_ORBITAL_TIER_THRESHOLDS))
        rate = (
            _ORBITAL_ATTACK_RATE
            if target > self._resonance_level
            else _ORBITAL_RELEASE_RATE)
        self._resonance_level += (
            (target - self._resonance_level)
            * (1.0 - math.exp(-dt * rate)))
        if abs(self._resonance_level - target) < 0.0005:
            self._resonance_level = target
        self._orbital_flash *= math.exp(-dt * _ORBITAL_FLASH_DECAY)
        if self._orbital_flash < 0.001:
            self._orbital_flash = 0.0

    def _advance_hover_weight(self, active, dt):
        """Spring the hover weight and manage idle reset timing.

        While an accretion disk is collapsing, keep a decaying lens floor so
        the quantum warp stays on the disk until it has converged back into
        the brain glyph.
        """
        if active:
            target = 1.0
        elif self._rewinding:
            energy = max(
                self._accretion_level,
                self._separation_level,
                self._singularity_level,
            )
            target = min(0.92, 0.92 * energy)
        elif self._accretion_level > 0.0:
            target = min(0.92, 0.92 * self._accretion_level)
        else:
            target = 0.0
        omega = _HW_ATTACK_OMEGA if active else _HW_RELEASE_OMEGA
        zeta = _HW_ATTACK_ZETA if active else _HW_RELEASE_ZETA
        substeps = max(1, math.ceil(dt / 0.015))
        hdt = dt / substeps
        for _ in range(substeps):
            accel = (
                omega * omega * (target - self.hw)
                - 2.0 * zeta * omega * self._hw_vel
            )
            self._hw_vel += accel * hdt
            self.hw += self._hw_vel * hdt
            if active:
                if self.hw > _HW_MAX:
                    self.hw = _HW_MAX
                    self._hw_vel = min(0.0, self._hw_vel)
            elif self.hw <= 0.0:
                self.hw = 0.0
                self._hw_vel = 0.0
                break
        if not active and self.hw < 0.001:
            self.hw = 0.0
            self._hw_vel = 0.0

        if not active:
            self._idle_time += dt
            if (self._idle_time > _IDLE_RESET_S and self.hw < 0.035
                    and self._accretion_level <= 0.0
                    and not self._rewinding
                    and not self._reset_done):
                self._snap_to_rest()
                self._reset_done = True
        else:
            self._idle_time = 0.0
            self._reset_done = False

    def _advance_accretion(self, active, dt):
        """Extend the energy ramp into the long-dwell accretion-disk form.

        Each accretion scale ramps smoothly; on release the same virtual
        interaction clock runs backwards so the higher scales unwind first
        instead of collapsing every level at once.
        """
        threshold_scale = (
            _ACCRETION_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        leaving = self._was_active and not active
        if active:
            self._accretion_collapse = False
            self._accretion_collapse_time = 0.0
            self._accretion_collapse_level = 0.0
            target_tier = 0
            for threshold in _ACCRETION_STAGE_TIMES:
                if self._dwell_time >= threshold * threshold_scale:
                    target_tier += 1
            while self.accretion_tier < target_tier:
                self.accretion_tier += 1
                self._accretion_flash = 1.0
                self._emit_pulse(
                    1.25 + 0.22 * self.accretion_tier)
            target = self._accretion_level_for_dwell(self._dwell_time)
            if target >= self._accretion_level:
                self._accretion_level = target
            else:
                # Re-entering during a collapse, or a policy change, eases the
                # level down rather than snapping.
                self._accretion_level = max(
                    0.0,
                    self._accretion_level - dt / _ACCRETION_COLLAPSE_DURATION,
                )
        elif self._rewinding:
            if leaving and self._accretion_level > 0.0:
                self._accretion_collapse = True
                self._accretion_collapse_time = 0.0
                self._accretion_collapse_level = self._accretion_level
            dwell = self._virtual_dwell()
            target = self._accretion_level_for_dwell(dwell)
            self._accretion_level = target
            target_tier = 0
            for threshold in _ACCRETION_STAGE_TIMES:
                if dwell >= threshold * threshold_scale:
                    target_tier += 1
            self.accretion_tier = min(self.accretion_tier, target_tier)
            if self._accretion_collapse:
                self._accretion_collapse_time = self._rewind_time
                if target <= 0.0005:
                    self._accretion_collapse_time = 0.0
                    self._accretion_collapse_level = 0.0
                    self._accretion_level = 0.0
                    self._accretion_collapse = False
        else:
            if leaving and self._accretion_level > 0.0:
                self._accretion_collapse = True
                self._accretion_collapse_time = 0.0
                self._accretion_collapse_level = self._accretion_level
                self.accretion_tier = 0
            if self._accretion_collapse:
                self._accretion_collapse_time = min(
                    _ACCRETION_COLLAPSE_DURATION,
                    self._accretion_collapse_time + dt,
                )
                t = (
                    self._accretion_collapse_time
                    / _ACCRETION_COLLAPSE_DURATION
                )
                ease = t * t * (3.0 - 2.0 * t)
                self._accretion_level = (
                    self._accretion_collapse_level * (1.0 - ease))
                if self._accretion_collapse_time >= _ACCRETION_COLLAPSE_DURATION:
                    self._accretion_level = 0.0
                    self._accretion_collapse = False
                    self._accretion_collapse_level = 0.0
        self._accretion_flash *= math.exp(-dt * _ACCRETION_FLASH_DECAY)
        if self._accretion_flash < 0.001:
            self._accretion_flash = 0.0
        if active or self._accretion_level > 0.0 or self._rewinding:
            self._advance_disk_motion(dt)

    def _advance_separation(self, active, dt):
        """Open the geometric pinch-offs after the final energy tier."""
        leaving = self._was_active and not active
        if active:
            target = (
                1.0 if self.resonance_tier >= _SEPARATION_TIER else 0.0)
            rate = (
                _SEPARATION_ATTACK_RATE
                if target > self._separation_level
                else _SEPARATION_RELEASE_RATE)
            self._separation_level += (
                (target - self._separation_level)
                * (1.0 - math.exp(-dt * rate)))
            if abs(self._separation_level - target) < 0.0005:
                self._separation_level = target
            self._separation_collapse = False
            self._separation_collapse_time = 0.0
            self._separation_collapse_level = 0.0
            return

        if self._rewinding:
            if leaving and self._separation_level > 0.001:
                self._separation_collapse = True
                self._separation_collapse_level = self._separation_level
                self._separation_collapse_time = 0.0
            dwell = self._virtual_dwell()
            scale = (
                _ORBITAL_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
            threshold = _ORBITAL_TIER_THRESHOLDS[-1] * scale
            if dwell > threshold:
                target = 1.0 - math.exp(
                    -_SEPARATION_ATTACK_RATE * (dwell - threshold))
            else:
                target = 0.0
            self._separation_level = max(0.0, min(1.0, target))
            if self._separation_collapse:
                self._separation_collapse_time = self._rewind_time
                if self._separation_level <= 0.0005:
                    self._separation_level = 0.0
                    self._separation_collapse = False
                    self._separation_collapse_level = 0.0
            return

        if leaving and self._separation_level > 0.001:
            self._separation_collapse = True
            self._separation_collapse_level = self._separation_level
            self._separation_collapse_time = 0.0

        if self._separation_collapse:
            collapsible = bool(
                self._accretion_collapse
                or self._accretion_collapse_level > 0.0
                or self._accretion_level > 0.001)
            duration = (
                _ACCRETION_COLLAPSE_DURATION
                if collapsible else _SEPARATION_RELEASE_DURATION)
            self._separation_collapse_time = min(
                duration, self._separation_collapse_time + dt)
            t = self._separation_collapse_time / max(duration, 1e-6)
            ease = t * t * (3.0 - 2.0 * t)
            self._separation_level = (
                self._separation_collapse_level * (1.0 - ease))
            if self._separation_collapse_time >= duration:
                self._separation_level = 0.0
                self._separation_collapse = False
                self._separation_collapse_level = 0.0
        else:
            self._separation_level *= math.exp(
                -dt * _SEPARATION_RELEASE_RATE)
            if self._separation_level < 0.0005:
                self._separation_level = 0.0

    def _advance_singularity(self, active, dt):
        """Ramp the Energy III singularity lens after the gravity handoff."""
        leaving = self._was_active and not active
        if active:
            target = self._singularity_level_for_dwell(self._dwell_time)
            if target >= self._singularity_level:
                self._singularity_level = target
            else:
                self._singularity_level += (
                    (target - self._singularity_level)
                    * (1.0 - math.exp(-dt * 1.5)))
            self._singularity_collapse = False
            self._singularity_collapse_time = 0.0
            self._singularity_collapse_level = 0.0
            return

        if self._rewinding:
            if leaving and self._singularity_level > 0.001:
                self._singularity_collapse = True
                self._singularity_collapse_level = self._singularity_level
                self._singularity_collapse_time = 0.0
            target = self._singularity_level_for_dwell(self._virtual_dwell())
            self._singularity_level = target
            if self._singularity_collapse:
                self._singularity_collapse_time = self._rewind_time
                if self._singularity_level <= 0.0005:
                    self._singularity_level = 0.0
                    self._singularity_collapse = False
                    self._singularity_collapse_level = 0.0
            return

        if leaving and self._singularity_level > 0.001:
            self._singularity_collapse = True
            self._singularity_collapse_level = self._singularity_level
            self._singularity_collapse_time = 0.0
        if self._singularity_collapse:
            collapsible = bool(
                self._accretion_collapse
                or self._accretion_collapse_level > 0.0
                or self._accretion_level > 0.001)
            duration = (
                _ACCRETION_COLLAPSE_DURATION
                if collapsible else _SEPARATION_RELEASE_DURATION)
            self._singularity_collapse_time = min(
                duration, self._singularity_collapse_time + dt)
            t = self._singularity_collapse_time / max(duration, 1e-6)
            ease = t * t * (3.0 - 2.0 * t)
            self._singularity_level = (
                self._singularity_collapse_level * (1.0 - ease))
            if self._singularity_collapse_time >= duration:
                self._singularity_level = 0.0
                self._singularity_collapse = False
                self._singularity_collapse_level = 0.0
        else:
            self._singularity_level *= math.exp(-dt * 1.2)
            if self._singularity_level < 0.0005:
                self._singularity_level = 0.0

    def _advance_disk_motion(self, dt):
        """Evolve accretion-disk tilt, roll and beaming from the pointer."""
        breath = math.sin(
            self._sim_time * _ACCRETION_TILT_BREATH_RATE + 0.4)
        bias_y = max(-1.0, min(1.0, self._well_y / 0.60))
        target_tilt = (
            _ACCRETION_TILT_BASE
            + _ACCRETION_TILT_BREATH * breath
            + _ACCRETION_TILT_POINTER * bias_y
            + _ACCRETION_TILT_MOTION_Y * self._motion_y
            + _ACCRETION_TILT_ACCEL_Y * self._accel_y
        )
        target_tilt = max(_ACCRETION_TILT_MIN, min(1.0, target_tilt))
        self._disk_tilt += (
            (target_tilt - self._disk_tilt)
            * (1.0 - math.exp(-dt * _ACCRETION_TILT_SMOOTH)))

        bias_x = max(-1.0, min(1.0, self._well_x / 0.60))
        target_roll = (
            _ACCRETION_ROLL_POINTER * bias_x
            + _ACCRETION_ROLL_TURN * self.turn_signal
        )
        self._disk_roll += (
            (target_roll - self._disk_roll)
            * (1.0 - math.exp(-dt * _ACCRETION_ROLL_SMOOTH)))

        target_beam = (
            _ACCRETION_BEAM_MOTION_X * self._motion_x
            + 0.15 * self.turn_signal
        )
        self._disk_beam += (
            (target_beam - self._disk_beam)
            * (1.0 - math.exp(-dt * _ACCRETION_BEAM_SMOOTH)))

    def _excite_orbital(self, tier):
        """Inject a normalized orbital-angular-momentum wavepacket."""
        index = max(0, min(len(_ORBITAL_MODES) - 1, int(tier) - 1))
        mode = _ORBITAL_MODES[index]
        order = abs(mode)
        chirality = 1.0 if mode >= 0 else -1.0
        dx = self._x - self._well_x
        dy = self._y - self._well_y
        sigma = _ORBITAL_SIGMA
        z = (dx + 1j * dy) / sigma
        if chirality < 0.0:
            z = np.conj(z)
        envelope = np.exp(
            -(dx * dx + dy * dy) / (2.0 * sigma * sigma))
        wavepacket = (z ** order) * envelope
        norm = math.sqrt(
            float(np.sum(np.abs(wavepacket) ** 2)) * (_H * _H))
        if norm <= 1e-30:
            return
        gain = (
            _ORBITAL_INJECT_GAIN * self._scale
            * _ORBITAL_TIER_GAIN[index])
        psi = self._psi + wavepacket * (gain / norm)
        psi_norm = float(np.sum(np.abs(psi) ** 2) * (_H * _H))
        if psi_norm > 1e-30:
            psi *= math.sqrt(1.0 / psi_norm)
        self._psi = psi
        self._orbital_chirality = chirality

    def _update_direction_signals(self):
        speed = math.hypot(self._well_vx, self._well_vy)
        if speed > 1e-4:
            self._motion_strength = math.tanh(
                speed / _VELOCITY_REFERENCE)
            self._motion_dir_x = self._well_vx / speed
            self._motion_dir_y = self._well_vy / speed
            self._motion_x = self._motion_dir_x * self._motion_strength
            self._motion_y = self._motion_dir_y * self._motion_strength
        else:
            self._motion_strength = 0.0
            self._motion_dir_x = 0.0
            self._motion_dir_y = 0.0
            self._motion_x = 0.0
            self._motion_y = 0.0
        accel = math.hypot(self._well_ax, self._well_ay)
        if accel > 1e-4:
            self._accel_strength = math.tanh(accel / _ACCEL_REFERENCE)
            self._accel_dir_x = self._well_ax / accel
            self._accel_dir_y = self._well_ay / accel
            self._accel_x = self._accel_dir_x * self._accel_strength
            self._accel_y = self._accel_dir_y * self._accel_strength
        else:
            self._accel_strength = 0.0
            self._accel_dir_x = 0.0
            self._accel_dir_y = 0.0
            self._accel_x = 0.0
            self._accel_y = 0.0

    def _emit_pulse(self, strength, direction_x=0.0, direction_y=0.0,
                    bias=0.0, origin=None):
        if not self.available:
            return
        if origin is None:
            pulse_x, pulse_y = self._well_x, self._well_y
        else:
            pulse_x, pulse_y = origin
        self._pulses.append((
            float(pulse_x), float(pulse_y), self._sim_time,
            float(strength), float(direction_x), float(direction_y),
            float(bias)))
        if len(self._pulses) > _PULSE_MAX:
            del self._pulses[0:len(self._pulses) - _PULSE_MAX]

    def _step_half_phase(self, wx, wy, hw):
        v_map = self._potential(wx, wy, hw)
        return np.exp(-1j * v_map * (DT * 0.5))

    def _pump_amp_g(self, wx, wy, active, hw, speed):
        """Return the constant pump amplitude * Gaussian envelope or None."""
        if not (active and hw > 0.02):
            return None
        sigma = _PUMP_SIGMA
        amp = _PUMP_RATE * hw * DT / (sigma * math.sqrt(math.pi))
        pump_gain = (
            _ENERGY_PUMP_BASELINE
            + (_ENERGY_PUMP_CEILING - _ENERGY_PUMP_BASELINE)
            * self.charge)
        amp *= (
            pump_gain
            + 0.45 * min(1.0, speed * 0.40)
            + _ACCEL_PUMP_BOOST * self._accel_strength)
        if amp <= 1e-9:
            return None
        dx = self._x - wx
        dy = self._y - wy
        g = np.exp(-(dx * dx + dy * dy) / (2.0 * sigma * sigma))
        return amp * g

    def _step(self, wx, wy, active, hw, half_phase=None, pump_amp_g=None):
        if half_phase is None:
            half_phase = self._step_half_phase(wx, wy, hw)
        psi = self._psi * half_phase
        cv2 = _get_cv2()
        if cv2 is not None:
            # OpenCV's batched double-precision DFT is much faster than
            # NumPy's pocketfft for the 64x64 split-step solver while
            # matching its float64 result.
            grid = np.ascontiguousarray(psi).view(np.float64).reshape(
                GRID_N, GRID_N, 2)
            spectrum = cv2.dft(grid, flags=cv2.DFT_COMPLEX_OUTPUT)
            spec_complex = spectrum.view(np.complex128).reshape(
                GRID_N, GRID_N)
            spec_complex *= self._kinetic_phase
            transformed = cv2.dft(
                spectrum,
                flags=(cv2.DFT_INVERSE | cv2.DFT_SCALE
                       | cv2.DFT_COMPLEX_OUTPUT))
            psi = transformed.view(np.complex128).reshape(
                GRID_N, GRID_N)
        else:
            spectrum = np.fft.fft2(psi)
            spectrum *= self._kinetic_phase
            psi = np.fft.ifft2(spectrum)
        psi *= half_phase
        self.unitary_norm = float(np.vdot(psi, psi).real * (_H * _H))
        if active and hw > 0.02:
            if pump_amp_g is None:
                speed = math.hypot(self._well_vx, self._well_vy)
                pump_amp_g = self._pump_amp_g(
                    wx, wy, active, hw, speed)
            if pump_amp_g is not None:
                direction = self._sim_time * 0.62 + 0.7
                kx = 2.0 * math.cos(direction)
                ky = 2.0 * math.sin(direction)
                kx += _MOMENTUM_MAX * math.tanh(
                    self._well_vx * _MOMENTUM_GAIN)
                ky += _MOMENTUM_MAX * math.tanh(
                    self._well_vy * _MOMENTUM_GAIN)
                kx += _ACCEL_MOMENTUM_MAX * self._accel_x
                ky += _ACCEL_MOMENTUM_MAX * self._accel_y
                # The pump plane wave factors into separable x and y phases,
                # avoiding a full-grid complex exponential on every step.
                phase_x = np.exp(1j * (kx * (self._x - wx)))
                phase_y = np.exp(1j * (ky * (self._y - wy)))
                pump = np.multiply(phase_y, phase_x)
                pump *= pump_amp_g
                psi += pump
        norm = float(np.vdot(psi, psi).real * (_H * _H))
        if norm > 1e-30:
            psi = psi * math.sqrt(1.0 / norm)
        self._psi = psi

    def _potential(self, wx, wy, hw):
        well_gain = (
            _ENERGY_WELL_BASELINE
            + (_ENERGY_WELL_CEILING - _ENERGY_WELL_BASELINE) * self.charge)
        depth = _WELL_DEPTH * hw * well_gain
        dx = self._x - wx
        dy = self._y - wy
        return (
            self._base_v
            - depth * np.exp(
                -(dx * dx + dy * dy) / (2.0 * _WELL_SIGMA ** 2))
        )

    def _compute(self, wx, wy, hw):
        psi = self._psi
        rho = np.abs(psi) ** 2
        total = float(np.sum(rho))
        inv_total = 1.0 / max(total, 1e-30)
        self.com_x = float(np.sum(rho * self._x) * inv_total)
        self.com_y = float(np.sum(rho * self._y) * inv_total)

        # separable 5-tap binomial blur for the density field
        tmp = (
            np.roll(rho, -2, axis=1) + 4.0 * np.roll(rho, -1, axis=1)
            + 6.0 * rho
            + 4.0 * np.roll(rho, 1, axis=1) + np.roll(rho, 2, axis=1)
        ) / 16.0
        rho_s = (
            np.roll(tmp, -2, axis=0) + 4.0 * np.roll(tmp, -1, axis=0)
            + 6.0 * tmp
            + 4.0 * np.roll(tmp, 1, axis=0) + np.roll(tmp, 2, axis=0)
        ) / 16.0

        dpsi_dx = (
            np.roll(psi, -1, axis=1) - np.roll(psi, 1, axis=1)
        ) / (2.0 * _H)
        dpsi_dy = (
            np.roll(psi, -1, axis=0) - np.roll(psi, 1, axis=0)
        ) / (2.0 * _H)
        conj = np.conj(psi)
        jx = np.imag(conj * dpsi_dx)
        jy = np.imag(conj * dpsi_dy)
        denom = rho + 0.12
        vx = jx / denom
        vy = jy / denom
        speed = np.sqrt(vx * vx + vy * vy)
        fade = 1.0 / (1.0 + 0.22 * speed)
        flow_x = vx * fade
        flow_y = vy * fade

        dx = self._x - wx
        dy = self._y - wy
        well_gain = (
            _ENERGY_WELL_BASELINE
            + (_ENERGY_WELL_CEILING - _ENERGY_WELL_BASELINE) * self.charge)
        depth = _WELL_DEPTH * hw * well_gain
        v_map = self._base_v - depth * np.exp(
            -(dx * dx + dy * dy) / (2.0 * _WELL_SIGMA ** 2))
        kinetic = 0.5 * float(
            np.sum(np.abs(dpsi_dx) ** 2 + np.abs(dpsi_dy) ** 2)
        ) * (_H * _H)
        potential = float(np.sum(v_map * rho)) * (_H * _H)
        lz = float(np.sum(
            (self._x - self.com_x) * jy - (self._y - self.com_y) * jx
        )) * (_H * _H)

        # Laplacian curvature of the smoothed density exposes wavepacket
        # interference fringes and orbital nodal rings in the warp map.
        lap = (
            np.roll(rho_s, -1, axis=0) + np.roll(rho_s, 1, axis=0)
            + np.roll(rho_s, -1, axis=1) + np.roll(rho_s, 1, axis=1)
            - 4.0 * rho_s
        )
        curv_scale = 24.0 / max(float(np.max(rho_s)), 1e-6)
        self._curvature_s = np.clip(
            lap * curv_scale, -1.5, 1.5).astype(np.float32)

        self._rho = rho
        self._rho_s = rho_s
        self._flow_x = flow_x
        self._flow_y = flow_y
        self._flow_x_sat = np.clip(flow_x, -1.0, 1.0).astype(np.float32)
        self._flow_y_sat = np.clip(flow_y, -1.0, 1.0).astype(np.float32)
        self.rho_peak = float(np.max(rho))
        self.kinetic = kinetic
        self.energy = kinetic + potential
        self.lz = lz
        self.spin = math.tanh(lz / _SPIN_SCALE)

    def _sample(self, values, x, y):
        """Bilinearly sample a grid array at world coordinates (x, y)."""
        gx = max(0.0, min(GRID_N - 1.001, (x + 1.0) * 0.5 * GRID_N - 0.5))
        gy = max(0.0, min(GRID_N - 1.001, (y + 1.0) * 0.5 * GRID_N - 0.5))
        ix = int(gx)
        iy = int(gy)
        tx = gx - ix
        ty = gy - iy
        ix1 = min(ix + 1, GRID_N - 1)
        iy1 = min(iy + 1, GRID_N - 1)
        value = values
        return float(
            value[iy, ix] * (1.0 - tx) * (1.0 - ty)
            + value[iy, ix1] * tx * (1.0 - ty)
            + value[iy1, ix] * (1.0 - tx) * ty
            + value[iy1, ix1] * tx * ty
        )

    # -- coordinate warp --------------------------------------------------

    def _coarse_map(self, mres, chroma=0.0):
        """Evaluate the coordinate map on an ``mres`` x ``mres`` lattice.

        Returns normalized float32 source coordinates ``(unit_x, unit_y)`` in
        [0, 1].  The base geometry is evaluated once per simulation tick and
        cached together with its dispersion vector; ``chroma`` linearly
        offsets the base map along that vector so spectral bands remain
        parallel and vanish where the warp does.
        """
        cache_key = (self._map_stamp, int(mres), self._subtle)
        if self._map_cache is None or self._map_cache[0] != cache_key:
            self._map_cache = (cache_key, {})
        maps = self._map_cache[1]
        chroma_key = round(float(chroma), 4)
        if chroma_key in maps:
            return maps[chroma_key]
        base = maps.get("base")
        dispersion = maps.get("dispersion")
        if base is None or dispersion is None:
            (
                qx, qy, idx00, idx10, idx01, idx11,
                w00, w10, w01, w11, sample_x, sample_y, unit,
            ) = _coarse_lattice(mres)

            def bilinear(values, scaling=1.0):
                flat = values.ravel()
                v00 = flat.take(idx00)
                v10 = flat.take(idx10)
                v01 = flat.take(idx01)
                v11 = flat.take(idx11)
                if scaling != 1.0:
                    v00 = v00 * scaling
                    v10 = v10 * scaling
                    v01 = v01 * scaling
                    v11 = v11 * scaling
                return (
                    v00 * w00 + v10 * w10 + v01 * w01 + v11 * w11
                ).reshape(mres, mres)

            cv2 = _get_cv2()
            if cv2 is not None:
                sampled = cv2.remap(
                    cv2.merge((
                        self._rho_s.astype(np.float32),
                        self._curvature_s,
                        self._flow_x_sat,
                        self._flow_y_sat,
                    )),
                    sample_x, sample_y, cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                dens, curv, flow_x, flow_y = cv2.split(sampled)
                dens *= np.float32(4.0)
            else:
                dens = bilinear(self._rho_s, 4.0)
                curv = bilinear(self._curvature_s)
                flow_x = bilinear(self._flow_x_sat)
                flow_y = bilinear(self._flow_y_sat)

            hw = float(self.hw)
            scale = self._scale
            intensity = (
                _ENERGY_MAP_BASELINE
                + (_ENERGY_MAP_CEILING - _ENERGY_MAP_BASELINE)
                * self.charge
                + 0.18 * self._accretion_level
                + _ACCRETION_QUANTUM_BOOST
                * self._accretion_level * self._accretion_level
                + _SEPARATION_QUANTUM_BOOST * self._separation_level
                + _SINGULARITY_QUANTUM_BOOST * self._singularity_level)
            power = WARP_POWER * scale * hw * intensity
            radius = WARP_RADIUS
            quantum = QUANTUM_COUPLING * scale * intensity
            resonance = self.resonance_level
            resonance_flash = self.orbital_flash
            dens_boost = 1.0 + 0.90 * resonance + 0.40 * resonance_flash
            curv_boost = 1.0 + 0.75 * resonance + 0.40 * resonance_flash
            shear_boost = 1.0 + 0.75 * resonance + 0.35 * resonance_flash
            shear_gain = (
                0.085 * BOHMIAN_SHEAR * scale * hw * intensity
                * shear_boost)
            twist_gain = TWIST_GAIN * scale * intensity

            rc_x = qx - float(self.center_x)
            rc_y = qy - float(self.center_y)
            # A moving well trails its lens region behind the pointer.
            wake_offset = (
                _MOTION_WAKE * self._motion_strength * hw * intensity)
            lens_x = rc_x + self._motion_dir_x * wake_offset
            lens_y = rc_y + self._motion_dir_y * wake_offset
            u = lens_x * lens_x + lens_y * lens_y
            np.sqrt(u, out=u)
            u /= radius
            scratch = np.empty((mres, mres), dtype=np.float32)
            shoulder = _smoothstep_array(0.58, 1.0, u, out=scratch)
            np.subtract(1.0, shoulder, out=shoulder)
            env = _smoothstep_array(0.78, 1.08, u, out=scratch)
            np.subtract(1.0, env, out=env)

            dens -= 1.0
            np.clip(dens, -1.0, 9.0, out=dens)
            k = power * shoulder
            dens *= quantum * DENSITY_COUPLING
            dens *= env
            dens *= hw
            dens *= dens_boost
            k += dens
            curv *= CURVATURE_COUPLING * scale * intensity * hw
            curv *= env
            curv *= curv_boost
            k -= curv
            np.clip(k, WARP_GAIN_MIN, WARP_GAIN_MAX, out=k)

            ang = np.multiply(
                env, twist_gain * float(self.twist_signal) * 0.78 * hw,
                out=scratch)
            np.clip(ang, -WARP_TWIST_MAX, WARP_TWIST_MAX, out=ang)
            ca = np.cos(ang)
            sa = np.sin(ang)
            rot_x = ca * rc_x - sa * rc_y
            rot_y = sa * rc_x + ca * rc_y
            np.subtract(1.0, k, out=k)
            stay = k
            rot_x *= stay
            rot_x += float(self.center_x)
            flow_x *= shear_gain
            flow_x *= env
            rot_x -= flow_x
            rot_y *= stay
            rot_y += float(self.center_y)
            flow_y *= shear_gain
            flow_y *= env
            rot_y -= flow_y
            src_x = rot_x
            src_y = rot_y

            # First-order gesture: velocity stretches the lens into a
            # directional wake and drags it slightly behind the pointer.
            if self._motion_strength > 1e-4:
                vdir_x = self._motion_dir_x
                vdir_y = self._motion_dir_y
                along = rc_x * vdir_x + rc_y * vdir_y
                perp = -rc_x * vdir_y + rc_y * vdir_x
                drive = (
                    self._motion_strength * hw * intensity * env)
                stretch = _MOTION_STRETCH * drive
                squeeze = _MOTION_SQUEEZE * drive
                drag = _MOTION_DRAG * drive
                src_x = src_x + (
                    vdir_x * (along * stretch - drag)
                    + vdir_y * perp * squeeze)
                src_y = src_y + (
                    vdir_y * (along * stretch - drag)
                    - vdir_x * perp * squeeze)

            # Second-order gesture: acceleration direction adds a localized
            # dipole kick and axial focus, so quick starts, stops and reverses
            # deform the glyph differently from steady motion.
            if self._accel_strength > 1e-4:
                adir_x = self._accel_dir_x
                adir_y = self._accel_dir_y
                along_a = rc_x * adir_x + rc_y * adir_y
                drive_a = (
                    self._accel_strength * hw * intensity * env)
                kick = _ACCEL_WARP_KICK * drive_a
                focus = _ACCEL_WARP_FOCUS * drive_a
                offset = kick + along_a * focus
                src_x = src_x + adir_x * offset
                src_y = src_y + adir_y * offset

            # Outgoing wavefront pulses ripple radially across the glyph.
            # Directional pulses are beamed along the gesture vector.
            pulse_amp = _PULSE_DISPLACEMENT * hw * scale * intensity
            if pulse_amp > 1e-5:
                scratch = np.empty((mres, mres), dtype=np.float32)
                for (px, py, born, strength,
                     pdir_x, pdir_y, pbias) in self._pulses:
                    age = self._sim_time - born
                    if age <= 0.0 or age >= _PULSE_LIFE:
                        continue
                    fade = 1.0 - age / _PULSE_LIFE
                    fade = (
                        fade * fade * math.exp(-age * _PULSE_DECAY)
                        * float(strength)
                    )
                    if fade <= 1e-4:
                        continue
                    front = _PULSE_SPEED * age
                    width = _PULSE_WIDTH * (1.0 + 0.45 * age)
                    dxp = qx - float(px)
                    dyp = qy - float(py)
                    r = dxp * dxp + dyp * dyp
                    np.sqrt(r, out=r)
                    inv_r = np.maximum(r, np.float32(1e-3))
                    np.reciprocal(inv_r, out=inv_r)
                    if pbias > 1e-4:
                        proj = dxp * pdir_x + dyp * pdir_y
                        proj *= inv_r
                        beam_shift = (
                            _PULSE_BEAM_SHIFT * pbias
                            * (1.0 - math.exp(-age * 4.0)))
                        effective_front = front + beam_shift * proj
                        amplitude = (
                            1.0 + _PULSE_BEAM_GAIN * pbias * proj)
                    else:
                        effective_front = front
                        amplitude = 1.0
                    rel = r - effective_front
                    np.divide(rel, width, out=rel)
                    np.square(rel, out=rel)
                    np.negative(rel, out=rel)
                    np.exp(rel, out=rel)
                    carrier = np.subtract(r, front, out=scratch)
                    carrier *= _PULSE_WAVENUMBER
                    np.sin(carrier, out=carrier)
                    envelope = rel
                    if pbias > 1e-4:
                        wave = amplitude
                        wave *= pulse_amp * fade
                        wave *= envelope
                    else:
                        wave = envelope
                        wave *= pulse_amp * fade
                    wave *= carrier
                    wave *= inv_r
                    np.multiply(dxp, wave, out=scratch)
                    src_x = src_x + scratch
                    np.multiply(dyp, wave, out=scratch)
                    src_y = src_y + scratch

            # world -> normalized buffer coordinate (0 .. 1)
            inv_half = 0.5 / BUFFER_WORLD_HALF
            unit_x = src_x * inv_half + 0.5
            unit_y = src_y * inv_half + 0.5
            unit_x, unit_y, self._map_fold_scale = _stabilize_coordinate_map(
                unit_x, unit_y, mres, unit)
            base = (unit_x, unit_y)
            # Dispersion shifts each band as a fraction of the local warp
            # displacement, keeping spectral bands coherent and local.
            dispersion_energy = (
                _ENERGY_DISPERSION_BASELINE
                + (_ENERGY_DISPERSION_CEILING
                   - _ENERGY_DISPERSION_BASELINE) * self.charge
                + 0.45 * self._accretion_level
                + 0.20 * self._separation_level
                + _SINGULARITY_DISPERSION_BOOST * self._singularity_level)
            dispersion_gain = (
                CHROMATIC_SPREAD * scale * dispersion_energy * inv_half)
            dispersion_x = src_x - qx
            dispersion_y = src_y - qy
            if resonance > 1e-4 or resonance_flash > 1e-4:
                # Orbital coherence: a slowly rotating tangential dispersion
                # swirl around the pointer whose chirality follows the last
                # excited orbital mode.  The radial envelope keeps the effect
                # local to the lens and vanishing outside the glyph.
                inv_r = 1.0 / np.maximum(
                    np.sqrt(rc_x * rc_x + rc_y * rc_y), 0.12)
                tangent_x = -rc_y * inv_r
                tangent_y = rc_x * inv_r
                orbit_angle = np.arctan2(rc_y, rc_x)
                phase = self._orbital_chirality * (
                    orbit_angle
                    - _ORBITAL_DISPERSION_OMEGA * self._sim_time)
                coherence = 0.5 + 0.5 * np.cos(phase)
                orbit_world = (
                    _ORBITAL_DISPERSION * scale * env
                    * (0.70 * resonance + 0.35 * resonance_flash)
                    * coherence)
                dispersion_x = dispersion_x + tangent_x * orbit_world
                dispersion_y = dispersion_y + tangent_y * orbit_world
            dispersion = (
                (dispersion_x * dispersion_gain).astype(np.float32),
                (dispersion_y * dispersion_gain).astype(np.float32),
            )
            maps["base"] = base
            maps["dispersion"] = dispersion
            maps[0.0] = base

        if chroma_key == 0.0:
            return base
        unit_x = (base[0] + dispersion[0] * np.float32(chroma_key))
        unit_y = (base[1] + dispersion[1] * np.float32(chroma_key))
        result = (
            unit_x.astype(np.float32, copy=False),
            unit_y.astype(np.float32, copy=False),
        )
        maps[chroma_key] = result
        return result

    def warp(self, source, accent=None, *, dispersion_palette=None,
             dispersion_scale=1.0, accretion_pre_morphed=False):
        """Return ``source`` resampled through the current quantum warp."""
        if not self.available or source is None or source.isNull():
            return source
        accretion_active = (
            not accretion_pre_morphed
            and self._accretion_level > 0.001
            and accretion_glyph_retention(self._accretion_level) < 0.998)
        separation_level = self._separation_level
        if accretion_pre_morphed and self._accretion_level > 0.001:
            # Smoothly hand off Energy I orbital separation into the real
            # vector morph so the accretion-disk geometry stays crisp.
            separation_level *= max(0.0, 1.0 - self._accretion_level)
        separation_active = separation_level > 0.001
        singularity_active = (
            not accretion_pre_morphed and self._singularity_level > 0.001)
        if (self.hw <= WARP_SNAP and not accretion_active
                and not separation_active and not singularity_active):
            return source
        if (accretion_active or separation_active or singularity_active):
            # Always warp the same glyph pixels through one unified geometry
            # field: quantum separation pinches the geometry, gravity pulls
            # it onto the disk anchors, and the singularity lens condenses it.
            source = warp_glyph_geometry(
                source,
                accretion_level=(
                    0.0 if accretion_pre_morphed else self._accretion_level),
                separation_level=separation_level,
                singularity_level=(
                    0.0 if accretion_pre_morphed else self._singularity_level))
        if accent is not None:
            self.set_accent(accent)
        if dispersion_palette is not None:
            self.set_dispersion_palette(dispersion_palette)
        try:
            strength = max(0.0, min(2.0, float(dispersion_scale)))
        except (TypeError, ValueError):
            strength = 1.0
        errors = _WARP_ERRORS + _CV2_ERRORS
        cv2 = _get_cv2()
        if cv2 is not None:
            try:
                warped = _warp_quantum_cv2(
                    self, source, cv2, strength)
            except errors:
                warped = None
            if warped is not None:
                return warped
        try:
            return _warp_quantum_numpy(self, source, strength)
        except errors:
            # A visual flourish must never take down a paint pass.
            return source


def _target_image_from_bgra(array):
    height, width = array.shape[:2]
    image = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    dst = np.frombuffer(
        image.bits(), dtype=np.uint8, count=width * height * 4,
    ).reshape(height, width, 4)
    dst[:] = array
    return image


def _transparent_image(width, height):
    image = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    return image


def _compose_dispersion_cv2(base, band_alphas, field, cv2,
                            as_image=False):
    """Fast planar OpenCV compositor for theme-tinted dispersion."""
    if base is None or base.ndim != 3 or base.shape[2] != 4:
        return base
    luts = field._dispersion_factor_luts
    anchor = field._dispersion_anchor
    if luts is None or anchor is None:
        return base
    height, width = base.shape[:2]
    # The glyph occupies a compact area in the centre of its larger warp
    # buffer.  Restrict the float compositing pass to the non-empty support
    # of the alpha and spectral-band maps; the transparent surround stays
    # exactly zero.
    p0 = band_alphas[0] if band_alphas[0] is not None else base[..., 3]
    p2 = band_alphas[2] if band_alphas[2] is not None else base[..., 3]
    active = base[..., 3] != 0
    active |= p0 != 0
    active |= p2 != 0
    row_mask = active.any(axis=1)
    col_mask = active.any(axis=0)
    if not row_mask.any() or not col_mask.any():
        if as_image:
            return _transparent_image(width, height)
        return np.zeros_like(base)
    rows = np.flatnonzero(row_mask)
    cols = np.flatnonzero(col_mask)
    r0, r1 = int(rows[0]), int(rows[-1]) + 1
    c0, c1 = int(cols[0]), int(cols[-1]) + 1
    if r0 == 0 and r1 == height and c0 == 0 and c1 == width:
        region = _compose_dispersion_cv2_region(
            base, band_alphas, field, cv2)
        if as_image:
            return _target_image_from_bgra(region)
        return region
    crop_base = np.ascontiguousarray(base[r0:r1, c0:c1])
    crop_bands = [None] * len(band_alphas)
    for index in (0, 2):
        band = band_alphas[index]
        if band is not None:
            crop_bands[index] = np.ascontiguousarray(band[r0:r1, c0:c1])
    region = _compose_dispersion_cv2_region(
        crop_base, crop_bands, field, cv2)
    if as_image:
        image = _transparent_image(width, height)
        dst = np.frombuffer(
            image.bits(), dtype=np.uint8, count=width * height * 4,
        ).reshape(height, width, 4)
        dst[r0:r1, c0:c1] = region
        return image
    out = np.zeros_like(base)
    out[r0:r1, c0:c1] = region
    return out


def _compose_dispersion_cv2_region(base, band_alphas, field, cv2):
    """Composite one contiguous region with the themed dispersion factors."""
    luts = field._dispersion_factor_luts
    anchor = field._dispersion_anchor
    b_u8, g_u8, r_u8, a_u8 = cv2.split(base)
    bf = cv2.addWeighted(
        b_u8, 1.0 / 255.0, b_u8, 0.0, 0.0, dtype=cv2.CV_32F)
    gf = cv2.addWeighted(
        g_u8, 1.0 / 255.0, g_u8, 0.0, 0.0, dtype=cv2.CV_32F)
    rf = cv2.addWeighted(
        r_u8, 1.0 / 255.0, r_u8, 0.0, 0.0, dtype=cv2.CV_32F)
    af = cv2.addWeighted(
        a_u8, 1.0 / 255.0, a_u8, 0.0, 0.0, dtype=cv2.CV_32F)

    p0 = band_alphas[0] if band_alphas[0] is not None else af
    p2 = band_alphas[2] if band_alphas[2] is not None else af
    w_side = float(_SAMPLE_SIDE_WEIGHT)
    w_center = float(1.0 - 2.0 * _SAMPLE_SIDE_WEIGHT)

    a_spec = cv2.addWeighted(
        cv2.add(p0, p2), w_side, af, w_center, 0.0)
    moment = cv2.multiply(cv2.subtract(p2, p0), w_side)
    amax = cv2.max(a_spec, np.array(1e-5, dtype=np.float32))
    balance = cv2.divide(moment, amax)
    # convertScaleAbs saturates to the LUT range, so outliers clamp safely.
    index = cv2.convertScaleAbs(balance, alpha=127.0, beta=127.0)

    fb = cv2.LUT(index, luts[0])
    fg = cv2.LUT(index, luts[1])
    fr = cv2.LUT(index, luts[2])

    a_union = cv2.max(cv2.max(p0, p2), af)
    excess = cv2.max(
        cv2.subtract(a_union, af),
        np.array(0.0, dtype=np.float32))

    ob = cv2.multiply(
        cv2.addWeighted(bf, 1.0, excess, float(anchor[0]), 0.0), fb)
    og = cv2.multiply(
        cv2.addWeighted(gf, 1.0, excess, float(anchor[1]), 0.0), fg)
    orr = cv2.multiply(
        cv2.addWeighted(rf, 1.0, excess, float(anchor[2]), 0.0), fr)
    out_alpha = cv2.max(af, a_union)
    ob = cv2.min(ob, out_alpha)
    og = cv2.min(og, out_alpha)
    orr = cv2.min(orr, out_alpha)
    return cv2.merge([
        cv2.convertScaleAbs(ob, alpha=255.0),
        cv2.convertScaleAbs(og, alpha=255.0),
        cv2.convertScaleAbs(orr, alpha=255.0),
        cv2.convertScaleAbs(out_alpha, alpha=255.0),
    ])


def _compose_dispersion_numpy(base, band_alphas, field):
    """Pure-NumPy compositor using the same theme factor LUT."""
    if base is None or base.ndim != 3 or base.shape[2] != 4:
        return base
    luts = field._dispersion_factor_luts
    anchor = field._dispersion_anchor
    if luts is None or anchor is None:
        return base
    height, width = base.shape[:2]
    scale = np.float32(1.0 / 255.0)
    base_f = base.astype(np.float32) * scale
    alpha = base_f[..., 3]
    base_bgr = base_f[..., :3]

    p0 = band_alphas[0] if band_alphas[0] is not None else alpha
    p2 = band_alphas[2] if band_alphas[2] is not None else alpha
    w_side = np.float32(_SAMPLE_SIDE_WEIGHT)
    w_center = np.float32(1.0 - 2.0 * _SAMPLE_SIDE_WEIGHT)

    a_spec = w_side * (p0 + p2) + w_center * alpha
    moment = w_side * (p2 - p0)
    balance = np.clip(
        moment / np.maximum(a_spec, np.float32(1e-5)), -1.0, 1.0)
    index = np.clip(
        np.rint(balance * 127.0 + 127.0).astype(np.int32), 0, 254)
    fb = luts[0][0][index]
    fg = luts[1][0][index]
    fr = luts[2][0][index]

    a_union = np.maximum(np.maximum(p0, p2), alpha)
    excess = np.maximum(a_union - alpha, 0.0)
    out_alpha = np.maximum(alpha, a_union)
    out_b = (base_bgr[..., 0] + excess * anchor[0]) * fb
    out_g = (base_bgr[..., 1] + excess * anchor[1]) * fg
    out_r = (base_bgr[..., 2] + excess * anchor[2]) * fr
    out_b = np.clip(out_b, 0.0, out_alpha)
    out_g = np.clip(out_g, 0.0, out_alpha)
    out_r = np.clip(out_r, 0.0, out_alpha)

    out = np.empty((height, width, 4), dtype=np.uint8)
    out[..., 0] = np.clip(out_b * 255.0 + 0.5, 0, 255).astype(np.uint8)
    out[..., 1] = np.clip(out_g * 255.0 + 0.5, 0, 255).astype(np.uint8)
    out[..., 2] = np.clip(out_r * 255.0 + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(
        out_alpha * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return out


def _warp_quantum_cv2(field, source, cv2, dispersion_scale=1.0):
    """OpenCV remap path with theme-tinted spectral dispersion."""
    src_w, src_h = source.width(), source.height()
    if src_w <= 1 or src_h <= 1:
        return source
    if source.format() != QImage.Format.Format_ARGB32_Premultiplied:
        source = source.convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied)
    scale = min(1.0, WARP_WORK_MAX / float(max(src_w, src_h)))
    work_w = max(2, round(src_w * scale))
    work_h = max(2, round(src_h * scale))
    src_bytes = np.frombuffer(
        source.constBits(), dtype=np.uint8, count=src_w * src_h * 4,
    ).reshape(src_h, src_w, 4)
    work = src_bytes
    if (work_w, work_h) != (src_w, src_h):
        work = cv2.resize(
            np.ascontiguousarray(src_bytes), (work_w, work_h),
            interpolation=cv2.INTER_AREA)

    cache_key = (field._map_stamp, work_w, work_h)
    cache = field._warp_maps_cache
    if cache is not None and cache[0] == cache_key:
        base_x, base_y, band_maps = cache[1]
    else:
        base_ux, base_uy = field._coarse_map(WARP_MAP_RES, 0.0)
        base_x = cv2.resize(
            base_ux, (work_w, work_h), interpolation=cv2.INTER_LINEAR)
        base_y = cv2.resize(
            base_uy, (work_w, work_h), interpolation=cv2.INTER_LINEAR)
        base_x = cv2.multiply(base_x, float(work_w - 1))
        base_y = cv2.multiply(base_y, float(work_h - 1))
        band_maps = {}
        field._warp_maps_cache = (
            cache_key, (base_x, base_y, band_maps))

    base = cv2.remap(
        np.ascontiguousarray(work), base_x, base_y, cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    if not SPECTRAL_DISPERSION_ENABLED:
        return _target_image_from_bgra(base)
    alpha_u8 = cv2.extractChannel(work, 3)
    alpha_plane = cv2.addWeighted(
        alpha_u8, 1.0 / 255.0, alpha_u8, 0.0, 0.0, dtype=cv2.CV_32F)
    band_alphas = [None] * len(_SAMPLE_POSITIONS)
    for index, position in enumerate(_SAMPLE_POSITIONS):
        if index == 1:
            continue
        chroma = float(position * dispersion_scale)
        band = band_maps.get(chroma)
        if band is None:
            band_ux, band_uy = field._coarse_map(WARP_MAP_RES, chroma)
            map_x = cv2.resize(
                band_ux, (work_w, work_h),
                interpolation=cv2.INTER_LINEAR)
            map_y = cv2.resize(
                band_uy, (work_w, work_h),
                interpolation=cv2.INTER_LINEAR)
            map_x = cv2.multiply(map_x, float(work_w - 1))
            map_y = cv2.multiply(map_y, float(work_h - 1))
            band = (map_x, map_y)
            band_maps[chroma] = band
        map_x, map_y = band
        band_alphas[index] = cv2.remap(
            alpha_plane, map_x, map_y, cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)
    return _compose_dispersion_cv2(
        base, band_alphas, field, cv2, as_image=True)


def _warp_quantum_numpy(field, source, dispersion_scale=1.0):
    """Pure-NumPy fallback with theme-tinted spectral resampling."""
    src_w, src_h = source.width(), source.height()
    if src_w <= 1 or src_h <= 1:
        return source
    scale = min(1.0, WARP_NUMPY_WORK_MAX / float(max(src_w, src_h)))
    work_w = max(2, round(src_w * scale))
    work_h = max(2, round(src_h * scale))
    if (work_w, work_h) != (src_w, src_h):
        work = source.scaled(
            work_w, work_h, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        work = work.convertToFormat(
            QImage.Format.Format_ARGB32_Premultiplied)
    else:
        work = source
    work_w, work_h = work.width(), work.height()
    src_bytes = np.frombuffer(
        work.constBits(), dtype=np.uint8, count=work_w * work_h * 4,
    ).reshape(work_h, work_w, 4)

    map_res = max(48, min(112, WARP_MAP_RES))
    base_ux, base_uy = field._coarse_map(map_res, 0.0)
    disp_ux, disp_uy = field._coarse_map(map_res, 1.0)
    disp_ux = disp_ux - base_ux
    disp_uy = disp_uy - base_uy

    xs = np.linspace(0.0, 1.0, work_w, dtype=np.float32) * (map_res - 1)
    ys = np.linspace(0.0, 1.0, work_h, dtype=np.float32) * (map_res - 1)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.minimum(x0 + 1, map_res - 1)
    y1 = np.minimum(y0 + 1, map_res - 1)
    tx = (xs - x0)[None, :]
    ty = (ys - y0)[:, None]

    def upsample(grid):
        top = grid[y0[:, None], x0[None, :]] * (1.0 - tx) + \
            grid[y0[:, None], x1[None, :]] * tx
        bottom = grid[y1[:, None], x0[None, :]] * (1.0 - tx) + \
            grid[y1[:, None], x1[None, :]] * tx
        return top * (1.0 - ty) + bottom * ty

    base_ux_hi = upsample(base_ux) * (work_w - 1)
    base_uy_hi = upsample(base_uy) * (work_h - 1)
    disp_ux_hi = upsample(disp_ux) * (work_w - 1)
    disp_uy_hi = upsample(disp_uy) * (work_h - 1)

    def coords_at(chroma):
        ux = base_ux_hi + disp_ux_hi * np.float32(chroma)
        uy = base_uy_hi + disp_uy_hi * np.float32(chroma)
        x0f = np.floor(ux)
        y0f = np.floor(uy)
        fx = (ux - x0f).astype(np.float32)
        fy = (uy - y0f).astype(np.float32)
        ix0 = np.clip(x0f.astype(np.int32), 0, work_w - 2)
        iy0 = np.clip(y0f.astype(np.int32), 0, work_h - 2)
        return ix0, iy0, ix0 + 1, iy0 + 1, fx, fy

    base_coord = coords_at(0.0)

    def sample_bilinear(channel, coord):
        cix0, ciy0, cix1, ciy1, cfx, cfy = coord
        top = (
            channel[ciy0, cix0] * (1.0 - cfx)
            + channel[ciy0, cix1] * cfx
        )
        bottom = (
            channel[ciy1, cix0] * (1.0 - cfx)
            + channel[ciy1, cix1] * cfx
        )
        return top * (1.0 - cfy) + bottom * cfy

    base = np.empty((work_h, work_w, 4), dtype=np.uint8)
    for channel_index in range(4):
        channel = src_bytes[..., channel_index].astype(np.float32)
        sampled = sample_bilinear(channel, base_coord)
        base[..., channel_index] = np.clip(
            sampled + 0.5, 0.0, 255.0).astype(np.uint8)
    if not SPECTRAL_DISPERSION_ENABLED:
        return _target_image_from_bgra(base)

    alpha_source = src_bytes[..., 3].astype(np.float32) * (1.0 / 255.0)
    band_alphas = [None] * len(_SAMPLE_POSITIONS)
    for index, position in enumerate(_SAMPLE_POSITIONS):
        if index == 1:
            continue
        chroma = position * dispersion_scale
        band_alphas[index] = sample_bilinear(
            alpha_source, coords_at(chroma))
    out = _compose_dispersion_numpy(base, band_alphas, field)
    return _target_image_from_bgra(out)
