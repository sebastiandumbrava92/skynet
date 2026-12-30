"""Animated Skynet brain mark.

The mark is a fixed brand asset. A token-rate driven *Pulse Chorus* lights the
brain from nine anatomical hubs sitting on actual fold pixels. Hubs fire in
rotating chords; each firing launches a branching neural activation cascade
that travels along the brain's fold network, lighting only the real glyph
pixels, and leaves a crisp four-point star at its centre. Every firing varies
its propagation curve, width, afterglow, timing, and star flash, and some
chords throw trailing spike bursts for a livelier neural texture. Throughput raises
tempo and chord size while steady streams stay below the adaptive ceiling so
bursts and pauses still read clearly.

The mark itself contains no chat or tool state. The chat layer feeds it one
number: aggregate output tokens per second across every live conversation.
A separate finish flourish is played when an agent finishes with no work left.
"""

from __future__ import annotations

import heapq
import math
import random
import time
from bisect import bisect_left
from functools import lru_cache
from itertools import pairwise

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from skynet.ui.shared.theme import (
    brain_mask_pixmap,
    color,
    is_dark_theme,
)
from skynet.ui.shared.widgets.brain_morph_frames import (
    BRAIN_MORPH_FRAME_COUNT,
    brain_morph_mask_pixmap,
)

BRAIN_STATES = ("idle", "active", "done", "error")
_LEGACY_ACTIVE_STATES = frozenset(("thinking", "streaming", "tool"))
_STATE_LABELS = {
    "idle": "Idle",
    "active": "Active",
    "done": "Done",
    "error": "Error",
}
_MARK_EXTENT = 1.30
_DETAIL_MIN_MARK_PX = 48.0
_ECHO_MAX_GROW = 0.07
_BOOP_DURATION = 0.62
_DONE_DURATION = 1.55

# Multi-timescale intensity model.
# - ``fast`` (0.45s attack / 0.70s release) follows bursts and lingers briefly
#   when token output pauses.
# - ``medium`` (1.8s attack / 3.5s release) averages chunk cadence into a stable
#   working pace.
# - ``reference`` adapts to the working pace (1.4s attack / 10s release) and
#   sets an adaptive ceiling so slow and fast models both span the scale.
#   Release envelopes are intentionally slower than attack so inactive token
#   events fade down gradually instead of snapping off.
# - Activity blends adaptive relative load with an absolute saturation curve,
#   then holds a visible baseline while any agent request is active.
# - The high end of the curve amplifies smoothly up to ``_MAX_ACTIVITY`` (2.5x
#   the original 1.0 ceiling) so peak bursts and dense streams hit 2.5 times
#   the activation intensity while resting and light-cadence states stay
#   readable.
_FAST_TAU = 0.45
_FAST_RELEASE_TAU = 0.70
_MEDIUM_TAU = 1.8
_MEDIUM_RELEASE_TAU = 3.5
_REF_ATTACK_TAU = 1.4
_REF_RELEASE_TAU = 10.0
_REFERENCE_FLOOR_TPS = 4.0
_REFERENCE_RESERVE = 1.15
_REFERENCE_BASE_TPS = 2.0
_ABS_RATE_SCALE_TPS = 30.0
_ADAPTIVE_BLEND = 0.62
_TOKEN_ACTIVITY_MAX = (
    _ADAPTIVE_BLEND / _REFERENCE_RESERVE + (1.0 - _ADAPTIVE_BLEND))
_MAX_ACTIVITY = 2.5
_ACTIVITY_RAMP_START = 0.67
_ACTIVITY_RAMP_END = 0.96
# While any agent is running, keep a visible resting pulse even during thinking
# or tool pauses so activity never looks dead between token bursts. Token flow
# still pushes both activity and seed rate above this floor.
_BASELINE_ACTIVITY = 0.32
_BASELINE_SEED_RATE = 3.0
_TOKEN_SEED_GAIN = 3.6
_TOKEN_SEED_LINEAR = 0.08
_MAX_SEED_RATE = 62.5
_PRESENCE_ATTACK = 0.12
_PRESENCE_RELEASE = 0.5

# Radial fisheye distortion driven by smoothed token-rate acceleration
# (tokens/second^2). Positive acceleration (speeding up) produces barrel
# distortion; negative acceleration (slowing down) produces pincushion.
_FISHEYE_ACCEL_TAU = 0.42
_FISHEYE_SMOOTH_TAU = 0.16
_FISHEYE_ACCEL_SCALE_TPS2 = 60.0
_FISHEYE_MAX = 0.11
_FISHEYE_WARP_MAX = 0.42
# Small marks (the 24px sidebar glyph) need a larger normalized warp so the
# radial distortion remains perceptible at icon scale instead of falling below
# a pixel of displacement.
_FISHEYE_SMALL_MARK_REF_PX = 96.0
_FISHEYE_SUBTLE_SCALE = 0.65
_FISHEYE_SNAP = 0.0006
_ACCEL_SNAP = 0.02
_ACCEL_REST_EPS = 0.05
_FISHEYE_OVERSAMPLE_GAIN = 0.35

# Pulse Chorus tuning (ported from the third-pass HTML prototype).
# Hub coordinates are placed on actual glyph pixels along the fold network.
_CHORUS_HUBS = (
    (8.30, 7.90),    # frontal fold junction
    (16.50, 8.35),   # parietal fold
    (20.80, 10.90),  # posterior hook
    (18.90, 18.80),  # lower posterior lobe
    (13.65, 16.52),  # temporal fold
    (9.50, 17.10),   # left-base fold
    (4.50, 14.30),   # left-base outer fold
    (11.80, 2.10),   # crown fold
    (12.00, 10.90),  # centre fold
)
# Firing order walks around the brain instead of hopping at random.
_CHORUS_ORDER = (7, 0, 6, 5, 8, 4, 3, 2, 1)
# Additional fold-network origins spread across the whole silhouette. Activity
# chords draw from hubs plus these nodes without replacement, so cascades keep
# firing from every region instead of repeatedly starting at the crown or base.
_CHORUS_SPREAD_SOURCES = (
    (2.61, 4.61),
    (17.22, 3.10),
    (22.39, 16.10),
    (1.88, 10.80),
    (7.35, 3.95),
    (21.00, 6.90),
    (15.94, 21.40),
    (5.00, 9.00),
    (6.20, 12.60),
    (14.85, 13.40),
    (16.62, 16.07),
    (2.00, 7.50),
    (13.46, 20.01),
    (9.75, 5.30),
    (12.15, 13.80),
    (22.86, 12.33),
    (12.00, 4.45),
    (16.07, 5.03),
    (6.58, 15.13),
)
_CHORUS_SOURCES = _CHORUS_HUBS + _CHORUS_SPREAD_SOURCES
_CHORUS_MAX_WAVES = 48
_CHORUS_SLOW_PERIOD = 2.15
_CHORUS_FAST_PERIOD = 0.80
_CHORUS_WAVE_LIFE_SLOW = 1.95
_CHORUS_WAVE_LIFE_FAST = 1.02
_CHORUS_WAVE_RADIUS_SLOW = 12.0
_CHORUS_WAVE_RADIUS_FAST = 17.2
_SUBTLE_WAVE_SCALE = 0.72
_SUBTLE_STAR_SCALE = 0.80
_SUBTLE_TEMPO_SCALE = 0.72
_FINISH_WAVE_SCALE = 0.74
# Per-wave variation ranges keep successive activity chords from reading as
# identical stamped copies. Every firing gets its own propagation curve,
# pulse width, afterglow, star flash, and optional trailing spike burst.
_CHORUS_VARIATION_SEED = 0x5C7E7
_CHORUS_DELAY_SPREAD = (0.55, 1.45)
_CHORUS_LIFE_SPREAD = (0.82, 1.22)
_CHORUS_RADIUS_SPREAD = (0.95, 1.17)
_CHORUS_STRENGTH_SPREAD = (0.97, 1.18)
_CHORUS_CURVE_SPREAD = (1.45, 2.48)
_CHORUS_SIGMA_SPREAD = (0.68, 1.42)
_CHORUS_TRAIL_SPREAD = (0.60, 1.52)
_CHORUS_FADE_SPREAD = (1.10, 1.78)
_CHORUS_STAR_SCALE_SPREAD = (0.80, 1.24)
_CHORUS_STAR_LIFE_SPREAD = (0.52, 0.84)
_CHORUS_SPIN_SPREAD = (-0.70, 0.70)
_CHORUS_SPIKE_RADIUS_SPREAD = (0.58, 0.96)
_CHORUS_SPIKE_GAIN_SPREAD = (0.32, 0.74)
_CHORUS_SPIKE_SIGMA_SPREAD = (0.50, 0.84)
_CHORUS_SPIKE_CURVE_SPREAD = (1.45, 2.50)
_CHORUS_SPIKE_DELAY_SPREAD = (0.05, 0.17)
_CHORUS_SPIKE_LIFE_SPREAD = (0.34, 0.62)
# Neural cascade tuning. Fold-network paths are longer than straight-line
# Euclidean radii, so this reference keeps the cascade at a readable pace:
# baseline pulses stay local while fast surges branch across much of the mark.
_NETWORK_REFERENCE_RADIUS = 37.5
_NETWORK_FINISH_SPEED = 1.50
_NETWORK_TRAIL_FRACTION = 0.15
_NETWORK_TRAIL_MIN = 2.6
_NETWORK_TRAIL_MAX = 6.8
_NETWORK_FIELD_CACHE_LIMIT = 48

# Convex hull of the brain silhouette in 24x24 glyph coordinates, used as a
# broad interior clip so activity can cross the negative space between folds.
_HULL_POINTS = (
    (0.357, 8.37), (0.547, 7.797), (1.502, 5.316), (1.693, 4.934),
    (2.838, 3.789), (3.792, 3.025), (4.556, 2.453), (5.128, 2.071),
    (5.892, 1.88), (8.946, 1.307), (12.764, 1.307), (16.199, 1.88),
    (16.772, 2.071), (19.253, 3.598), (19.826, 3.98), (20.398, 4.552),
    (20.78, 5.125), (22.116, 7.225), (22.307, 7.606), (23.453, 11.042),
    (23.453, 15.241), (23.262, 15.814), (23.071, 16.196), (22.307, 16.959),
    (16.39, 21.922), (13.527, 21.922), (2.265, 14.287), (1.502, 13.523),
    (0.929, 12.378), (0.738, 11.615), (0.357, 9.515),
)


def _luminance(qcolor):
    return (
        0.2126 * qcolor.redF()
        + 0.7152 * qcolor.greenF()
        + 0.0722 * qcolor.blueF()
    )


def _mix_color(base, tint, amount):
    amount = max(0.0, min(1.0, float(amount)))
    return QColor(
        round(base.red() + (tint.red() - base.red()) * amount),
        round(base.green() + (tint.green() - base.green()) * amount),
        round(base.blue() + (tint.blue() - base.blue()) * amount),
    )


_DISPERSION_POSITIONS = (-1.0, -0.5, 0.0, 0.5, 1.0)


@lru_cache(maxsize=64)
def _theme_dispersion_palette(accent_hex, alt_hex, hover_hex):
    """Return five theme-derived dispersion colours from short to long wave.

    Neutral themes stay on their grey luminance ladder using the accent,
    accent_alt and accent_hover tokens.  Coloured themes spread slightly in
    hue around the accent and pull back toward the paired alternate/hover
    tokens, producing prismatic fringes that still belong to the palette.
    """
    accent = QColor(accent_hex)
    alt = QColor(alt_hex)
    hover = QColor(hover_hex)
    saturation = accent.hsvSaturationF()
    colors = []
    if saturation <= 0.12:
        for position in _DISPERSION_POSITIONS:
            if position < 0.0:
                color = _mix_color(accent, alt, abs(position) * 0.50)
            elif position > 0.0:
                color = _mix_color(accent, hover, position * 0.42)
            else:
                color = QColor(accent)
            colors.append(color.getRgbF()[:3])
        return tuple(colors)
    hue = accent.hsvHueF() * 360.0
    value = accent.valueF()
    for position in _DISPERSION_POSITIONS:
        if position == 0.0:
            color = QColor(accent)
        else:
            spread = abs(position)
            band_hue = (hue + position * 14.0) % 360.0
            band_sat = max(0.0, min(1.0, saturation * (1.0 - 0.05 * spread)))
            band_val = max(0.0, min(1.0, value * (1.0 - 0.04 * spread)))
            color = QColor.fromHsvF(band_hue / 360.0, band_sat, band_val)
            if position < 0.0:
                color = _mix_color(color, alt, 0.16 * spread)
            else:
                color = _mix_color(color, hover, 0.12 * spread)
        colors.append(color.getRgbF()[:3])
    return tuple(colors)


def _alpha_color(qcolor, alpha):
    result = QColor(qcolor)
    result.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return result


def _lerp(start, end, amount):
    return start + (end - start) * amount


def _smoothstep(start, end, value):
    t = max(0.0, min(1.0, (value - start) / (end - start)))
    return t * t * (3.0 - 2.0 * t)


def _spring_curve(phase):
    """Damped spring impulse used by the click boop."""
    if phase <= 0.0 or phase >= 1.0:
        return 0.0
    return (
        1.25 * math.sin(phase * math.pi * 1.5)
        * ((1.0 - phase) ** 0.6)
    )


# Gaussian-like radial profile for wavefront rings: (distance in sigmas,
# normalized alpha). Both tails meet transparent at 2.3 sigma.
_RING_PROFILE = (
    (2.30, 0.0),
    (1.75, 0.135),
    (1.15, 0.476),
    (0.55, 0.847),
    (0.00, 1.0),
)


def _ring_gradient(cx, cy, radius, sigma, qcolor, alpha):
    """Return a radial gradient and outer radius for a soft wavefront ring.

    The gradient follows a truncated Gaussian peaking at ``radius`` and
    fading to transparent at ``radius +/- 2.3*sigma``. Young waves whose
    inner tail would cross the centre only sample the outer tail, keeping the
    visual peak on the true wave radius instead of jumping to half the
    gradient extent.
    """
    sigma = max(0.05, float(sigma))
    radius = max(0.0, float(radius))
    outer = max(0.05, radius + sigma * 2.3)
    peak = max(0.0, min(1.0, float(alpha)))
    gradient = QRadialGradient(QPointF(cx, cy), outer)
    gradient.setColorAt(0.0, _alpha_color(qcolor, 0.0))
    inner_edge = radius - sigma * 2.3
    if inner_edge > 0.001:
        for offset, weight in _RING_PROFILE:
            if offset <= 0.0:
                continue
            position = (radius - sigma * offset) / outer
            gradient.setColorAt(
                max(0.0, min(1.0, position)),
                _alpha_color(qcolor, peak * weight),
            )
    peak_position = radius / outer
    if peak_position > 0.001:
        gradient.setColorAt(
            min(1.0, peak_position), _alpha_color(qcolor, peak))
    for offset, weight in reversed(_RING_PROFILE):
        if offset <= 0.0:
            continue
        position = min(1.0, (radius + sigma * offset) / outer)
        gradient.setColorAt(
            position, _alpha_color(qcolor, peak * weight))
    return gradient, outer


