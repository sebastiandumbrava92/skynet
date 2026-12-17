"""Character motion authored for the preview cards and used by live playback.

The card is the visual reference. Keep its cadence, transforms, and scrambling
here so transcript playback uses the same treatment.
"""

from math import pi, sin

from PySide6.QtCore import QRect

from .easing import easing_value

CHAR_INTERVAL_MS = 32.0
CHAR_ENTER_MS = 140.0
DECODE_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#%&*"
SCRAMBLE_GLYPHS = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    "!@#$%^&*()[]{}<>=+-_/\\|~?,.;:"
)

# Each flow gets a distinct entrance curve. The reveal clock stays linear and
# ordered; easing only changes how an individual glyph occupies its time slice.
_KIND_EASING = {
    "fade": "in_out_sine",
    "rise": "out_cubic",
    "drop": "out_cubic",
    "slide": "out_cubic",
    "pop": "out_back",
    "wipe": "out_quad",
    "scanline": "out_cubic",
    "type": "linear",
    "decode": "out_cubic",
    "unscramble": "out_cubic",
    "converge": "out_cubic",
    "ripple": "in_out_sine",
    "fold": "out_cubic",
    "bloom": "out_back",
    "ink": "out_cubic",
    "shimmer": "out_quad",
    "glitch": "linear",
    "vortex": "out_cubic",
}

_INSTANT_OPACITY = frozenset({
    "type", "wipe", "scanline", "decode", "unscramble", "shimmer", "glitch",
})


def character_timing(profile, pace=1.0, enter_ms=CHAR_ENTER_MS,
                     stagger_ms=CHAR_INTERVAL_MS):
    """Return the per-glyph entrance and start-to-start cadence."""
    return (float(enter_ms) * profile.char_enter_scale * pace,
            float(stagger_ms) * profile.char_stagger_scale * pace)


def _mix32(value):
    """Small deterministic 32-bit mixer for per-cell visual noise."""
    value &= 0xFFFFFFFF
    value ^= value >> 16
    value = (value * 0x7FEB352D) & 0xFFFFFFFF
    value ^= value >> 15
    value = (value * 0x846CA68B) & 0xFFFFFFFF
    value ^= value >> 16
    return value


def scramble_beat(index, elapsed_ms, churn=1.0):
    """Return an independent churn step for one character cell.

    Each cell gets its own update rate so a whole line does not flash its
    stand-in glyphs in lockstep.
    """
    rate = 45.0 + (_mix32(int(index) + 1) % 31)
    return int(max(0.0, float(elapsed_ms)) / 1000.0 * rate
               * max(0.1, float(churn)))


def scramble_glyph(index, beat):
    """Pick a uniformly distributed stand-in glyph deterministically."""
    seed = _mix32(
        ((int(index) + 1) * 0x9E3779B1) ^ ((int(beat) + 1) * 0x85EBCA6B))
    return SCRAMBLE_GLYPHS[seed % len(SCRAMBLE_GLYPHS)]


def character_progress(kind, progress):
    """Ease one glyph's entrance without changing the reveal order."""
    return easing_value(_KIND_EASING.get(str(kind or ""), "out_cubic"), progress)


def character_opacity(kind, progress):
    """Opacity envelope for the kinds that are drawn rather than clipped."""
    if str(kind or "") in _INSTANT_OPACITY:
        return 1.0
    return max(0.0, min(1.0, easing_value("out_sine", progress)))


def transform_character(painter, x, baseline, width, kind, progress,
                         index, metrics, profile):
    if kind in ("rise", "drop"):
        dy = (1.0 - progress) * 10.0 * profile.distance_scale
        painter.translate(0.0, dy if kind == "rise" else -dy)
    elif kind == "slide":
        painter.translate(
            (1.0 - progress) * 14.0 * profile.distance_scale, 0.0)
    elif kind == "ripple":
        dy = (sin(progress * pi * 2.0 + index * 0.55)
              * 4.5 * profile.distance_scale * (1.0 - progress))
        painter.translate(0.0, dy)
    elif kind == "fold":
        scale = max(0.1, 0.25 + 0.75 * progress)
        cx = x + width / 2.0
        cy = baseline - (metrics.ascent() - metrics.descent()) / 2.0
        painter.translate(cx, cy)
        painter.scale(scale, 1.0)
        painter.translate(-cx, -cy)
    elif kind == "bloom":
        scale = max(0.1, 0.72 + 0.28 * progress)
        cx = x + width / 2.0
        cy = baseline - (metrics.ascent() - metrics.descent()) / 2.0
        painter.translate(cx, cy)
        painter.scale(1.0, scale)
        painter.translate(-cx, -cy)
    elif kind == "converge":
        scatter = (1.0 - progress) ** 2
        dx = ((index * 37) % 21 - 10) * 2.2 * scatter * profile.distance_scale
        dy = ((index * 17) % 9 - 4) * 1.7 * scatter * profile.distance_scale
        painter.translate(dx, dy)
        scale = 1.0 + 0.22 * scatter * profile.scale_delta
        cx = x + width / 2.0
        cy = baseline - (metrics.ascent() - metrics.descent()) / 2.0
        painter.translate(cx, cy)
        painter.rotate(
            profile.rotation * (1.0 - progress) * (1 if index % 2 else -1))
        painter.scale(scale, scale)
        painter.translate(-cx, -cy)
    elif kind in ("pop", "ink", "vortex"):
        delta = min({
            "pop": 0.3,
            "ink": 0.2,
            "vortex": 0.65,
        }[kind] * profile.scale_delta, 0.85 if kind == "pop" else 0.90)
        if kind == "ink":
            scale = 1.0 + (1.0 - progress) * delta
        else:
            scale = 1.0 - (1.0 - progress) * delta
        scale = max(0.1, scale)
        cx = x + width / 2.0
        cy = baseline - (metrics.ascent() - metrics.descent()) / 2.0
        painter.translate(cx, cy)
        painter.scale(scale, scale)
        painter.translate(-cx, -cy)
    elif kind == "glitch":
        # Snap in a few discrete steps so the effect reads as digital rather
        # than a smooth wobble.
        step = min(1.0, max(0.0, int(progress * 3.0 + 0.5) / 3.0))
        shift = profile.shift_px * 0.45
        painter.translate(
            (1.0 - step) * (shift if index % 2 else -shift), 0.0)
    elif kind in ("unscramble", "type", "decode") and profile.jitter:
        jitter = profile.jitter * (1.0 - progress)
        painter.translate(
            ((index * 13) % 7 - 3) * jitter / 3.0,
            ((index * 17) % 5 - 2) * jitter / 2.0)
    elif kind == "wipe":
        painter.setClipRect(QRect(
            int(x), int(baseline - metrics.ascent()),
            max(1, int(width * progress)), max(1, metrics.height())))
    elif kind == "scanline":
        painter.setClipRect(QRect(
            int(x), int(baseline - metrics.ascent()), max(1, int(width)),
            max(1, int(metrics.height() * progress))))
