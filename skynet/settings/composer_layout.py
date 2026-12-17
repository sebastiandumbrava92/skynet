"""Canonical composer context-placement identifiers and labels.

Kept outside the UI package so configuration normalization and settings
metadata can reference placements without importing Qt or a widget painter.
"""

from __future__ import annotations

from enum import StrEnum


class ComposerContextPlacement(StrEnum):
    TOOLBAR = "toolbar"
    COMPOSER = "composer"


PLACEMENT_ORDER = (
    ComposerContextPlacement.TOOLBAR,
    ComposerContextPlacement.COMPOSER,
)

PLACEMENT_LABELS = {
    ComposerContextPlacement.TOOLBAR.value: "Above transcript",
    ComposerContextPlacement.COMPOSER.value: "In composer",
}

COMPOSER_CONTEXT_PLACEMENT_CHOICES = tuple(
    (PLACEMENT_LABELS[placement.value], placement.value)
    for placement in PLACEMENT_ORDER)

DEFAULT_COMPOSER_CONTEXT_PLACEMENT = ComposerContextPlacement.COMPOSER.value


def normalize_composer_context_placement(value) -> str:
    """Return a registered placement id, falling back to the default."""
    if isinstance(value, ComposerContextPlacement):
        return value.value
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return text if text in PLACEMENT_LABELS else DEFAULT_COMPOSER_CONTEXT_PLACEMENT