class _FoldPath:
    """Arc-length-parameterised Catmull-Rom polyline on the 24x24 grid."""

    __slots__ = ("length", "lengths", "points")

    def __init__(self, anchors, resolution=12):
        points = list(anchors)
        if len(anchors) == 1:
            self.points = tuple(points)
            self.lengths = (0.0,)
            self.length = 0.0
            return
        sampled = []
        last = len(anchors) - 1
        for index in range(last):
            p0 = anchors[max(index - 1, 0)]
            p1 = anchors[index]
            p2 = anchors[index + 1]
            p3 = anchors[min(index + 2, last)]
            for step in range(resolution):
                t = step / resolution
                t2 = t * t
                t3 = t2 * t
                x = 0.5 * (
                    2.0 * p1[0]
                    + (-p0[0] + p2[0]) * t
                    + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                    + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3
                )
                y = 0.5 * (
                    2.0 * p1[1]
                    + (-p0[1] + p2[1]) * t
                    + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                    + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3
                )
                sampled.append((x, y))
        sampled.append(tuple(anchors[-1]))
        raw = [0.0]
        for first, second in pairwise(sampled):
            raw.append(
                raw[-1] + math.hypot(
                    second[0] - first[0], second[1] - first[1]))
        total = max(raw[-1], 1e-6)
        self.points = tuple(sampled)
        self.lengths = tuple(value / total for value in raw)
        self.length = total

    def point_at(self, t):
        t = max(0.0, min(1.0, float(t)))
        if len(self.points) == 1:
            return self.points[0]
        index = bisect_left(self.lengths, t)
        if index <= 0:
            return self.points[0]
        if index >= len(self.points):
            return self.points[-1]
        start = self.lengths[index - 1]
        end = self.lengths[index]
        ratio = (t - start) / (end - start) if end > start else 0.0
        first = self.points[index - 1]
        second = self.points[index]
        return (
            first[0] + (second[0] - first[0]) * ratio,
            first[1] + (second[1] - first[1]) * ratio,
        )


class _PolylinePath:
    """Arc-length-parameterised polyline used for graph edges."""

    __slots__ = ("length", "lengths", "points")

    def __init__(self, points):
        sampled = tuple((float(x), float(y)) for x, y in points)
        raw = [0.0]
        for first, second in pairwise(sampled):
            raw.append(
                raw[-1] + math.hypot(
                    second[0] - first[0], second[1] - first[1]))
        total = max(raw[-1], 1e-6)
        self.points = sampled
        self.lengths = tuple(value / total for value in raw)
        self.length = total

    def point_at(self, t):
        t = max(0.0, min(1.0, float(t)))
        if len(self.points) == 1:
            return self.points[0]
        index = bisect_left(self.lengths, t)
        if index <= 0:
            return self.points[0]
        if index >= len(self.points):
            return self.points[-1]
        start = self.lengths[index - 1]
        end = self.lengths[index]
        ratio = (t - start) / (end - start) if end > start else 0.0
        first = self.points[index - 1]
        second = self.points[index]
        return (
            first[0] + (second[0] - first[0]) * ratio,
            first[1] + (second[1] - first[1]) * ratio,
        )


class _SignalBranch:
    """One branch that leaves a fold at ``at`` and follows its own path."""

    __slots__ = ("at", "node", "path", "span")

    def __init__(self, at, span, node, path):
        self.at = at
        self.span = span
        self.node = node
        self.path = path


class _SignalRoute:
    """A fold centerline and its branching sub-folds."""

    __slots__ = ("branches", "name", "offset", "path", "priority", "speed")

    def __init__(self, name, path, speed, offset, priority, branches):
        self.name = name
        self.path = path
        self.speed = speed
        self.offset = offset
        self.priority = priority
        self.branches = branches


def _make_path_branch(path, at, span, anchors_after_start):
    start = path.point_at(at)
    return _SignalBranch(
        at, span, start, _FoldPath((start, *anchors_after_start)))


def _make_route_obj(name, anchors, speed, offset, priority, *branches):
    path = _FoldPath(anchors)
    built = tuple(
        _make_path_branch(path, at, span, anchors_after_start)
        for at, span, anchors_after_start in branches
    )
    return _SignalRoute(name, path, speed, offset, priority, built)


# Historical helper names used by tests/tools that inspect route geometry.
make_route = _make_route_obj
_make_route = _make_route_obj


# Routes follow the brain's fold centre lines. Branch anchors begin at the
# exact split point on the parent fold and continue along another drawn fold.
_ROUTES = (
    _make_route_obj(
        "left-fold",
        ((9.75, 5.30), (9.35, 6.80), (8.30, 7.90), (6.70, 8.65), (5.00, 9.00)),
        0.58, 0.10, 1,
    ),
    _make_route_obj(
        "right-fold",
        ((18.65, 7.05), (17.55, 7.40), (16.50, 8.35), (15.65, 9.90),
         (15.10, 11.70), (14.85, 13.40)),
        0.68, 0.58, 0,
    ),
    _make_route_obj(
        "center-fold",
        ((13.45, 8.95), (13.30, 9.95), (12.90, 10.50), (12.00, 10.90),
         (11.15, 11.30), (10.35, 11.75), (9.65, 12.65), (9.45, 13.05)),
        0.74, 0.32, 1,
    ),
    _make_route_obj(
        "lower-fold",
        ((12.15, 13.80), (12.20, 14.85), (12.70, 15.90), (13.65, 16.52),
         (14.80, 16.55), (15.90, 16.50), (16.70, 15.98), (17.08, 15.05),
         (17.35, 14.05)),
        0.57, 0.06, 0,
        (0.34074, 0.25, (
            (13.20, 16.80), (13.55, 17.50), (14.15, 18.15), (14.95, 18.80),
            (15.85, 19.30), (15.90, 20.20), (15.94, 21.40))),
    ),
    _make_route_obj(
        "crown-fold",
        ((2.15, 6.45), (2.45, 4.85), (3.80, 3.55), (5.70, 2.60), (8.00, 2.00),
         (10.50, 1.95), (12.50, 2.05), (14.80, 2.35), (17.00, 3.00),
         (18.85, 4.05), (20.20, 5.45), (21.25, 7.10)),
        0.70, 0.44, 0,
        (0.31375, 0.20, ((6.95, 2.95), (7.35, 3.95))),
        (0.50825, 0.16, ((11.75, 2.80), (11.88, 3.50), (12.00, 4.45))),
        (0.83702, 0.24, (
            (17.80, 3.98), (16.65, 4.35), (15.95, 5.25), (15.45, 6.55))),
    ),
    _make_route_obj(
        "left-base-fold",
        ((2.00, 7.50), (1.55, 9.10), (1.95, 11.05), (2.70, 13.05),
         (4.50, 14.30), (6.40, 15.00), (7.25, 15.95), (8.15, 16.60),
         (9.50, 17.10), (11.10, 17.40), (12.00, 17.30)),
        0.61, 0.76, 1,
        (0.20742, 0.15, ((2.45, 11.10), (3.10, 11.35), (3.85, 11.50))),
        (0.93972, 0.22, (
            (12.60, 18.80), (13.60, 20.20), (14.60, 21.40))),
    ),
)

# The lateral brain glyph continues behind the central folds: the posterior
# outline, lower-right lobe, and the short inner hook. These routes keep the
# fold geometry aligned with the glyph mask; Pulse Chorus hubs are placed on
# those fold pixels so activation cascades light the back of the mark too.
_BACK_ROUTES = (
    _make_route_obj(
        "back-fold",
        ((21.00, 6.90), (21.40, 7.50), (21.85, 8.40), (22.00, 9.50),
         (22.50, 10.60), (22.85, 12.20), (22.85, 13.50), (22.85, 14.80),
         (22.70, 15.60), (22.20, 16.30), (21.40, 16.80), (20.40, 17.10),
         (19.60, 17.50), (19.20, 18.20), (18.90, 18.80), (18.30, 19.40),
         (17.50, 19.75), (16.80, 20.00), (16.20, 20.20)),
        0.63, 0.52, 1,
    ),
    _make_route_obj(
        "back-hook",
        ((21.30, 10.60), (20.80, 10.90), (20.20, 11.25), (19.55, 11.45)),
        0.72, 0.30, 0,
    ),
)

# The anterior frontal fold sits between the left crown and left-base routes.
# It joins the lower fold network so activity cascades climb through the
# frontal lobe instead of only tracing the outer silhouette.
_FRONTAL_ROUTES = (
    _make_route_obj(
        "frontal-fold",
        ((5.85, 14.15), (5.92, 13.55), (6.15, 12.95), (6.52, 12.35),
         (6.82, 11.85), (7.02, 11.35), (7.05, 11.12)),
        0.66, 0.22, 1,
    ),
)
# Keep the historical public name for code/tests that inspect route geometry.
make_route = _make_route_obj
_ALL_ROUTES = _ROUTES + _BACK_ROUTES + _FRONTAL_ROUTES


class _GraphNode:
    __slots__ = ("group", "id", "junction", "neighbors", "x", "y")

    def __init__(self, node_id, x, y, group):
        self.id = node_id
        self.x = x
        self.y = y
        self.group = group
        self.neighbors = []  # list[(neighbor_node_id, edge_id)]
        self.junction = False


class _GraphEdge:
    __slots__ = ("a", "b", "id", "kind", "length", "path")

    def __init__(self, edge_id, a, b, kind, path):
        self.id = edge_id
        self.a = a
        self.b = b
        self.kind = kind
        self.path = path
        self.length = path.length


class _FoldGraph:
    __slots__ = ("edges", "nodes")

    def __init__(self, nodes, edges):
        self.nodes = tuple(nodes)
        self.edges = tuple(edges)


def _curved_points(a, b, bend):
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    length = max(1e-4, math.hypot(dx, dy))
    nx = -dy / length
    ny = dx / length
    mx = (a[0] + b[0]) * 0.5 + nx * length * bend
    my = (a[1] + b[1]) * 0.5 + ny * length * bend
    points = []
    for index in range(5):
        t = index / 4.0
        u = 1.0 - t
        points.append((
            u * u * a[0] + 2.0 * u * t * mx + t * t * b[0],
            u * u * a[1] + 2.0 * u * t * my + t * t * b[1],
        ))
    return points


def _build_fold_graph():
    nodes = []
    edges = []
    edge_keys = set()

    def add_node(x, y, group):
        node = _GraphNode(len(nodes), x, y, group)
        nodes.append(node)
        return node

    def add_edge(node_a, node_b, kind, points):
        if node_a is None or node_b is None or node_a.id == node_b.id:
            return None
        key = (
            (node_a.id, node_b.id)
            if node_a.id < node_b.id
            else (node_b.id, node_a.id)
        )
        if key in edge_keys:
            return None
        path = _PolylinePath(points)
        edge = _GraphEdge(len(edges), node_a.id, node_b.id, kind, path)
        edges.append(edge)
        edge_keys.add(key)
        node_a.neighbors.append((node_b.id, edge.id))
        node_b.neighbors.append((node_a.id, edge.id))
        return edge

    route_infos = []
    for route in _ALL_ROUTES:
        route_path = route.path
        base_ts = []
        count = max(2, round(route_path.length / 1.95))
        for index in range(count + 1):
            base_ts.append(index / count)
        for branch in route.branches:
            at = branch.at
            if not any(abs(value - at) < 0.025 for value in base_ts):
                base_ts.append(at)
        base_ts.sort()
        node_ids = []
        for value in base_ts:
            x, y = route_path.point_at(value)
            node_ids.append(add_node(x, y, route.name).id)
        for index in range(len(base_ts) - 1):
            t0 = base_ts[index]
            t1 = base_ts[index + 1]
            points = [
                route_path.point_at(t0 + (t1 - t0) * (k / 4.0))
                for k in range(5)
            ]
            add_edge(
                nodes[node_ids[index]],
                nodes[node_ids[index + 1]],
                "fold",
                points,
            )
        route_infos.append((route, base_ts, node_ids))

    for route, base_ts, node_ids in route_infos:
        for branch_index, branch in enumerate(route.branches):
            branch_path = branch.path
            at = branch.at
            best_index = min(
                range(len(base_ts)),
                key=lambda idx: abs(base_ts[idx] - at),
            )
            previous_id = node_ids[best_index]
            previous_t = 0.0
            count = max(1, round(branch_path.length / 1.85))
            group = f"{route.name}:branch-{branch_index}"
            for index in range(1, count + 1):
                t = index / count
                x, y = branch_path.point_at(t)
                next_node = add_node(x, y, group)
                points = [
                    branch_path.point_at(
                        previous_t + (t - previous_t) * (k / 4.0))
                    for k in range(5)
                ]
                add_edge(nodes[previous_id], next_node, "branch", points)
                previous_id = next_node.id
                previous_t = t

    pairs = []
    for first in range(len(nodes)):
        a = nodes[first]
        for second in range(first + 1, len(nodes)):
            b = nodes[second]
            if a.group == b.group:
                continue
            distance = math.hypot(a.x - b.x, a.y - b.y)
            if 1.25 < distance < 2.75:
                pairs.append((distance, first, second))
    pairs.sort(key=lambda item: item[0])
    link_degree = [0] * len(nodes)
    links_added = 0
    for _distance, first, second in pairs:
        if links_added >= 24:
            break
        a = nodes[first]
        b = nodes[second]
        if len(a.neighbors) >= 5 or len(b.neighbors) >= 5:
            continue
        if link_degree[first] >= 2 or link_degree[second] >= 2:
            continue
        bend = (((first * 73 + second * 31) % 1000) / 1000.0 - 0.5) * 0.34
        edge = add_edge(
            a, b, "link",
            _curved_points((a.x, a.y), (b.x, b.y), bend),
        )
        if edge is not None:
            links_added += 1
            link_degree[first] += 1
            link_degree[second] += 1

    for node in nodes:
        node.junction = len(node.neighbors) >= 3
    return _FoldGraph(nodes, edges)


_FOLD_GRAPH = _build_fold_graph()


class _ActivationSegment:
    """One sampled span of a fold-graph edge used to draw a cascade."""

    __slots__ = ("edge_id", "t", "x1", "x2", "y1", "y2")

    def __init__(self, edge_id, t, x1, y1, x2, y2):
        self.edge_id = edge_id
        self.t = t
        self.x1 = x1
        self.y1 = y1
        self.x2 = x2
        self.y2 = y2


class _ActivationNetwork:
    """Draw-ready segment and junction view of the fold graph."""

    __slots__ = ("junctions", "segments")

    def __init__(self, graph):
        segments = []
        for edge in graph.edges:
            points = edge.path.points
            lengths = edge.path.lengths
            for index in range(len(points) - 1):
                t = (lengths[index] + lengths[index + 1]) * 0.5
                x1, y1 = points[index]
                x2, y2 = points[index + 1]
                segments.append(
                    _ActivationSegment(edge.id, t, x1, y1, x2, y2))
        self.segments = tuple(segments)
        self.junctions = tuple(
            node for node in graph.nodes if node.junction)


