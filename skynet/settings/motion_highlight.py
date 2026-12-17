"""Canonical highlight themes applied over response text motion.

Highlights are independent of the text animation: any highlight can play over
any text motion. Keep this module Qt-free so configuration normalization can
validate persisted values without importing the UI.
"""

from __future__ import annotations

from enum import StrEnum


class HighlightTheme(StrEnum):
    NONE = "none"
    STATIC = "static"
    FLASH = "flash"
    PULSE = "pulse"
    ELECTRICITY = "electricity"
    WAVE = "wave"
    CURTAIN = "curtain"
    AURORA = "aurora"
    EMBER = "ember"
    HOLOGRAM = "hologram"


HIGHLIGHT_ORDER = (
    HighlightTheme.NONE,
    HighlightTheme.STATIC,
    HighlightTheme.FLASH,
    HighlightTheme.PULSE,
    HighlightTheme.ELECTRICITY,
    HighlightTheme.WAVE,
    HighlightTheme.CURTAIN,
    HighlightTheme.AURORA,
    HighlightTheme.EMBER,
    HighlightTheme.HOLOGRAM,
)

HIGHLIGHT_LABELS = {
    HighlightTheme.NONE.value: "None",
    HighlightTheme.STATIC.value: "Static",
    HighlightTheme.FLASH.value: "Flash",
    HighlightTheme.PULSE.value: "Pulse",
    HighlightTheme.ELECTRICITY.value: "Electricity",
    HighlightTheme.WAVE.value: "Wave",
    HighlightTheme.CURTAIN.value: "Curtain",
    HighlightTheme.AURORA.value: "Aurora",
    HighlightTheme.EMBER.value: "Ember",
    HighlightTheme.HOLOGRAM.value: "Hologram",
}

HIGHLIGHT_DESCRIPTIONS = {
    HighlightTheme.NONE.value: "No overlay.",
    HighlightTheme.STATIC.value: "Fine animated grain.",
    HighlightTheme.FLASH.value: "Single bright flash.",
    HighlightTheme.PULSE.value: "Soft rhythmic pulses.",
    HighlightTheme.ELECTRICITY.value: "Jagged arcs and sparks.",
    HighlightTheme.WAVE.value: "Bright rolling wave.",
    HighlightTheme.CURTAIN.value: "Broad curtain of light.",
    HighlightTheme.AURORA.value: "Slow multi-hue wash.",
    HighlightTheme.EMBER.value: "Warm flicker and drifting specks.",
    HighlightTheme.HOLOGRAM.value: "Scanlines and chromatic sweep.",
}

HIGHLIGHT_CHOICES = tuple(
    (HIGHLIGHT_LABELS[theme.value], theme.value) for theme in HIGHLIGHT_ORDER
)

DEFAULT_HIGHLIGHT = HighlightTheme.NONE.value


def normalize_highlight(value) -> str:
    """Normalize persisted or malformed highlight ids to a known theme."""
    if isinstance(value, HighlightTheme):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in HIGHLIGHT_LABELS else DEFAULT_HIGHLIGHT


def highlight_label(value) -> str:
    return HIGHLIGHT_LABELS[normalize_highlight(value)]
