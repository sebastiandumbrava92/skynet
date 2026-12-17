"""Resolve persisted motion settings into one runtime policy."""

from __future__ import annotations

from skynet.settings import (
    motion_intensity_factor,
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
})

_MOTION_LEVELS = frozenset({"full", "subtle", "off"})

# Cap the entrance snapshot so very tall responses animate only the visible
# slice instead of the whole widget.
_DEFAULT_ENTER_REGION_PX = 2000


def _clamp(value, low, high):
    return max(low, min(high, value))


def normalize_highlight_strength(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 100.0
    return _clamp(number, 0.0, 100.0) / 100.0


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
        highlight="none",
        highlight_color="accent",
        highlight_strength=0,
        glyph_effect="none",
        glyph_color="accent",
        pace=pace_factor(values.get("chat_output_motion_pace")),
        stream=normalize_stream(values.get("chat_output_motion_stream")),
        max_chars=2000,
        enter_region_px=_DEFAULT_ENTER_REGION_PX,
        fallback="fade",
    )