class _ActivationField:
    """Travel distance from one activation source to every graph span.

    Distances follow the fold graph rather than Euclidean space, so a pulse
    naturally branches at junctions and takes detours along actual folds.
    Values are in the same 24x24 glyph coordinate space as the mark.
    """

    __slots__ = (
        "anchor_offset",
        "anchor_x",
        "anchor_y",
        "max_distance",
        "node_dists",
        "np_junction_dists",
        "np_segment_dists",
        "segment_dists",
        "source_x",
        "source_y",
    )

    def __init__(
        self,
        source_x,
        source_y,
        anchor_x,
        anchor_y,
        anchor_offset,
        segment_dists,
        node_dists,
    ):
        self.source_x = source_x
        self.source_y = source_y
        self.anchor_x = anchor_x
        self.anchor_y = anchor_y
        self.anchor_offset = anchor_offset
        self.segment_dists = segment_dists
        self.node_dists = node_dists
        self.np_segment_dists = None
        self.np_junction_dists = None
        self.max_distance = max(
            1.0,
            max(segment_dists, default=0.0),
            max(node_dists, default=0.0),
        )


_ACTIVATION_NETWORK = _ActivationNetwork(_FOLD_GRAPH)


def _nearest_network_point(x, y):
    """Return the closest point on the fold graph and its edge parameter."""
    best = None
    for edge in _FOLD_GRAPH.edges:
        points = edge.path.points
        lengths = edge.path.lengths
        for index in range(len(points) - 1):
            ax, ay = points[index]
            bx, by = points[index + 1]
            dx = bx - ax
            dy = by - ay
            length_sq = dx * dx + dy * dy
            if length_sq <= 1e-12:
                ratio = 0.0
            else:
                ratio = max(
                    0.0,
                    min(1.0, ((x - ax) * dx + (y - ay) * dy) / length_sq),
                )
            qx = ax + dx * ratio
            qy = ay + dy * ratio
            distance = math.hypot(x - qx, y - qy)
            if best is None or distance < best[0]:
                t = (
                    lengths[index]
                    + (lengths[index + 1] - lengths[index]) * ratio
                )
                best = (distance, edge, t, qx, qy)
    return best


def _build_activation_field(x, y):
    """Compute fold-network travel distances from a source point."""
    source_x = float(x)
    source_y = float(y)
    distance, source_edge, t0, anchor_x, anchor_y = (
        _nearest_network_point(source_x, source_y))
    nodes = _FOLD_GRAPH.nodes
    edges = _FOLD_GRAPH.edges
    node_count = len(nodes)
    dist = [math.inf] * node_count
    queue = []
    length = source_edge.length
    for node_id, seed in (
        (source_edge.a, distance + t0 * length),
        (source_edge.b, distance + (1.0 - t0) * length),
    ):
        if seed < dist[node_id]:
            dist[node_id] = seed
            heapq.heappush(queue, (seed, node_id))
    while queue:
        current, node_id = heapq.heappop(queue)
        if current > dist[node_id] + 1e-9:
            continue
        for neighbor_id, edge_id in nodes[node_id].neighbors:
            candidate = current + edges[edge_id].length
            if candidate < dist[neighbor_id] - 1e-9:
                dist[neighbor_id] = candidate
                heapq.heappush(queue, (candidate, neighbor_id))

    segment_dists = []
    for segment in _ACTIVATION_NETWORK.segments:
        edge = edges[segment.edge_id]
        edge_length = edge.length
        t = segment.t
        along = min(
            dist[edge.a] + t * edge_length,
            dist[edge.b] + (1.0 - t) * edge_length,
        )
        if segment.edge_id == source_edge.id:
            along = min(
                along, distance + abs(t - t0) * edge_length)
        segment_dists.append(max(0.0, along - distance))
    node_dists = tuple(
        max(0.0, value - distance)
        for value in dist
    )
    return _ActivationField(
        source_x,
        source_y,
        anchor_x,
        anchor_y,
        distance,
        tuple(segment_dists),
        node_dists,
    )


class _ChorusSpike:
    """A trailing action-potential burst launched behind a wave's front."""

    __slots__ = ("curve", "delay", "gain", "life", "radius", "sigma")

    def __init__(self, delay, life, radius, gain, sigma, curve):
        self.delay = max(0.0, float(delay))
        self.life = max(0.05, float(life))
        self.radius = max(0.1, float(radius))
        self.gain = max(0.0, float(gain))
        self.sigma = max(0.1, float(sigma))
        self.curve = max(1.0, float(curve))


class _ChorusWave:
    """One firing of a ganglion hub, or a click / finish activation cascade.

    ``delay`` staggers hubs inside a chord (and finish waves around the
    glyph). The wave is visible once ``age > delay`` and expires at
    ``delay + life``. Per-wave shape fields give each firing its own pulse
    profile, and ``spikes`` adds optional trailing spike bursts.
    """

    __slots__ = (
        "age",
        "click",
        "curve",
        "delay",
        "fade_power",
        "finish",
        "hub",
        "life",
        "max_radius",
        "sigma_scale",
        "spikes",
        "spin",
        "star",
        "star_life",
        "star_scale",
        "strength",
        "trail_scale",
        "x",
        "y",
    )

    def __init__(self, x, y, *, delay, life, max_radius, strength,
                 hub=-1, star=True, finish=False, click=False,
                 curve=1.90, sigma_scale=1.0, trail_scale=1.0,
                 fade_power=1.40, spikes=(), star_scale=1.0,
                 star_life=0.68, spin=0.0):
        self.x = float(x)
        self.y = float(y)
        self.age = 0.0
        self.delay = max(0.0, float(delay))
        self.life = max(0.05, float(life))
        self.max_radius = max(0.1, float(max_radius))
        self.strength = max(0.0, float(strength))
        self.hub = int(hub)
        self.star = bool(star)
        self.finish = bool(finish)
        self.click = bool(click)
        self.curve = max(1.0, float(curve))
        self.sigma_scale = max(0.1, float(sigma_scale))
        self.trail_scale = max(0.1, float(trail_scale))
        self.fade_power = max(0.2, float(fade_power))
        self.spikes = tuple(spikes)
        self.star_scale = max(0.1, float(star_scale))
        self.star_life = max(0.05, float(star_life))
        self.spin = float(spin)

    @property
    def local_age(self):
        return self.age - self.delay

    def progress(self):
        return max(0.0, min(1.0, self.local_age / self.life))


class _ChorusEngine:
    """Pure simulation state for the Pulse Chorus animation."""

    def __init__(self):
        self.hubs = _CHORUS_HUBS
        self.order = _CHORUS_ORDER
        self.sources = _CHORUS_SOURCES
        self.waves = []
        self._order_pos = 0
        self._fire_timer = 0.28
        self._rng = random.Random(_CHORUS_VARIATION_SEED)
        self._source_deck = []
        self._recent_sources = []
        self._chords_fired = 0

    def reset(self):
        self.waves.clear()
        self._order_pos = 0
        self._fire_timer = 0.28
        self._rng.seed(_CHORUS_VARIATION_SEED)
        self._source_deck = []
        self._recent_sources = []
        self._chords_fired = 0

    @staticmethod
    def _uniform(rng, spread):
        return rng.uniform(spread[0], spread[1])

    def _refill_source_deck(self, rng):
        self._source_deck = list(range(len(self.sources)))
        rng.shuffle(self._source_deck)

    def _remember_source(self, index):
        self._recent_sources.append(index)
        if len(self._recent_sources) > 5:
            del self._recent_sources[:-5]

    def _pick_source(self, rng, hub_id, *, force_hub=False):
        """Choose a spatially spread origin, cycling through every region."""
        if not self._source_deck:
            self._refill_source_deck(rng)
        if force_hub:
            index = hub_id
            if index in self._source_deck:
                self._source_deck.remove(index)
        else:
            recent = [self.sources[i] for i in self._recent_sources]
            if recent:
                qualified = []
                for index in self._source_deck:
                    x, y = self.sources[index]
                    if all(
                        math.hypot(x - rx, y - ry) >= 3.2
                        for rx, ry in recent
                    ):
                        qualified.append(index)
                if qualified:
                    index = rng.choice(qualified)
                else:
                    index = max(
                        self._source_deck,
                        key=lambda item: min(
                            math.hypot(
                                self.sources[item][0] - rx,
                                self.sources[item][1] - ry,
                            )
                            for rx, ry in recent
                        ),
                    )
            else:
                index = self._source_deck[-1]
            self._source_deck.remove(index)
        self._remember_source(index)
        return index, self.sources[index]

    def _make_spikes(self, rng, intensity, wave_life):
        """Return a random short spike train trailing the primary front."""
        chance = 0.24 + 0.62 * intensity
        if rng.random() > chance:
            return ()
        roll = rng.random()
        count = 1
        if roll < 0.06 + 0.38 * intensity:
            count = 2
        if roll < 0.015 + 0.14 * intensity:
            count = 3
        spikes = []
        cursor = 0.0
        for index in range(count):
            start = cursor + self._uniform(
                rng, _CHORUS_SPIKE_DELAY_SPREAD)
            if start >= 0.78:
                break
            life_fraction = self._uniform(
                rng, _CHORUS_SPIKE_LIFE_SPREAD)
            life_fraction = min(life_fraction, max(0.12, 0.94 - start))
            if life_fraction <= 0.0:
                break
            cursor = start + life_fraction * 0.55
            spikes.append(_ChorusSpike(
                delay=start * wave_life,
                life=life_fraction * wave_life,
                radius=self._uniform(rng, _CHORUS_SPIKE_RADIUS_SPREAD),
                gain=(
                    self._uniform(rng, _CHORUS_SPIKE_GAIN_SPREAD)
                    * (0.76 ** index)
                ),
                sigma=self._uniform(rng, _CHORUS_SPIKE_SIGMA_SPREAD),
                curve=self._uniform(rng, _CHORUS_SPIKE_CURVE_SPREAD),
            ))
        return tuple(spikes)

    def has_visuals(self):
        return bool(self.waves)

    @staticmethod
    def intensity_for(activity):
        return max(0.0, min(1.06, float(activity) / _MAX_ACTIVITY))

    @staticmethod
    def chord_size(intensity):
        if intensity < 0.28:
            return 1
        if intensity < 0.58:
            return 2
        if intensity < 0.86:
            return 3
        return 4

    @staticmethod
    def period(intensity):
        shaped = _smoothstep(0.08, 1.0, max(0.0, min(1.0, intensity)))
        return _lerp(
            _CHORUS_SLOW_PERIOD, _CHORUS_FAST_PERIOD, shaped ** 0.82)

    def cancel_finish(self):
        if self.waves:
            self.waves = [wave for wave in self.waves if not wave.finish]

    def _append_wave(self, wave):
        self.waves.append(wave)
        overflow = len(self.waves) - _CHORUS_MAX_WAVES
        if overflow > 0:
            del self.waves[:overflow]

    def fire_chord(self, activity):
        """Fire the next rotating chord and return the waves it created."""
        intensity = self.intensity_for(activity)
        chord_n = self.chord_size(intensity)
        level = max(0.0, min(1.0, intensity))
        rng = self._rng
        delay_step = _lerp(0.14, 0.05, level)
        strength = max(0.56, min(1.12, 0.56 + 0.50 * intensity))
        life = _lerp(
            _CHORUS_WAVE_LIFE_SLOW, _CHORUS_WAVE_LIFE_FAST, level)
        max_radius = _lerp(
            _CHORUS_WAVE_RADIUS_SLOW, _CHORUS_WAVE_RADIUS_FAST, level)
        created = []
        count = len(self.order)
        delay = 0.0
        for index in range(chord_n):
            if index > 0:
                delay += delay_step * self._uniform(
                    rng, _CHORUS_DELAY_SPREAD)
            hub_id = self.order[(self._order_pos + index) % count]
            _, (x, y) = self._pick_source(
                rng,
                hub_id,
                force_hub=(self._chords_fired == 0 and index == 0),
            )
            wave_life = max(
                0.05, life * self._uniform(rng, _CHORUS_LIFE_SPREAD))
            wave = _ChorusWave(
                x, y,
                delay=delay,
                life=wave_life,
                max_radius=max_radius * self._uniform(
                    rng, _CHORUS_RADIUS_SPREAD),
                strength=max(
                    0.50,
                    strength * self._uniform(
                        rng, _CHORUS_STRENGTH_SPREAD),
                ),
                hub=hub_id,
                star=True,
                curve=self._uniform(rng, _CHORUS_CURVE_SPREAD),
                sigma_scale=self._uniform(rng, _CHORUS_SIGMA_SPREAD),
                trail_scale=self._uniform(rng, _CHORUS_TRAIL_SPREAD),
                fade_power=self._uniform(rng, _CHORUS_FADE_SPREAD),
                spikes=self._make_spikes(rng, intensity, wave_life),
                star_scale=self._uniform(
                    rng, _CHORUS_STAR_SCALE_SPREAD),
                star_life=self._uniform(
                    rng, _CHORUS_STAR_LIFE_SPREAD),
                spin=self._uniform(rng, _CHORUS_SPIN_SPREAD),
            )
            self._append_wave(wave)
            created.append(wave)
        advance = chord_n + (1 if intensity > 0.5 else 0)
        if rng.random() < 0.35:
            advance += 1
        self._order_pos = (self._order_pos + advance) % count
        self._chords_fired += 1
        return created

    def trigger_finish(self, activity):
        """Queue the completion chord: every hub, then a centre wave."""
        level = max(0.0, min(1.0, float(activity) / _MAX_ACTIVITY))
        for hub_id, (x, y) in enumerate(self.hubs):
            distance = math.hypot(x - 12.0, y - 12.0) / 12.0
            self._append_wave(_ChorusWave(
                x, y,
                delay=0.06 + distance * 0.19,
                life=0.95,
                max_radius=_lerp(10.5, 14.5, level * 0.4 + 0.3),
                strength=0.95,
                hub=hub_id,
                star=True,
                finish=True,
            ))
        self._append_wave(_ChorusWave(
            12.0, 12.1,
            delay=0.01,
            life=1.10,
            max_radius=19.5,
            strength=1.10,
            hub=-1,
            star=False,
            finish=True,
        ))
        self._fire_timer = 0.28

    def trigger_pulse(self, origin=None):
        """Queue a click activation cascade at the pointer's normalized origin."""
        wx, wy = 12.0, 12.0
        if origin is not None:
            try:
                ox = max(-0.6, min(0.6, float(origin[0])))
                oy = max(-0.6, min(0.6, float(origin[1])))
            except (TypeError, ValueError, IndexError):
                ox = oy = 0.0
            wx = 12.0 + ox * 24.0
            wy = 12.0 + oy * 24.0
        wave = _ChorusWave(
            wx, wy,
            delay=0.0,
            life=1.05,
            max_radius=13.5,
            strength=1.0,
            hub=-1,
            star=True,
            click=True,
        )
        self._append_wave(wave)
        return wave

    def update(self, dt, activity, working, done_age, subtle=False):
        dt = max(0.0, float(dt))
        if dt <= 0.0:
            return
        for wave in self.waves:
            wave.age += dt
        if self.waves:
            self.waves = [
                wave for wave in self.waves
                if wave.age < wave.delay + wave.life
            ]

        finish_busy = 0.0 <= done_age < _DONE_DURATION * _FINISH_WAVE_SCALE
        if finish_busy or not working:
            self._fire_timer = min(self._fire_timer, 0.26)
            return

        density = _SUBTLE_TEMPO_SCALE if subtle else 1.0
        self._fire_timer -= dt * density
        guard = 0
        while self._fire_timer <= 0.0 and guard < 4:
            guard += 1
            self.fire_chord(activity)
            intensity = self.intensity_for(activity)
            self._fire_timer += self.period(intensity)
        if self._fire_timer < 0.0:
            self._fire_timer = 0.2


