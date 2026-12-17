"""Deterministic easing shared by snapshot and character playback."""

from __future__ import annotations

from math import cos, pi, sin


def easing_value(name: str, progress: float) -> float:
    """Map normalized time to progress, preserving exact endpoints."""
    value = max(0.0, min(1.0, progress))
    if name == "linear":
        return value
    if name == "in_cubic":
        return value ** 3
    if name == "in_out_cubic":
        return 4 * value ** 3 if value < 0.5 else 1 - (-2 * value + 2) ** 3 / 2
    if name == "out_quad":
        return 1 - (1 - value) ** 2
    if name == "in_out_sine":
        return (1 - cos(pi * value)) / 2
    if name == "out_sine":
        return sin(pi * value / 2.0)
    if name == "smoothstep":
        return value * value * (3.0 - 2.0 * value)
    if name == "out_back":
        # Small controlled overshoot, useful for pop/swell entrances.
        back = 1.70158
        shifted = value - 1.0
        return 1.0 + (back + 1.0) * shifted ** 3 + back * shifted ** 2
    # Unknown names use the same safe default as RevealSpec.
    return 1 - (1 - value) ** 3
