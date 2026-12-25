"""Hover-driven QDL/GDL/QGDL lensing warp for the large New-chat glyph.

The effect warps the rendered glyph pixels over a 12-second, four-stage
timeline (pointer motion accelerates the stage clock up to 1.35x):

* Stage 1 (seconds 0-3): QDL -- Quantum Distortion Lensing.  A 2-D
  time-dependent Schrödinger equation is evolved with a split-step Fourier
  method on a 64x64 grid, ``i dψ/dt = [-1/2 ∇² + V(x, y, t)] ψ`` (ħ = m = 1),
  where ``V`` is a harmonic trap plus an attractive Gaussian pointer well.
  Probability density, curvature, Bohmian current and frame dragging bend the
  coordinate map, while each Energy stage injects an orbital-angular-momentum
  wavepacket, emits a wavefront and deepens a traveling wave-like quantum
  ripple.
* Stage 2 (seconds 3-6): GDL -- Gravitational Distortion Lensing.  A
  second-order effect sourced by the quantum wave field: pockets of lensing
  condense on crests of wave acceleration (temporal second derivative of
  smoothed probability density blended with spatial curvature), drift with
  the probability current, and shear along the local acceleration gradient.
  Their combined Einstein deflection ramps through seven internal Energy
  tiers, producing arcs, Einstein rings and companion inverted images without
  being locked to the pointer.  The brain stays crisp with no blur.
* Stage 3 (seconds 6-9): Brain-to-Accretion-Disk morph.  While QDL and GDL
  remain active and crisp, the 21-frame slideshow smoothly crossfades the
  brain silhouette into the accretion disk.
* Stage 4 (seconds 9-12 and hold): QGDL -- Accretion Disk Smoke propagating
  via Schrödinger's wave equation.  With the accretion disk formed and QDL +
  GDL still active alongside it, a 64x64 two-component incompressible
  Schrödinger flow (Schrödinger's Smoke) paired with the live TDSE wave field
  drives outward-propagating quantum smoke plumes and luminous wavefront
  caustics off the accretion disk.
* Once the final stage completes at 12 seconds, the accretion disk continues
  into the 40-frame Infinity Brain loop (Seal Top -> Dual Orbit CCW -> Seal
  Top -> Dual Orbit CW -> Seal Top).  After sealing the top once, the hovered
  loop wraps seamlessly from the final Seal Top frame back to the post-Seal-Top
  disk so the cycle always plays forward without bouncing; leaving rapidly
  reverses the loop back to the unsealed open-top disk, then rewinds the
  twelve-second stage timeline back to the brain.

Leaving the glyph rewinds the lensing clock in reverse over a fixed duration
independent of how long the pointer hovered, so every stage unwinds smoothly
back to the brain.  The active interaction clock clamps at the completed
timeline so a very long hold cannot stretch the reversal.  A tuned
theme-derived spectral dispersion pass
fades in with lensing energy (on the soft bloom at very large buffers) and a
photon-ring highlight blends existing lensed glyph pixels toward the paired
contrast ink along the Einstein ring, breaking into rotating interference arcs
during QGDL.  The dreamy final hold adds a quantum finale: standing-wave
fringes from counter-rotating lobes, a lobe twist in the warp map, three
breathing superposition ghost echoes, rotating interference corona arcs, and
sparse sparks triggered by QGDL stage flashes and the hold itself.  Nothing is
painted outside the glyph coverage: output pixels are warped, blur-retinted,
and contrast-lit rendered pixels only.

NumPy is used when available (it is optional for Skynet); without it the
controller disables itself and the mark keeps its normal painted appearance.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

try:  # NumPy is optional in Skynet; the effect simply stays off without it.
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without NumPy
    np = None  # type: ignore[assignment]

from skynet.ui.shared.widgets.infinity_loop_frames import (
    INFINITY_LOOP_BOUNCE_START as _INFINITY_LOOP_BOUNCE_START,
)
from skynet.ui.shared.widgets.infinity_loop_frames import (
    INFINITY_LOOP_DURATION as _INFINITY_LOOP_SECONDS,
)
from skynet.ui.shared.widgets.infinity_loop_frames import (
    INFINITY_LOOP_FRAME_SPAN as _INFINITY_LOOP_FRAME_SPAN,
)
from skynet.ui.shared.widgets.schrodinger_fluid import SchrodingerFluid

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
CHROMATIC_SPREAD = 0.23
_BAND_POSITIONS = (-1.0, -0.5, 0.0, 0.5, 1.0)
_SAMPLE_POSITIONS = (-1.0, 0.0, 1.0)
_SAMPLE_SIDE_WEIGHT = 0.30

# Per-layer dispersion strengths: the crisp glyph body stays readable while
# the soft bloom carries a wider prismatic halo.
GLYPH_DISPERSION_SCALE = 0.50
BLOOM_DISPERSION_SCALE = 1.22
ECHO_DISPERSION_SCALE = 0.82

# Outgoing wavefront pulses emitted by the pumped well.  They travel across
# the glyph and radially displace glyph pixels as each ring passes.
_PULSE_INTERVAL = 0.30
_PULSE_MAX = 6
_PULSE_LIFE = 1.45
_PULSE_SPEED = 1.15
_PULSE_WIDTH = 0.105
_PULSE_WAVENUMBER = 20.0
_PULSE_DECAY = 0.85
_PULSE_DISPLACEMENT = 0.010
# Pulses ease in only after their front has travelled away from the pointer
# well so no persistent ripple sits directly under the cursor.
_PULSE_EMIT_START = 0.03
_PULSE_EMIT_FULL = 0.15

# Four-part evolution timeline.  The brain stays crisp through QDL and GDL,
# morphs into the accretion disk in Stage 3, and then ignites Schrödinger-wave
# accretion disk smoke (QGDL) in Stage 4 while QDL and GDL remain active.
# Pointer motion accelerates the stage clock up to 1.35x, while subtle motion
# mode stretches it:
#
#   Stage 1 (0-3s)  -> QDL  (7 internal Energy tiers: quantum wiggles)
#   Stage 2 (3-6s)  -> GDL  (7 internal Energy tiers: + gravitational lensing)
#   Stage 3 (6-9s)  -> 21-frame brain-to-accretion-disk slideshow morph
#   Stage 4 (9-12s) -> QGDL (7 internal Energy tiers: + Schrödinger-wave
#                      accretion disk smoke)
#
# Each internal tier ramps in over 3/7 seconds; all four stages complete at
# 12 seconds.  "Energy" is the artistic intensity of the lensing effect, not a
# physical energy readout.
_LENSING_STAGE_COUNT = 7
_EFFECT_STAGE_DURATION = 3.0
_MORPH_STAGE_START = 2.0 * _EFFECT_STAGE_DURATION
_MORPH_STAGE_DURATION = 3.0
_LENSING_STAGE_DURATION = _EFFECT_STAGE_DURATION / _LENSING_STAGE_COUNT
# Moving the pointer (or accelerating it) energizes the quantum stage clock,
# letting engaged users reach the later stages sooner without changing the
# resting 12-second choreography.
_STAGE_MOTION_BOOST = 0.28
_STAGE_ACCEL_BOOST = 0.07
_STAGE_SPEED_MAX = 1.35
_QDL_TIER_THRESHOLDS = tuple(
    index * _LENSING_STAGE_DURATION
    for index in range(_LENSING_STAGE_COUNT))
_GDL_TIER_THRESHOLDS = tuple(
    _EFFECT_STAGE_DURATION + index * _LENSING_STAGE_DURATION
    for index in range(_LENSING_STAGE_COUNT))
_QGDL_TIER_THRESHOLDS = tuple(
    _MORPH_STAGE_START + _MORPH_STAGE_DURATION
    + index * _LENSING_STAGE_DURATION
    for index in range(_LENSING_STAGE_COUNT))
_LENSING_STAGE_RAMP = _LENSING_STAGE_DURATION
_LENSING_EFFECTS_TOTAL_TIME = (
    _MORPH_STAGE_START + _MORPH_STAGE_DURATION + _EFFECT_STAGE_DURATION)
_LENSING_TOTAL_TIME = _LENSING_EFFECTS_TOTAL_TIME
_LENSING_STAGE_TOTAL = 3 * _LENSING_STAGE_COUNT
_LENSING_SUBTLE_THRESHOLD_SCALE = 1.35
_LENSING_SUBTLE_RAMP_SCALE = 1.15

# Infinity Brain loop continuation played after the four-stage timeline
# completes.  Positions are continuous frame units in [0, 39]; after sealing
# the top (0 -> 7), the hovered loop wraps forward across [7, 39).
_LOOP_FRAME_SPAN = float(_INFINITY_LOOP_FRAME_SPAN)
_LOOP_BOUNCE_START = float(_INFINITY_LOOP_BOUNCE_START)
_LOOP_LEG_DURATION = float(_INFINITY_LOOP_SECONDS)
_LOOP_REWIND_SPEED = 2.8

# QDL artistic character: seven quantized wavepacket injections around the
# pointer well (alternating chirality and order), outgoing wavefronts and a
# traveling geometric wave ripple that deepens with each Energy stage.
_QDL_MODES = (1, -2, 3, -4, 5, -6, 7)
_QDL_SIGMA = 0.29
_QDL_INJECT_GAIN = 0.38
_QDL_TIER_GAIN = (0.90, 1.00, 1.12, 1.22, 1.34, 1.44, 1.54)
_QDL_FLASH_DECAY = 1.30
_QDL_DISPERSION = 0.11
_QDL_DISPERSION_OMEGA = 1.15
_QDL_WAVE_AMPLITUDE = 0.014
_QDL_WAVE_K_BASE = 12.0
_QDL_WAVE_K_STEP = 3.0
_QDL_WAVE_OMEGA_BASE = 3.1
_QDL_WAVE_OMEGA_STEP = 0.55
_QDL_CREST_GAIN = 0.06
_QDL_WAVE_LIGHT_SIGMA = 0.0048
_QDL_CREST_MIN_RADIUS_FRAC = 0.16
_QDL_WAVE_CORE_START = 0.015
_QDL_WAVE_CORE_FULL = 0.11
_QDL_GLINT_LIFE = 0.90
_QDL_GLINT_GAIN = 0.72
_QDL_GLINT_MAX = 12

# Gravitational Distortion Lensing is a second-order relativistic effect
# sourced by the quantum wave field.  Two broad, stately orbital mass wells
# condense on wave-acceleration crests with a wide Schwarzschild core, bending
# entire brain lobes into sweeping tangential Einstein arcs paired with macro
# quadrupole tidal shear and subtle Lense-Thirring frame-dragging swirl.
_GDL_THETA_E_MAX = 0.34
_GDL_POCKET_CORE = 0.145
_GDL_POCKET_MAX = 2
_GDL_POCKET_MIN_SEP = 0.42
_GDL_POCKET_RX = 0.62
_GDL_POCKET_RY = 0.57
_GDL_POCKET_REGION = _GDL_POCKET_RX
_GDL_POCKET_EDGE_FADE = 0.16
_GDL_POCKET_SPREAD = 0.56
_GDL_POCKET_SCORE_FLOOR = 0.40
_GDL_POCKET_THRESHOLD = 0.14
_GDL_POCKET_MATCH_DIST = 0.42
_GDL_POCKET_SPRING = 3.2
_GDL_POCKET_DAMPING = 0.92
_GDL_POCKET_FLOW_DRIFT = 0.48
_GDL_POCKET_MAX_SPEED = 0.95
_GDL_POCKET_DECAY = 2.2
_GDL_POCKET_SHEAR = 0.36
_GDL_POCKET_BIRTH_BOOST = 0.28
_GDL_POCKET_FLASH_DECAY = 2.8
_GDL_POCKET_SIZE_MIN = 0.88
_GDL_POCKET_SIZE_SPAN = 0.32
_GDL_ACCEL_NORM_PERCENTILE = 99.0
_GDL_ACCEL_FIELD_SMOOTH = 12.0
_GDL_ACCEL_TIME_WEIGHT = 0.58
_GDL_MAX_DEFLECT = 0.68
# Radial scale of the smooth quartic falloff applied to each pocket's
# deflection.  Without it, the long-range tail of the lens pushes the whole
# brain silhouette outward during GDL; confining the bend to the pocket keeps
# its local arcs and Einstein rings while preserving the brain's radius.
_GDL_DEFLECT_FALLOFF_RADIUS = 0.55
_GDL_TIDAL_SHEAR = 0.085
_GDL_SWIRL_GAIN = 0.14
_GDL_BREATH = 0.042
_GDL_BREATH_RATE = 1.45
_GDL_QUANTUM_BOOST = 0.18
_GDL_DISPERSION_BOOST = 0.28
_GDL_FLASH_DECAY = 1.25

# QGDL artistic character: spatially selective decoherence.  A traveling
# interference field sweeps the buffer, blending a crisp coherent image with a
# blurred decoherent image in moving wave bands.  Higher Energy stages shorten
# the wavelength, increase the blur radius and sharpen the coherence islands.
_QGDL_MASK_RES = 96
_QGDL_BLUR_SIGMA = 0.0095
_QGDL_MAX_BLUR_MIX = 0.56
_QGDL_CAUSTIC_GAIN = 0.20
# Stage 4 / Finale outward-propagating quantum smoke wave parameters.
# The broad, low-frequency quantum wavepacket is warped by the live
# Schrödinger's Smoke fluid itself so the smoke plumes organically swell and
# billow outward without rigid concentric rings.
_QGDL_OUTWARD_K = 9.5
_QGDL_OUTWARD_OMEGA = 2.6
_QGDL_OUTWARD_GROUP_K = 4.2
_QGDL_OUTWARD_GROUP_OMEGA = 1.25
_QGDL_OUTWARD_MAX_MIX = 0.86
_QGDL_OUTWARD_CAUSTIC_GAIN = 0.22
_QGDL_WAVE_FREQ_BASE = 4.0
_QGDL_WAVE_FREQ_STEP = 1.30
_QGDL_WAVE_OMEGA_BASE = 1.85
_QGDL_WAVE_OMEGA_STEP = 0.34
_QGDL_WAVE_RADIAL_FREQ_BASE = 2.5
_QGDL_WAVE_RADIAL_FREQ_STEP = 0.72
_QGDL_WAVE_RADIAL_OMEGA = 2.65
_QGDL_FLASH_DECAY = 1.35
_QGDL_FLASH_BLUR_BOOST = 0.22
_QGDL_FLASH_MASK_BOOST = 0.18
_QGDL_POCKET_FADE = 0.15
_QGDL_POCKET_ARC_FADE = 0.15
_QGDL_FINE_FREQ = 1.85
_QGDL_FINE_WEIGHT = 0.11
# Incompressible Schrödinger flow (Schrödinger's Smoke) drives QGDL
# coherence/decoherence as a real two-component quantum fluid.
_QGDL_FLUID_WARP = 0.040
_QGDL_FLUID_VEL_SOFT = 1.10
_QGDL_FLUID_DRIVE = 1.00
_QGDL_FLUID_STAGE_GAIN = 1.05
# Step the smoke FFT at the 30 Hz paint cadence so the fluid warp and mask
# glide smoothly without 20 Hz stepping artifacts.
_QGDL_FLUID_STEP_INTERVAL = 0.032
# Quantum finale: standing-wave fringes, counter-rotating lobes, ghost
# superposition echoes, and sparse flash-triggered sparks layered over the
# last QGDL stages and the final singularity hold.
_FINALE_LEVEL_START = 0.35
_FINALE_LEVEL_FULL = 0.90
_FINALE_FRINGE_GAIN = 0.28
_FINALE_FRINGE_DARK = 0.14
_FINALE_FRINGE_FREQ = 20.0
_FINALE_RADIAL_RATE = 2.65
_FINALE_LOBE_RATE = 1.48
_FINALE_LOBES_TWIST = 0.065
_FINALE_TWIST_RADIAL_FREQ = 16.0
_FINALE_TWIST_RADIAL_RATE = 2.05
_FINALE_TWIST_LOBE_RATE = 1.18
_FINALE_ARC_GAIN = 0.28
_FINALE_BEAM_GAIN = 0.34
_FINALE_PHOTON_RING_GAIN = 0.48
_FINALE_PLASMA_GAIN = 0.24
_FINALE_SPARK_WAKE_COOLDOWN = 0.12
_MORPH_COLLAPSE_PINCH = 0.14
_LOCKIN_FLASH_DECAY = 1.65
_QGDL_SPARK_LIFE = 0.94
_QGDL_SPARK_GAIN = 0.96
_QGDL_SPARK_MAX = 44

# Leaving the glyph reverses every active lensing stage smoothly back to the
# brain.  The reversal scales proportionally from a snappy brief-graze exit
# up to ``_REWIND_DURATION`` at full timeline, clamped so a long hold never
# stretches the rewind.
_REWIND_MIN_DURATION = 0.45
_REWIND_DURATION = 1.65

# Three macro lensing effects:
#   Energy I   (QDL)       -> quantum distortion lensing
#   Energy II  (QDL + GDL) -> plus gravitational distortion lensing
#   Energy III (QDL + GDL + QGDL) -> plus quantum-gravity blur dynamics
_ENERGY_STAGE_QUANTUM = 1
_ENERGY_STAGE_GRAVITY = 2
_ENERGY_STAGE_QUANTUM_GRAVITY = 3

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

# Warp work-buffer resolution cap (per side, in pixels).  The glyph is warped
# from an overscanned buffer at up to twice the glyph size, so a low cap
# visibly softened large HiDPI marks.  This cap keeps the large New chat mark
# crisp while still bounding remap work on very large displays.
WARP_WORK_MAX = 768
# Render-time spectral dispersion.  Theme-derived prismatic fringes are gated
# by the active lensing energy and disabled for the expensive glyph layer at
# low energy, so early stages stay clean and fast.
SPECTRAL_DISPERSION_ENABLED = True
# Full prismatic compositing is CPU-heavy on very large buffers; above this
# work size only the cheaper soft bloom carries dispersion while the glyph
# stays crisp and fast.
WARP_DISPERSION_WORK_MAX = 560
_DISPERSION_ENERGY_START = 0.01
_DISPERSION_ENERGY_FULL = 0.18
# The curvature field is smooth, so the coordinate map is evaluated on a
# smaller lattice and bilinearly upsampled before resampling the glyph.
# 96x96 keeps the dreamy warp map fluid while cutting per-frame map work.
WARP_MAP_RES = 96
# Pure-NumPy fallback work cap (smaller to stay within the 30 fps budget when
# OpenCV is not installed; chromatic resampling touches three maps).
WARP_NUMPY_WORK_MAX = 320

# Solver parameters.
_OMEGA0 = 4.0
_WELL_SIGMA = 0.34
_WELL_DEPTH = 9.0
_WALL = 6.0
_PUMP_RATE = 0.72
_PUMP_SIGMA = 0.265
_H = 2.0 / GRID_N

# Once the QDL stages deepen, the gradient-heavy deformation terms scale back
# so the shared Jacobian stabilizer does not contract the whole map (which
# would make the pointer warp feel stiff).  The opening seconds keep their
# full character.
_MAP_RELIEF_START = 0.15
_MAP_RELIEF_FULL = 0.75
_MAP_RELIEF_MAX = 0.75
_FINALE_FLUX_AMPLITUDE = 0.034
_QGDL_FLOW_WARP = 0.20
_QGDL_ACCEL_PHASE = 1.15
_QGDL_MOTION_ANGLE_GAIN = 3.0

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


def _smoothstep(start, end, value):
    t = max(0.0, min(1.0, (float(value) - start) / (end - start)))
    return t * t * (3.0 - 2.0 * t)


def _smooth_grid(values):
    """Separable 1-2-1 blur for a 64x64 wave-field grid."""
    tmp = (
        np.roll(values, -1, axis=1) + 2.0 * values
        + np.roll(values, 1, axis=1)
    ) * 0.25
    return (
        np.roll(tmp, -1, axis=0) + 2.0 * tmp
        + np.roll(tmp, 1, axis=0)
    ) * 0.25


def _soft_normalize_field(values, percentile=_GDL_ACCEL_NORM_PERCENTILE):
    """Normalize a wave-energy grid against a robust peak with soft clipping."""
    flat = np.asarray(values).ravel()
    if flat.size == 0:
        return np.zeros_like(values, dtype=np.float32)
    index = max(
        0, min(flat.size - 1, int(flat.size * float(percentile) / 100.0)))
    scale = float(np.partition(flat, index)[index])
    if scale <= 1e-9:
        return np.zeros_like(values, dtype=np.float32)
    return (1.0 - np.exp(-values / scale)).astype(np.float32)


_COARSE_LATTICE_CACHE: dict[int, tuple] = {}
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


class _LensPocket:
    """A transient gravitational-lensing pocket sourced by wave acceleration."""

    __slots__ = (
        "activity",
        "axis_x",
        "axis_y",
        "flash",
        "life",
        "size",
        "strength",
        "vx",
        "vy",
        "x",
        "y",
    )

    def __init__(self, x, y, activity, axis_x, axis_y, strength,
                 size=1.0, flash=0.0):
        self.x = float(x)
        self.y = float(y)
        self.activity = float(activity)
        self.axis_x = float(axis_x)
        self.axis_y = float(axis_y)
        self.strength = float(strength)
        self.size = float(size)
        self.flash = float(flash)
        self.vx = 0.0
        self.vy = 0.0
        self.life = 1.0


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
        self._warp_maps_cache = None
        self._map_fold_scale = 1.0
        self._ghost_buffer = None
        self._ghost_echo_buffer = None
        self._light_axis_cache = None
        self._reset_lensing_state()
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
        self._rho_prev = self._rho_s.copy()
        self._rho_vel = np.zeros_like(self._rho)
        self._rho_accel = np.zeros_like(self._rho)
        self._wave_accel_field = np.zeros_like(self._rho)
        self._last_compute_time = 0.0
        self._gdl_pockets = []
        self._compute(self._well_x, self._well_y, 0.0)

    def _reset_lensing_state(self):
        """Reset the QDL / GDL / QGDL stage timeline and flashes."""
        self.qdl_tier = 0
        self.gdl_tier = 0
        self.qgdl_tier = 0
        self._qdl_level = 0.0
        self._gdl_level = 0.0
        self._qgdl_level = 0.0
        self._qdl_flash = 0.0
        self._gdl_flash = 0.0
        self._qgdl_flash = 0.0
        self._lockin_flash = 0.0
        self._lockin_triggered = False
        self._spark_wake_cd = 0.0
        self._orbital_chirality = 1.0
        self._gdl_pockets = []
        self._gdl_seen_tier = 0
        self._qdl_glints = []
        self._qgdl_sparks = []
        self._fluid = None
        self._fluid_seen_tier = 0
        self._fluid_sim_time = None
        self._fluid_step_acc = 0.0
        self._qgdl_spark_timer = 0.0
        self._qgdl_spark_serial = 0
        self._loop_position = 0.0
        self._loop_direction = 1.0
        self._rewinding = False
        self._rewind_time = 0.0
        self._rewind_duration = 0.0
        self._rewind_dwell_start = 0.0
        self._rewind_charge_start = 0.0
        self._rewind_loop_active = False
        self._rewind_loop_start = 0.0
        self._rewind_loop_time = 0.0
        self._rewind_loop_duration = 0.0

    # -- public state -----------------------------------------------------

    @property
    def active(self):
        return self.available and (
            self.hw > WARP_SNAP or self._qdl_level > 0.001
            or self._gdl_level > 0.001 or self._qgdl_level > 0.001
            or self._loop_position > 0.001)

    @property
    def should_animate(self):
        return self.available and (
            self._requested or self.hw > 0.001
            or self._qdl_level > 0.001
            or self._gdl_level > 0.001
            or self._qgdl_level > 0.001
            or self._loop_position > 0.001 or not self._reset_done)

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
    def qdl_tier_value(self):
        return self.qdl_tier

    @property
    def qdl_level(self):
        return max(0.0, min(1.0, self._qdl_level))

    @property
    def gdl_level(self):
        return max(0.0, min(1.0, self._gdl_level))

    def _incandescent_highlight_bgr(self, signal_color):
        """Return a luminous BGR float32 highlight derived from the theme.

        ``signal_color`` (``accent_text``) is dark on dark themes so text reads
        on bright accent fills; using it directly for sparks, caustics, and
        photon rings would paint dark smudges.  When the glyph accent itself is
        bright, lift the accent toward incandescent white instead.
        """
        ab, ag, ar = (float(c) / 255.0 for c in self._accent_bgr)
        accent_lum = 0.2126 * ar + 0.7152 * ag + 0.0722 * ab
        if hasattr(signal_color, "blue"):
            sb = signal_color.blueF()
            sg = signal_color.greenF()
            sr = signal_color.redF()
        elif signal_color is not None and len(signal_color) >= 3:
            sr, sg, sb = (float(c) for c in signal_color[:3])
        else:
            sb, sg, sr = ab, ag, ar
        sig_lum = 0.2126 * sr + 0.7152 * sg + 0.0722 * sb
        if accent_lum >= 0.30:
            # Dark theme (bright glyph accent): glow toward incandescent white.
            lift = 0.72
            hb = ab + (1.0 - ab) * lift
            hg = ag + (1.0 - ag) * lift
            hr = ar + (1.0 - ar) * lift
        elif sig_lum > accent_lum + 0.15:
            # Light theme with bright contrast ink: lift accent toward ink.
            hb = ab * 0.22 + sb * 0.78
            hg = ag * 0.22 + sg * 0.78
            hr = ar * 0.22 + sr * 0.78
        else:
            hb = min(1.0, ab + (1.0 - ab) * 0.65)
            hg = min(1.0, ag + (1.0 - ag) * 0.65)
            hr = min(1.0, ar + (1.0 - ar) * 0.65)
        return np.array((hb, hg, hr), dtype=np.float32)

    def _stage2_pre_vapor(self):
        """Return 0.0: the brain stays crisp through Stage 2 and Stage 3."""
        return 0.0

    def _stage4_crystallize(self):
        """Return 0..1 accretion-disk formation factor from Stage 3 morph."""
        return _smoothstep(0.08, 0.92, self.morph_progress)

    def _finale_strength(self):
        """Return 0..1 strength of the last-stage quantum finale effects."""
        span = max(1e-6, _FINALE_LEVEL_FULL - _FINALE_LEVEL_START)
        u = max(0.0, min(1.0, (self.qgdl_level - _FINALE_LEVEL_START) / span))
        return u * u * (3.0 - 2.0 * u)

    def _emit_qgdl_sparks(self, count, *, bias_angle=None):
        """Queue sparse deterministic quantum sparks along the final ring."""
        if np is None:
            return
        for _ in range(max(0, int(count))):
            serial = self._qgdl_spark_serial
            self._qgdl_spark_serial += 1
            if bias_angle is not None:
                spread = 0.55 * math.sin(serial * 2.399963 + self._sim_time)
                angle = (float(bias_angle) + spread) % math.tau
            else:
                angle = (
                    serial * 2.399963 + 0.35 * math.sin(
                        self._sim_time * 0.7 + serial * 0.3)
                ) % math.tau
            radial = 0.32 + 0.14 * (
                0.5 + 0.5 * math.sin(
                    serial * 1.71 + self.qgdl_tier * 0.8))
            seed = abs(
                math.sin(serial * 12.9898 + self.qgdl_tier * 4.1) * 43758.5453
            ) % 1.0
            self._qgdl_sparks.append((
                float(angle), float(radial), float(self._sim_time),
                float(seed)))
        if len(self._qgdl_sparks) > _QGDL_SPARK_MAX:
            del self._qgdl_sparks[:-_QGDL_SPARK_MAX]
        self._qgdl_spark_timer = 0.34 + 0.18 * (
            0.5 + 0.5 * math.sin(self._sim_time * 0.83))

    @property
    def qgdl_level(self):
        return max(0.0, min(1.0, self._qgdl_level))

    @property
    def qdl_flash(self):
        return max(0.0, min(1.0, self._qdl_flash))

    @property
    def gdl_flash(self):
        return max(0.0, min(1.0, self._gdl_flash))

    @property
    def qgdl_flash(self):
        return max(0.0, min(1.0, self._qgdl_flash))

    @property
    def lensing_stage(self):
        """Return total completed Energy stage count (0..21)."""
        return self.qdl_tier + self.gdl_tier + self.qgdl_tier

    @property
    def lensing_progress(self):
        """Return continuous lensing-effect progress in 0..1.

        The three QDL / GDL / QGDL effects each contribute one third.  It
        reaches 1.0 when the third stage completes; the separate
        ``morph_progress`` then drives the final slideshow stage.
        """
        progress = max(0.0, min(
            1.0,
            (self.qdl_level + self.gdl_level + self.qgdl_level)
            / 3.0,
        ))
        if progress >= 1.0 - 1e-9:
            return 1.0
        return progress

    @property
    def morph_progress(self):
        """Return Stage 3 brain-to-accretion-disk progress in 0..1.

        The slideshow holds the brain through Stage 1 (QDL, 0-3s) and Stage 2
        (GDL, 3-6s), advances smoothly into the accretion disk across Stage 3
        (6-9s), and holds at 1.0 throughout Stage 4 (QGDL accretion smoke) and
        the Singularity → Infinity loop continuation.
        """
        if not self.available:
            return 0.0
        dwell = (
            self._virtual_dwell() if self._rewinding
            else max(0.0, float(self._dwell_time)))
        start = self._morph_stage_start()
        duration = max(1e-6, self._morph_stage_duration())
        u = (dwell - start) / duration
        if u <= 1e-9:
            return 0.0
        if u >= 1.0 - 1e-9:
            return 1.0
        return u * u * (3.0 - 2.0 * u)

    @property
    def infinity_loop_position(self):
        """Return continuous loop frame position in [0, 39].

        Position 0 is the open-top accretion disk (also the final brain-morph
        frame), position 7 is the sealed two-hole disk after Seal Top, and
        position 39 closes back onto that same sealed disk.  While hovered the
        loop runs Seal Top once and then wraps forward from 39 back to 7.
        """
        if not self.available:
            return 0.0
        return max(
            0.0, min(_LOOP_FRAME_SPAN, float(self._loop_position)))

    @property
    def infinity_loop_direction(self):
        """Return +1 while the loop advances and -1 while it reverses."""
        return 1 if self._loop_direction >= 0.0 else -1

    @property
    def lensing_effect(self):
        """Return the highest active lensing effect name."""
        if self.qgdl_tier > 0 or self._qgdl_level > 0.001:
            return "QGDL"
        if self.gdl_tier > 0 or self._gdl_level > 0.001:
            return "GDL"
        if self.qdl_tier > 0 or self._qdl_level > 0.001:
            return "QDL"
        return "idle"

    @property
    def gravitational_pull(self):
        """Return the GDL gravitational distortion lensing strength (0..1)."""
        return self.gdl_level

    @property
    def energy_stage(self):
        """Return the active macro lensing effect (0 idle, 1, 2 or 3).

        Energy I is QDL (quantum distortion lensing), Energy II adds GDL
        (gravitational distortion lensing), and Energy III adds QGDL
        (quantum-gravity distortion lensing with wave-like blur).
        """
        if not self.available:
            return 0
        scale = (
            _LENSING_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        if self._qgdl_level > 0.001:
            return _ENERGY_STAGE_QUANTUM_GRAVITY
        if self._requested and (
                self._dwell_time >= _QGDL_TIER_THRESHOLDS[0] * scale):
            return _ENERGY_STAGE_QUANTUM_GRAVITY
        if self._gdl_level > 0.001:
            return _ENERGY_STAGE_GRAVITY
        if self._requested and (
                self._dwell_time >= _GDL_TIER_THRESHOLDS[0] * scale):
            return _ENERGY_STAGE_GRAVITY
        if not self._requested and not self.should_animate:
            return 0
        return _ENERGY_STAGE_QUANTUM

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
        qdl = self.qdl_level
        qdl_flash = self.qdl_flash
        gdl = self.gdl_level
        gdl_flash = self.gdl_flash
        qgdl = self.qgdl_level
        qgdl_flash = self.qgdl_flash
        gesture = min(
            1.0, 0.60 * self._accel_strength
            + 0.35 * self._motion_strength
            + 0.50 * abs(self.turn_signal))
        beat = 0.86 + 0.14 * math.sin(
            self._sim_time * 7.4 + self.center_x * 3.0
            + self.center_y * 2.0)
        level = (
            0.30 + 0.18 * surge + 0.10 * excitation
            + 0.08 * spin_surge + 0.60 * charge + 0.07 * gesture
            + self._scale * (
                0.16 * qdl + 0.10 * qdl_flash
                + 0.10 * gdl + 0.06 * gdl_flash
                + 0.16 * qgdl + 0.10 * qgdl_flash))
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

    def _clear_wave_derivatives(self):
        """Reset temporal wave-acceleration history before a ground state."""
        self._rho_prev = None
        self._last_compute_time = self._sim_time
        if np is not None and self._rho is not None:
            self._rho_vel = np.zeros_like(self._rho)
            self._rho_accel = np.zeros_like(self._rho)
            self._wave_accel_field = np.zeros_like(self._rho)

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
        self._reset_lensing_state()
        self._warp_maps_cache = None
        self._map_fold_scale = 1.0
        self._map_stamp += 1
        self._map_cache = None
        if not self.available:
            return
        self._psi = self._rest.copy()
        self._clear_wave_derivatives()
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
        self._reset_lensing_state()
        self._clear_wave_derivatives()
        self._compute(self._well_x, self._well_y, 0.0)
        self._map_stamp += 1

    # -- simulation -------------------------------------------------------

    def _begin_rewind(self):
        """Start a proportional reversal from the current lensing state.

        Brief grazes unwind snappily (~0.45s), while deeper stages unwind
        gracefully up to ``_REWIND_DURATION`` (1.65s), clamped at the completed
        timeline so a long hold never stretches the reversal.
        """
        max_dwell = max(1e-6, self._max_lensing_dwell())
        start = min(max(0.0, float(self._dwell_time)), max_dwell)
        ratio = max(0.0, min(1.0, start / max_dwell))
        self._rewinding = True
        self._rewind_time = 0.0
        self._rewind_dwell_start = start
        self._rewind_charge_start = max(0.0, float(self.charge))
        self._rewind_duration = (
            _REWIND_MIN_DURATION
            + (_REWIND_DURATION - _REWIND_MIN_DURATION) * math.sqrt(ratio)
        )
        self._rewind_loop_start = max(
            0.0, min(_LOOP_FRAME_SPAN, float(self._loop_position)))
        self._rewind_loop_time = 0.0
        self._rewind_loop_duration = (
            (self._infinity_loop_leg_duration() / _LOOP_REWIND_SPEED)
            * self._rewind_loop_start / _LOOP_FRAME_SPAN
            if self._rewind_loop_start > 1e-6 else 0.0
        )
        self._rewind_loop_active = self._rewind_loop_duration > 1e-6
        self._loop_direction = -1.0

    def _rewind_progress(self):
        if not self._rewinding or self._rewind_duration <= 0.0:
            return 1.0
        return max(0.0, min(
            1.0, self._rewind_time / self._rewind_duration))

    def _virtual_dwell(self):
        if not self._rewinding:
            return max(0.0, float(self._dwell_time))
        progress = self._rewind_progress()
        eased = progress * progress * (3.0 - 2.0 * progress)
        return max(0.0, self._rewind_dwell_start * (1.0 - eased))

    def _stage_threshold_scale(self):
        return (
            _LENSING_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)

    def _stage_ramp_scale(self):
        return (
            _LENSING_STAGE_RAMP
            * (_LENSING_SUBTLE_RAMP_SCALE if self._subtle else 1.0))

    def _morph_stage_start(self):
        """Dwell time at which the Stage 3 brain-to-accretion morph begins."""
        return _MORPH_STAGE_START * self._stage_threshold_scale()

    def _lensing_effects_duration(self):
        """Dwell time at which all three lensing effects (QDL/GDL/QGDL) complete."""
        return (
            max(_QGDL_TIER_THRESHOLDS) * self._stage_threshold_scale()
            + self._stage_ramp_scale())

    def _morph_stage_duration(self):
        """Duration of the Stage 3 brain-to-accretion-disk slideshow."""
        return _MORPH_STAGE_DURATION * self._stage_threshold_scale()

    def _max_lensing_dwell(self):
        """Return the dwell time at which the whole four-stage timeline is full."""
        return max(
            self._lensing_effects_duration(),
            self._morph_stage_start() + self._morph_stage_duration(),
        )

    def _effect_level_for_dwell(self, dwell, thresholds):
        """Return artistic Energy level (0..1) for one lensing effect.

        Each 3/7-second stage contributes an equal share of the effect's
        total energy with a smoothstep ramp, so the final stage is complete
        at the end of its 3/7-second window (3 seconds per effect).
        """
        if not thresholds:
            return 0.0
        scale = self._stage_threshold_scale()
        ramp = max(1e-6, self._stage_ramp_scale())
        level = 0.0
        for threshold in thresholds:
            start = threshold * scale
            if dwell < start:
                continue
            u = min(1.0, max(0.0, (dwell - start) / ramp))
            eased = u * u * (3.0 - 2.0 * u)
            level += eased / float(len(thresholds))
        level = max(0.0, min(1.0, level))
        if level >= 1.0 - 1e-9:
            level = 1.0
        return level

    def _tier_for_dwell(self, dwell, thresholds):
        scale = self._stage_threshold_scale()
        tier = 0
        for threshold in thresholds:
            if dwell >= threshold * scale:
                tier += 1
        return min(len(thresholds), tier)

    def _infinity_loop_leg_duration(self):
        """Return seconds for one full Infinity Brain loop span."""
        scale = (
            _LENSING_SUBTLE_THRESHOLD_SCALE if self._subtle else 1.0)
        return max(1e-6, _LOOP_LEG_DURATION * scale)

    def _update_rewind_clock(self, active, dt):
        if active:
            if self._rewinding:
                if self._rewind_loop_active:
                    # Resume the loop from its current frame with the stage
                    # clock saturated so the lensing levels stay full.
                    self._dwell_time = self._max_lensing_dwell()
                    self._loop_direction = 1.0
                else:
                    # Resume seamlessly from the current virtual dwell.
                    self._dwell_time = self._virtual_dwell()
                    self._loop_direction = 1.0
                self._rewinding = False
                self._rewind_time = 0.0
                self._rewind_duration = 0.0
                self._rewind_loop_active = False
                self._rewind_loop_start = 0.0
                self._rewind_loop_time = 0.0
                self._rewind_loop_duration = 0.0
            return
        if self._was_active:
            self._begin_rewind()
        if not self._rewinding:
            return
        if self._rewind_loop_active:
            # Play the loop backwards from wherever it was when hover ended.
            self._rewind_loop_time = min(
                self._rewind_loop_duration,
                self._rewind_loop_time + dt)
            progress = (
                self._rewind_loop_time / self._rewind_loop_duration
                if self._rewind_loop_duration > 0.0 else 1.0)
            self._loop_position = self._rewind_loop_start * max(
                0.0, 1.0 - progress)
            if progress >= 1.0 - 1e-9:
                self._loop_position = 0.0
                self._rewind_loop_active = False
            return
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
        self._rewind_loop_active = False
        self._rewind_loop_start = 0.0
        self._rewind_loop_time = 0.0
        self._rewind_loop_duration = 0.0
        self._loop_position = 0.0
        self._loop_direction = 1.0
        self._dwell_time = 0.0
        self._interaction_time = 0.0
        self.charge = 0.0
        self.qdl_tier = 0
        self.gdl_tier = 0
        self.qgdl_tier = 0
        self._qdl_level = 0.0
        self._gdl_level = 0.0
        self._qgdl_level = 0.0
        self._qdl_flash = 0.0
        self._gdl_flash = 0.0
        self._qgdl_flash = 0.0
        self._lockin_flash = 0.0
        self._lockin_triggered = False
        self._spark_wake_cd = 0.0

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

    def advance(self, dt):  # noqa: C901 - stage tick orchestrates many envelopes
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
            if self._dwell_time <= 0.05:
                self._pulses = []
                self._pulse_timer = 0.0
            self._emit_pulse(0.76)

        self._advance_hover_weight(active, dt)

        speed = math.hypot(self._well_vx, self._well_vy)
        self._advance_charge(active, speed, dt)
        self._advance_lensing_stages(active, dt)
        self._finish_rewind_frame()
        self._advance_qgdl_fluid(dt, active)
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
                    + 0.45 * self.gdl_level + 0.55 * self.qgdl_level)
                if self._pulse_timer >= _PULSE_INTERVAL:
                    self._pulse_timer -= _PULSE_INTERVAL
                    strength = (
                        0.58 + 0.42 * min(1.0, speed * 0.60)
                        + 0.16 * self.charge
                        + 0.28 * self._accel_strength
                        + 0.20 * self.gdl_level + 0.24 * self.qgdl_level)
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
        if self._gdl_level > 0.001 or self._gdl_pockets:
            self._update_gdl_pockets(dt)

        follow = CENTER_FOLLOW * max(0.0, min(1.0, self.hw * 1.25))
        self.center_x = self._well_x * (1.0 - follow) + self.com_x * follow
        self.center_y = self._well_y * (1.0 - follow) + self.com_y * follow
        self.twist_signal = max(-1.8, min(
            1.8, self.frame_drag * 0.95 + self.spin * 0.9
            + self.turn_signal * 0.85))
        self._map_stamp += 1

    def _stage_clock_speed(self):
        """Return the active timeline speed multiplier (1.0 .. 1.35)."""
        if not self._was_active:
            return 1.0
        motion = max(0.0, min(1.0, float(self._motion_strength)))
        accel = max(0.0, min(1.0, float(self._accel_strength)))
        boost = (
            _STAGE_MOTION_BOOST * motion
            + _STAGE_ACCEL_BOOST * accel)
        return max(1.0, min(_STAGE_SPEED_MAX, 1.0 + boost))

    def _advance_infinity_loop(self, step):
        """Advance the post-finale loop forward, wrapping after Seal Top."""
        self._loop_direction = 1.0
        duration = self._infinity_loop_leg_duration()
        delta = (step / duration) * _LOOP_FRAME_SPAN
        position = self._loop_position + delta
        # Advance through Seal Top (0 -> _LOOP_BOUNCE_START) once, then wrap
        # seamlessly from the final Seal Top frame (_LOOP_FRAME_SPAN) back to
        # the identical post-Seal-Top disk (_LOOP_BOUNCE_START) so the loop
        # never bounces or repeats a half-cycle in reverse.
        cycle_span = _LOOP_FRAME_SPAN - _LOOP_BOUNCE_START
        if position >= _LOOP_FRAME_SPAN and cycle_span > 0.0:
            position = _LOOP_BOUNCE_START + (
                (position - _LOOP_BOUNCE_START) % cycle_span)
        self._loop_position = max(
            0.0, min(_LOOP_FRAME_SPAN, position))

    def _advance_lensing_stages(self, active, dt):
        """Advance the three three-second QDL / GDL / QGDL timeline stages.

        The internal Energy tiers are compressed into 3 seconds per effect:
        QDL occupies 0-3s, GDL 3-6s (holding QDL at full), and QGDL 6-9s
        (holding QDL and GDL at full).  The remaining 9-12s is Stage 4, the
        brain-to-accretion-disk slideshow, during which all three lensing
        levels stay at full strength.  Once the final stage completes the
        Singularity → Infinity loop ping-pongs until hover ends.  Pointer
        motion accelerates the active stage clock up to 1.35x.  Leaving
        reverses the loop first, then rewinds the same clock so every effect
        unwinds in reverse.
        """
        leaving = self._was_active and not active
        if active:
            step = dt * self._stage_clock_speed()
            max_dwell = self._max_lensing_dwell()
            was_saturated = self._dwell_time >= max_dwell - 1e-9
            self._dwell_time = min(
                self._dwell_time + step, max_dwell)
            if was_saturated and self._dwell_time >= max_dwell - 1e-9:
                self._advance_infinity_loop(step)

        if active or self._rewinding:
            dwell = (
                self._dwell_time if active else self._virtual_dwell())
            if self._rewinding:
                self._dwell_time = dwell

            qdl_target = self._tier_for_dwell(
                dwell, _QDL_TIER_THRESHOLDS)
            gdl_target = self._tier_for_dwell(
                dwell, _GDL_TIER_THRESHOLDS)
            qgdl_target = self._tier_for_dwell(
                dwell, _QGDL_TIER_THRESHOLDS)

            if active:
                while self.qdl_tier < qdl_target:
                    self.qdl_tier += 1
                    self._excite_orbital(self.qdl_tier)
                    self._emit_pulse(0.96 + 0.18 * self.qdl_tier)
                    self._qdl_flash = 1.0
                while self.gdl_tier < gdl_target:
                    self.gdl_tier += 1
                    # Act 1 -> Act 2 beat: stronger condensation wave on GDL ignition.
                    pulse_gain = (
                        1.38 if self.gdl_tier == 1
                        else 1.05 + 0.16 * self.gdl_tier)
                    self._emit_pulse(pulse_gain)
                    self._gdl_flash = 1.0
                while self.qgdl_tier < qgdl_target:
                    self.qgdl_tier += 1
                    self._emit_pulse(1.18 + 0.18 * self.qgdl_tier)
                    self._qgdl_flash = 1.0
            else:
                if leaving:
                    if self.qdl_tier > 0:
                        collapse = (
                            (0.88 + 0.22 * self.qdl_tier)
                            * (0.70 + 0.30 * self._qdl_level))
                        self._emit_pulse(collapse)
                        self._qdl_flash = max(self._qdl_flash, 0.90)
                    if self.gdl_tier > 0:
                        self._emit_pulse(
                            1.05 + 0.16 * self.gdl_tier)
                        self._gdl_flash = max(self._gdl_flash, 0.90)
                    if self.qgdl_tier > 0:
                        self._emit_pulse(
                            1.18 + 0.18 * self.qgdl_tier)
                        self._qgdl_flash = max(self._qgdl_flash, 0.90)
                self.qdl_tier = min(self.qdl_tier, qdl_target)
                self.gdl_tier = min(self.gdl_tier, gdl_target)
                self.qgdl_tier = min(self.qgdl_tier, qgdl_target)

            self._qdl_level = self._effect_level_for_dwell(
                dwell, _QDL_TIER_THRESHOLDS)
            self._gdl_level = self._effect_level_for_dwell(
                dwell, _GDL_TIER_THRESHOLDS)
            self._qgdl_level = self._effect_level_for_dwell(
                dwell, _QGDL_TIER_THRESHOLDS)
        else:
            self._dwell_time = 0.0
            self.qdl_tier = 0
            self.gdl_tier = 0
            self.qgdl_tier = 0
            self._qdl_level = 0.0
            self._gdl_level = 0.0
            self._qgdl_level = 0.0

        self._qdl_flash *= math.exp(-dt * _QDL_FLASH_DECAY)
        if self._qdl_flash < 0.001:
            self._qdl_flash = 0.0
        self._gdl_flash *= math.exp(-dt * _GDL_FLASH_DECAY)
        if self._gdl_flash < 0.001:
            self._gdl_flash = 0.0
        self._qgdl_flash *= math.exp(-dt * _QGDL_FLASH_DECAY)
        if self._qgdl_flash < 0.001:
            self._qgdl_flash = 0.0
        mp = self.morph_progress
        if active and mp >= 0.995 and not self._lockin_triggered:
            # Stage 3 -> Stage 4 lock-in signature beat.
            self._lockin_triggered = True
            self._lockin_flash = 1.0
            self._emit_pulse(1.42)
        elif mp < 0.85:
            self._lockin_triggered = False
        self._lockin_flash *= math.exp(-dt * _LOCKIN_FLASH_DECAY)
        if self._lockin_flash < 0.001:
            self._lockin_flash = 0.0

    def _advance_hover_weight(self, active, dt):
        """Spring the hover weight and manage idle reset timing."""
        if active:
            target = 1.0
        elif self._rewinding:
            energy = max(
                self._qdl_level,
                self._gdl_level,
                self._qgdl_level,
            )
            target = min(0.92, 0.92 * energy)
        elif max(self._qdl_level, self._gdl_level, self._qgdl_level) > 0.0:
            target = min(
                0.92,
                0.92 * max(
                    self._qdl_level,
                    self._gdl_level,
                    self._qgdl_level),
            )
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
                    and max(
                        self._qdl_level,
                        self._gdl_level,
                        self._qgdl_level) <= 0.0
                    and not self._rewinding
                    and not self._reset_done):
                self._snap_to_rest()
                self._reset_done = True
        else:
            self._idle_time = 0.0
            self._reset_done = False

    def _excite_orbital(self, tier):
        """Inject one QDL Energy stage's orbital wavepacket."""
        index = max(0, min(len(_QDL_MODES) - 1, int(tier) - 1))
        mode = _QDL_MODES[index]
        order = abs(mode)
        chirality = 1.0 if mode >= 0 else -1.0
        dx = self._x - self._well_x
        dy = self._y - self._well_y
        sigma = _QDL_SIGMA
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
            _QDL_INJECT_GAIN * self._scale
            * _QDL_TIER_GAIN[index])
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

        # Second-order wave acceleration: temporal second derivative of the
        # smoothed probability density, blended with spatial density
        # curvature.  Local crests of this field become the pockets of
        # gravitational lensing once GDL stages are active.
        previous = self._rho_prev
        dt_compute = self._sim_time - self._last_compute_time
        if previous is not None and dt_compute > 1e-5:
            rho_vel = (rho_s - previous) / dt_compute
            rho_accel = (rho_vel - self._rho_vel) / dt_compute
            accel_s = _smooth_grid(np.clip(rho_accel, -1e4, 1e4))
            blend = 1.0 - math.exp(-dt_compute * 14.0)
            self._rho_accel += (accel_s - self._rho_accel) * blend
            vel_blend = 1.0 - math.exp(-dt_compute * 9.0)
            self._rho_vel += (rho_vel - self._rho_vel) * vel_blend
        elif previous is not None:
            self._rho_accel *= 0.92
        self._rho_prev = rho_s.copy()
        self._last_compute_time = self._sim_time

        curv_energy = _smooth_grid(np.abs(lap))
        time_energy = _smooth_grid(np.abs(self._rho_accel))
        curv_norm = _soft_normalize_field(curv_energy)
        time_norm = _soft_normalize_field(time_energy)
        wave_accel = (
            (1.0 - _GDL_ACCEL_TIME_WEIGHT) * curv_norm
            + _GDL_ACCEL_TIME_WEIGHT * time_norm
        )
        wave_accel = _smooth_grid(wave_accel)
        support = rho_s / max(float(rho_s.max()), 1e-9)
        wave_accel *= 0.35 + 0.65 * np.sqrt(
            np.clip(support / 0.25, 0.0, 1.0))
        field = np.clip(wave_accel, 0.0, 1.0).astype(np.float32)
        previous_field = self._wave_accel_field
        if (previous_field is not None
                and float(previous_field.max()) > 1e-6
                and dt_compute > 1e-5):
            field_blend = 1.0 - math.exp(
                -dt_compute * _GDL_ACCEL_FIELD_SMOOTH)
            field = (
                previous_field * (1.0 - field_blend)
                + field * field_blend
            ).astype(np.float32)
        self._wave_accel_field = field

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

    def _advance_qgdl_fluid(self, dt, active):
        """Drive the incompressible Schrödinger flow for Stage 4 accretion smoke.

        The fluid activates only once Stage 4 begins (after the Stage 3 morph
        forms the accretion disk), seeding from live gravitational lensing
        pockets and propagating smoke outward via the Schrödinger wave equation.
        """
        if not self.available or not SchrodingerFluid.available:
            return
        if self._qgdl_level <= 0.001 and self.qgdl_tier <= 0:
            if self._fluid is not None:
                self._fluid = None
            self._fluid_seen_tier = 0
            return
        if self._fluid is None:
            self._fluid = SchrodingerFluid()
            self._fluid_seen_tier = 0
            self._fluid_sim_time = float(self._sim_time)
            self._fluid_step_acc = 0.0
        fluid = self._fluid
        if self._gdl_pockets and self._qgdl_level > 0.001:
            fluid.seed_from_pockets(
                self._gdl_pockets, dt,
                strength=0.32 * self._scale * self.qgdl_level)
        if self.qgdl_tier > self._fluid_seen_tier:
            for tier in range(
                    self._fluid_seen_tier + 1, self.qgdl_tier + 1):
                kick_strength = (
                    _QGDL_FLUID_STAGE_GAIN * self._scale
                    * max(0.28, self.qgdl_level))
                fluid.stage_kick(
                    tier, float(self._well_x), float(self._well_y),
                    strength=kick_strength)
        self._fluid_seen_tier = self.qgdl_tier
        crystal = self._stage4_crystallize()
        if active and self._qgdl_level > 0.001:
            fluid.drive(
                dt, float(self._well_x), float(self._well_y),
                strength=(
                    _QGDL_FLUID_DRIVE * self._scale
                    * (0.35 + 0.65 * self.qgdl_level)
                    * (1.0 - 0.30 * crystal)))
        if self._qgdl_level > 0.001:
            fluid.outward_wave_drive(
                dt,
                strength=(
                    max(0.35, crystal) * self._scale
                    * max(0.3, self.qgdl_level)))
        self._fluid_step_acc += dt
        if self._fluid_step_acc >= _QGDL_FLUID_STEP_INTERVAL:
            step_dt = self._fluid_step_acc
            self._fluid_step_acc = 0.0
            fluid.step(step_dt)
            self._fluid_sim_time = float(self._sim_time)

    def _fluid_coherence_mask(self, width, height):
        fluid = self._fluid
        if fluid is None:
            return None
        if (self._fluid_sim_time is None
                or abs(float(self._sim_time)
                       - float(self._fluid_sim_time)) > 0.25):
            return None
        return fluid.coherence_mask(width, height)

    def _update_gdl_pockets(self, dt):
        """Condense/decay elliptical lens pockets on wave-acceleration crests."""
        if np is None:
            return
        gdl = self.gdl_level
        if gdl <= 0.001:
            if self._gdl_pockets:
                self._gdl_pockets = []
            self._gdl_seen_tier = self.gdl_tier
            return
        field = self._wave_accel_field
        if field is None or field.size == 0:
            self._gdl_pockets = []
            return

        # Elliptical glyph-coverage envelope with a soft edge fade so pockets
        # condense over the silhouette rather than in the empty buffer corners.
        rx = _GDL_POCKET_RX
        ry = _GDL_POCKET_RY
        radial = np.sqrt((self._x / rx) ** 2 + (self._y / ry) ** 2)
        edge = np.clip(
            (1.0 - radial) / _GDL_POCKET_EDGE_FADE, 0.0, 1.0)
        falloff = edge * edge * (3.0 - 2.0 * edge)
        floor = _GDL_POCKET_SCORE_FLOOR
        selection = np.where(
            (radial <= 1.0) & (field >= _GDL_POCKET_THRESHOLD),
            field * (floor + (1.0 - floor) * falloff),
            0.0,
        ).astype(np.float32)

        count = max(
            2,
            min(
                _GDL_POCKET_MAX,
                2 + round((_GDL_POCKET_MAX - 2) * gdl),
            ),
        )
        min_sep_sq = _GDL_POCKET_MIN_SEP ** 2
        pool = selection.copy()
        candidates = []
        for _ in range(count):
            index = int(np.argmax(pool))
            iy, ix = divmod(index, GRID_N)
            if float(pool[iy, ix]) <= 1e-5:
                break
            x = float(-1.0 + (ix + 0.5) * _H)
            y = float(-1.0 + (iy + 0.5) * _H)
            activity = float(field[iy, ix])
            gx = float(
                field[iy, min(GRID_N - 1, ix + 1)]
                - field[iy, max(0, ix - 1)])
            gy = float(
                field[min(GRID_N - 1, iy + 1), ix]
                - field[max(0, iy - 1), ix])
            norm = math.hypot(gx, gy)
            if norm > 1e-6:
                axis_x = gx / norm
                axis_y = gy / norm
            else:
                radius = math.hypot(x / rx, y / ry)
                axis_x = x / max(radius, 1e-6) if radius > 1e-6 else 1.0
                axis_y = y / max(radius, 1e-6) if radius > 1e-6 else 0.0
            candidates.append((x, y, activity, axis_x, axis_y))
            # Hard exclusion keeps pockets from overlapping; the softer spread
            # penalty encourages them to distribute across the glyph.
            dx_grid = self._x - x
            dy_grid = self._y - y
            dist_sq = dx_grid * dx_grid + dy_grid * dy_grid
            pool = np.where(dist_sq < min_sep_sq, 0.0, pool)
            dist = np.sqrt(dist_sq)
            spread = np.clip(
                dist / max(1e-6, _GDL_POCKET_SPREAD), 0.0, 1.0)
            pool *= floor + (1.0 - floor) * spread
            pool = pool.astype(np.float32)

        if self.gdl_tier > self._gdl_seen_tier:
            for pocket in self._gdl_pockets:
                pocket.flash = max(pocket.flash, 0.85)
        self._gdl_seen_tier = self.gdl_tier

        step = max(0.0, min(0.1, float(dt)))
        target_blend = 1.0 - math.exp(-step * 6.0)
        spring = _GDL_POCKET_SPRING
        damping = _GDL_POCKET_DAMPING
        used = set()
        updated = []
        for pocket in self._gdl_pockets:
            best_index = -1
            best_distance = _GDL_POCKET_MATCH_DIST ** 2
            for index, candidate in enumerate(candidates):
                if index in used:
                    continue
                dx = candidate[0] - pocket.x
                dy = candidate[1] - pocket.y
                distance = dx * dx + dy * dy
                if distance < best_distance:
                    best_distance = distance
                    best_index = index
            if best_index >= 0:
                used.add(best_index)
                cx, cy, activity, axis_x, axis_y = candidates[best_index]
                # Critically damped spring gives pockets inertia instead of
                # snapping directly onto fast-moving acceleration crests.
                ax_acc = (
                    (cx - pocket.x) * spring * spring
                    - pocket.vx * 2.0 * spring * damping)
                ay_acc = (
                    (cy - pocket.y) * spring * spring
                    - pocket.vy * 2.0 * spring * damping)
                pocket.vx += ax_acc * step
                pocket.vy += ay_acc * step
                speed = math.hypot(pocket.vx, pocket.vy)
                if speed > _GDL_POCKET_MAX_SPEED:
                    limit = _GDL_POCKET_MAX_SPEED / max(speed, 1e-6)
                    pocket.vx *= limit
                    pocket.vy *= limit
                pocket.x += pocket.vx * step
                pocket.y += pocket.vy * step
                # Let the Bohmian probability current carry each pocket a
                # little with the wave flow as well.
                flow_x = self._sample(
                    self._flow_x_sat, pocket.x, pocket.y)
                flow_y = self._sample(
                    self._flow_y_sat, pocket.x, pocket.y)
                pocket.x += flow_x * step * _GDL_POCKET_FLOW_DRIFT
                pocket.y += flow_y * step * _GDL_POCKET_FLOW_DRIFT
                ux = pocket.x / rx
                uy = pocket.y / ry
                radius = math.hypot(ux, uy)
                if radius > 1.0:
                    pocket.x /= radius
                    pocket.y /= radius
                pocket.activity += (activity - pocket.activity) * target_blend
                ax = pocket.axis_x + (axis_x - pocket.axis_x) * target_blend
                ay = pocket.axis_y + (axis_y - pocket.axis_y) * target_blend
                norm = math.hypot(ax, ay)
                if norm > 1e-6:
                    pocket.axis_x = ax / norm
                    pocket.axis_y = ay / norm
                target = 0.55 + 0.45 * pocket.activity
                pocket.strength += (target - pocket.strength) * target_blend
                pocket.flash *= math.exp(
                    -step * _GDL_POCKET_FLASH_DECAY)
                pocket.life = 1.0
                updated.append(pocket)
            else:
                pocket.life -= step * _GDL_POCKET_DECAY
                if pocket.life > 0.0:
                    decay = max(0.0, 1.0 - step * 3.0)
                    pocket.strength *= decay
                    pocket.vx *= decay
                    pocket.vy *= decay
                    pocket.flash *= math.exp(
                        -step * _GDL_POCKET_FLASH_DECAY)
                    updated.append(pocket)
        for index, candidate in enumerate(candidates):
            if index in used:
                continue
            if len(updated) >= count:
                break
            cx, cy, activity, axis_x, axis_y = candidate
            mass_ratio = 1.12 if len(updated) == 0 else 0.84
            size = (
                _GDL_POCKET_SIZE_MIN + _GDL_POCKET_SIZE_SPAN * (
                    0.5 + 0.5 * math.sin(cx * 17.3 + cy * 29.1 + 0.7))
            ) * mass_ratio
            updated.append(_LensPocket(
                cx, cy, activity, axis_x, axis_y,
                strength=0.55 + 0.45 * activity,
                size=size, flash=1.0,
            ))
        self._gdl_pockets = updated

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

    def _coarse_map(self, mres, chroma=0.0):  # noqa: C901 - multi-stage warp map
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
            qdl = self.qdl_level
            qdl_flash = self.qdl_flash
            relief = _smoothstep(
                _MAP_RELIEF_START, _MAP_RELIEF_FULL, qdl)
            relief_factor = 1.0 - _MAP_RELIEF_MAX * relief
            final_relief = _smoothstep(0.05, 0.50, self.qgdl_level)
            final_factor = 1.0 - 0.78 * final_relief
            flow_factor = 1.0 - 0.58 * final_relief
            map_factor = relief_factor * final_factor
            intensity = (
                _ENERGY_MAP_BASELINE
                + (_ENERGY_MAP_CEILING - _ENERGY_MAP_BASELINE)
                * self.charge
                + 0.10 * self.gdl_level
                + _GDL_QUANTUM_BOOST
                * self.gdl_level * self.gdl_level
                + 0.18 * self.qgdl_level)
            power = WARP_POWER * scale * hw * intensity * flow_factor
            radius = WARP_RADIUS
            quantum = (
                QUANTUM_COUPLING * scale * intensity * map_factor)
            dens_boost = 1.0 + 0.90 * qdl + 0.40 * qdl_flash
            curv_boost = 1.0 + 0.75 * qdl + 0.40 * qdl_flash
            shear_boost = 1.0 + 0.75 * qdl + 0.35 * qdl_flash
            shear_gain = (
                0.085 * BOHMIAN_SHEAR * scale * hw * intensity
                * shear_boost * map_factor)
            twist_gain = TWIST_GAIN * scale * intensity * map_factor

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
            curv *= map_factor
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
                    self._motion_strength * hw * intensity * env
                    * flow_factor)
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
                    self._accel_strength * hw * intensity * env
                    * flow_factor)
                kick = _ACCEL_WARP_KICK * drive_a
                focus = _ACCEL_WARP_FOCUS * drive_a
                offset = kick + along_a * focus
                src_x = src_x + adir_x * offset
                src_y = src_y + adir_y * offset

            # Outgoing wavefront pulses ripple radially across the glyph.
            # Directional pulses are beamed along the gesture vector.
            pulse_amp = (
                _PULSE_DISPLACEMENT * hw * scale * intensity
                * flow_factor)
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
                    fade *= _smoothstep(
                        _PULSE_EMIT_START, _PULSE_EMIT_FULL, front)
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

            # QDL artistic wave-like motion: a traveling quantum wave ripple
            # centered on the pointer whose wavelength shortens and whose
            # amplitude deepens through the seven QDL Energy stages.
            wave_amp = (
                _QDL_WAVE_AMPLITUDE * scale * qdl * hw * intensity
                * flow_factor)
            if wave_amp > 1e-5:
                tier = max(1, int(self.qdl_tier))
                wave_x = qx - float(self._well_x)
                wave_y = qy - float(self._well_y)
                wave_r = np.sqrt(wave_x * wave_x + wave_y * wave_y)
                wave_r_safe = np.maximum(wave_r, np.float32(1e-4))
                theta_wave = np.arctan2(wave_y, wave_x)
                k_wave = (
                    _QDL_WAVE_K_BASE
                    + _QDL_WAVE_K_STEP * (tier - 1))
                omega_wave = (
                    _QDL_WAVE_OMEGA_BASE
                    + _QDL_WAVE_OMEGA_STEP * (tier - 1))
                mode_index = min(
                    tier - 1, max(0, len(_QDL_MODES) - 1))
                mode = _QDL_MODES[mode_index]
                phase = (
                    k_wave * wave_r_safe
                    - omega_wave * self._sim_time
                    + abs(mode) * 0.35 * theta_wave
                    * self._orbital_chirality)
                ripple = np.sin(phase)
                ripple *= wave_amp
                ripple *= env
                core_gate = np.empty_like(wave_r)
                _smoothstep_array(
                    _QDL_WAVE_CORE_START, _QDL_WAVE_CORE_FULL,
                    wave_r, out=core_gate)
                ripple *= core_gate
                np.divide(wave_x, wave_r_safe, out=scratch)
                src_x = src_x + scratch * ripple
                np.divide(wave_y, wave_r_safe, out=scratch)
                src_y = src_y + scratch * ripple

            # world -> normalized buffer coordinate (0 .. 1).  The fold-free
            # stabilizer protects the quantum ripple map; the gravitational
            # lens below is intentionally allowed to fold so its companion
            # image can appear.
            inv_half = 0.5 / BUFFER_WORLD_HALF
            unit_x = src_x * inv_half + 0.5
            unit_y = src_y * inv_half + 0.5
            unit_x, unit_y, self._map_fold_scale = _stabilize_coordinate_map(
                unit_x, unit_y, mres, unit)
            world_x = (unit_x - np.float32(0.5)) / np.float32(inv_half)
            world_y = (unit_y - np.float32(0.5)) / np.float32(inv_half)

            # GDL gravitational distortion lensing: pockets of lensing
            # condense on crests of wave acceleration and drift with the
            # interference pattern.  During Stage 3-4, pockets ease slightly
            # so the accretion disk remains crisp while keeping active
            # gravitational lensing alongside the quantum wiggles and smoke.
            crystal = self._stage4_crystallize()
            gdl = self.gdl_level
            pockets = self._gdl_pockets
            if gdl > 1e-4 and pockets:
                breath = 1.0 + _GDL_BREATH * math.sin(
                    self._sim_time * _GDL_BREATH_RATE
                    + self.gdl_tier * 0.7)
                qgdl = self.qgdl_level
                theta_base = (
                    _GDL_THETA_E_MAX * gdl * self._scale * breath
                    * (1.0 + 0.18 * self.gdl_flash)
                    * (1.0 - _QGDL_POCKET_FADE * qgdl)
                    * (1.0 - 0.25 * crystal))
                weights = [
                    max(0.04, pocket.strength * pocket.life)
                    * pocket.size
                    for pocket in pockets
                ]
                total_weight = max(1e-6, sum(weights))
                defl_total_x = np.zeros_like(world_x, dtype=np.float32)
                defl_total_y = np.zeros_like(world_y, dtype=np.float32)
                core_sq = np.float32(
                    _GDL_POCKET_CORE * _GDL_POCKET_CORE)
                falloff_scale = np.float32(
                    1.0 / (_GDL_DEFLECT_FALLOFF_RADIUS ** 4))
                for index, (pocket, weight) in enumerate(
                        zip(pockets, weights, strict=True)):
                    share = weight / total_weight
                    birth = 1.0 + _GDL_POCKET_BIRTH_BOOST * pocket.flash
                    theta_sq = np.float32(
                        theta_base * theta_base * share * birth)
                    if float(theta_sq) <= 1e-8:
                        continue
                    dx = qx - np.float32(pocket.x)
                    dy = qy - np.float32(pocket.y)
                    lens_r2 = dx * dx + dy * dy
                    deflect = theta_sq / (lens_r2 + core_sq)
                    deflect *= np.exp(
                        -(lens_r2 * lens_r2) * falloff_scale)
                    shear = 1.0 + _GDL_POCKET_SHEAR * (
                        0.25 + 0.75 * pocket.activity)
                    squeeze = 1.0 / math.sqrt(max(1.0, shear))
                    ax = np.float32(pocket.axis_x)
                    ay = np.float32(pocket.axis_y)
                    along = dx * ax + dy * ay
                    perp = -dx * ay + dy * ax
                    along *= np.float32(shear)
                    perp *= np.float32(squeeze)
                    sheared_x = ax * along - ay * perp
                    sheared_y = ay * along + ax * perp
                    # Add gentle Lense-Thirring frame-dragging swirl around
                    # each orbital mass well so folds curve into sweeping arcs.
                    chirality = np.float32(
                        _GDL_SWIRL_GAIN * (1.0 if index % 2 == 0 else -1.0))
                    defl_total_x += (
                        sheared_x - sheared_y * chirality) * deflect
                    defl_total_y += (
                        sheared_y + sheared_x * chirality) * deflect
                defl_mag = np.sqrt(
                    defl_total_x * defl_total_x
                    + defl_total_y * defl_total_y)
                limit = np.float32(_GDL_MAX_DEFLECT)
                scale_down = np.minimum(
                    np.float32(1.0),
                    limit / np.maximum(defl_mag, np.float32(1e-6)))
                world_x = world_x - defl_total_x * scale_down
                world_y = world_y - defl_total_y * scale_down

                # Macro quadrupole tidal shear: stretches spacetime tangentially
                # across the silhouette along the primary orbital axis so the
                # entire brain feels weighted by relativistic curvature.
                tidal_amp = np.float32(
                    _GDL_TIDAL_SHEAR * gdl * self._scale
                    * (1.0 - 0.25 * crystal))
                if float(tidal_amp) > 1e-4:
                    p0 = pockets[0]
                    t_angle = (
                        math.atan2(p0.axis_y, p0.axis_x)
                        + 0.25 * math.sin(self._sim_time * 0.8))
                    c2 = np.float32(math.cos(2.0 * t_angle))
                    s2 = np.float32(math.sin(2.0 * t_angle))
                    tidal_env = np.exp(
                        -(world_x * world_x + world_y * world_y)
                        * np.float32(0.85))
                    tx = (c2 * world_x + s2 * world_y) * tidal_env * tidal_amp
                    ty = (s2 * world_x - c2 * world_y) * tidal_env * tidal_amp
                    world_x = world_x + tx
                    world_y = world_y + ty

            # Quantum finale: counter-rotating angular lobes and a standing
            # wave twist deform the last singularity frame while it holds.
            finale = self._finale_strength()
            if finale > 1e-4:
                t = np.float32(self._sim_time)
                flow_phase = (
                    float(self.center_x) * 1.6
                    - float(self.center_y) * 1.3
                    + float(self.spin) * 0.55
                    + float(self._motion_strength) * 0.45)
                world_r = np.sqrt(world_x * world_x + world_y * world_y)
                world_theta = np.arctan2(world_y, world_x)
                radial_beat = np.sin(
                    np.float32(_FINALE_TWIST_RADIAL_FREQ) * world_r
                    - np.float32(_FINALE_TWIST_RADIAL_RATE) * t
                    + np.float32(0.75 * flow_phase))
                lobe_a = np.sin(
                    np.float32(3.0) * world_theta
                    - np.float32(_FINALE_TWIST_LOBE_RATE) * t
                    + np.float32(1.15 * flow_phase))
                lobe_b = np.sin(
                    np.float32(3.0) * world_theta
                    + np.float32(_FINALE_TWIST_LOBE_RATE * 0.78) * t
                    + np.float32(1.1)
                    - np.float32(0.85 * flow_phase))
                lobe_mix = (
                    np.float32(0.55) * lobe_a
                    + np.float32(0.45) * lobe_b)
                twist_amp = (
                    _FINALE_LOBES_TWIST * self._scale * finale
                    * (0.85 + 0.25 * abs(float(self.spin))
                       + 0.20 * float(self._accel_strength)))
                twist = (
                    np.float32(twist_amp)
                    * lobe_mix
                    * (np.float32(0.55) + np.float32(0.45) * radial_beat))
                cos_twist = np.cos(twist)
                sin_twist = np.sin(twist)
                twisted_x = cos_twist * world_x - sin_twist * world_y
                twisted_y = sin_twist * world_x + cos_twist * world_y
                world_x = twisted_x
                world_y = twisted_y

                # Smooth low-frequency flux waves make the final ring undulate
                # like a fluid probability field without tripping the Jacobian
                # strain limiter.
                wave_t = np.float32(self._sim_time)
                phase = np.float32(flow_phase)
                flux_x = np.sin(
                    np.float32(4.6) * world_y
                    + np.float32(2.1) * wave_t
                    + np.float32(1.3) * phase
                    + np.float32(0.8) * np.sin(
                        np.float32(3.1) * world_x
                        - np.float32(1.4) * wave_t))
                flux_y = np.cos(
                    np.float32(4.2) * world_x
                    - np.float32(1.8) * wave_t
                    - np.float32(1.1) * phase
                    + np.float32(0.7) * np.sin(
                        np.float32(2.8) * world_y
                        + np.float32(1.6) * wave_t))
                flux_amp = np.float32(
                    _FINALE_FLUX_AMPLITUDE * self._scale * finale
                    * (1.0 - 0.62 * crystal))
                world_x = world_x + flux_amp * flux_x
                world_y = world_y + flux_amp * flux_y

            fluid = self._fluid
            if fluid is not None and self._qgdl_level > 0.001:
                fluid_strength = (
                    _smoothstep(0.0, 0.75, self.qgdl_level) * 0.75)
                if fluid_strength > 1e-3:
                    smooth_vx, smooth_vy = fluid.smooth_velocity()
                    if smooth_vx is None:
                        smooth_vx, smooth_vy = fluid.vel_x, fluid.vel_y
                    fluid_x = bilinear(smooth_vx)
                    fluid_y = bilinear(smooth_vy)
                    flow_mask_field = fluid.coherence_field()
                    if flow_mask_field is not None:
                        flow_mask = bilinear(flow_mask_field)
                    else:
                        flow_mask = np.float32(0.5)
                    fluid_amp = np.float32(
                        _QGDL_FLUID_WARP * self._scale * fluid_strength)
                    local_amp = fluid_amp * (
                        np.float32(0.62) + np.float32(0.55) * flow_mask)
                    world_x = world_x + local_amp * np.tanh(
                        fluid_x * np.float32(_QGDL_FLUID_VEL_SOFT))
                    world_y = world_y + local_amp * np.tanh(
                        fluid_y * np.float32(_QGDL_FLUID_VEL_SOFT))

            # Stage 4 event-horizon collapse pinch: smoothly draws the brain
            # silhouette inward toward the accretion equator mid-morph and
            # relaxes cleanly to zero at both endpoints (0.0 and 1.0).
            mp = self.morph_progress
            if 0.002 < mp < 0.998:
                pinch = np.float32(
                    (math.sin(math.pi * mp) ** 1.35)
                    * _MORPH_COLLAPSE_PINCH * self._scale)
                env_pinch = np.exp(
                    -(world_x * world_x + world_y * world_y)
                    * np.float32(1.4))
                world_x = world_x * (
                    np.float32(1.0) + np.float32(0.35) * pinch * env_pinch)
                world_y = world_y * (
                    np.float32(1.0) + pinch * env_pinch)

            final_x = world_x * np.float32(inv_half) + np.float32(0.5)
            final_y = world_y * np.float32(inv_half) + np.float32(0.5)
            base = (
                np.ascontiguousarray(final_x, dtype=np.float32),
                np.ascontiguousarray(final_y, dtype=np.float32),
            )
            # Dispersion shifts each band as a fraction of the local warp
            # displacement, keeping spectral bands coherent and local.
            dispersion_energy = (
                _ENERGY_DISPERSION_BASELINE
                + (_ENERGY_DISPERSION_CEILING
                   - _ENERGY_DISPERSION_BASELINE) * self.charge
                + 0.28 * self.gdl_level
                + _GDL_DISPERSION_BOOST * self.gdl_level * self.gdl_flash
                + 0.25 * self.qgdl_level)
            dispersion_gain = (
                CHROMATIC_SPREAD * scale * dispersion_energy * inv_half)
            dispersion_x = world_x - qx
            dispersion_y = world_y - qy
            if qdl > 1e-4 or qdl_flash > 1e-4:
                # Orbital coherence: a slowly rotating tangential dispersion
                # swirl around the pointer whose chirality follows the last
                # excited QDL mode.
                inv_r = 1.0 / np.maximum(
                    np.sqrt(rc_x * rc_x + rc_y * rc_y), 0.12)
                tangent_x = -rc_y * inv_r
                tangent_y = rc_x * inv_r
                orbit_angle = np.arctan2(rc_y, rc_x)
                phase = self._orbital_chirality * (
                    orbit_angle
                    - _QDL_DISPERSION_OMEGA * self._sim_time)
                coherence = 0.5 + 0.5 * np.cos(phase)
                orbit_world = (
                    _QDL_DISPERSION * scale * env
                    * (0.70 * qdl + 0.35 * qdl_flash)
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

    def _coarse_map_dispersion(self, mres):
        """Return the cached spectral dispersion offset for the base map."""
        self._coarse_map(mres, 0.0)
        if self._map_cache is None:
            return None
        maps = self._map_cache[1]
        dispersion = maps.get("dispersion")
        if dispersion is None:
            return None
        return dispersion

    def warp(self, source, accent=None, *, dispersion_palette=None,
             dispersion_scale=1.0, signal_color=None, light_gain=1.0,
             glyph_glow=True):
        """Return ``source`` resampled through QDL/GDL and QGDL blur waves."""
        if not self.available or source is None or source.isNull():
            return source
        if (self.hw <= WARP_SNAP and self._qdl_level <= 0.001
                and self._gdl_level <= 0.001
                and self._qgdl_level <= 0.001):
            return source
        if accent is not None:
            self.set_accent(accent)
        if dispersion_palette is not None:
            self.set_dispersion_palette(dispersion_palette)
        try:
            strength = max(0.0, min(2.0, float(dispersion_scale)))
        except (TypeError, ValueError):
            strength = 1.0
        # Dispersion follows the artistic energy of the lensing effects:
        # clean at rest and in the first moments of hover, prismatic once the
        # wavepacket has charged.  Subtle motion keeps less fringing.
        energy = max(
            self._qdl_level, self._gdl_level, self._qgdl_level,
            0.75 * max(self._qdl_flash, self._gdl_flash, self._qgdl_flash),
        )
        gate = max(0.0, min(1.0, (
            energy - _DISPERSION_ENERGY_START)
            / max(1e-6, _DISPERSION_ENERGY_FULL - _DISPERSION_ENERGY_START)))
        gate = gate * gate * (3.0 - 2.0 * gate)
        strength *= gate * self._scale
        errors = _WARP_ERRORS + _CV2_ERRORS
        cv2 = _get_cv2()
        result = None
        if cv2 is not None:
            try:
                result = _warp_quantum_cv2(
                    self, source, cv2, strength)
            except errors:
                result = None
        if result is None:
            try:
                result = _warp_quantum_numpy(self, source, strength)
            except errors:
                # A visual flourish must never take down a paint pass.
                return source
        if self._qgdl_level > 0.001 or self._qgdl_flash > 0.001:
            result = self._apply_qgdl_wave(result, highlight=glyph_glow)
        if signal_color is not None and glyph_glow:
            if (light_gain >= 0.8
                    and self._finale_strength() > 0.01):
                result = self._apply_finale_ghosts(
                    result, signal_color, light_gain)
            result = self._apply_lensing_light(
                result, signal_color, light_gain)
        return result

    def _apply_lensing_light(self, image, signal_color, gain=1.0):  # noqa: C901 - layered light pass
        """Blend a themed photon-ring highlight into lensed glyph pixels.

        The highlight never expands the silhouette: it only brightens existing
        premultiplied glyph coverage toward the paired contrast ink along the
        gravitational Einstein ring.  During QGDL the ring breaks into
        slowly rotating interference arcs.
        """
        if np is None or image is None or image.isNull():
            return image
        gdl = self.gdl_level
        qdl = self.qdl_level
        if gdl <= 0.002 and qdl <= 0.01:
            return image
        try:
            if image.format() != QImage.Format.Format_ARGB32_Premultiplied:
                image = image.convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied)
            width, height = image.width(), image.height()
            if width <= 4 or height <= 4:
                return image
            # During active hover (Stage 2-4), use the incandescent theme
            # highlight so Einstein arcs, caustics, photon rings, and sparks
            # glow brightly on both dark and light themes instead of painting
            # dark grooves; preserve explicit signal_color for direct/static
            # callers.
            if (self._dwell_time > 0.01 or self.qgdl_level > 0.01
                    or self.morph_progress > 0.01):
                signal = self._incandescent_highlight_bgr(signal_color)
            elif hasattr(signal_color, "blue"):
                signal = np.array(
                    (signal_color.blueF(), signal_color.greenF(),
                     signal_color.redF()), dtype=np.float32)
            else:
                signal = np.array(
                    (float(signal_color[2]), float(signal_color[1]),
                     float(signal_color[0])), dtype=np.float32)
            scale = 2.0 * BUFFER_WORLD_HALF
            dst = np.frombuffer(
                image.bits(), dtype=np.uint8,
                count=width * height * 4,
            ).reshape(height, width, 4)
            alpha_active = dst[..., 3] > 0
            active_rows = np.flatnonzero(alpha_active.any(axis=1))
            active_cols = np.flatnonzero(alpha_active.any(axis=0))
            if active_rows.size == 0 or active_cols.size == 0:
                return image
            alpha_y0 = int(active_rows[0])
            alpha_y1 = int(active_rows[-1]) + 1
            alpha_x0 = int(active_cols[0])
            alpha_x1 = int(active_cols[-1]) + 1

            signal_scale = signal
            light_gain = max(0.0, min(2.0, float(gain)))
            detail_layer = light_gain >= 0.9
            # Accumulate every ring / glint / arc contribution in one weight
            # map over the active glyph bbox, then composite once.  The old
            # per-shape path converted the same RGB crops to float on every
            # ring, which dominated the hover frame cost.
            weight_map = np.zeros(
                (alpha_y1 - alpha_y0, alpha_x1 - alpha_x0),
                dtype=np.float32)

            def paint_weight(x0, x1, y0, y1, weight):
                local_weight = np.clip(weight, 0.0, 0.82)
                local = weight_map[
                    y0 - alpha_y0:y1 - alpha_y0,
                    x0 - alpha_x0:x1 - alpha_x0]
                local += (np.float32(1.0) - local) * local_weight
                np.clip(local, 0.0, 0.96, out=local)

            def blend_ring(cx, cy, radius, sigma, amp,
                           arcs_phase=None, arcs_depth=0.0, arcs_count=3,
                           axis_x=1.0, axis_y=0.0, shear=1.0,
                           halo_gain=0.22):
                if amp <= 0.002 or radius <= 0.5:
                    return
                major = math.sqrt(max(1.0, float(shear)))
                reach = radius * major + sigma * 4.8
                x0 = max(alpha_x0, math.floor(cx - reach))
                x1 = min(alpha_x1, math.ceil(cx + reach) + 1)
                y0 = max(alpha_y0, math.floor(cy - reach))
                y1 = min(alpha_y1, math.ceil(cy + reach) + 1)
                if x1 <= x0 or y1 <= y0:
                    return
                xs = np.arange(x0, x1, dtype=np.float32)
                xs -= float(cx)
                xs = xs[None, :]
                ys = np.arange(y0, y1, dtype=np.float32)
                ys -= float(cy)
                ys = ys[:, None]
                ax = float(axis_x)
                ay = float(axis_y)
                along = xs * ax + ys * ay
                perp = ys * ax - xs * ay
                # Elliptical ring aligned with the pocket's wave-acceleration
                # shear: major axis stretched by sqrt(shear), minor squeezed.
                inv_major = 1.0 / major
                dist_sq = along * inv_major
                dist_sq *= dist_sq
                perp_scaled = perp * major
                dist_sq += perp_scaled * perp_scaled
                dist = np.sqrt(dist_sq, out=dist_sq)
                offset = dist - float(radius)
                offset /= max(sigma, 1e-4)
                profile = offset * offset
                profile *= -0.5
                np.exp(profile, out=profile)
                halo = np.abs(offset)
                halo *= (-1.0 / 3.0)
                halo += 1.0
                np.maximum(halo, 0.0, out=halo)
                halo *= halo
                halo *= float(halo_gain)
                profile += halo
                if arcs_phase is not None and arcs_depth > 0.0:
                    # Recurrence for cos(n * theta + phase) avoids atan2 and
                    # trig over every ring pixel; the interference arcs run
                    # every frame during QGDL/finale.
                    np.maximum(dist, 1e-4, out=dist)
                    np.reciprocal(dist, out=dist)
                    cos_t = along * dist
                    sin_t = perp * dist
                    cn = cos_t
                    sn = sin_t
                    for _ in range(2, max(1, int(arcs_count)) + 1):
                        cn_next = cn * cos_t
                        cn_next -= sn * sin_t
                        sn_next = sn * cos_t
                        sn_next += cn * sin_t
                        cn, sn = cn_next, sn_next
                    phase = float(arcs_phase)
                    arcs = cn * math.cos(phase)
                    arcs -= sn * math.sin(phase)
                    arcs *= float(arcs_depth)
                    arcs += float(1.0 - arcs_depth)
                    profile *= arcs
                profile *= float(amp)
                paint_weight(x0, x1, y0, y1, profile)

            if gdl > 0.002 and self._gdl_pockets:
                breath = 1.0 + _GDL_BREATH * math.sin(
                    self._sim_time * _GDL_BREATH_RATE
                    + self.gdl_tier * 0.7)
                qgdl = self.qgdl_level
                theta_base = (
                    _GDL_THETA_E_MAX * gdl * self._scale * breath
                    * (1.0 + 0.12 * self.gdl_flash)
                    * (1.0 - _QGDL_POCKET_FADE * qgdl))
                weights = [
                    max(0.04, pocket.strength * pocket.life)
                    * pocket.size
                    for pocket in self._gdl_pockets
                ]
                total_weight = max(1e-6, sum(weights))
                sigma = max(1.0, min(width, height) * 0.0044)
                for index, (pocket, weight) in enumerate(
                        zip(self._gdl_pockets, weights, strict=True)):
                    share = weight / total_weight
                    birth = 1.0 + _GDL_POCKET_BIRTH_BOOST * pocket.flash
                    theta_e = theta_base * math.sqrt(share * birth)
                    radius = theta_e / scale * float(width - 1)
                    if radius <= 0.5:
                        continue
                    ring_radius = radius * (1.0 + 0.045 * pocket.flash)
                    cx = (pocket.x / scale + 0.5) * float(width - 1)
                    cy = (pocket.y / scale + 0.5) * float(height - 1)
                    pocket_sigma = sigma * (0.82 + 0.30 * pocket.size)
                    shear = 1.0 + _GDL_POCKET_SHEAR * (
                        0.25 + 0.75 * pocket.activity)
                    amp = (
                        self._scale * gdl * light_gain
                        * (0.72 + 0.28 * pocket.activity)
                        * (0.28 + 0.30 * max(
                            self.gdl_flash, 0.65 * self.qgdl_flash))
                        * (1.0 + 1.0 * pocket.flash)
                        * (1.0 - _QGDL_POCKET_ARC_FADE * qgdl))
                    if qgdl > 0.002:
                        blend_ring(
                            cx, cy, ring_radius, pocket_sigma, amp,
                            arcs_phase=(
                                -self._sim_time * 2.35
                                + self.qgdl_tier * 0.55
                                + index * 0.85),
                            arcs_depth=0.34 + 0.20 * qgdl,
                            arcs_count=3,
                            axis_x=pocket.axis_x,
                            axis_y=pocket.axis_y,
                            shear=shear,
                            halo_gain=0.16)
                    else:
                        blend_ring(
                            cx, cy, ring_radius, pocket_sigma, amp,
                            arcs_phase=(
                                -self._sim_time * 0.95
                                + index * 1.55
                                + pocket.x * 1.2),
                            arcs_depth=0.24 + 0.14 * pocket.flash,
                            arcs_count=2,
                            axis_x=pocket.axis_x,
                            axis_y=pocket.axis_y,
                            shear=shear,
                            halo_gain=0.18)

            # Outgoing QDL wavefronts leave a faint crisp light crest on the
            # fold pixels as each ripple crosses the glyph.
            if qdl > 0.01 and self._pulses:
                limit = 0.34 * float(max(width, height))
                min_crest_radius = (
                    _QDL_CREST_MIN_RADIUS_FRAC * float(max(width, height)))
                candidates = []
                for pulse in self._pulses:
                    px, py, born, strength = pulse[:4]
                    age = self._sim_time - born
                    if age <= 0.0 or age >= _PULSE_LIFE:
                        continue
                    fade = 1.0 - age / _PULSE_LIFE
                    fade = (
                        fade * fade * math.exp(-age * _PULSE_DECAY)
                        * float(strength))
                    if fade <= 0.035:
                        continue
                    radius = _PULSE_SPEED * age / scale * float(width - 1)
                    if radius < min_crest_radius or radius > limit:
                        continue
                    candidates.append(
                        (fade, px, py, radius, age))
                candidates.sort(key=lambda item: item[0], reverse=True)
                ring_count = 1
                for fade, px, py, radius, age in candidates[:ring_count]:
                    cx = (px / scale + 0.5) * float(width - 1)
                    cy = (py / scale + 0.5) * float(height - 1)
                    sigma = max(
                        1.1,
                        min(width, height) * _QDL_WAVE_LIGHT_SIGMA
                        * (1.0 + 0.26 * age))
                    amp = (
                        _QDL_CREST_GAIN * self._scale * qdl * fade
                        * light_gain)
                    blend_ring(
                        cx, cy, radius, sigma, amp, halo_gain=0.08)

            finale = self._finale_strength()
            if finale > 0.01:
                # Counter-rotating interference corona arcs wrap the final
                # singularity, painted only on existing glyph pixels.  The
                # soft bloom skips them to stay cheap; its pocket/fringe
                # lighting already carries the glow.
                if detail_layer:
                    arc_center = (width - 1) * 0.5
                    arc_specs = (
                        (0.24, 0.38, 1.45, 2, 0.72, 0.34),
                        (0.35, 0.30, -1.10, 3, 0.80, 0.30),
                        (0.47, 0.24, 0.82, 5, 0.86, 0.26),
                    )
                    for index, (
                            radius_world, amp_scale, rate, arcs_count,
                            arcs_depth, sigma_frac) in enumerate(arc_specs):
                        arc_radius = (
                            radius_world / max(scale, 1e-6)
                            * float(max(1, width - 1)))
                        if arc_radius <= 0.5:
                            continue
                        arc_sigma = max(
                            1.0, min(width, height) * 0.004 * sigma_frac)
                        arc_amp = (
                            _FINALE_ARC_GAIN * self._scale * light_gain
                            * finale * amp_scale
                            * (1.0 + 0.18 * float(self._motion_strength)))
                        if arc_amp <= 0.002:
                            continue
                        blend_ring(
                            arc_center, arc_center, arc_radius, arc_sigma,
                            arc_amp,
                            arcs_phase=(
                                self._sim_time * rate + index * 1.37
                                + float(self.center_x) * 1.2
                                - float(self.center_y) * 0.9),
                            arcs_depth=arcs_depth,
                            arcs_count=arcs_count,
                            halo_gain=0.10)

                # Standing-wave fringes from counter-rotating angular lobes
                # and a radial probability wave, clipped to existing pixels.
                axis_cache = self._light_axis_cache
                if (axis_cache is None
                        or axis_cache[0] != width
                        or axis_cache[1] != height):
                    full_x = (
                        np.arange(width, dtype=np.float32)
                        / np.float32(max(1, width - 1)) - np.float32(0.5)
                    ) * np.float32(scale)
                    full_y = (
                        np.arange(height, dtype=np.float32)
                        / np.float32(max(1, height - 1)) - np.float32(0.5)
                    ) * np.float32(scale)
                    axis_cache = (width, height, full_x, full_y)
                    self._light_axis_cache = axis_cache
                x_world = axis_cache[2][alpha_x0:alpha_x1][None, :]
                y_world = axis_cache[3][alpha_y0:alpha_y1][:, None]
                radius = np.sqrt(
                    x_world * x_world + y_world * y_world)
                theta = np.arctan2(y_world, x_world)
                t_finale = np.float32(self._sim_time)
                flow_phase = (
                    float(self.center_x) * 1.9
                    - float(self.center_y) * 1.5
                    + float(self.spin) * 0.75
                    + float(self._motion_strength) * 0.6)
                radial_wave = np.sin(
                    np.float32(_FINALE_FRINGE_FREQ) * radius
                    - np.float32(_FINALE_RADIAL_RATE) * t_finale
                    + np.float32(0.8 * flow_phase))
                lobe_a = np.sin(
                    np.float32(3.0) * theta
                    - np.float32(_FINALE_LOBE_RATE) * t_finale
                    + np.float32(1.05 * flow_phase))
                lobe_b = np.sin(
                    np.float32(3.0) * theta
                    + np.float32(_FINALE_LOBE_RATE * 0.78) * t_finale
                    + np.float32(1.15)
                    - np.float32(0.8 * flow_phase))
                lobes = np.float32(0.5) * (lobe_a + lobe_b)
                interference = radial_wave * (
                    np.float32(0.55) + np.float32(0.45) * lobes)
                morph_hold = _smoothstep(0.35, 1.0, self.morph_progress)
                # Soften rigid concentric standing-wave stripes once the
                # accretion disk forms so the organic smoke wave, photon ring,
                # and streaming plasma carry the motion without bullseye bands.
                fringe_atten = 1.0 - 0.78 * morph_hold
                fade_gain = (
                    self._scale * light_gain * finale * fringe_atten
                    * (1.0 + 0.22 * float(self._accel_strength)))
                bright_map = (
                    np.clip(interference, 0.0, 1.0)
                    * np.float32(_FINALE_FRINGE_GAIN * fade_gain))
                dark_map = (
                    np.clip(-interference, 0.0, 1.0)
                    * np.float32(_FINALE_FRINGE_DARK * fade_gain))
                # Cursor-steered relativistic Doppler beaming, radiant inner
                # photon ring, and streaming plasma filaments on the accretion
                # disk during the Stage 4 / Finale hold.
                if morph_hold > 0.01:
                    motion = max(0.0, min(1.0, float(self._motion_strength)))
                    bx = (
                        float(self.center_x) * (1.0 - 0.55 * motion)
                        + float(self._motion_dir_x) * (0.55 * motion))
                    by = (
                        float(self.center_y) * (1.0 - 0.55 * motion)
                        + float(self._motion_dir_y) * (0.55 * motion))
                    beam_angle = (
                        math.atan2(by, bx)
                        if (bx * bx + by * by) > 1e-5
                        else 0.0)
                    beam_cos = np.cos(theta - np.float32(beam_angle))
                    # Incandescent inner photon ring hugging the accretion
                    # cavity rim + hot equatorial disk core ridge.
                    photon_rim = np.exp(
                        -((radius - np.float32(0.32))
                          / np.float32(0.055)) ** 2)
                    equator_core = (
                        np.exp(-(y_world / np.float32(0.048)) ** 2)
                        * np.exp(-(x_world / np.float32(0.68)) ** 2))
                    rim_env = np.maximum(
                        photon_rim, equator_core * np.float32(0.85))
                    # Streaming orbital plasma filaments swirling around the
                    # disk arches and equatorial plane.
                    plasma = np.float32(0.5) + np.float32(0.5) * np.sin(
                        np.float32(5.0) * theta
                        - np.float32(2.8) * t_finale
                        + np.float32(14.0) * radius
                        + np.float32(0.9 * flow_phase))
                    plasma = plasma * plasma
                    ring_env = np.exp(
                        -((radius - np.float32(0.40))
                          / np.float32(0.24)) ** 2)
                    hold_gain = np.float32(
                        self._scale * light_gain * morph_hold)
                    bright_map = bright_map + (
                        rim_env * np.float32(_FINALE_PHOTON_RING_GAIN)
                        * hold_gain
                        + plasma * ring_env
                        * np.float32(_FINALE_PLASMA_GAIN) * hold_gain)
                    beam_amp = np.float32(
                        _FINALE_BEAM_GAIN * (0.45 + 0.55 * motion)) * hold_gain
                    bright_map = bright_map + (
                        np.clip(beam_cos, 0.0, 1.0) * ring_env * beam_amp)
                    dark_map = dark_map + (
                        np.clip(-beam_cos, 0.0, 1.0) * ring_env
                        * (beam_amp * np.float32(0.45)))
                if self._lockin_flash > 0.01:
                    lock_ring = np.exp(
                        -((radius - np.float32(0.44))
                          / np.float32(0.11)) ** 2)
                    bright_map = bright_map + (
                        lock_ring * np.float32(
                            0.42 * self._lockin_flash * self._scale
                            * light_gain))

                # Composite the accumulated ring/arc weights and the
                # signed interference fringes in one float pass.
                if float(weight_map.max()) > 1e-4 or fade_gain > 1e-4:
                    crop = dst[
                        alpha_y0:alpha_y1, alpha_x0:alpha_x1]
                    alpha = crop[..., 3].astype(np.float32)[..., None]
                    rgb = crop[..., :3].astype(np.float32)
                    target = alpha * signal_scale[None, None, :]
                    total_bright = (
                        weight_map
                        + bright_map * (np.float32(1.0) - weight_map))
                    np.clip(total_bright, 0.0, 0.96, out=total_bright)
                    total_dark = np.clip(
                        dark_map, 0.0, 0.85)[..., None]
                    rgb *= (np.float32(1.0) - total_dark)
                    rgb += (
                        target - rgb
                    ) * total_bright[..., None]
                    crop[..., :3] = np.clip(
                        rgb + 0.5, 0.0, 255.0).astype(np.uint8)
                return image

            if float(weight_map.max()) > 1e-4:
                crop = dst[alpha_y0:alpha_y1, alpha_x0:alpha_x1]
                alpha = crop[..., 3].astype(np.float32)[..., None]
                rgb = crop[..., :3].astype(np.float32)
                target = alpha * signal_scale[None, None, :]
                rgb += (target - rgb) * weight_map[..., None]
                crop[..., :3] = np.clip(
                    rgb + 0.5, 0.0, 255.0).astype(np.uint8)
            return image
        except _WARP_ERRORS:
            return image

    def _apply_finale_ghosts(self, image, signal_color, gain=1.0):
        """Add faint theme-split superposition echoes of the final glyph."""
        if image is None or image.isNull():
            return image
        strength = self._finale_strength() * max(0.0, min(2.0, float(gain)))
        if strength <= 0.01:
            return image
        try:
            if image.format() != QImage.Format.Format_ARGB32_Premultiplied:
                image = image.convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied)
            width, height = image.width(), image.height()
            if width <= 8 or height <= 8:
                return image
            inc = self._incandescent_highlight_bgr(signal_color)
            base_tint = QColor.fromRgbF(
                float(inc[2]), float(inc[1]), float(inc[0]))
            ab, ag, ar = (float(c) / 255.0 for c in self._accent_bgr)
            is_dark_glyph = (0.2126 * ar + 0.7152 * ag + 0.0722 * ab) < 0.30
            # Split the three superposition echoes across the active theme's
            # dispersion palette (cool / incandescent / warm) so colored themes
            # get a radiant chromatic corona while neutral themes stay neutral.
            palette = self._dispersion_palette_key
            if palette is not None and len(palette) >= 5:
                cool_rgb = palette[0]
                warm_rgb = palette[-1]
                cool_tint = QColor.fromRgbF(
                    0.50 * cool_rgb[0] + 0.50 * base_tint.redF(),
                    0.50 * cool_rgb[1] + 0.50 * base_tint.greenF(),
                    0.50 * cool_rgb[2] + 0.50 * base_tint.blueF())
                warm_tint = QColor.fromRgbF(
                    0.50 * warm_rgb[0] + 0.50 * base_tint.redF(),
                    0.50 * warm_rgb[1] + 0.50 * base_tint.greenF(),
                    0.50 * warm_rgb[2] + 0.50 * base_tint.blueF())
            else:
                cool_tint = base_tint
                warm_tint = base_tint

            ghost_w = max(4, width // 3)
            ghost_h = max(4, height // 3)
            if (self._ghost_buffer is None
                    or self._ghost_buffer.width() != ghost_w
                    or self._ghost_buffer.height() != ghost_h):
                self._ghost_buffer = QImage(
                    ghost_w, ghost_h,
                    QImage.Format.Format_ARGB32_Premultiplied)
            if (self._ghost_echo_buffer is None
                    or self._ghost_echo_buffer.width() != ghost_w
                    or self._ghost_echo_buffer.height() != ghost_h):
                self._ghost_echo_buffer = QImage(
                    ghost_w, ghost_h,
                    QImage.Format.Format_ARGB32_Premultiplied)
            ghost = self._ghost_buffer
            echo_buf = self._ghost_echo_buffer
            ghost.fill(Qt.GlobalColor.transparent)

            cx = width * 0.5
            cy = height * 0.5
            sx = ghost_w / float(width)
            sy = ghost_h / float(height)
            t = self._sim_time
            flow_phase = (
                float(self.center_x) * 1.7
                - float(self.center_y) * 1.4
                + float(self.spin) * 0.5
                + float(self._motion_strength) * 0.8)
            motion_boost = 1.0 + 0.55 * min(
                1.0,
                float(self._motion_strength)
                + 0.5 * float(self._accel_strength))
            echoes = (
                (
                    2.6 * math.sin(t * 0.33 + flow_phase * 1.4)
                    + flow_phase * 1.1,
                    1.018 + 0.009 * math.cos(
                        t * 0.47 + flow_phase * 1.2),
                    0.55 + 0.45 * math.sin(
                        t * 0.53 + flow_phase * 1.5),
                    cool_tint,
                ),
                (
                    -(2.2 * math.sin(
                        t * 0.29 + 1.1 - flow_phase * 1.2))
                    - flow_phase * 0.9,
                    0.985 + 0.008 * math.sin(
                        t * 0.51 + 0.5 - flow_phase * 1.1),
                    0.55 + 0.45 * math.sin(
                        t * 0.47 + 1.4 - flow_phase * 1.3),
                    base_tint,
                ),
                # A third wider counter-rotating corona echo frames the settled
                # accretion disk with a delicate luminous plasma halo.
                (
                    -(4.0 * math.sin(
                        t * 0.21 + 2.3 - flow_phase * 1.5))
                    - flow_phase * 1.3,
                    1.042 + 0.012 * math.sin(
                        t * 0.37 + 1.2 + flow_phase * 0.8),
                    0.50 + 0.50 * math.sin(
                        t * 0.41 + 2.3 - flow_phase * 1.6),
                    warm_tint,
                ),
            )
            acc = QPainter(ghost)
            acc.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for angle, scale_factor, phase, tint in echoes:
                opacity = min(
                    0.18,
                    strength * self._scale * motion_boost * (
                        0.045 + 0.065 * phase))
                if opacity <= 0.002:
                    continue
                echo_buf.fill(Qt.GlobalColor.transparent)
                ep = QPainter(echo_buf)
                ep.setRenderHint(QPainter.RenderHint.Antialiasing)
                ep.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                ep.scale(sx, sy)
                ep.setOpacity(opacity)
                ep.translate(cx, cy)
                ep.rotate(angle)
                ep.scale(scale_factor, scale_factor)
                ep.translate(-cx, -cy)
                ep.drawImage(0, 0, image)
                ep.resetTransform()
                ep.setOpacity(1.0)
                ep.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_SourceIn)
                ep.fillRect(echo_buf.rect(), tint)
                ep.end()
                acc.drawImage(0, 0, echo_buf)
            acc.end()
            compositor = QPainter(image)
            compositor.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform)
            if not is_dark_glyph:
                compositor.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_Plus)
            compositor.drawImage(
                QRectF(0.0, 0.0, float(width), float(height)), ghost)
            compositor.end()
            return image
        except _WARP_ERRORS:
            return image

    def _outward_quantum_wave_mask(
        self, width, height, x0, y0, x1, y1, fluid_ribbon=None,
    ):
        """Return a 0..1 organic outward-propagating quantum smoke wave mask.

        Instead of stamping rigid concentric circles over the smoke, the live
        Schrödinger fluid's own smoke field warps the radial wave phase so the
        organic plumes themselves swell, billow, and propagate outward from the
        accretion horizon.
        """
        scale = 2.0 * BUFFER_WORLD_HALF
        axis_cache = self._light_axis_cache
        if (axis_cache is None
                or axis_cache[0] != width
                or axis_cache[1] != height):
            full_x = (
                np.arange(width, dtype=np.float32)
                / np.float32(max(1, width - 1)) - np.float32(0.5)
            ) * np.float32(scale)
            full_y = (
                np.arange(height, dtype=np.float32)
                / np.float32(max(1, height - 1)) - np.float32(0.5)
            ) * np.float32(scale)
            axis_cache = (width, height, full_x, full_y)
            self._light_axis_cache = axis_cache
        xw = axis_cache[2][x0:x1][None, :]
        yw = axis_cache[3][y0:y1][:, None]
        radius = np.sqrt(xw * xw + yw * yw)
        theta = np.arctan2(yw, xw)
        t = np.float32(self._sim_time)
        motion = np.float32(max(0.0, min(1.0, float(self._motion_strength))))
        # Warp radial phase by both the Schrödinger fluid's smoke wisps and the
        # live TDSE probability density |ψ|² so accretion-disk smoke propagates
        # organically via Schrödinger's wave equation.
        r_eff = radius
        if fluid_ribbon is not None:
            r_eff = r_eff - np.float32(0.18) * (
                fluid_ribbon - np.float32(0.5))
        rho_s = getattr(self, "_rho_s", None)
        if rho_s is not None:
            rho_max = float(np.max(rho_s))
            if rho_max > 1e-6:
                rho_norm = (rho_s / np.float32(rho_max)).astype(
                    np.float32, copy=False)
                gx = np.clip(
                    (xw + np.float32(1.0)) * np.float32(0.5 * GRID_N - 0.5),
                    np.float32(0.0), np.float32(GRID_N - 1.0))
                gy = np.clip(
                    (yw + np.float32(1.0)) * np.float32(0.5 * GRID_N - 0.5),
                    np.float32(0.0), np.float32(GRID_N - 1.0))
                ix = np.rint(gx).astype(np.int32)
                iy = np.rint(gy).astype(np.int32)
                psi_density = rho_norm[iy, ix]
                r_eff = r_eff + np.float32(0.08) * psi_density
        # Broad, silky outgoing wavepacket breath + gentle azimuthal drift.
        carrier = np.float32(0.5) + np.float32(0.5) * np.cos(
            np.float32(_QGDL_OUTWARD_K) * r_eff
            - np.float32(_QGDL_OUTWARD_OMEGA) * t
            + np.float32(0.45) * np.sin(
                np.float32(2.0) * theta - np.float32(1.1) * t))
        # Smooth, non-spiky probability envelope.
        crest = carrier * (np.float32(0.35) + np.float32(0.65) * carrier)
        group = np.float32(0.60) + np.float32(0.40) * np.cos(
            np.float32(_QGDL_OUTWARD_GROUP_K) * r_eff
            - np.float32(_QGDL_OUTWARD_GROUP_OMEGA) * t
            - np.float32(0.4) * motion)
        radial_gate = _smoothstep_array(0.22, 0.38, radius)
        return np.clip(
            crest * group * radial_gate,
            np.float32(0.0), np.float32(1.0)).astype(np.float32, copy=False)

    def _apply_qgdl_wave(self, image, highlight=True):
        """Propagate Schrödinger-wave smoke off the formed accretion disk.

        Runs exclusively in Stage 4 (and the Finale hold) after the Stage 3
        morph completes, so the brain glyph stays crisp during Stages 1-3 and
        smoke billows outward from the accretion disk via the Schrödinger wave
        equation while QDL and GDL remain active.
        """
        if np is None or image is None or image.isNull():
            return image
        crystal = max(0.35, self._stage4_crystallize())
        fluid_level = self.qgdl_level * (1.0 - 0.45 * crystal)
        wave_level = self.qgdl_level * crystal
        level = max(fluid_level, wave_level)
        flash = self.qgdl_flash * (1.0 - 0.35 * crystal)
        if level <= 0.015 and flash <= 0.015:
            return image
        try:
            if image.format() != QImage.Format.Format_ARGB32_Premultiplied:
                image = image.convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied)
            width, height = image.width(), image.height()
            if width <= 1 or height <= 1:
                return image
            src = np.frombuffer(
                image.constBits(), dtype=np.uint8,
                count=width * height * 4,
            ).reshape(height, width, 4)
            # The glyph occupies only the centre of the larger warp buffer.
            # Restrict the blur/smear/composite work to the active alpha bbox
            # (with a blur kernel margin) so transparent surround costs
            # nothing, while the result image keeps the full buffer shape.
            alpha_active = src[..., 3] > 0
            active_rows = np.flatnonzero(alpha_active.any(axis=1))
            active_cols = np.flatnonzero(alpha_active.any(axis=0))
            if active_rows.size == 0 or active_cols.size == 0:
                return image
            tier = max(1, int(self.qgdl_tier))
            strength = min(1.25, level + 0.12 * flash)
            sigma = max(
                0.55,
                max(width, height) * _QGDL_BLUR_SIGMA * strength
                * (0.76 + 0.06 * tier)
                * (1.0 + 1.15 * crystal))
            pad = math.ceil(sigma * 3.2)
            y0 = max(0, int(active_rows[0]) - pad)
            y1 = min(height, int(active_rows[-1]) + 1 + pad)
            x0 = max(0, int(active_cols[0]) - pad)
            x1 = min(width, int(active_cols[-1]) + 1 + pad)
            crop = np.ascontiguousarray(src[y0:y1, x0:x1])
            crop_h, crop_w = crop.shape[:2]
            cv2 = _get_cv2()
            if cv2 is not None:
                # Blur a smaller copy for broad QGDL wave bands: the blur is
                # strongly low-pass, so this is visually equivalent to a large
                # full-resolution kernel at a fraction of the frame cost.
                factor = 0.25 if sigma >= 4.0 else 0.5
                small_w = max(2, round(crop_w * factor))
                small_h = max(2, round(crop_h * factor))
                if (small_w, small_h) != (crop_w, crop_h):
                    small_clean = cv2.resize(
                        crop, (small_w, small_h),
                        interpolation=cv2.INTER_AREA)
                    small_blurred = cv2.GaussianBlur(
                        small_clean, (0, 0),
                        sigmaX=sigma * small_w / float(crop_w),
                        sigmaY=sigma * small_h / float(crop_h),
                        borderType=cv2.BORDER_CONSTANT)
                else:
                    small_clean = crop
                    small_blurred = cv2.GaussianBlur(
                        crop, (0, 0), sigmaX=sigma, sigmaY=sigma,
                        borderType=cv2.BORDER_CONSTANT)
                small_out = small_blurred
                fluid = self._fluid
                fluid_synced = (
                    fluid is not None
                    and self._fluid_sim_time is not None
                    and abs(float(self._sim_time)
                            - float(self._fluid_sim_time)) <= 0.25)
                if fluid_synced:
                    # Flow-aligned directional smear: sample the blurred glyph
                    # up/downstream along the local Schrödinger fluid
                    # velocity so decoherence streaks and rolls like smoke.
                    full_small_w = max(2, round(width * factor))
                    full_small_h = max(2, round(height * factor))
                    vel_x_full = cv2.resize(
                        np.ascontiguousarray(
                            fluid.vel_x, dtype=np.float32),
                        (full_small_w, full_small_h),
                        interpolation=cv2.INTER_LINEAR)
                    vel_y_full = cv2.resize(
                        np.ascontiguousarray(
                            fluid.vel_y, dtype=np.float32),
                        (full_small_w, full_small_h),
                        interpolation=cv2.INTER_LINEAR)
                    sx0 = min(
                        full_small_w - small_w,
                        max(0, round(x0 * full_small_w / float(width))))
                    sy0 = min(
                        full_small_h - small_h,
                        max(0, round(y0 * full_small_h / float(height))))
                    vel_x_small = np.ascontiguousarray(
                        vel_x_full[sy0:sy0 + small_h, sx0:sx0 + small_w])
                    vel_y_small = np.ascontiguousarray(
                        vel_y_full[sy0:sy0 + small_h, sx0:sx0 + small_w])
                    speed = cv2.magnitude(vel_x_small, vel_y_small)
                    inv_speed = 1.0 / np.maximum(speed, 1e-3)
                    dir_x = vel_x_small * inv_speed
                    dir_y = vel_y_small * inv_speed
                    flow_weight = np.clip(speed / 0.80, 0.0, 1.0)
                    grid_x, grid_y = _qgdl_grid(small_w, small_h)
                    if crystal > 0.01:
                        # Blend directional smear toward the outward radial
                        # vector from the singularity so the smokey blur
                        # physically streaks outward as each wave passes.
                        cx_s = (width * 0.5 - x0) * (
                            small_w / float(max(1, crop_w)))
                        cy_s = (height * 0.5 - y0) * (
                            small_h / float(max(1, crop_h)))
                        rx_s = grid_x - np.float32(cx_s)
                        ry_s = grid_y - np.float32(cy_s)
                        rr_s = np.maximum(
                            np.sqrt(rx_s * rx_s + ry_s * ry_s),
                            np.float32(1e-3))
                        rad_x = rx_s / rr_s
                        rad_y = ry_s / rr_s
                        c_f = np.float32(crystal)
                        dir_x = dir_x * (np.float32(1.0) - c_f) + rad_x * c_f
                        dir_y = dir_y * (np.float32(1.0) - c_f) + rad_y * c_f
                        d_norm = np.maximum(
                            np.sqrt(dir_x * dir_x + dir_y * dir_y),
                            np.float32(1e-3))
                        dir_x = dir_x / d_norm
                        dir_y = dir_y / d_norm
                        flow_weight = np.maximum(
                            flow_weight, c_f * np.float32(0.85))
                    sigma_small = sigma * small_w / float(max(1, crop_w))
                    reach = np.clip(
                        sigma_small * (0.85 + 0.55 * crystal)
                        * (0.30 + 0.90 * flow_weight),
                        0.30, max(0.8, sigma_small * (1.95 + 1.10 * crystal)))
                    map_xp = np.ascontiguousarray(
                        grid_x + dir_x * reach, dtype=np.float32)
                    map_yp = np.ascontiguousarray(
                        grid_y + dir_y * reach, dtype=np.float32)
                    map_xn = np.ascontiguousarray(
                        grid_x - dir_x * reach, dtype=np.float32)
                    map_yn = np.ascontiguousarray(
                        grid_y - dir_y * reach, dtype=np.float32)
                    tap_a = cv2.remap(
                        small_blurred, map_xp, map_yp,
                        cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_CONSTANT)
                    tap_b = cv2.remap(
                        small_blurred, map_xn, map_yn,
                        cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_CONSTANT)
                    blurred_f = small_blurred.astype(np.float32)
                    # Sampling inward along the outward radial vector pushes
                    # the smokey plume physically outward beyond the disk rim.
                    w_in = 0.25 + 0.22 * crystal
                    w_out = 0.25 - 0.14 * crystal
                    w_mid = 1.0 - w_in - w_out
                    directional = (
                        blurred_f * w_mid
                        + tap_a.astype(np.float32) * w_out
                        + tap_b.astype(np.float32) * w_in)
                    smear_weight = (
                        0.62 * (0.35 + 0.65 * flow_weight))[..., None]
                    mixed_small = (
                        blurred_f * (1.0 - smear_weight)
                        + directional * smear_weight)
                    small_out = np.clip(
                        mixed_small + 0.5, 0.0, 255.0).astype(np.uint8)
                if (small_w, small_h) != (crop_w, crop_h):
                    blurred = cv2.resize(
                        small_out, (crop_w, crop_h),
                        interpolation=cv2.INTER_LINEAR)
                else:
                    blurred = small_out
                mask = _qgdl_coherence_mask(width, height, self)
                mask_crop = mask[y0:y1, x0:x1]
                # Stage 3: localized Schrödinger-fluid vapor ribbons.
                # Stage 4 / Finale: outward-propagating quantum wave crests
                # modulated by the fluid wisps so smokey blur radiates outward
                # across the crisp accretion disk.
                ribbon = _smoothstep_array(0.18, 0.90, mask_crop)
                fluid_mix = ribbon * np.float32(
                    min(_QGDL_MAX_BLUR_MIX,
                        fluid_level * _QGDL_MAX_BLUR_MIX
                        * (1.0 + 0.22 * flash)))
                if wave_level > 0.01:
                    outward = self._outward_quantum_wave_mask(
                        width, height, x0, y0, x1, y1, fluid_ribbon=ribbon)
                    smoky_wave = outward * (
                        np.float32(0.28) + np.float32(0.72) * ribbon)
                    wave_mix = smoky_wave * np.float32(
                        min(_QGDL_OUTWARD_MAX_MIX,
                            wave_level * _QGDL_OUTWARD_MAX_MIX
                            * (1.0 + 0.16 * flash)))
                    mix = np.maximum(fluid_mix, wave_mix)
                    caustic_field = np.maximum(
                        ribbon * (np.float32(1.0) - ribbon)
                        * np.float32(4.0 * _QGDL_CAUSTIC_GAIN * fluid_level),
                        outward * (np.float32(1.0) - outward)
                        * np.float32(
                            4.0 * _QGDL_OUTWARD_CAUSTIC_GAIN * wave_level))
                else:
                    mix = fluid_mix
                    caustic_field = (
                        ribbon * (np.float32(1.0) - ribbon)
                        * np.float32(4.0 * _QGDL_CAUSTIC_GAIN * fluid_level))
                mix = np.clip(
                    mix, 0.0, _QGDL_OUTWARD_MAX_MIX
                ).astype(np.float32, copy=False)
                blended_crop = cv2.blendLinear(
                    crop, blurred,
                    np.float32(1.0) - mix, mix)
                caustic = caustic_field * np.float32(self._scale)
                if highlight and float(caustic.max()) > 0.004:
                    inc = self._incandescent_highlight_bgr(None)
                    alpha_f = blended_crop[..., 3].astype(np.float32)[..., None]
                    rgb_f = blended_crop[..., :3].astype(np.float32)
                    target = alpha_f * inc[None, None, :]
                    rgb_f += (target - rgb_f) * caustic[..., None]
                    blended_crop[..., :3] = np.clip(
                        rgb_f + 0.5, 0.0, 255.0).astype(np.uint8)
                out = np.array(src, dtype=np.uint8, copy=True)
                out[y0:y1, x0:x1] = blended_crop
                return _target_image_from_bgra(out)
            else:
                radius = max(1, round(sigma * 1.35))
                blurred = _box_blur_premultiplied(crop, radius)
            mask = _qgdl_coherence_mask(width, height, self)
            mask_crop = mask[y0:y1, x0:x1]
            ribbon = _smoothstep_array(0.18, 0.90, mask_crop)
            fluid_mix = ribbon * np.float32(
                min(_QGDL_MAX_BLUR_MIX,
                    fluid_level * _QGDL_MAX_BLUR_MIX * (1.0 + 0.22 * flash)))
            if wave_level > 0.01:
                outward = self._outward_quantum_wave_mask(
                    width, height, x0, y0, x1, y1, fluid_ribbon=ribbon)
                smoky_wave = outward * (
                    np.float32(0.28) + np.float32(0.72) * ribbon)
                wave_mix = smoky_wave * np.float32(
                    min(_QGDL_OUTWARD_MAX_MIX,
                        wave_level * _QGDL_OUTWARD_MAX_MIX
                        * (1.0 + 0.16 * flash)))
                mix = np.maximum(fluid_mix, wave_mix)
                caustic_field = np.maximum(
                    ribbon * (np.float32(1.0) - ribbon)
                    * np.float32(4.0 * _QGDL_CAUSTIC_GAIN * fluid_level),
                    outward * (np.float32(1.0) - outward)
                    * np.float32(
                        4.0 * _QGDL_OUTWARD_CAUSTIC_GAIN * wave_level))
            else:
                mix = fluid_mix
                caustic_field = (
                    ribbon * (np.float32(1.0) - ribbon)
                    * np.float32(4.0 * _QGDL_CAUSTIC_GAIN * fluid_level))
            mix = np.clip(
                mix, 0.0, _QGDL_OUTWARD_MAX_MIX)[..., None].astype(np.float32)
            crisp_f = crop.astype(np.float32)
            blurred_f = blurred.astype(np.float32)
            blended_crop = crisp_f + (blurred_f - crisp_f) * mix
            caustic = caustic_field * np.float32(self._scale)
            if highlight and float(caustic.max()) > 0.004:
                inc = self._incandescent_highlight_bgr(None)
                alpha_f = blended_crop[..., 3:4]
                target = alpha_f * inc[None, None, :]
                blended_crop[..., :3] += (
                    target - blended_crop[..., :3]) * caustic[..., None]
            out = np.array(src, dtype=np.uint8, copy=True)
            out[y0:y1, x0:x1] = np.clip(
                blended_crop + 0.5, 0.0, 255.0).astype(np.uint8)
            return _target_image_from_bgra(out)
        except _WARP_ERRORS:
            return image