_GLOW_VARIANT_CACHE_LIMIT = 64


def _build_glow_masks(mark_px, extent_scale=_MARK_EXTENT, source=None):
    """Return tight and wide white-alpha glow masks and their alpha peaks."""
    base = 96
    inner = max(12, round(base / float(extent_scale)))
    if source is None:
        source = brain_mask_pixmap(inner, 1.0)
    offset = (base - inner) / 2.0
    source_scale = inner / max(1.0, float(mark_px))
    tight_sigma = max(0.75, min(6.0, mark_px * 0.033)) * source_scale
    wide_sigma = max(1.5, min(14.0, mark_px * 0.075)) * source_scale

    offsets = (-2, -1, 0, 1, 2)
    axis = [math.exp(-0.5 * offset * offset) for offset in offsets]
    total = sum(axis) ** 2
    weights = [
        (ix, iy, axis[ix + 2] * axis[iy + 2] / total)
        for ix in offsets
        for iy in offsets
    ]
    masks = []
    peaks = []
    for sigma in (tight_sigma, wide_sigma):
        image = QImage(base, base, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_Plus)
        for ix, iy, weight in weights:
            painter.setOpacity(min(1.0, weight))
            painter.drawPixmap(
                QPointF(offset + ix * sigma, offset + iy * sigma), source)
        painter.setOpacity(1.0)
        fade = base * 0.08
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn)
        clear = QColor(color("text"))
        clear.setAlpha(0)
        opaque = QColor(color("text"))
        opaque.setAlpha(255)
        for gradient in (
            QLinearGradient(0.0, 0.0, fade, 0.0),
            QLinearGradient(base, 0.0, base - fade, 0.0),
            QLinearGradient(0.0, 0.0, 0.0, fade),
            QLinearGradient(0.0, base, 0.0, base - fade),
        ):
            gradient.setColorAt(0.0, clear)
            gradient.setColorAt(1.0, opaque)
            painter.fillRect(QRectF(0.0, 0.0, base, base), gradient)
        painter.end()
        alpha_view = memoryview(image.constBits()).cast("B")[3::4]
        peak = max(alpha_view) / 255.0 if len(alpha_view) else 1.0
        masks.append(image)
        peaks.append(max(0.05, peak))
    return masks[0], masks[1], peaks[0], peaks[1]


_HULL_QPAINTER_PATH = None


def _hull_path():
    global _HULL_QPAINTER_PATH
    if _HULL_QPAINTER_PATH is None:
        path = QPainterPath()
        path.moveTo(*_HULL_POINTS[0])
        for point in _HULL_POINTS[1:]:
            path.lineTo(*point)
        path.closeSubpath()
        _HULL_QPAINTER_PATH = path
    return _HULL_QPAINTER_PATH



_GLINT_SPRITE_CACHE: dict[tuple, QPixmap] = {}
_GLINT_SPRITE_PIXELS = 64
_STAR_ROTATION_STEPS = 12


def _glint_sprite(kind, rot, halo_color, core_color, dark, halo_mul, unit,
                  radius):
    """Return a cached pre-rendered glint sprite and its extent multiplier.

    Pre-rendering removes a radial gradient and several path operations from
    every active glint on every frame, which keeps dense token-rate animation
    smooth even at large mark sizes.
    """
    if kind == "star":
        turn = math.pi / 2.0
        rot_bucket = round(
            (rot % turn) / turn * _STAR_ROTATION_STEPS
        ) % _STAR_ROTATION_STEPS
        angle = rot_bucket / _STAR_ROTATION_STEPS * turn
        width_key = 0
    else:
        rot_bucket = 0
        angle = 0.0
        if kind == "cross":
            stroke = max(0.28, 0.72 / max(1e-6, unit * radius))
            width_key = max(1, round(stroke * 64.0))
        else:
            width_key = 0
    extent_mul = max(1.12 if kind == "cross" else 1.0, float(halo_mul))
    approx_px = radius * extent_mul * max(0.1, float(unit))
    if approx_px < 2.2:
        size = 16
    elif approx_px < 6.0:
        size = 32
    else:
        size = _GLINT_SPRITE_PIXELS
    key = (
        kind, rot_bucket, halo_color.rgb(), core_color.rgb(), bool(dark),
        round(float(halo_mul), 2), width_key, size,
    )
    sprite = _GLINT_SPRITE_CACHE.get(key)
    if sprite is not None:
        return sprite, extent_mul
    if len(_GLINT_SPRITE_CACHE) >= 512:
        _GLINT_SPRITE_CACHE.clear()

    center = size / 2.0
    outer_px = center - max(1.0, size / 32.0)
    unit_px = outer_px / extent_mul
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    sp = QPainter(image)
    sp.setRenderHint(QPainter.RenderHint.Antialiasing)
    if halo_mul > 0.0:
        halo_factor = 0.4 if dark else 0.11
        halo_radius = halo_mul * unit_px
        gradient = QRadialGradient(QPointF(center, center), halo_radius)
        gradient.setColorAt(0.0, _alpha_color(halo_color, halo_factor))
        gradient.setColorAt(
            0.38, _alpha_color(halo_color, halo_factor * 0.35))
        gradient.setColorAt(1.0, _alpha_color(halo_color, 0.0))
        sp.setPen(Qt.PenStyle.NoPen)
        sp.setBrush(QBrush(gradient))
        sp.drawEllipse(
            QPointF(center, center), halo_radius, halo_radius)

    solid_core = _alpha_color(core_color, 1.0)
    if kind == "dot":
        sp.setPen(Qt.PenStyle.NoPen)
        sp.setBrush(solid_core)
        radius_px = max(1.0, unit_px * 0.62)
        sp.drawEllipse(QPointF(center, center), radius_px, radius_px)
    elif kind == "cross":
        arm = unit_px * 1.08
        pen = QPen(solid_core, max(
            1.0, (width_key / 64.0) * unit_px))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        sp.setPen(pen)
        sp.drawLine(
            QPointF(center - arm, center), QPointF(center + arm, center))
        sp.drawLine(
            QPointF(center, center - arm), QPointF(center, center + arm))
        sp.setPen(Qt.PenStyle.NoPen)
        sp.setBrush(solid_core)
        radius_px = max(1.0, unit_px * 0.34)
        sp.drawEllipse(QPointF(center, center), radius_px, radius_px)
    else:
        sp.setPen(Qt.PenStyle.NoPen)
        sp.setBrush(solid_core)
        sp.translate(center, center)
        sp.rotate(math.degrees(angle))
        path = QPainterPath()
        for index in range(8):
            theta = index * math.pi / 4.0
            r = unit_px if index % 2 == 0 else unit_px * 0.21
            px = math.cos(theta) * r
            py = math.sin(theta) * r
            if index == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        path.closeSubpath()
        sp.drawPath(path)
    sp.end()
    sprite = QPixmap.fromImage(image)
    _GLINT_SPRITE_CACHE[key] = sprite
    return sprite, extent_mul


def _draw_glint(painter, unit, x, y, radius, alpha, kind, rot,
                halo_color, core_color, dark, halo_mul=2.5):
    if alpha <= 0.004 or radius <= 0.0:
        return
    sprite, extent_mul = _glint_sprite(
        kind, rot, halo_color, core_color, dark, halo_mul, unit, radius)
    extent = radius * extent_mul
    previous = painter.opacity()
    painter.setOpacity(previous * max(0.0, min(1.0, float(alpha))))
    painter.drawPixmap(
        QRectF(x - extent, y - extent, extent * 2.0, extent * 2.0),
        sprite, QRectF(sprite.rect()))
    painter.setOpacity(previous)


_CV2 = None
_CV2_CHECKED = False


def _get_cv2():
    """Return OpenCV when installed for the per-frame fisheye resample."""
    global _CV2, _CV2_CHECKED
    if not _CV2_CHECKED:
        _CV2_CHECKED = True
        try:
            import cv2 as cv2_module
        except (ImportError, OSError):  # pragma: no cover - optional dependency
            cv2_module = None
        if cv2_module is not None:
            # Tiny per-frame remaps are cheaper and use less total CPU on one
            # thread than spinning up OpenCV's worker pool.
            try:
                cv2_module.setNumThreads(1)
            except AttributeError:
                pass
        _CV2 = cv2_module
    return _CV2


def _fisheye_overscale(distortion):
    """Return a containment scale for contracting (pincushion) distortion."""
    if distortion >= 0.0:
        return 1.0
    return (
        1.0 + min(_FISHEYE_WARP_MAX, -distortion) * _FISHEYE_OVERSAMPLE_GAIN)


