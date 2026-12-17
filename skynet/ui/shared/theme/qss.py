"""Stylesheet generation helpers over the QSS template data."""

from __future__ import annotations

from .qss_templates import (
    _CAPSULE_TEMPLATE as _CAPSULE_TEMPLATE,
)
from .qss_templates import (
    _CLASSIC_TEMPLATE as _CLASSIC_TEMPLATE,
)
from .qss_templates import (
    _LAYERED_TEMPLATE as _LAYERED_TEMPLATE,
)
from .qss_templates import (
    _THEME_TEMPLATE as _THEME_TEMPLATE,
)


def presentation_stylesheet(style_id: str, colors: dict[str, str]) -> str:
    """Return additional QSS overrides for a presentation style."""
    if style_id == "classic":
        return _CLASSIC_TEMPLATE.substitute(**colors)
    if style_id == "layered":
        return _LAYERED_TEMPLATE.substitute(**colors)
    if style_id in ("capsule", "compact"):
        return _CAPSULE_TEMPLATE.substitute(**colors)
    return ""


