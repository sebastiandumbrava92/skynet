"""Per-kind reveal parameters derived from the selected intensity level.

The policy exposes one continuous intensity factor. Each animation kind maps it
to the properties it can actually strengthen: travel distance, scale delta,
scramble tail, shimmer strength, and so on. Keeping this mapping pure and shared
means the live runtime and the Settings preview cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import sqrt


@dataclass(frozen=True, slots=True)
class IntensityProfile:
    """Resolved values consumed by one reveal kind."""

    duration_scale: float = 1.0
    distance_scale: float = 1.0
    scale_delta: float = 1.0
    shift_px: float = 10.0
    band_alpha: int = 80
    sweep_alpha: int = 90
    scramble_lag: int = 3
    churn: float = 1.0
    glyph_hold: float = 1.0
    char_enter_scale: float = 1.0
    char_stagger_scale: float = 1.0
    strip_count: int = 8
    extreme: bool = False
    rotation: float = 0.0
    jitter: float = 0.0
    overshoot: float = 0.0
    echo: int = 0


def _clamp(value, low, high):
    return max(low, min(high, value))


def _factor(intensity):
    try:
        value = float(intensity)
    except (TypeError, ValueError):
        value = 1.0
    return _clamp(value, 0.1, 10.0)


def _duration_scale(factor, extreme):
    if factor <= 1.0:
        return _clamp(0.70 + 0.30 * (factor - 0.55) / 0.45, 0.65, 1.0)
    ceiling = 1.85 if extreme else 1.25
    return _clamp(1.0 + 0.15 * (factor - 1.0), 1.0, ceiling)


def _char_scale(factor, extreme):
    if factor <= 1.0:
        return _clamp(0.75 + 0.25 * (factor - 0.55) / 0.45, 0.70, 1.0)
    ceiling = 2.20 if extreme else 1.40
    return _clamp(1.0 + 0.18 * (factor - 1.0), 1.0, ceiling)


def _size_scale(factor, extreme):
    if not extreme:
        return _clamp(factor, 0.45, 2.30)
    # Preserve the old Insanity ceiling at 4.0, then keep growing toward 8.0.
    return _clamp(min(factor, 3.60) + max(0.0, factor - 4.0) * 0.60,
                  0.45, 6.0)


def _churn(factor, extreme):
    return _clamp(factor, 0.45, 8.0 if extreme else 2.50)


def _scramble_lag(factor, extreme):
    if extreme:
        if factor <= 4.0:
            ratio = _clamp((factor - 0.55) / (4.0 - 0.55), 0.0, 1.0)
            return round(2 + 7 * ratio)
        return round(9 + (factor - 4.0) / 4.0 * 5.0)
    ratio = _clamp((factor - 0.55) / (2.30 - 0.55), 0.0, 1.0)
    return round(2 + 5 * ratio)


def _glyph_hold(factor, extreme):
    if extreme:
        return 1.0
    ratio = _clamp((factor - 0.55) / (1.0 - 0.55), 0.0, 1.0)
    return 0.55 + 0.45 * ratio


def _base(factor, extreme):
    size = _size_scale(factor, extreme)
    char_scale = _char_scale(factor, extreme)
    return IntensityProfile(
        duration_scale=_duration_scale(factor, extreme),
        distance_scale=size,
        scale_delta=size,
        shift_px=_clamp(10.0 * factor, 4.0, 64.0 if extreme else 24.0),
        band_alpha=round(_clamp(
            _clamp(80.0 * factor, 30.0, 230.0 if extreme else 180.0)
            + (max(0.0, factor - 4.0) * 25.0 if extreme else 0.0),
            30.0, 255.0)),
        sweep_alpha=round(_clamp(
            90.0 * factor, 30.0, 255.0 if extreme else 200.0)),
        scramble_lag=_scramble_lag(factor, extreme),
        churn=_churn(factor, extreme),
        glyph_hold=_glyph_hold(factor, extreme),
        char_enter_scale=char_scale,
        char_stagger_scale=char_scale,
        strip_count=round(_clamp(
            8.0 * sqrt(factor), 4.0, 32.0 if extreme else 16.0)),
        extreme=extreme,
        rotation=(8.0 + max(0.0, factor - 4.0) * 1.5) if extreme else 0.0,
        jitter=(2.5 + max(0.0, factor - 4.0) * 0.625) if extreme else 0.0,
        overshoot=(
            (0.16 + max(0.0, factor - 4.0) * 0.04) if extreme
            else _clamp(0.04 + max(0.0, factor - 1.0) * 0.02, 0.04, 0.08)),
        echo=1 if extreme else 0,
    )


def _opacity_profile(factor, extreme):
    return replace(
        _base(factor, extreme), distance_scale=1.0, scale_delta=1.0)


def _travel_profile(factor, extreme):
    return replace(_base(factor, extreme), scale_delta=1.0)


def _scale_profile(factor, extreme):
    return replace(_base(factor, extreme), distance_scale=1.0)


def _sequential_profile(factor, extreme):
    return _base(factor, extreme)


def _converge_profile(factor, extreme):
    base = _base(factor, extreme)
    return replace(base, rotation=max(2.5, base.rotation))


def _unscramble_profile(factor, extreme):
    return _base(factor, extreme)


def _shimmer_profile(factor, extreme):
    return _opacity_profile(factor, extreme)


def _glitch_profile(factor, extreme):
    return _base(factor, extreme)


_HANDLERS = {
    "fade": _opacity_profile,
    "rise": _travel_profile,
    "drop": _travel_profile,
    "slide": _travel_profile,
    "pop": _scale_profile,
    "wipe": _sequential_profile,
    "scanline": _sequential_profile,
    "type": _sequential_profile,
    "decode": _sequential_profile,
    "unscramble": _unscramble_profile,
    "converge": _converge_profile,
    "ripple": _travel_profile,
    "fold": _scale_profile,
    "bloom": _scale_profile,
    "ink": _scale_profile,
    "shimmer": _shimmer_profile,
    "glitch": _glitch_profile,
    "vortex": _scale_profile,
}


def intensity_profile(kind, intensity, *, extreme=False) -> IntensityProfile:
    """Return the parameters for ``kind`` at the given intensity factor."""
    handler = _HANDLERS.get(str(kind or ""), _opacity_profile)
    return handler(_factor(intensity), bool(extreme))