def _warp_fisheye_qimage(source, distortion, grid_cache=None):
    """Warp ``source`` radially around its center.

    Positive ``distortion`` magnifies the center (barrel); negative distortion
    contracts and pinches the frame toward the center (pincushion). The
    mapping is neutral at the square boundary and sample coordinates are
    clamped, so no transparent borders are introduced.
    """
    if source is None or source.isNull():
        return source
    try:
        strength = float(distortion)
    except (TypeError, ValueError):
        return source
    if not math.isfinite(strength) or abs(strength) <= _FISHEYE_SNAP * 0.5:
        return source
    strength = max(-_FISHEYE_WARP_MAX, min(_FISHEYE_WARP_MAX, strength))
    width, height = source.width(), source.height()
    if width <= 1 or height <= 1:
        return source

    try:
        import numpy as np
    except ImportError:
        np = None

    if np is not None:
        key = (width, height)
        grid = grid_cache.get(key) if grid_cache is not None else None
        if grid is None:
            yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
            half_x = (width - 1) / 2.0
            half_y = (height - 1) / 2.0
            dx = (xx - half_x).astype(np.float32)
            dy = (yy - half_y).astype(np.float32)
            nx = dx / max(1e-3, half_x)
            ny = dy / max(1e-3, half_y)
            falloff = np.clip(
                1.0 - nx * nx - ny * ny, 0.0, 1.0).astype(np.float32)
            grid = (dx, dy, half_x, half_y, falloff)
            if grid_cache is not None:
                if len(grid_cache) >= 6:
                    grid_cache.clear()
                grid_cache[key] = grid
        dx, dy, half_x, half_y, falloff = grid
        source_bytes = np.frombuffer(
            source.constBits(), dtype=np.uint8,
            count=width * height * 4,
        ).reshape(height, width, 4)
        target = QImage(
            width, height, QImage.Format.Format_ARGB32_Premultiplied)
        target.fill(Qt.GlobalColor.transparent)
        target_bytes = np.frombuffer(
            target.bits(), dtype=np.uint8,
            count=width * height * 4,
        ).reshape(height, width, 4)
        scale = 1.0 - strength * falloff
        sx = dx * scale + half_x
        sy = dy * scale + half_y
        cv2 = _get_cv2()
        if cv2 is not None:
            # Native remap avoids the large temporary float arrays the numpy
            # bilinear path allocates on every animation frame.
            cv2.remap(
                source_bytes,
                np.ascontiguousarray(sx, dtype=np.float32),
                np.ascontiguousarray(sy, dtype=np.float32),
                cv2.INTER_LINEAR,
                dst=target_bytes,
                borderMode=cv2.BORDER_REPLICATE,
            )
            return target
        if min(width, height) <= 128:
            # Bilinear sampling keeps the 24px sidebar mark crisp; large marks
            # use the cheaper nearest lookup to stay within the frame budget.
            x0 = np.floor(sx).astype(np.int32)
            y0 = np.floor(sy).astype(np.int32)
            np.clip(x0, 0, width - 2, out=x0)
            np.clip(y0, 0, height - 2, out=y0)
            fx = (sx - x0)[..., None]
            fy = (sy - y0)[..., None]
            x1 = x0 + 1
            y1 = y0 + 1
            top = (
                source_bytes[y0, x0].astype(np.float32) * (1.0 - fx)
                + source_bytes[y0, x1].astype(np.float32) * fx)
            bottom = (
                source_bytes[y1, x0].astype(np.float32) * (1.0 - fx)
                + source_bytes[y1, x1].astype(np.float32) * fx)
            warped = top * (1.0 - fy) + bottom * fy
            target_bytes[:] = np.clip(warped + 0.5, 0, 255).astype(np.uint8)
        else:
            ix = np.rint(sx).astype(np.int32)
            iy = np.rint(sy).astype(np.int32)
            np.clip(ix, 0, width - 1, out=ix)
            np.clip(iy, 0, height - 1, out=iy)
            target_bytes[:] = source_bytes[iy, ix]
        return target

    # Pure-Python fallback for installations without NumPy. Large marks are
    # warped at a bounded resolution and scaled back to avoid a frame spike.
    work = source
    original_size = (width, height)
    if max(width, height) > 128:
        limit = 128.0 / max(width, height)
        work = source.scaled(
            max(1, round(width * limit)), max(1, round(height * limit)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
    width, height = work.width(), work.height()
    target = QImage(
        width, height, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(Qt.GlobalColor.transparent)
    source_bits = memoryview(work.constBits()).cast("I")
    target_bits = memoryview(target.bits()).cast("I")
    half_x = (width - 1) / 2.0
    half_y = (height - 1) / 2.0
    for y in range(height):
        dy = (y - half_y) / max(1e-3, half_y)
        dy2 = dy * dy
        row = y * width
        for x in range(width):
            dx = (x - half_x) / max(1e-3, half_x)
            falloff = max(0.0, 1.0 - dx * dx - dy2)
            scale = 1.0 - strength * falloff
            sx = int(dx * scale * half_x + half_x + 0.5)
            sy = int(dy * scale * half_y + half_y + 0.5)
            if sx < 0:
                sx = 0
            elif sx >= width:
                sx = width - 1
            if sy < 0:
                sy = 0
            elif sy >= height:
                sy = height - 1
            target_bits[row + x] = source_bits[sy * width + sx]
    if (width, height) != original_size:
        target = target.scaled(
            original_size[0], original_size[1],
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
    return target


class BrainMarkSurface(QWidget):
    """Shared theme-aware, token-rate driven brain mark animation surface."""

    _show_state_tooltip = True

    def __init__(
        self,
        parent=None,
        *,
        motion=None,
        settings=None,
        settings_service=None,
        mark_size=24,
    ):
        super().__init__(parent)
        self.motion = motion
        self.settings = settings if isinstance(settings, dict) else {}
        self._settings_service = settings_service
        self._mark_size = max(10, int(mark_size))
        self._state = "idle"
        self._time = 0.0
        self._input_rate = 0.0
        self._agents_active = False
        self._presence = 0.0
        self._fast = 0.0
        self._medium = 0.0
        self._reference = _REFERENCE_FLOOR_TPS
        self._ceiling = (
            _REFERENCE_FLOOR_TPS * _REFERENCE_RESERVE + _REFERENCE_BASE_TPS)
        self._seed_rate = 0.0
        self._activity = 0.0
        self._accel = 0.0
        self._fisheye = 0.0
        self._done_age = math.inf
        self._error_flash = 0.0
        self._boop = 0.0
        self._boop_phase = 1.0
        self._click_origin = None
        self._engine = _ChorusEngine()
        self._activation_fields = {}
        self._color = QColor(self._state_color())
        self._last_tick = None
        self._last_tick_wall = None
        self._minimized_paused = False
        self._hovered = False
        self._ticker = None
        self._buffer = None
        self._wave_buffer = None
        self._mask_buffer = None
        self._glow_buffer = None
        self._echo_buffer = None
        self._glow_tight = None
        self._glow_wide = None
        self._glow_peaks = (1.0, 1.0)
        self._glow_key = None
        self._glow_variants = {}
        self._warp_grids = {}
        self._mask_pixmap = None
        self._mask_key = None
        self._watched_window = None
        self._fallback_timer = QTimer(self)
        self._fallback_timer.setInterval(33)
        self._fallback_timer.timeout.connect(self._advance)

        self.setAccessibleName("Skynet")
        self._sync_metadata()

        if settings_service is not None:
            changed = getattr(settings_service, "changed", None)
            if changed is not None:
                changed.connect(self._setting_changed)

    # -- public activity API ---------------------------------------------

    @property
    def state(self):
        return self._state

    @property
    def activity(self):
        return self._activity

    @property
    def animation_enabled(self):
        return self._motion_enabled()

    @property
    def acceleration(self):
        return self._accel

    @property
    def distortion(self):
        return self._fisheye

    def set_activity_rate(self, rate, active=None):
        """Feed aggregate output tokens/second from every live chat.

        ``active`` indicates whether any agent request is still running. When
        omitted it is inferred from ``rate`` for compatibility with callers
        that only have a token rate.
        """
        try:
            value = float(rate)
        except (TypeError, ValueError):
            value = 0.0
        if not math.isfinite(value) or value < 0.0:
            value = 0.0
        if active is None:
            agents_active = value > 0.01
        else:
            agents_active = bool(active)
        was_ticking = self._ticker_running()
        if ((value > 0.01 or agents_active) and not was_ticking
                and self._last_tick_wall is not None):
            now = time.monotonic()
            gap = max(0.0, now - self._last_tick_wall)
            if gap > 0.25:
                self._fast *= math.exp(-gap / _FAST_RELEASE_TAU)
                self._medium *= math.exp(-gap / _MEDIUM_RELEASE_TAU)
                self._reference = max(
                    _REFERENCE_FLOOR_TPS,
                    _REFERENCE_FLOOR_TPS + (
                        self._reference - _REFERENCE_FLOOR_TPS)
                    * math.exp(-gap / _REF_RELEASE_TAU),
                )
                # Advance the wall clock once the gap has been applied so
                # repeated rate updates while hidden/minimized do not decay
                # the filters over and over against the same stale timestamp.
                self._last_tick_wall = now
        if agents_active:
            # New work supersedes a lingering completion or error transient.
            if self._done_age < _DONE_DURATION:
                self._engine.cancel_finish()
            self._done_age = math.inf
            self._error_flash = 0.0
        self._input_rate = value
        self._agents_active = agents_active
        self._update_state()
        self._sync_ticker()
        if (not agents_active and value <= 0.01
                and (not self.isVisible() or self._window_minimized())):
            # Hidden marks cannot tick their decay, so clear any frozen
            # activity or completion transients instead of replaying them when
            # the widget is shown again with no live request.
            self._settle_rest()
        self.update()

    def finish_activity(self):
        """Play the distinguished completion wave."""
        if not self._motion_enabled():
            self._done_age = math.inf
            self._update_state()
            self.update()
            return
        self._done_age = 0.0
        self._error_flash = 0.0
        self._engine.trigger_finish(self._activity)
        self._update_state()
        self._sync_ticker()
        self.update()

    def error_activity(self):
        """Play the brief failure flicker."""
        if not self._motion_enabled():
            self._error_flash = 0.0
            self._done_age = math.inf
            self._update_state()
            self.update()
            return
        self._done_age = math.inf
        self._error_flash = 1.0
        self._engine.cancel_finish()
        self._update_state()
        self._sync_ticker()
        self.update()

    def set_state(self, state):
        """Compatibility bridge for legacy callers.

        Live animation is token-rate driven; ``done`` and ``error`` map to
        their transient animations. Active/idle legacy labels do not create
        synthetic motion.
        """
        normalized = str(state or "idle").strip().lower()
        if normalized == "done":
            self.finish_activity()
            return
        if normalized == "error":
            self.error_activity()
            return
        if normalized not in _LEGACY_ACTIVE_STATES and normalized != "idle":
            normalized = "idle"
        self._update_state()
        self.update()

    def pulse(self, origin=None):
        if not self._motion_enabled():
            return
        self._click_origin = origin
        self._boop_phase = 0.0
        self._boop = 0.0
        self._engine.trigger_pulse(origin)
        self._sync_ticker()
        self.update()

    def refresh_theme(self):
        self._buffer = None
        self._wave_buffer = None
        self._mask_buffer = None
        self._glow_buffer = None
        self._echo_buffer = None
        self._glow_key = None
        self._glow_variants = {}
        self._color = QColor(self._state_color())
        self.update()

    apply_theme = refresh_theme

    def set_motion(self, motion, *, settings=None, settings_service=None):
        self._stop_ticker()
        self.motion = motion
        if settings is not None:
            self.settings = settings if isinstance(settings, dict) else {}
        if settings_service is not self._settings_service:
            old_changed = getattr(self._settings_service, "changed", None)
            if old_changed is not None:
                try:
                    old_changed.disconnect(self._setting_changed)
                except (RuntimeError, TypeError):
                    pass
            self._settings_service = settings_service
            changed = getattr(settings_service, "changed", None)
            if changed is not None:
                changed.connect(self._setting_changed)
        self._refresh_motion()

    def _update_state(self):
        if self._done_age < _DONE_DURATION:
            state = "done"
        elif self._error_flash > 0.02:
            state = "error"
        elif self._agents_active or self._input_rate > 0.01:
            state = "active"
        else:
            state = "idle"
        if state != self._state:
            self._state = state
            self._sync_metadata()

    def _sync_metadata(self):
        label = _STATE_LABELS.get(self._state, "Idle")
        self.setAccessibleName("Skynet")
        self.setAccessibleDescription(f"Agent status: {label}.")
        if self._show_state_tooltip:
            self.setToolTip(f"Skynet · {label}")

    # -- motion policy ----------------------------------------------------

    def _motion_enabled(self):
        if self.motion is not None:
            resolved = getattr(self.motion, "resolved", None)
            return bool(getattr(resolved, "interface_enabled", True))
        try:
            if str(self.settings.get("motion_level", "full") or "full").lower() == "off":
                return False
            if bool(self.settings.get("reduced_motion", False)):
                return False
        except (AttributeError, TypeError):
            pass
        app = QApplication.instance()
        if app is None:
            return True
        return not bool(app.property("skynet_reduced_motion"))

    def _subtle(self):
        try:
            level = str(self.settings.get("motion_level", "full") or "full").lower()
        except AttributeError:
            level = "full"
        return level == "subtle"

    def _setting_changed(self, _domain, key):
        if key in ("motion_level", "reduced_motion"):
            self._refresh_motion()

    def _refresh_motion(self):
        self._stop_ticker()
        self._quantum_reset()
        if not self._motion_enabled():
            self._time = 0.0
            self._fast = 0.0
            self._medium = 0.0
            self._reference = _REFERENCE_FLOOR_TPS
            self._ceiling = (
                _REFERENCE_FLOOR_TPS * _REFERENCE_RESERVE
                + _REFERENCE_BASE_TPS)
            self._seed_rate = 0.0
            self._activity = 0.0
            self._accel = 0.0
            self._fisheye = 0.0
            self._presence = 0.0
            self._done_age = math.inf
            self._error_flash = 0.0
            self._boop = 0.0
            self._boop_phase = 1.0
            self._click_origin = None
            self._engine.reset()
            self._color = QColor(self._state_color())
            self._update_state()
            self.update()
            return
        self._color = QColor(self._state_color())
        self._update_state()
        self._sync_ticker()
        self.update()

    # -- ticker -----------------------------------------------------------

    def _should_animate(self):
        if not self._motion_enabled():
            return False
        if (self._agents_active or self._presence > 0.004
                or self._input_rate > 0.01 or self._activity > 0.008
                or self._seed_rate > 0.01):
            return True
        if self._engine.has_visuals():
            return True
        if self._done_age < _DONE_DURATION:
            return True
        if self._error_flash > 0.002:
            return True
        if (abs(self._fisheye) > _FISHEYE_SNAP
                or abs(self._accel) > _ACCEL_REST_EPS):
            return True
        if self._quantum_should_animate():
            return True
        return bool(self._boop_phase < 1.0 or abs(self._boop) > 0.001)

    def _interval_ms(self):
        if not self._motion_enabled():
            return 1000
        return 33 * (1.15 if self._subtle() else 1.0)

    def _window_minimized(self):
        try:
            window = self.window()
            return bool(window is not None and window.isMinimized())
        except RuntimeError:
            return True

    def _ticker_running(self):
        if self._ticker is not None:
            has_fn = getattr(self._ticker, "has", None)
            if (callable(has_fn) and not has_fn(self)) or not self._ticker.is_active():
                self._ticker = None
        return (
            self._ticker is not None
            or self._fallback_timer.isActive()
        )

    def _sync_ticker(self):
        should_run = (
            self._motion_enabled()
            and self.isVisible()
            and not self._window_minimized()
            and self._should_animate()
        )
        if not should_run:
            self._stop_ticker()
            return
        if self._ticker_running():
            return
        self._last_tick = time.monotonic()
        ticker = getattr(self.motion, "ticker", None)
        if ticker is not None:
            self._ticker = ticker
            ticker.register(self, self._interval_ms, self._advance)
        else:
            self._fallback_timer.setInterval(max(1, int(self._interval_ms())))
            self._fallback_timer.start()

    def _stop_ticker(self):
        if self._ticker is not None:
            try:
                self._ticker.unregister(self)
            except RuntimeError:
                pass
            self._ticker = None
        self._fallback_timer.stop()

    def _settle_rest(self):
        self._fast = 0.0
        self._medium = 0.0
        self._reference = _REFERENCE_FLOOR_TPS
        self._ceiling = (
            _REFERENCE_FLOOR_TPS * _REFERENCE_RESERVE
            + _REFERENCE_BASE_TPS)
        self._seed_rate = 0.0
        self._activity = 0.0
        self._accel = 0.0
        self._fisheye = 0.0
        self._presence = 0.0
        self._input_rate = 0.0
        self._agents_active = False
        self._done_age = math.inf
        self._error_flash = 0.0
        self._boop = 0.0
        self._boop_phase = 1.0
        self._click_origin = None
        self._engine.reset()
        self._wave_buffer = None
        self._mask_buffer = None
        self._quantum_reset()
        self._update_state()

    # -- events -----------------------------------------------------------

    def _watch_window(self):
        window = self.window()
        if window is self:
            window = None
        if window is self._watched_window:
            return
        self._unwatch_window()
        if window is not None:
            window.installEventFilter(self)
            self._watched_window = window

    def _unwatch_window(self):
        window = self._watched_window
        self._watched_window = None
        if window is not None:
            try:
                window.removeEventFilter(self)
            except RuntimeError:
                pass

    def eventFilter(self, watched, event):
        if watched is self._watched_window:
            kind = event.type()
            if kind == QEvent.Type.WindowStateChange:
                if self._watched_window.isMinimized():
                    self._minimized_paused = True
                elif self._minimized_paused:
                    self._minimized_paused = False
                    self._settle_rest_if_idle()
                self._sync_ticker()
            elif kind in (QEvent.Type.Show, QEvent.Type.Hide):
                self._settle_rest_if_idle()
                self._sync_ticker()
        return super().eventFilter(watched, event)

    def _settle_rest_if_idle(self):
        if not self._agents_active and self._input_rate <= 0.01:
            self._settle_rest()

    def showEvent(self, event):
        super().showEvent(event)
        self._settle_rest_if_idle()
        self._watch_window()
        self._sync_ticker()

    def hideEvent(self, event):
        self._stop_ticker()
        self._unwatch_window()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange:
            self._refresh_motion()
        elif event.type() == QEvent.Type.WindowStateChange:
            self._sync_ticker()
        super().changeEvent(event)

    # -- animation --------------------------------------------------------

    def _advance(self):
        if not self._motion_enabled():
            self._stop_ticker()
            return
        if not self.isVisible():
            return
        if self._window_minimized():
            self._minimized_paused = True
            self._stop_ticker()
            return
        now = time.monotonic()
        if self._last_tick is None:
            self._last_tick = now
        dt = max(0.0, min(0.08, now - self._last_tick))
        self._last_tick = now
        self._last_tick_wall = now
        self._tick(dt)
        if not self._should_animate():
            self._stop_ticker()
            self._settle_rest()
        self.update()

    def _tick(self, dt):
        dt = max(0.0, float(dt))
        self._time += dt
        previous_fast = self._fast
        fast_tau = (
            _FAST_TAU
            if self._input_rate >= self._fast else _FAST_RELEASE_TAU
        )
        fast_alpha = 1.0 - math.exp(-dt / fast_tau)
        self._fast += (self._input_rate - self._fast) * fast_alpha
        if dt > 0.0:
            raw_accel = (self._fast - previous_fast) / dt
            accel_alpha = 1.0 - math.exp(-dt / _FISHEYE_ACCEL_TAU)
            self._accel += (raw_accel - self._accel) * accel_alpha
            if abs(self._accel) < _ACCEL_SNAP:
                self._accel = 0.0
            target_distortion = (
                _FISHEYE_MAX
                * (_FISHEYE_SUBTLE_SCALE if self._subtle() else 1.0)
                * math.tanh(self._accel / _FISHEYE_ACCEL_SCALE_TPS2)
            )
            fisheye_alpha = 1.0 - math.exp(-dt / _FISHEYE_SMOOTH_TAU)
            self._fisheye += (
                target_distortion - self._fisheye) * fisheye_alpha
            if (abs(self._fisheye) < _FISHEYE_SNAP
                    and abs(target_distortion) < _FISHEYE_SNAP):
                self._fisheye = 0.0
        medium_tau = (
            _MEDIUM_TAU
            if self._input_rate >= self._medium else _MEDIUM_RELEASE_TAU
        )
        medium_alpha = 1.0 - math.exp(-dt / medium_tau)
        self._medium += (self._input_rate - self._medium) * medium_alpha
        reference_target = max(_REFERENCE_FLOOR_TPS, self._medium)
        reference_tau = (
            _REF_ATTACK_TAU
            if reference_target > self._reference else _REF_RELEASE_TAU
        )
        self._reference += (reference_target - self._reference) * (
            1.0 - math.exp(-dt / reference_tau))
        self._ceiling = (
            max(_REFERENCE_FLOOR_TPS, self._reference) * _REFERENCE_RESERVE
            + _REFERENCE_BASE_TPS
        )
        adaptive = self._fast / self._ceiling
        absolute = 1.0 - math.exp(
            -max(0.0, self._fast) / _ABS_RATE_SCALE_TPS)
        token_activity = max(0.0, min(1.0, (
            _ADAPTIVE_BLEND * adaptive
            + (1.0 - _ADAPTIVE_BLEND) * absolute) / _TOKEN_ACTIVITY_MAX))
        intensity_scale = 1.0 + (_MAX_ACTIVITY - 1.0) * _smoothstep(
            _ACTIVITY_RAMP_START, _ACTIVITY_RAMP_END, token_activity)
        token_activity = min(
            _MAX_ACTIVITY, token_activity * intensity_scale)

        target_presence = 1.0 if self._agents_active else 0.0
        presence_tau = (
            _PRESENCE_ATTACK
            if target_presence > self._presence else _PRESENCE_RELEASE
        )
        self._presence += (target_presence - self._presence) * (
            1.0 - math.exp(-dt / presence_tau))
        if self._presence < 0.002 and target_presence == 0.0:
            self._presence = 0.0
        baseline = _BASELINE_ACTIVITY * self._presence
        self._activity = max(token_activity, baseline)
        token_seed = intensity_scale * (
            _TOKEN_SEED_GAIN * absolute
            + _TOKEN_SEED_LINEAR * max(0.0, self._fast)
        )
        self._seed_rate = self._presence * min(
            _MAX_SEED_RATE, _BASELINE_SEED_RATE + token_seed)

        if self._done_age < math.inf:
            self._done_age += dt
            if self._done_age >= _DONE_DURATION:
                self._done_age = math.inf
        self._error_flash *= math.exp(-dt * 4.8)
        if self._error_flash < 0.002:
            self._error_flash = 0.0

        if self._boop_phase < 1.0:
            self._boop_phase = min(
                1.0, self._boop_phase + dt / _BOOP_DURATION)
            self._boop = _spring_curve(self._boop_phase)
            if self._boop_phase >= 1.0:
                self._click_origin = None
        else:
            self._boop = 0.0

        working = bool(self._agents_active or self._input_rate > 0.01)
        self._engine.update(
            dt, self._activity, working, self._done_age,
            subtle=self._subtle(),
        )
        self._advance_quantum(dt)
        self._update_state()

    # -- painting helpers -------------------------------------------------

    def _state_color(self):
        # The logo always takes its color from the active theme; activity is
        # expressed through motion and light rather than a fixed semantic hue.
        return QColor(color("accent"))

    def _signal_color(self):
        """Return the external contrast ink for animated waves and stars.

        The glyph keeps its ambient accent fill throughout the animation, so
        waves, stars, and finish accents use the theme's paired ``accent_text``
        ink instead of the ambient accent.  That keeps them legible on both
        light and dark palettes and never washes the glyph out.
        """
        return QColor(color("accent_text"))

    @staticmethod
    def _contrast_target(accent):
        if is_dark_theme():
            options = (
                QColor(color("text")),
                QColor(color("accent_hover")),
            )
            brighter = [
                option for option in options
                if _luminance(option) > _luminance(accent)
            ]
            if brighter:
                return max(brighter, key=_luminance)
            return QColor(color("accent_hover"))
        options = (
            QColor(color("text")),
            QColor(color("accent_pressed")),
        )
        darker = [
            option for option in options
            if _luminance(option) < _luminance(accent)
        ]
        if darker:
            return min(darker, key=_luminance)
        return QColor(color("accent_pressed"))

    def _pulse_colors(self, base=None):
        # Legacy contrast palette kept for compatibility with callers that
        # inspect highlight colors. Painting uses the solid glyph accent.
        accent = QColor(base) if base is not None else self._state_color()
        luminance = _luminance(accent)
        target = self._contrast_target(accent)
        if is_dark_theme():
            if luminance >= 0.78:
                halo_amount, core_amount = 0.94, 1.0
            elif luminance >= 0.5:
                halo_amount, core_amount = 0.42, 0.78
            else:
                halo_amount, core_amount = 0.52, 0.86
        else:
            if luminance >= 0.5:
                halo_amount, core_amount = 0.45, 0.75
            else:
                halo_amount, core_amount = 0.34, 0.68
        return (
            _mix_color(accent, target, halo_amount),
            _mix_color(accent, target, core_amount),
        )

    def _paint_size(self):
        return float(self._mark_size)

    def _scene_side(self):
        return float(min(self.width(), self.height()))

    def _mark_opacity(self):
        return 1.0

    def _hover_enabled(self):
        return True

    def _hover_active(self):
        """Return True while the mark should show hover affordances."""
        return bool(
            self._hover_enabled()
            and (self._hovered or self.underMouse())
        )

    # -- optional quantum hover-warp hooks ---------------------------------
    # BrainMarkSurface keeps its classic behavior by default.  EmptyChatMark
    # overrides these hooks to drive the hover-only quantum spacetime warp.

    def _active_quantum_warp(self):
        return None

    def _quantum_detail_level(self):
        return 0.0

    def _quantum_glow(self):
        return 0.0

    def _quantum_should_animate(self):
        return False

    def _advance_quantum(self, _dt):
        pass

    def _quantum_reset(self):
        pass

    # -- accretion form ------------------------------------------------
    # There is no separate painted disk image: the accretion form is produced
    # by the quantum coordinate warp itself receiving the anchor-attraction
    # field, so the base glyph is always the image being warped.

    def _mark_pose(self, mark_px, anim_time, boop, done, error, enabled,
                   subtle):
        scale = 0.35 if subtle else 1.0
        rotation = boop * 4.5 * scale
        zoom = (
            1.0
            + boop * 0.115 * scale
            - error * 0.035 * scale
        )
        shake = 0.0
        if enabled and error > 0.01:
            shake = (
                math.sin(anim_time * math.tau * 8.5)
                * error * 1.15 * (mark_px / 24.0) * scale
            )
        return rotation, zoom, shake

    def _warp_fisheye(self, image, distortion):
        return _warp_fisheye_qimage(image, distortion, self._warp_grids)

    def _dispersion_palette_for(self, tint):
        accent = QColor(tint) if tint is not None else self._state_color()
        if not accent.isValid():
            accent = self._state_color()
        return _theme_dispersion_palette(
            accent.name(),
            QColor(color("accent_alt")).name(),
            QColor(color("accent_hover")).name(),
        )

    def _apply_warps(self, image, distortion, tint=None,
                     dispersion_layer="glyph"):
        """Compose the pointer quantum lensing warp with the activity fisheye.

        The QDL/GDL/QGDL lensing bends the glyph around the pointer first; the
        acceleration / deceleration fisheye is then applied in display space
        around the mark centre so both distortions stay visible together.
        Dispersion colours are resolved from the active theme per layer.
        """
        quantum_warp = self._active_quantum_warp()
        if quantum_warp is not None:
            palette = self._dispersion_palette_for(tint)
            dispersion_scale = float(getattr(
                quantum_warp, f"{dispersion_layer}_dispersion_scale", 1.0))
            image = quantum_warp.warp(
                image, tint,
                dispersion_palette=palette,
                dispersion_scale=dispersion_scale,
                signal_color=self._signal_color(),
                light_gain=0.50 if dispersion_layer == "bloom" else 1.0,
            )
        return self._warp_fisheye(image, distortion)

    @staticmethod
    def _display_distortion(mark_px, distortion):
        if not distortion or mark_px <= 0.0:
            return 0.0
        gain = max(1.0, _FISHEYE_SMALL_MARK_REF_PX / max(1.0, float(mark_px)))
        boosted = float(distortion) * gain
        return max(-_FISHEYE_WARP_MAX, min(_FISHEYE_WARP_MAX, boosted))

    def _paint_bloom(
        self, painter, center, mark_px, rotation, zoom, shake,
        breath, render_color, strength, distortion=0.0,
    ):
        if strength <= 0.004 or mark_px <= 0.0:
            return
        quantum_warp = self._active_quantum_warp()
        extent_scale = _MARK_EXTENT
        if quantum_warp is not None:
            extent_scale = max(
                _MARK_EXTENT,
                float(getattr(quantum_warp, "extent_scale", _MARK_EXTENT)),
            )
        tight, wide, tight_peak, wide_peak = self._glow_masks(
            mark_px, extent_scale)
        base = tight.width()
        if self._glow_buffer is None or self._glow_buffer.width() != base:
            self._glow_buffer = QImage(
                base, base, QImage.Format.Format_ARGB32_Premultiplied)
        self._glow_buffer.fill(Qt.GlobalColor.transparent)
        gp = QPainter(self._glow_buffer)
        gp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        gp.setOpacity(min(1.0, min(0.62, strength * 1.20) / tight_peak))
        gp.drawImage(0, 0, tight)
        wide_target = min(0.42, strength * (0.65 + 0.20 * breath))
        gp.setOpacity(min(1.0, wide_target / wide_peak))
        gp.drawImage(0, 0, wide)
        gp.setOpacity(1.0)
        gp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn)
        gp.fillRect(QRectF(0.0, 0.0, base, base), QColor(render_color))
        gp.end()

        layer = self._apply_warps(
            self._glow_buffer, distortion, render_color,
            dispersion_layer="bloom")
        extent = mark_px * extent_scale * _fisheye_overscale(distortion)
        painter.save()
        painter.translate(center)
        painter.rotate(rotation)
        painter.scale(zoom, zoom)
        painter.translate(shake, 0.0)
        painter.drawImage(
            QRectF(-extent / 2.0, -extent / 2.0, extent, extent),
            layer)
        painter.restore()

    def _paint_silhouette_echo(
        self, painter, center, mark_px, pose, ring, subtle, color_value,
        strength=1.0, grow_limit=None, distortion=0.0,
    ):
        """Expand a soft echo of the brain silhouette as a settle pulse."""
        if ring <= 0.01 or mark_px <= 0.0 or strength <= 0.01:
            return
        tight, wide, tight_peak, wide_peak = self._glow_masks(mark_px)
        base = tight.width()
        if self._echo_buffer is None or self._echo_buffer.width() != base:
            self._echo_buffer = QImage(
                base, base, QImage.Format.Format_ARGB32_Premultiplied)
        self._echo_buffer.fill(Qt.GlobalColor.transparent)
        alpha = ring * (0.34 if subtle else 0.68) * min(1.0, strength)
        gp = QPainter(self._echo_buffer)
        gp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        gp.setOpacity(min(1.0, alpha * 0.46 / tight_peak))
        gp.drawImage(0, 0, tight)
        gp.setOpacity(min(1.0, alpha * 0.82 / wide_peak))
        gp.drawImage(0, 0, wide)
        gp.setOpacity(1.0)
        gp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn)
        gp.fillRect(QRectF(0.0, 0.0, base, base), QColor(color_value))
        gp.end()

        progress = 1.0 - ring
        eased = 1.0 - (1.0 - progress) ** 2
        grow_max = _ECHO_MAX_GROW if grow_limit is None else grow_limit
        grow = 1.0 + (0.035 if subtle else grow_max) * eased
        layer = self._apply_warps(
            self._echo_buffer, distortion, color_value,
            dispersion_layer="echo")
        extent = (
            mark_px * _MARK_EXTENT * grow * _fisheye_overscale(distortion))
        rotation, zoom, shake = pose
        painter.save()
        painter.translate(center)
        painter.rotate(rotation)
        painter.scale(zoom * grow, zoom * grow)
        painter.translate(shake, 0.0)
        painter.drawImage(
            QRectF(-extent / 2.0, -extent / 2.0, extent, extent),
            layer)
        painter.restore()

    # -- Pulse Chorus world painting -------------------------------------

    def _wave_field(self, wave):
        """Return the cached fold-network distance field for a wave source."""
        key = None
        if wave.hub >= 0 and not wave.click:
            hub_x, hub_y = _CHORUS_HUBS[wave.hub]
            if wave.x == hub_x and wave.y == hub_y:
                key = ("hub", wave.hub)
        if key is None:
            key = (
                "point",
                round(float(wave.x) * 16.0),
                round(float(wave.y) * 16.0),
            )
        field = self._activation_fields.get(key)
        if field is None:
            field = _build_activation_field(wave.x, wave.y)
            if len(self._activation_fields) >= _NETWORK_FIELD_CACHE_LIMIT:
                self._activation_fields.clear()
            self._activation_fields[key] = field
        return field

    def _base_glyph_alpha(self, activity, accent, error, anim_time,
                          enabled, subtle):
        """Return the ambient glyph opacity for the current work load.

        The mark keeps its solid brand accent at rest and during work. Activity
        is drawn in the contrasting signal ink on top, so the glyph never dims
        or shifts away from its natural theme color on light or dark surfaces.
        """
        del activity
        dark = is_dark_theme()
        if dark:
            alpha = 0.78 if _luminance(accent) > 0.70 else 0.84
        else:
            alpha = 0.80
        if enabled and error > 0.01:
            flicker = 0.5 + 0.5 * math.sin(
                anim_time * math.tau * 8.5 + 1.1)
            alpha *= 1.0 - 0.18 * error * flicker * (
                0.5 if subtle else 1.0)
        return max(0.0, min(1.0, alpha))

    @staticmethod
    def _field_numpy_arrays(field, np):
        """Cache numpy distance vectors for one activation source field."""
        if field.np_segment_dists is None:
            field.np_segment_dists = np.asarray(
                field.segment_dists, dtype=np.float64)
            field.np_junction_dists = np.asarray(
                [field.node_dists[node.id]
                 for node in _ACTIVATION_NETWORK.junctions],
                dtype=np.float64)
        return field.np_segment_dists, field.np_junction_dists

    @classmethod
    def _accumulate_cascade_numpy(
            cls, field, fronts, segment_totals, node_totals, np):
        """Add one wave's fronts to the vectorized segment/node totals."""
        segment_dists, node_dists = cls._field_numpy_arrays(field, np)
        for (front, sigma, trail, lead_sigma, lead_cut,
             trail_cut, weight) in fronts:
            delta = segment_dists - front
            active = (delta <= lead_cut) & (delta >= -trail_cut)
            if not active.any():
                continue
            d = delta[active]
            values = np.where(
                d >= 0.0,
                np.exp(-0.5 * (d * d) / (lead_sigma * lead_sigma)),
                np.maximum(
                    np.exp(-0.5 * (d * d) / (sigma * sigma)),
                    0.68 * np.exp(d / trail)),
            )
            segment_totals[active] += values * weight
        if node_totals is None:
            return
        for (front, _sigma, trail, lead_sigma, lead_cut,
             trail_cut, weight) in fronts:
            delta = node_dists - front
            active = (delta <= lead_cut) & (delta >= -trail_cut)
            if not active.any():
                continue
            d = delta[active]
            spark = np.exp(
                -0.5 * (d * d) / (lead_sigma * lead_sigma * 0.64))
            if (d < 0.0).any():
                spark = np.maximum(
                    spark,
                    np.where(
                        d < 0.0,
                        0.40 * np.exp(d / trail),
                        spark))
            node_totals[active] += spark * weight

    def _cascade_intensities(self, waves, act_norm, unit):
        """Accumulate per-segment and per-junction cascade brightness."""
        segments = _ACTIVATION_NETWORK.segments
        junctions = _ACTIVATION_NETWORK.junctions
        show_nodes = self._paint_size() >= _DETAIL_MIN_MARK_PX
        try:
            import numpy as np
        except ImportError:
            np = None
        segment_totals = (
            np.zeros(len(segments), dtype=np.float64) if np is not None else None)
        node_totals = (
            np.zeros(len(junctions), dtype=np.float64)
            if np is not None and show_nodes else None)
        intensity = None if np is not None else [0.0] * len(segments)
        node_intensity = (
            None if np is not None or not show_nodes
            else [0.0] * len(junctions))
        min_sigma = 0.90 / max(unit, 1e-6)
        min_trail = 1.6 / max(unit, 1e-6)
        for wave in waves:
            local = wave.local_age
            if local <= 0.0:
                continue
            field = self._wave_field(wave)
            finish_speed = _NETWORK_FINISH_SPEED if wave.finish else 1.0
            finish_gain = 1.06 if wave.finish else 1.0
            strength_gain = max(0.62, min(1.10, 0.68 + 0.36 * wave.strength))
            base_sigma = (
                (1.05 if wave.finish else _lerp(1.02, 0.78, act_norm))
                * wave.sigma_scale
            )
            base_trail = max(
                _NETWORK_TRAIL_MIN,
                min(_NETWORK_TRAIL_MAX,
                    field.max_distance * _NETWORK_TRAIL_FRACTION),
            ) * wave.trail_scale
            distance_scale = (
                field.max_distance / _NETWORK_REFERENCE_RADIUS
                * finish_speed
            )
            fronts = []

            u = max(0.0, min(1.0, local / wave.life))
            radius = wave.max_radius * (1.0 - (1.0 - u) ** wave.curve)
            fade = (
                _smoothstep(0.0, 0.085, u)
                * ((1.0 - u) ** wave.fade_power)
            )
            if fade > 0.004:
                sigma = max(
                    base_sigma * (0.88 + 0.20 * u), min_sigma)
                trail = max(base_trail, min_trail)
                lead_sigma = sigma * 0.72
                fronts.append((
                    radius * distance_scale,
                    sigma,
                    trail,
                    lead_sigma,
                    lead_sigma * 2.5,
                    trail * 4.5,
                    finish_gain * strength_gain * fade,
                ))

            for spike in wave.spikes:
                spike_local = local - spike.delay
                if spike_local <= 0.0:
                    continue
                su = max(0.0, min(1.0, spike_local / spike.life))
                spike_fade = (
                    _smoothstep(0.0, 0.085, su)
                    * ((1.0 - su) ** wave.fade_power)
                )
                if spike_fade <= 0.004:
                    continue
                spike_radius = (
                    wave.max_radius * spike.radius
                    * (1.0 - (1.0 - su) ** spike.curve)
                )
                sigma = max(
                    base_sigma * spike.sigma * (0.88 + 0.20 * su),
                    min_sigma,
                )
                trail = max(base_trail * 0.78, min_trail)
                lead_sigma = sigma * 0.72
                fronts.append((
                    spike_radius * distance_scale,
                    sigma,
                    trail,
                    lead_sigma,
                    lead_sigma * 2.5,
                    trail * 4.5,
                    finish_gain * strength_gain * spike_fade * spike.gain,
                ))

            if not fronts:
                continue

            if np is not None:
                self._accumulate_cascade_numpy(
                    field, fronts, segment_totals, node_totals, np)
                continue

            for index, distance in enumerate(field.segment_dists):
                total = 0.0
                for (front, sigma, trail, lead_sigma, lead_cut,
                     trail_cut, weight) in fronts:
                    delta = distance - front
                    if delta > lead_cut or delta < -trail_cut:
                        continue
                    if delta >= 0.0:
                        value = math.exp(
                            -0.5 * (delta * delta)
                            / (lead_sigma * lead_sigma))
                    else:
                        core = math.exp(
                            -0.5 * (delta * delta) / (sigma * sigma))
                        glow = 0.68 * math.exp(delta / trail)
                        value = max(core, glow)
                    total += value * weight
                if total > 0.0:
                    intensity[index] += total

            if not show_nodes:
                continue
            node_dists = field.node_dists
            for index, node in enumerate(junctions):
                distance = node_dists[node.id]
                total = 0.0
                for (front, _sigma, trail, lead_sigma, lead_cut,
                     trail_cut, weight) in fronts:
                    delta = distance - front
                    if delta > lead_cut or delta < -trail_cut:
                        continue
                    spark = math.exp(
                        -0.5 * (delta * delta) / (
                            lead_sigma * lead_sigma * 0.64))
                    if delta < 0.0:
                        spark = max(
                            spark, 0.40 * math.exp(delta / trail))
                    total += spark * weight
                if total > 0.0:
                    node_intensity[index] += total
        if np is not None:
            return segment_totals.tolist(), (
                node_totals.tolist() if node_totals is not None else []
            ), show_nodes
        return intensity, node_intensity or [], show_nodes

    @staticmethod
    def _cascade_paths(segments, intensity, base_alpha):
        """Group lit spans into continuous polylines by alpha bucket."""
        buckets = {}
        open_state = {}
        threshold = 0.012
        for index, value in enumerate(intensity):
            if value <= threshold:
                continue
            alpha = min(1.0, base_alpha * 1.16 * value)
            if alpha <= 0.008:
                continue
            bucket = round(alpha * 5.0) / 5.0
            if bucket <= 0.0:
                continue
            segment = segments[index]
            path = buckets.get(bucket)
            if path is None:
                path = QPainterPath()
                buckets[bucket] = path
            previous = open_state.get(bucket)
            if (
                previous is not None
                and previous[0] == segment.edge_id
                and previous[1] == index - 1
                and previous[2] == segment.x1
                and previous[3] == segment.y1
            ):
                path.lineTo(segment.x2, segment.y2)
            else:
                path.moveTo(segment.x1, segment.y1)
                path.lineTo(segment.x2, segment.y2)
            open_state[bucket] = (
                segment.edge_id, index, segment.x2, segment.y2)
        return buckets

    @staticmethod
    def _paint_cascade_paths(
            p, buckets, unit, accent, crisp, core_width, glow_width):
        """Stroke cascade paths with a crisp or softened profile."""
        if not buckets:
            return
        p.setBrush(Qt.BrushStyle.NoBrush)

        def stroke(width, alpha_scale):
            for bucket in sorted(buckets):
                pen = QPen(
                    _alpha_color(
                        accent, min(1.0, bucket * alpha_scale)),
                    width,
                )
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.drawPath(buckets[bucket])

        if crisp:
            stroke(glow_width, 0.58)
            stroke(core_width, 0.98)
        else:
            stroke(max(glow_width, core_width * 1.35), 0.82)

    def _paint_chorus_waves(self, p, unit, activity, subtle, dark, accent):
        """Draw fold-network activation cascades into the masked wave layer.

        Each wave becomes a traveling excitation band plus a decaying calcium
        afterglow following the brain's fold graph. Distances from the source
        are shortest paths over the graph, so the pulse visibly splits and
        recombines at junctions instead of drawing concentric circles.
        """
        waves = self._engine.waves
        if not waves:
            return
        act_norm = max(0.0, min(1.0, float(activity) / _MAX_ACTIVITY))
        alpha_scale = _SUBTLE_WAVE_SCALE if subtle else 1.0
        base_alpha = (0.54 + 0.30 * act_norm) * alpha_scale
        crisp = unit >= 1.15 and not subtle
        segments = _ACTIVATION_NETWORK.segments
        junctions = _ACTIVATION_NETWORK.junctions
        intensity, node_intensity, show_nodes = self._cascade_intensities(
            waves, act_norm, unit)
        buckets = self._cascade_paths(segments, intensity, base_alpha)
        if buckets:
            core_width = max(
                0.30,
                1.18 / max(unit, 1e-6),
            ) * (1.10 if crisp else 1.0)
            glow_width = max(
                0.96,
                2.15 / max(unit, 1e-6),
            ) * (1.10 if crisp else 1.0)
            self._paint_cascade_paths(
                p, buckets, unit, accent, crisp, core_width, glow_width)

        if show_nodes:
            threshold = 0.012
            for index, node in enumerate(junctions):
                value = node_intensity[index]
                if value <= threshold:
                    continue
                alpha = min(1.0, base_alpha * 1.15 * value)
                if alpha <= 0.008:
                    continue
                radius = max(
                    0.26 + 0.08 * act_norm,
                    0.72 / max(unit, 1e-6),
                )
                _draw_glint(
                    p, unit, node.x, node.y, radius, alpha, "dot", 0.0,
                    accent, accent, dark, halo_mul=2.0,
                )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_chorus_stars(self, p, unit, anim_time, subtle, dark,
                            halo_color, core_color):
        """Draw hub / click / finish stars in world coordinates."""
        alpha_scale = _SUBTLE_STAR_SCALE if subtle else 1.0
        for wave in self._engine.waves:
            if not wave.star:
                continue
            local = wave.local_age
            if local <= 0.0:
                continue
            u = local / wave.star_life
            if u >= 1.0:
                continue
            if u < 0.10:
                envelope = u / 0.10
            else:
                envelope = ((1.0 - (u - 0.10) / 0.90) ** 1.8)
            alpha = max(0.0, min(1.0, (
                envelope * (0.80 + 0.22 * min(1.0, wave.strength))
                * alpha_scale
            )))
            if alpha <= 0.01:
                continue
            base_radius = (
                (0.48 if wave.click else 0.40)
                + 0.24 * min(1.1, wave.strength)
                + (0.10 if wave.finish else 0.0)
            ) * wave.star_scale
            min_radius = (1.05 if wave.finish else 0.92) / max(unit, 1e-6)
            radius = max(
                base_radius * _lerp(0.82, 1.08, envelope),
                min_radius,
            )
            rotation = (
                (wave.hub + 1) * 0.7 + u * 0.9
                if wave.hub >= 0 else
                0.6 + u * 0.9
            ) + wave.spin
            _draw_glint(
                p, unit, wave.x, wave.y, radius, alpha, "star", rotation,
                halo_color, core_color, dark, halo_mul=2.8,
            )

    def _paint_finish_outer(self, p, unit, done_age, subtle, dark,
                            halo_color, core_color):
        """Expanding finish ring and radial sparks (world coordinates)."""
        if not (0.0 <= done_age < _DONE_DURATION):
            return
        progress = max(0.0, min(1.0, done_age / _DONE_DURATION))
        eased = 1.0 - (1.0 - progress) ** 2.4
        fade = (1.0 - progress) ** 2.0
        alpha_scale = _SUBTLE_WAVE_SCALE if subtle else 1.0
        detailed = self._paint_size() >= _DETAIL_MIN_MARK_PX

        # Expanding ring around the silhouette (clipped to the hull by caller).
        radius = 1.6 + 15.8 * eased
        pen = QPen(
            _alpha_color(halo_color, 0.33 * fade * alpha_scale),
            max(
                (0.24 if detailed else 0.17) * (0.35 + 0.65 * (1.0 - progress)),
                0.85 / max(unit, 1e-6),
            ),
        )
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(12.0, 12.1), radius, radius)

        count = 16 if detailed else 10
        for index in range(count):
            delay = (index % 4) * 0.034
            local = max(0.0, min(1.0, (progress - delay) / (1.0 - delay)))
            if local <= 0.0:
                continue
            angle = (
                (index / count) * math.tau + 0.25
                + math.sin(index * 5.3) * 0.17
            )
            ease = 1.0 - (1.0 - local) ** 2.2
            r0 = 2.2 + (index % 3) * 0.75
            r1 = 7.0 + ((index * 7) % 6) * 0.95
            distance = r0 + (r1 - r0) * ease
            x = 12.0 + math.cos(angle) * distance * 1.04
            y = 12.15 + math.sin(angle) * distance * 0.92
            alpha = (
                ((1.0 - local) ** 1.6)
                * (1.0 - math.exp(-local * 18.0))
                * alpha_scale * 0.92
            )
            if alpha <= 0.01:
                continue
            base_radius = (
                (0.24 + (index % 3) * 0.08)
                * (0.65 + 0.35 * (1.0 - local))
                * (0.78 if subtle else 1.0)
            )
            min_radius = (0.95 if index % 3 == 0 else 0.8) / max(unit, 1e-6)
            _draw_glint(
                p, unit, x, y,
                max(base_radius, min_radius),
                alpha,
                "star" if index % 3 == 0 else "dot",
                angle + local * 1.1,
                halo_color, core_color, dark, halo_mul=2.4,
            )

    def _paint_error_glitch(self, bp, mask, mark_px, unit, error,
                            anim_time, subtle, accent):
        """Shift thin glyph slices during the error flicker.

        Called while ``bp`` is in glyph-local pixel coordinates (0..mark_px).
        """
        if error <= 0.015:
            return
        strength = min(1.0, error) * (0.55 if subtle else 1.0)
        px = mark_px / 24.0
        bands = (
            (6.2 + 1.8 * math.sin(anim_time * 13.1), 1.2,
             0.55 * math.sin(anim_time * math.tau * 8.5), 0.34),
            (12.9 + 1.6 * math.sin(anim_time * 17.3 + 1.2), 0.95,
             -0.42 * math.sin(anim_time * math.tau * 8.5 + 0.8), 0.26),
            (18.1 + 1.0 * math.sin(anim_time * 11.7 + 2.4), 0.65,
             0.32 * math.sin(anim_time * math.tau * 11.3 + 0.4), 0.20),
        )
        for world_y, world_h, dx_world, alpha_factor in bands:
            top = world_y * px
            height = world_h * px
            dx = dx_world * px * min(1.0, error)
            bp.save()
            bp.setClipRect(QRectF(0.0, top, mark_px, height))
            bp.translate(dx, 0.0)
            bp.setOpacity(min(1.0, alpha_factor * strength))
            bp.drawPixmap(0, 0, mask)
            bp.setOpacity(1.0)
            bp.translate(-dx, 0.0)
            bp.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_SourceAtop)
            bp.fillRect(QRectF(0.0, top, mark_px, height), accent)
            bp.restore()

    def _paint_brain(self, painter, center, side, anim_time, activity,
                     boop, done_age, error, enabled, subtle, render_color,
                     pose, distortion=0.0):
        mark_px = self._paint_size()
        if mark_px <= 0.0:
            return
        quantum_warp = self._active_quantum_warp()
        extent_scale = _MARK_EXTENT
        if quantum_warp is not None:
            extent_scale = max(
                _MARK_EXTENT,
                float(getattr(quantum_warp, "extent_scale", _MARK_EXTENT)),
            )
        extent = mark_px * extent_scale
        dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        render_dpr = max(2.0, dpr) if mark_px < 96.0 else dpr
        physical = max(8, round(extent * render_dpr))
        if (self._buffer is None
                or self._buffer.width() != physical
                or self._buffer.height() != physical):
            self._buffer = QImage(
                physical, physical,
                QImage.Format.Format_ARGB32_Premultiplied)
            self._wave_buffer = None
        self._buffer.fill(Qt.GlobalColor.transparent)

        rotation, zoom, shake = pose
        dark = is_dark_theme()
        accent = QColor(render_color)
        signal = self._signal_color()
        unit = mark_px / 24.0
        mask = None

        def apply_pose(target):
            target.scale(physical / extent, physical / extent)
            target.translate(extent / 2.0, extent / 2.0)
            target.rotate(rotation)
            target.scale(zoom, zoom)
            target.translate(-mark_px / 2.0 + shake, -mark_px / 2.0)

        bp = QPainter(self._buffer)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing)
        bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        apply_pose(bp)

        # The glyph keeps its ambient accent color across all states. Activity
        # is painted in the paired external ``accent_text`` signal color so
        # waves, stars, and glints stay legible without recoloring the glyph.
        base_alpha = self._base_glyph_alpha(
            activity, accent, error, anim_time, enabled, subtle)
        self._draw_mask_layers(bp, round(mark_px), render_dpr)
        bp.save()
        bp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn)
        bp.resetTransform()
        bp.fillRect(
            QRectF(0.0, 0.0, physical, physical),
            _alpha_color(accent, base_alpha),
        )
        bp.restore()

        if enabled:
            # 1. Activation cascades are painted on a separate signal layer,
            #    masked to the glyph shape, then composited over the ambient
            #    base. This raises contrast only on real glyph pixels;
            #    transparent fold gaps stay clear.
            if self._engine.waves:
                if (self._wave_buffer is None
                        or self._wave_buffer.width() != physical
                        or self._wave_buffer.height() != physical):
                    self._wave_buffer = QImage(
                        physical, physical,
                        QImage.Format.Format_ARGB32_Premultiplied)
                if (self._mask_buffer is None
                        or self._mask_buffer.width() != physical
                        or self._mask_buffer.height() != physical):
                    self._mask_buffer = QImage(
                        physical, physical,
                        QImage.Format.Format_ARGB32_Premultiplied)
                self._mask_buffer.fill(Qt.GlobalColor.transparent)
                sp = QPainter(self._mask_buffer)
                sp.setRenderHint(QPainter.RenderHint.Antialiasing)
                sp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                apply_pose(sp)
                self._draw_mask_layers(sp, round(mark_px), render_dpr)
                sp.end()

                self._wave_buffer.fill(Qt.GlobalColor.transparent)
                wp = QPainter(self._wave_buffer)
                wp.setRenderHint(QPainter.RenderHint.Antialiasing)
                wp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                apply_pose(wp)
                wp.scale(unit, unit)
                self._paint_chorus_waves(
                    wp, unit, activity, subtle, dark, signal)
                # Mask the painted cascades to the posed glyph alpha in
                # place. DestinationIn keeps the signal-colored wave layer
                # and clears everything outside glyph pixels, including the
                # transparent fold gaps. The stencil is full-bounds so the
                # composition pass also clears the buffer margin.
                wp.resetTransform()
                wp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationIn)
                wp.drawImage(0, 0, self._mask_buffer)
                wp.end()

                bp.save()
                bp.resetTransform()
                bp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_SourceOver)
                bp.drawImage(0, 0, self._wave_buffer)
                bp.restore()

            # 2. Hub stars, click pop and finish ring/sparks stay inside the
            #    silhouette hull so transparent bounds never receive paint.
            if self._engine.waves or 0.0 <= done_age < _DONE_DURATION:
                bp.save()
                bp.scale(unit, unit)
                bp.setClipPath(_hull_path())
                bp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_SourceOver)
                self._paint_chorus_stars(
                    bp, unit, anim_time, subtle, dark, signal, signal)
                if 0.0 <= done_age < _DONE_DURATION:
                    self._paint_finish_outer(
                        bp, unit, done_age, subtle, dark, signal, signal)
                bp.restore()

            # 3. Error glitch slices are applied in glyph-local pixels.
            if error > 0.015:
                if mask is None:
                    mask = self._brain_mask(round(mark_px), render_dpr)
                self._paint_error_glitch(
                    bp, mask, mark_px, unit, error, anim_time, subtle, accent)

        bp.end()
        layer = self._apply_warps(self._buffer, distortion, accent)
        draw_extent = extent * _fisheye_overscale(distortion)
        destination = QRectF(
            center.x() - draw_extent / 2.0, center.y() - draw_extent / 2.0,
            draw_extent, draw_extent)
        painter.drawImage(destination, layer)

    def _glow_source_pixmap(self, size):
        """Return the silhouette source used to build bloom/echo masks."""
        return brain_mask_pixmap(size, 1.0)

    def _glow_variant_key(self):
        """Return a cache discriminator for silhouette-changing marks."""
        return

    def _glow_masks(self, mark_px, extent_scale=_MARK_EXTENT):
        bucket = max(16, round(mark_px / 8.0) * 8)
        variant_key = self._glow_variant_key()
        if (variant_key is not None
                or abs(extent_scale - _MARK_EXTENT) > 1e-6):
            key = (
                bucket, round(float(extent_scale), 2), variant_key)
            variant = self._glow_variants.get(key)
            if variant is None:
                if len(self._glow_variants) >= _GLOW_VARIANT_CACHE_LIMIT:
                    self._glow_variants.clear()
                inner = max(12, round(96 / float(extent_scale)))
                variant = _build_glow_masks(
                    float(bucket), extent_scale,
                    source=self._glow_source_pixmap(inner))
                self._glow_variants[key] = variant
            return variant
        if self._glow_key != bucket or self._glow_tight is None:
            (
                self._glow_tight,
                self._glow_wide,
                tight_peak,
                wide_peak,
            ) = _build_glow_masks(float(bucket), _MARK_EXTENT)
            self._glow_peaks = (tight_peak, wide_peak)
            self._glow_key = bucket
        return (
            self._glow_tight,
            self._glow_wide,
            self._glow_peaks[0],
            self._glow_peaks[1],
        )

    def _mask_layers(self, mark_size, render_dpr):
        """Return ``(pixmap, opacity)`` pairs composited as the glyph mask."""
        return ((self._brain_mask(mark_size, render_dpr), 1.0),)

    def _draw_mask_layers(self, painter, mark_size, render_dpr):
        for pixmap, opacity in self._mask_layers(
                mark_size, render_dpr):
            if opacity <= 0.0:
                continue
            painter.save()
            painter.setOpacity(max(0.0, min(1.0, float(opacity))))
            painter.drawPixmap(0, 0, pixmap)
            painter.restore()

    def _brain_mask(self, mark_size, render_dpr):
        key = (int(mark_size), round(float(render_dpr), 2))
        if self._mask_key != key or self._mask_pixmap is None:
            self._mask_pixmap = brain_mask_pixmap(key[0], key[1])
            self._mask_key = key
        return self._mask_pixmap

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(self._mark_opacity())

        width, height = self.width(), self.height()
        side = self._scene_side()
        if side <= 0:
            painter.end()
            return
        hovered = self._hover_active()
        enabled = self._motion_enabled()
        subtle = self._subtle()
        if enabled:
            anim_time = self._time
            activity = max(0.0, min(_MAX_ACTIVITY, self._activity))
            boop = self._boop
            done_age = self._done_age
            error = self._error_flash
            distortion = self._fisheye
        else:
            anim_time = 0.0
            activity = 0.0
            boop = 0.0
            done_age = math.inf
            error = 0.0
            distortion = 0.0

        state_color = self._state_color()
        render_color = QColor(state_color)
        center = QPointF(width / 2.0, height / 2.0)
        mark_px = self._paint_size()
        distortion = self._display_distortion(mark_px, distortion)
        pose = self._mark_pose(
            mark_px, anim_time, boop, 0.0, error, enabled, subtle)

        done_boost = 0.0
        if 0.0 <= done_age < _DONE_DURATION:
            done_boost = math.sin(
                math.pi * max(0.0, min(1.0, done_age / _DONE_DURATION)))

        glow_strength = 0.0
        if enabled:
            act_norm = max(0.0, min(1.0, activity / _MAX_ACTIVITY))
            glow_strength = (
                0.004 + 0.050 * (act_norm ** 0.72)
                + 0.075 * done_boost + 0.025 * error
            )
            if subtle:
                glow_strength *= 0.82
            if not is_dark_theme():
                glow_strength *= 0.68
            if hovered:
                glow_strength = min(
                    0.3, max(glow_strength, 0.015) + 0.018)
            quantum_glow = self._quantum_glow() if enabled else 0.0
            if quantum_glow > 0.0:
                glow_strength = min(
                    0.52, glow_strength + 0.15 * quantum_glow)
        self._paint_bloom(
            painter, center, mark_px, pose[0], pose[1], pose[2],
            activity, render_color, glow_strength, distortion)

        if enabled and 0.0 <= done_age < _DONE_DURATION:
            echo_ring = max(
                0.0, 1.0 - done_age / (_DONE_DURATION * 0.82))
            if echo_ring > 0.01:
                self._paint_silhouette_echo(
                    painter, center, mark_px, pose, echo_ring,
                    subtle, render_color, strength=1.0,
                    grow_limit=_ECHO_MAX_GROW, distortion=distortion,
                )

        self._paint_brain(
            painter, center, side, anim_time, activity, boop,
            done_age, error, enabled, subtle, render_color, pose,
            distortion)
        painter.end()