_QGDL_MASK_GEOMETRY_CACHE: dict[tuple[int, int, int, int], tuple] = {}
_QGDL_GRID_CACHE: dict[tuple[int, int], tuple] = {}


def _qgdl_grid(width, height):
    """Return cached pixel-coordinate grids for QGDL flow smearing."""
    key = (int(height), int(width))
    cached = _QGDL_GRID_CACHE.get(key)
    if cached is not None:
        return cached
    grid_x = np.tile(
        np.arange(width, dtype=np.float32)[None, :], (height, 1))
    grid_y = np.tile(
        np.arange(height, dtype=np.float32)[:, None], (1, width))
    result = (grid_x, grid_y)
    if len(_QGDL_GRID_CACHE) >= 16:
        _QGDL_GRID_CACHE.clear()
    _QGDL_GRID_CACHE[key] = result
    return result


def _qgdl_mask_geometry(height, width, rows, cols):
    """Return cached bilinear upsample indices/weights for a mask grid."""
    key = (int(height), int(width), int(rows), int(cols))
    cached = _QGDL_MASK_GEOMETRY_CACHE.get(key)
    if cached is not None:
        return cached
    xs = np.linspace(0.0, cols - 1.0, int(width), dtype=np.float32)
    ys = np.linspace(0.0, rows - 1.0, int(height), dtype=np.float32)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.minimum(x0 + 1, cols - 1)
    y1 = np.minimum(y0 + 1, rows - 1)
    tx = (xs - x0).astype(np.float32)
    ty = (ys - y0).astype(np.float32)
    result = (x0, x1, y0, y1, tx, ty)
    if len(_QGDL_MASK_GEOMETRY_CACHE) >= 8:
        _QGDL_MASK_GEOMETRY_CACHE.clear()
    _QGDL_MASK_GEOMETRY_CACHE[key] = result
    return result


