"""Registry of built-in turn-minimap styles."""

from __future__ import annotations

from dataclasses import replace

from skynet.settings import (
    STYLE_DESCRIPTIONS,
    STYLE_LABELS,
    normalize_turn_minimap_style,
)
from skynet.ui.chat.navigation.styles.rail import RailStyle
from skynet.ui.chat.navigation.styles.spine import SpineStyle


def _spec_for(style_class):
    spec = style_class.spec
    return replace(
        spec,
        label=STYLE_LABELS.get(spec.id, spec.label),
        description=STYLE_DESCRIPTIONS.get(spec.id, spec.description),
    )


_STYLE_CLASSES = {
    SpineStyle.spec.id: SpineStyle,
    RailStyle.spec.id: RailStyle,
}
STYLE_SPECS = {
    style_id: _spec_for(style_class)
    for style_id, style_class in _STYLE_CLASSES.items()
}


def get_style_spec(style_id):
    style_id = normalize_turn_minimap_style(style_id)
    return STYLE_SPECS.get(style_id, STYLE_SPECS['spine'])


def create_style(style_id):
    spec = get_style_spec(style_id)
    style = _STYLE_CLASSES[spec.id]()
    style.spec = spec
    return style
