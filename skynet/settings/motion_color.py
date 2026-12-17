"""Canonical color choices for motion highlights and glyph coloring.

Keep this module Qt-free so configuration normalization and the motion policy
can validate persisted values without importing the UI. ``accent`` stays
symbolic and is resolved against the active theme where painting happens.
"""

from __future__ import annotations

import re

ACCENT_COLOR = "accent"
WHITE_COLOR = "white"
BLACK_COLOR = "black"
OFF_COLOR = "off"
GLOW_COLOR = "glow"
GRADIENT_COLOR = "gradient"
DEFAULT_MOTION_COLOR = ACCENT_COLOR

MOTION_COLOR_LABELS = {
    OFF_COLOR: "Off",
    ACCENT_COLOR: "Tint",
    WHITE_COLOR: "White",
    BLACK_COLOR: "Black",
    GLOW_COLOR: "Glow",
    GRADIENT_COLOR: "RGB gradient",
}

# The selector applies a coloring treatment to the animation; it is not a
# general color picker. Legacy white/black values remain normalized for old
# profiles, but the UI offers only the treatment modes.
MOTION_COLOR_CHOICES = (
    (MOTION_COLOR_LABELS[OFF_COLOR], OFF_COLOR),
    (MOTION_COLOR_LABELS[ACCENT_COLOR], ACCENT_COLOR),
    (MOTION_COLOR_LABELS[GLOW_COLOR], GLOW_COLOR),
    (MOTION_COLOR_LABELS[GRADIENT_COLOR], GRADIENT_COLOR),
)

_COLOR_PATTERN = re.compile(r"^#[0-9a-f]{6}([0-9a-f]{2})?$")


def normalize_motion_color(value) -> str:
    """Normalize a persisted color to accent, white, black, gradient, or hex."""
    text = str(value or "").strip().lower()
    if text in MOTION_COLOR_LABELS:
        return text
    if _COLOR_PATTERN.fullmatch(text):
        return text
    return DEFAULT_MOTION_COLOR