def _qgdl_coherence_mask(width, height, field):
    """Return the moving coherence/decoherence field for QGDL blur.

    Values near 0 stay crisp (coherent); values near 1 blend in the blurred
    decoherent image.  Two crossing traveling waves plus a radial wave from the
    pointer form moving coherent islands and decoherent bands, with each QGDL
    Energy stage shortening the wavelength and sharpening the islands.
    """
    res = int(_QGDL_MASK_RES)
    fluid_mask = field._fluid_coherence_mask(width, height)
    if fluid_mask is not None:
        flash = float(field.qgdl_flash)
        if flash > 1e-4:
            fluid_mask = np.clip(
                fluid_mask * np.float32(1.0 + 0.18 * flash),
                0.0, 1.0).astype(np.float32, copy=False)
        return fluid_mask
    axis = (
        (np.arange(res, dtype=np.float32) + np.float32(0.5))
        / np.float32(res) * np.float32(2.0) - np.float32(1.0)
    )
    u = axis[None, :]
    v = axis[:, None]
    tier = max(1, min(_LENSING_STAGE_COUNT, int(field.qgdl_tier)))
    t = float(field._sim_time)
    freq = (
        _QGDL_WAVE_FREQ_BASE
        + _QGDL_WAVE_FREQ_STEP * (tier - 1))
    omega = (
        _QGDL_WAVE_OMEGA_BASE
        + _QGDL_WAVE_OMEGA_STEP * (tier - 1))
    grid_index = np.clip(
        np.rint((axis + np.float32(1.0)) * np.float32(0.5)
                * np.float32(GRID_N - 1)).astype(np.int32),
        0, GRID_N - 1)

    def resample_grid(values):
        local_cv2 = _get_cv2()
        if local_cv2 is not None:
            return local_cv2.resize(
                np.ascontiguousarray(values, dtype=np.float32),
                (res, res), interpolation=local_cv2.INTER_LINEAR)
        return np.asarray(values, dtype=np.float32)[
            np.ix_(grid_index, grid_index)]

    flow_x_grid = resample_grid(field._flow_x_sat)
    flow_y_grid = resample_grid(field._flow_y_sat)
    accel_grid = resample_grid(field._wave_accel_field)
    angle = 0.45 * math.sin(t * 0.37 + tier * 0.55)
    ca_f = math.cos(angle)
    sa_f = math.sin(angle)
    if field.motion_magnitude > 0.01:
        motion_x, motion_y = field.motion_direction
        blend = min(
            0.85, field.motion_magnitude * _QGDL_MOTION_ANGLE_GAIN)
        ca_f = ca_f * (1.0 - blend) + motion_x * blend
        sa_f = sa_f * (1.0 - blend) + motion_y * blend
        norm = math.hypot(ca_f, sa_f)
        if norm > 1e-6:
            ca_f /= norm
            sa_f /= norm
    ca = np.float32(ca_f)
    sa = np.float32(sa_f)
    along = u * ca + v * sa
    cross = -u * sa + v * ca
    # Domain-warp the interference coordinates along the Bohmian probability
    # current so coherence bands curve and flow with the live wave field
    # instead of scanning as rigid straight stripes.
    flow_along = flow_x_grid * ca + flow_y_grid * sa
    flow_cross = -flow_x_grid * sa + flow_y_grid * ca
    along = along + np.float32(_QGDL_FLOW_WARP) * flow_along
    cross = cross + np.float32(_QGDL_FLOW_WARP) * flow_cross
    accel_phase = np.float32(_QGDL_ACCEL_PHASE) * accel_grid
    wave_a = np.sin(
        np.float32(freq) * along
        - np.float32(omega * t) + np.float32(0.8 * tier)
        + accel_phase)
    wave_b = np.sin(
        np.float32(freq * 0.63) * cross
        + np.float32(omega * 1.37 * t) + np.float32(1.7)
        - np.float32(0.70) * accel_phase)
    inv_half = 1.0 / max(BUFFER_WORLD_HALF, 1e-6)
    lx = np.float32(field._well_x * inv_half)
    ly = np.float32(field._well_y * inv_half)
    dx = u - lx
    dy = v - ly
    radius = np.sqrt(dx * dx + dy * dy)
    k_rad = (
        _QGDL_WAVE_RADIAL_FREQ_BASE
        + _QGDL_WAVE_RADIAL_FREQ_STEP * (tier - 1))
    wave_r = np.sin(
        np.float32(k_rad) * radius
        - np.float32(_QGDL_WAVE_RADIAL_OMEGA * t)
        + np.float32(0.5 * tier)
        + np.float32(0.45) * accel_phase)
    fine_freq = np.float32(freq * _QGDL_FINE_FREQ)
    fine_a = np.sin(
        fine_freq * along + np.float32(omega * 1.7 * t)
        + np.float32(1.3 * tier))
    fine_b = np.sin(
        fine_freq * cross - np.float32(omega * 2.1 * t)
        + np.float32(0.9 * tier))
    raw = (
        np.float32(0.48) * wave_a
        + np.float32(0.30) * wave_b
        + np.float32(0.32) * wave_r
        + np.float32(_QGDL_FINE_WEIGHT) * fine_a * fine_b)
    lo = np.float32(0.06 + 0.025 * (tier - 1))
    hi = np.float32(0.86 - 0.035 * (tier - 1))
    mask = _smoothstep_array(lo, hi, raw)
    # Second smoothstep sharpens the coherent/decoherent island boundaries so
    # QGDL reads as crisp interference bands rather than a soft blur overlay.
    mask = mask * mask * (np.float32(3.0) - np.float32(2.0) * mask)
    flash = float(field.qgdl_flash)
    if flash > 1e-4:
        mask = np.clip(
            mask + np.float32(_QGDL_FLASH_MASK_BOOST * flash) * (
                np.float32(0.5) + np.float32(0.5) * raw),
            0.0, 1.0)
    cv2 = _get_cv2()
    if cv2 is not None:
        return cv2.resize(
            mask, (int(width), int(height)),
            interpolation=cv2.INTER_LINEAR).astype(np.float32, copy=False)
    x0, x1, y0, y1, tx, ty = _qgdl_mask_geometry(
        height, width, res, res)
    tx = tx[None, :]
    ty = ty[:, None]
    top = (
        mask[y0[:, None], x0[None, :]] * (np.float32(1.0) - tx)
        + mask[y0[:, None], x1[None, :]] * tx)
    bottom = (
        mask[y1[:, None], x0[None, :]] * (np.float32(1.0) - tx)
        + mask[y1[:, None], x1[None, :]] * tx)
    return (top * (np.float32(1.0) - ty) + bottom * ty).astype(
        np.float32)


