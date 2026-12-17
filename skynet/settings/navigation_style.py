"""Canonical turn-minimap style identifiers and labels.

Kept outside the UI package so configuration normalization and settings
metadata can reference styles without importing Qt or a painter.
"""

from __future__ import annotations

from enum import StrEnum


class TurnMinimapStyle(StrEnum):
    SPINE = "spine"
    RAIL = "rail"


STYLE_ORDER = (TurnMinimapStyle.SPINE, TurnMinimapStyle.RAIL)

STYLE_LABELS = {
    TurnMinimapStyle.SPINE.value: "Timeline",
    TurnMinimapStyle.RAIL.value: "Rail",
}

STYLE_DESCRIPTIONS = {
    TurnMinimapStyle.SPINE.value: (
        "Weighted prompt spine with dots, a draft leaf, and a growing live "
        "reply edge."
    ),
    TurnMinimapStyle.RAIL.value: (
        "Compact uniform rail with one tick per prompt and a slim viewport "
        "marker."
    ),
}

TURN_MINIMAP_STYLE_CHOICES = tuple(
    (STYLE_LABELS[style.value], style.value) for style in STYLE_ORDER)

DEFAULT_TURN_MINIMAP_STYLE = TurnMinimapStyle.SPINE.value


def normalize_turn_minimap_style(value) -> str:
    """Return a registered style id, falling back to the default."""
    if isinstance(value, TurnMinimapStyle):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in STYLE_LABELS else DEFAULT_TURN_MINIMAP_STYLE


def turn_minimap_style_label(value) -> str:
    return STYLE_LABELS[normalize_turn_minimap_style(value)]
