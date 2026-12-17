"""Canonical glyph-color effects applied to incoming response text.

The effect is decorative and transient: it colors glyphs while they arrive and
settles to the normal text color. Keep this module Qt-free so policy resolution
and configuration normalization stay testable without a display.
"""

from __future__ import annotations

from enum import StrEnum

from skynet.settings.motion_color import normalize_motion_color


class GlyphEffect(StrEnum):
    NONE = "none"
    TINT = "tint"
    GLOW = "glow"
    GRADIENT = "gradient"


GLYPH_EFFECT_ORDER = (
    GlyphEffect.NONE,
    GlyphEffect.TINT,
    GlyphEffect.GLOW,
    GlyphEffect.GRADIENT,
)

GLYPH_EFFECT_LABELS = {
    GlyphEffect.NONE.value: "Off",
    GlyphEffect.TINT.value: "Tint",
    GlyphEffect.GLOW.value: "Glow",
    GlyphEffect.GRADIENT.value: "RGB gradient",
}

GLYPH_EFFECT_CHOICES = tuple(
    (GLYPH_EFFECT_LABELS[effect.value], effect.value)
    for effect in GLYPH_EFFECT_ORDER
)

DEFAULT_GLYPH_EFFECT = GlyphEffect.NONE.value


def normalize_glyph_effect(value) -> str:
    if isinstance(value, GlyphEffect):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in GLYPH_EFFECT_LABELS else DEFAULT_GLYPH_EFFECT


def normalize_glyph_color(value) -> str:
    return normalize_motion_color(value)
