"""Qt-free settings normalization plus the app settings service."""

from __future__ import annotations

from importlib import import_module

from skynet.settings.composer_glow import (
    COMPOSER_GLOW_STYLE_CHOICES as COMPOSER_GLOW_STYLE_CHOICES,
)
from skynet.settings.composer_glow import (
    DEFAULT_COMPOSER_GLOW_STYLE as DEFAULT_COMPOSER_GLOW_STYLE,
)
from skynet.settings.composer_glow import (
    GLOW_STYLE_DESCRIPTIONS as GLOW_STYLE_DESCRIPTIONS,
)
from skynet.settings.composer_glow import (
    GLOW_STYLE_LABELS as GLOW_STYLE_LABELS,
)
from skynet.settings.composer_glow import (
    ComposerGlowStyle as ComposerGlowStyle,
)
from skynet.settings.composer_glow import (
    normalize_composer_glow_style as normalize_composer_glow_style,
)
from skynet.settings.composer_layout import (
    COMPOSER_CONTEXT_PLACEMENT_CHOICES as COMPOSER_CONTEXT_PLACEMENT_CHOICES,
)
from skynet.settings.composer_layout import (
    DEFAULT_COMPOSER_CONTEXT_PLACEMENT as DEFAULT_COMPOSER_CONTEXT_PLACEMENT,
)
from skynet.settings.composer_layout import (
    ComposerContextPlacement as ComposerContextPlacement,
)
from skynet.settings.composer_layout import (
    normalize_composer_context_placement as normalize_composer_context_placement,
)
from skynet.settings.config import *
from skynet.settings.motion_color import (
    ACCENT_COLOR as ACCENT_COLOR,
)
from skynet.settings.motion_color import (
    BLACK_COLOR as BLACK_COLOR,
)
from skynet.settings.motion_color import (
    GLOW_COLOR as GLOW_COLOR,
)
from skynet.settings.motion_color import (
    GRADIENT_COLOR as GRADIENT_COLOR,
)
from skynet.settings.motion_color import (
    MOTION_COLOR_CHOICES as MOTION_COLOR_CHOICES,
)
from skynet.settings.motion_color import (
    OFF_COLOR as OFF_COLOR,
)
from skynet.settings.motion_color import (
    WHITE_COLOR as WHITE_COLOR,
)
from skynet.settings.motion_color import (
    normalize_motion_color as normalize_motion_color,
)
from skynet.settings.motion_glyph import (
    DEFAULT_GLYPH_EFFECT as DEFAULT_GLYPH_EFFECT,
)
from skynet.settings.motion_glyph import (
    GLYPH_EFFECT_CHOICES as GLYPH_EFFECT_CHOICES,
)
from skynet.settings.motion_glyph import (
    GlyphEffect as GlyphEffect,
)
from skynet.settings.motion_glyph import (
    normalize_glyph_color as normalize_glyph_color,
)
from skynet.settings.motion_glyph import (
    normalize_glyph_effect as normalize_glyph_effect,
)
from skynet.settings.motion_highlight import (
    DEFAULT_HIGHLIGHT as DEFAULT_HIGHLIGHT,
)
from skynet.settings.motion_highlight import (
    HIGHLIGHT_CHOICES as HIGHLIGHT_CHOICES,
)
from skynet.settings.motion_highlight import (
    HIGHLIGHT_DESCRIPTIONS as HIGHLIGHT_DESCRIPTIONS,
)
from skynet.settings.motion_highlight import (
    HighlightTheme as HighlightTheme,
)
from skynet.settings.motion_highlight import (
    highlight_label as highlight_label,
)
from skynet.settings.motion_highlight import (
    normalize_highlight as normalize_highlight,
)
from skynet.settings.motion_intensity import (
    INSANE_INTENSITY as INSANE_INTENSITY,
)
from skynet.settings.motion_intensity import (
    MOTION_INTENSITY_ALL_CHOICES as MOTION_INTENSITY_ALL_CHOICES,
)
from skynet.settings.motion_intensity import (
    motion_intensity_factor as motion_intensity_factor,
)
from skynet.settings.motion_intensity import (
    motion_intensity_label as motion_intensity_label,
)
from skynet.settings.motion_intensity import (
    normalize_motion_intensity as normalize_motion_intensity,
)
from skynet.settings.motion_pace import (
    DEFAULT_PACE as DEFAULT_PACE,
)
from skynet.settings.motion_pace import (
    DEFAULT_STREAM as DEFAULT_STREAM,
)
from skynet.settings.motion_pace import (
    PACE_CHOICES as PACE_CHOICES,
)
from skynet.settings.motion_pace import (
    STREAM_CHOICES as STREAM_CHOICES,
)
from skynet.settings.motion_pace import (
    MotionPace as MotionPace,
)
from skynet.settings.motion_pace import (
    MotionStream as MotionStream,
)
from skynet.settings.motion_pace import (
    normalize_pace as normalize_pace,
)
from skynet.settings.motion_pace import (
    normalize_stream as normalize_stream,
)
from skynet.settings.motion_pace import (
    pace_factor as pace_factor,
)
from skynet.settings.navigation_style import (
    DEFAULT_TURN_MINIMAP_STYLE as DEFAULT_TURN_MINIMAP_STYLE,
)
from skynet.settings.navigation_style import (
    STYLE_DESCRIPTIONS as STYLE_DESCRIPTIONS,
)
from skynet.settings.navigation_style import (
    STYLE_LABELS as STYLE_LABELS,
)
from skynet.settings.navigation_style import (
    TURN_MINIMAP_STYLE_CHOICES as TURN_MINIMAP_STYLE_CHOICES,
)
from skynet.settings.navigation_style import (
    TurnMinimapStyle as TurnMinimapStyle,
)
from skynet.settings.navigation_style import (
    normalize_turn_minimap_style as normalize_turn_minimap_style,
)
from skynet.settings.navigation_style import (
    turn_minimap_style_label as turn_minimap_style_label,
)
from skynet.settings.schema import (
    PREFERENCE as PREFERENCE,
)
from skynet.settings.schema import (
    SETTING_SPECS as SETTING_SPECS,
)
from skynet.settings.schema import (
    SettingsValidationError as SettingsValidationError,
)
from skynet.settings.schema import (
    coerce as coerce,
)
from skynet.settings.transfer import (
    TransferError as TransferError,
)
from skynet.settings.transfer import (
    export_payload as export_payload,
)
from skynet.settings.transfer import (
    import_payload as import_payload,
)

_LAZY_EXPORTS = {
    "SettingsService": "skynet.settings.service",
    "SAVE_MODES": "skynet.settings.service",
}


def __getattr__(name):
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value