_HOVER_MORPH_FORWARD_DURATION = 0.65
_HOVER_MORPH_REVERSE_DURATION = 0.55


class _HoverMorphMixin:
    """Hover-driven brain-to-accretion-disk slideshow morph.

    Shared by the compact sidebar mark and the large empty-state marks.  The
    morph is a pure hover transition: it advances forward while the pointer
    hovers the mark and eases back when the pointer leaves (or motion is
    disabled).
    """

    def __init__(self, *args, **kwargs):
        self._morph_progress = 0.0
        super().__init__(*args, **kwargs)

    def morph_progress(self):
        """Return hover-morph progress in [0.0 (brain), 1.0 (accretion disk)]."""
        return float(self._morph_progress)

    def morph_frame_index(self):
        """Return active hover-morph frame index in [0, BRAIN_MORPH_FRAME_COUNT - 1]."""
        if not self._motion_enabled() or self._morph_progress <= 0.0:
            return 0
        return round(self._morph_progress * (BRAIN_MORPH_FRAME_COUNT - 1))

    def _morph_hovered(self):
        return bool(self._hover_enabled() and self._hovered)

    def _should_animate(self):
        if not self._motion_enabled():
            return False
        if super()._should_animate():
            return True
        hovered = self._morph_hovered()
        if hovered and self._morph_progress < 1.0:
            return True
        return bool(not hovered and self._morph_progress > 0.0)

    def _tick(self, dt):
        super()._tick(dt)
        if not self._motion_enabled():
            self._morph_progress = 0.0
            return
        step_dt = max(0.0, float(dt))
        if self._morph_hovered():
            self._morph_progress = min(
                1.0,
                self._morph_progress + step_dt / _HOVER_MORPH_FORWARD_DURATION,
            )
        elif self._morph_progress > 0.0:
            self._morph_progress = max(
                0.0,
                self._morph_progress - step_dt / _HOVER_MORPH_REVERSE_DURATION,
            )

    def _refresh_motion(self):
        if not self._motion_enabled():
            self._morph_progress = 0.0
        super()._refresh_motion()

    def _settle_rest(self):
        super()._settle_rest()
        if not self._morph_hovered():
            self._morph_progress = 0.0

    def _brain_mask(self, mark_size, render_dpr):
        frame_idx = self.morph_frame_index()
        if frame_idx <= 0:
            return super()._brain_mask(mark_size, render_dpr)
        return brain_morph_mask_pixmap(frame_idx, mark_size, render_dpr)

    def _set_hover_state(self, hovered):
        hovered = bool(hovered)
        changed = hovered != self._hovered
        self._hovered = hovered
        self._sync_ticker()
        if changed:
            self.update()


