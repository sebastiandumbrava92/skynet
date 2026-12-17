"""Canonical composer glow style identifiers, labels, and descriptions.

Kept outside the UI package so configuration normalization and settings
metadata can reference styles without importing Qt or a widget painter.
"""

from __future__ import annotations

from enum import StrEnum


class ComposerGlowStyle(StrEnum):
    OFF = "off"
    PERIMETER = "perimeter"
    HALO = "halo"
    SWEEP = "sweep"


GLOW_STYLE_ORDER = (
    ComposerGlowStyle.OFF,
    ComposerGlowStyle.PERIMETER,
    ComposerGlowStyle.HALO,
    ComposerGlowStyle.SWEEP,
)

GLOW_STYLE_LABELS = {
    ComposerGlowStyle.OFF.value: "Off",
    ComposerGlowStyle.PERIMETER.value: "Perimeter",
    ComposerGlowStyle.HALO.value: "Halo",
    ComposerGlowStyle.SWEEP.value: "Sweep",
}

GLOW_STYLE_DESCRIPTIONS = {
    ComposerGlowStyle.OFF.value: "No glow.",
    ComposerGlowStyle.PERIMETER.value: "Crisp border aura.",
    ComposerGlowStyle.HALO.value: "Soft aura hugging the border.",
    ComposerGlowStyle.SWEEP.value: "Comet around the border.",
}

COMPOSER_GLOW_STYLE_CHOICES = tuple(
    (GLOW_STYLE_LABELS[style.value], style.value) for style in GLOW_STYLE_ORDER)

DEFAULT_COMPOSER_GLOW_STYLE = ComposerGlowStyle.PERIMETER.value

# Radiation filled the card from the center and did not scale to the wide
# composer, so saved choices now resolve to the edge-hugging Halo treatment.
_LEGACY_STYLE_ALIASES = {
    "radiation": ComposerGlowStyle.HALO.value,
}


def normalize_composer_glow_style(value) -> str:
    """Return a registered glow style id, falling back to the default."""
    if isinstance(value, ComposerGlowStyle):
        return value.value
    text = str(value or "").strip().lower()
    text = _LEGACY_STYLE_ALIASES.get(text, text)
    return text if text in GLOW_STYLE_LABELS else DEFAULT_COMPOSER_GLOW_STYLE
