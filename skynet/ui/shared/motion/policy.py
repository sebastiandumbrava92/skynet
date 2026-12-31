"""Resolve persisted motion settings into one runtime policy."""

from __future__ import annotations

from skynet.settings import (
    motion_intensity_factor,
    normalize_glyph_color,
    normalize_glyph_effect,
    normalize_highlight,
    normalize_motion_color,
    normalize_motion_intensity,
    normalize_stream,
    pace_factor,
)

from .catalog import DEFAULT_MOTION_ID, get_motion_spec
from .specs import ResolvedMotion

MOTION_SETTING_KEYS = frozenset({
    "motion_level",
    "reduced_motion",
    "chat_output_motion",
    "chat_output_motion_intensity",
    "chat_output_motion_pace",
    "chat_output_motion_stream",
    "chat_output_highlight",
    "chat_output_highlight_color",
    "chat_output_highlight_strength",
    "chat_output_glyph_effect",
    "chat_output_glyph_color",
})

_MOTION_LEVELS = frozenset({"full", "subtle", "off"})

# Cap the entrance snapshot so very tall responses animate only the visible
# slice instead of the whole widget.
_DEFAULT_ENTER_REGION_PX = 2000


def _highlight_strength(value) -> float:
    if isinstance(value, bool):
        value = 100 if value else 0
    try:
        percent = float(100 if value is None else value)
    except (TypeError, ValueError):
        percent = 100.0
    return max(0.0, min(1.0, percent / 100.0))


def resolve_motion(settings) -> ResolvedMotion:
    """Resolve the Animations settings into a Qt-free policy value.

    Theme choice never participates in motion. ``interface_enabled`` follows
    the global motion level and reduced-motion preference. ``text_enabled``
    additionally follows the response-motion choice, so disabling response
    text does not stop interface animation.
    """
    values = settings if isinstance(settings, dict) else {}
    level = str(values.get("motion_level", "full") or "full").lower()
    if level not in _MOTION_LEVELS:
        level = "full"
    interface_enabled = not (
        level == "off" or bool(values.get("reduced_motion", False)))
    if not interface_enabled:
        return ResolvedMotion(
            spec=get_motion_spec(DEFAULT_MOTION_ID),
            text_enabled=False,
            interface_enabled=False,
        )

    requested = str(
        values.get("chat_output_motion", DEFAULT_MOTION_ID)
        or DEFAULT_MOTION_ID).lower()
    if requested == "off":
        return ResolvedMotion(
            spec=get_motion_spec(DEFAULT_MOTION_ID),
            text_enabled=False,
            interface_enabled=True,
        )
    if requested in ("", "theme", "default"):
        requested = DEFAULT_MOTION_ID
    spec = get_motion_spec(requested)

    intensity_level = normalize_motion_intensity(
        values.get("chat_output_motion_intensity"))
    intensity = motion_intensity_factor(intensity_level)
    if level == "subtle":
        intensity *= 0.65

    return ResolvedMotion(
        spec=spec,
        text_enabled=True,
        interface_enabled=True,
        intensity=intensity,
        intensity_level=intensity_level,
        highlight=normalize_highlight(values.get("chat_output_highlight")),
        highlight_color=normalize_motion_color(
            values.get("chat_output_highlight_color")),
        highlight_strength=_highlight_strength(
            values.get("chat_output_highlight_strength")),
        glyph_effect=normalize_glyph_effect(
            values.get("chat_output_glyph_effect")),
        glyph_color=normalize_glyph_color(
            values.get("chat_output_glyph_color")),
        pace=pace_factor(values.get("chat_output_motion_pace")),
        stream=normalize_stream(values.get("chat_output_motion_stream")),
        max_chars=2000,
        enter_region_px=_DEFAULT_ENTER_REGION_PX,
        fallback="fade",
    )