class BrainMark(_HoverMorphMixin, BrainMarkSurface):
    """Sidebar brain mark with theme-aware, token-driven motion."""

    clicked = Signal()

    def __init__(
        self,
        parent=None,
        *,
        motion=None,
        settings=None,
        settings_service=None,
        mark_size=24,
    ):
        super().__init__(
            parent,
            motion=motion,
            settings=settings,
            settings_service=settings_service,
            mark_size=mark_size,
        )
        self.setObjectName("brainMark")
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

    def sizeHint(self):
        return QSize(36, 36)

    def _pointer_inside(self, event):
        """Return whether a pointer event lies inside the widget rect.

        ``None`` means the event carried no usable position; callers keep the
        event's default hover meaning in that case.
        """
        position = getattr(event, "position", None)
        if callable(position):
            point = position()
        else:
            legacy = getattr(event, "pos", None)
            if not callable(legacy):
                return None
            point = legacy()
        try:
            point = QPointF(point)
        except TypeError:
            return None
        return QRectF(self.rect()).contains(point)

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.HoverEnter:
            self._set_hover_state(True)
        elif kind == QEvent.Type.HoverMove:
            # HoverMove can arrive with a position just outside the widget
            # while the pointer crosses an edge (notably the top edge).
            # Treat it as a leave instead of re-arming hover, otherwise the
            # reverse morph never runs and the next hover appears dead.
            inside = self._pointer_inside(event)
            self._set_hover_state(inside is not False)
        elif kind == QEvent.Type.HoverLeave:
            self._set_hover_state(False)
        return super().event(event)

    def enterEvent(self, event):
        self._set_hover_state(True)
        super().enterEvent(event)

    def mouseMoveEvent(self, event):
        inside = self._pointer_inside(event)
        if inside is not None:
            self._set_hover_state(inside)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_hover_state(False)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._hovered = False
        self._morph_progress = 0.0
        super().hideEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            mark_px = max(1.0, self._paint_size())
            position = event.position()
            origin = (
                (position.x() - self.width() / 2.0) / mark_px,
                (position.y() - self.height() / 2.0) / mark_px,
            )
            self.pulse(origin)
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