def _box_blur_axis(values, radius, axis):
    """Zero-padded box-filter along one axis using a cumulative sum."""
    pad = [(0, 0)] * values.ndim
    pad[axis] = (int(radius), int(radius))
    padded = np.pad(values, pad, mode='constant')
    cumulative = np.cumsum(padded, axis=axis, dtype=np.float32)
    zero_shape = list(cumulative.shape)
    zero_shape[axis] = 1
    cumulative = np.concatenate(
        (np.zeros(zero_shape, dtype=np.float32), cumulative), axis=axis)
    count = values.shape[axis]
    hi = [slice(None)] * values.ndim
    lo = [slice(None)] * values.ndim
    hi[axis] = slice(2 * radius + 1, 2 * radius + 1 + count)
    lo[axis] = slice(0, count)
    return (
        (cumulative[tuple(hi)] - cumulative[tuple(lo)])
        / np.float32(2 * radius + 1))


def _box_blur_premultiplied(data, radius):
    """Pure-NumPy Gaussian-like blur for premultiplied BGRA data."""
    values = data.astype(np.float32)
    for _ in range(2):
        values = _box_blur_axis(values, radius, axis=0)
        values = _box_blur_axis(values, radius, axis=1)
    return np.clip(values + 0.5, 0.0, 255.0).astype(np.uint8)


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
        base_x, base_y, disp_x, disp_y, band_maps = cache[1]
    else:
        base_ux, base_uy = field._coarse_map(WARP_MAP_RES, 0.0)
        base_x = cv2.resize(
            base_ux, (work_w, work_h), interpolation=cv2.INTER_LINEAR)
        base_y = cv2.resize(
            base_uy, (work_w, work_h), interpolation=cv2.INTER_LINEAR)
        base_x = cv2.multiply(base_x, float(work_w - 1))
        base_y = cv2.multiply(base_y, float(work_h - 1))
        # Resize the spectral dispersion vector once per layer instead of
        # resizing one full coordinate pair per wavelength band.  Linear
        # resampling commutes with the band offset, so this is visually
        # identical and removes two map resizes per layer per frame.
        dispersion = field._coarse_map_dispersion(WARP_MAP_RES)
        if dispersion is None:
            disp_x = np.zeros((work_h, work_w), dtype=np.float32)
            disp_y = np.zeros((work_h, work_w), dtype=np.float32)
        else:
            disp_x = cv2.resize(
                dispersion[0], (work_w, work_h),
                interpolation=cv2.INTER_LINEAR)
            disp_y = cv2.resize(
                dispersion[1], (work_w, work_h),
                interpolation=cv2.INTER_LINEAR)
            disp_x = cv2.multiply(disp_x, float(work_w - 1))
            disp_y = cv2.multiply(disp_y, float(work_h - 1))
        band_maps = {}
        field._warp_maps_cache = (
            cache_key, (base_x, base_y, disp_x, disp_y, band_maps))

    base = cv2.remap(
        np.ascontiguousarray(work), base_x, base_y, cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    use_dispersion = (
        SPECTRAL_DISPERSION_ENABLED
        and dispersion_scale > 1e-4
        and max(work_w, work_h) <= WARP_DISPERSION_WORK_MAX)
    if not use_dispersion:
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
            if abs(chroma) <= 1e-6:
                band = (base_x, base_y)
            else:
                band = (
                    cv2.addWeighted(
                        base_x, 1.0, disp_x, chroma, 0.0),
                    cv2.addWeighted(
                        base_y, 1.0, disp_y, chroma, 0.0),
                )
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
    if (not SPECTRAL_DISPERSION_ENABLED
            or dispersion_scale <= 1e-4
            or max(work_w, work_h) > WARP_DISPERSION_WORK_MAX):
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
