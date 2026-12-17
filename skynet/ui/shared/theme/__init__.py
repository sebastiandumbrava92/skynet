"""Design tokens, QSS, typography, and the built-in vector icon set."""
import re

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QComboBox, QProxyStyle, QStyle

from skynet.platform import appearance
from skynet.ui.shared.focus import enforce_focus_policy

# ---------------------------------------------------------------------------
# Design tokens and application theme
# ---------------------------------------------------------------------------
from .brand_marks import BRAND_MARK_PATHS as _BRAND_MARK_PATHS
from .data import (
    MONO_FONT as MONO_FONT,
)
from .data import (
    UI_FONT as UI_FONT,
)
from .presentation import (
    PRESENTATION_STYLES as PRESENTATION_STYLES,
)
from .presentation import (
    PresentationStyle as PresentationStyle,
)
from .presentation import (
    presentation_style_spec as _presentation_style_spec,
)
from .qss import _THEME_TEMPLATE, presentation_stylesheet
from .specs import (
    SPECS as SPECS,
)
from .specs import (
    THEMES as THEMES,
)
from .syntax import (
    _SYNTAX_STYLES,
    SkynetCharcoalStyle,
    SkynetIvoryStyle,
)

_current_theme = appearance.DEFAULT_THEME
_ui_font_family = ""


def _relative_luminance(hex_color):
    """Return WCAG relative luminance for a ``#rgb`` or ``#rrggbb`` colour."""
    value = str(hex_color or "").lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return 0.0
    try:
        channels = [int(value[index:index + 2], 16) / 255.0
                    for index in (0, 2, 4)]
    except ValueError:
        return 0.0
    linear = [channel / 12.92 if channel <= 0.04045
              else ((channel + 0.055) / 1.055) ** 2.4
              for channel in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def is_dark_theme(name=None):
    """Return whether a theme's canvas reads as dark.

    This is a rendering hint for shadows, syntax fallbacks, and dark-only QSS.
    It is derived from the canvas rather than the display category so General
    themes do not need to be classified as dark or light.
    """
    palette = THEMES.get(normalize_theme_name(name or _current_theme))
    if not palette:
        palette = THEMES[appearance.DEFAULT_THEME]
    return _relative_luminance(palette.get("canvas", "#000000")) < 0.5


def normalize_theme_name(name):
    """Return a supported theme id, preserving legacy dark/light values."""
    return appearance.normalize_theme_name(str(name or ''))


def set_theme_name(name):
    global _current_theme
    _current_theme = normalize_theme_name(name)
    return _current_theme


def theme_name():
    return _current_theme


_PRESENTATION_STYLE_IDS = {style.id for style in PRESENTATION_STYLES}
_presentation_style = "capsule"


def presentation_style_spec(style=None):
    """Return the requested style profile, or the active style profile."""
    return _presentation_style_spec(style or _presentation_style)


def normalize_presentation_style(style):
    """Return a supported presentation style id, defaulting to capsule."""
    candidate = str(style or "").strip().lower()
    if candidate == "compact":
        candidate = "capsule"
    return candidate if candidate in _PRESENTATION_STYLE_IDS else "capsule"


def presentation_style_label(style=None):
    """Return the display label for a presentation style id."""
    return presentation_style_spec(style or _presentation_style).label


def set_presentation_style(style):
    """Set the active presentation style and invalidate cached stylesheets."""
    global _presentation_style
    _presentation_style = normalize_presentation_style(style)
    _STYLESHEET_CACHE.clear()
    return _presentation_style


def presentation_style():
    return _presentation_style


def set_ui_font_family(family):
    """Override the platform UI-font stack; empty restores the default."""
    global _ui_font_family
    _ui_font_family = str(family or "").strip()
    _STYLESHEET_CACHE.clear()
    return _ui_font_family


def ui_font_family():
    return _ui_font_family


def system_theme_name():
    """Return the default variant for the desktop's light/dark color scheme."""
    app = QApplication.instance()
    hints = app.styleHints() if app is not None else None
    scheme = hints.colorScheme() if hints is not None and hasattr(hints, "colorScheme") else None
    color_scheme = getattr(Qt, "ColorScheme", None)
    mode = "light" if color_scheme is not None and scheme == color_scheme.Light else "dark"
    return appearance.default_theme_for_category(mode)


def theme_category(name=None):
    return appearance.theme_category(name or _current_theme)


def theme_label(name=None):
    return appearance.theme_info(name or _current_theme)['label']


def themes_for_category(category):
    return appearance.themes_for_category(category)


def color(key):
    return THEMES[_current_theme].get(key, THEMES[appearance.DEFAULT_THEME].get(key, '#000000'))


def theme_colors(name=None):
    selected = normalize_theme_name(name or _current_theme)
    return dict(THEMES.get(selected, THEMES[appearance.DEFAULT_THEME]))


def theme_palette(name=None):
    """Keep native controls and popup containers aligned with the theme."""
    c = theme_colors(name)
    palette = QPalette()
    roles = (
        (QPalette.ColorRole.Window, "sidebar"),
        (QPalette.ColorRole.WindowText, "text"),
        (QPalette.ColorRole.Base, "surface"),
        (QPalette.ColorRole.AlternateBase, "surface_alt"),
        (QPalette.ColorRole.Button, "surface_alt"),
        (QPalette.ColorRole.ButtonText, "text"),
        (QPalette.ColorRole.Text, "text"),
        (QPalette.ColorRole.PlaceholderText, "text_muted"),
        (QPalette.ColorRole.Highlight, "selection"),
        (QPalette.ColorRole.HighlightedText, "text"),
        (QPalette.ColorRole.ToolTipBase, "overlay"),
        (QPalette.ColorRole.ToolTipText, "text"),
        (QPalette.ColorRole.Link, "accent"),
        (QPalette.ColorRole.LinkVisited, "accent_hover"),
        (QPalette.ColorRole.BrightText, "accent_pressed"),
        (QPalette.ColorRole.Light, "surface_raised"),
        (QPalette.ColorRole.Midlight, "surface_hover"),
        (QPalette.ColorRole.Mid, "border"),
        (QPalette.ColorRole.Dark, "border_strong"),
        (QPalette.ColorRole.Shadow, "text_faint"),
    )
    for role, key in roles:
        palette.setColor(role, QColor(c[key]))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText, QPalette.ColorRole.PlaceholderText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["text_disabled"]))
    return palette


def syntax_style(name=None):
    selected = normalize_theme_name(name or _current_theme)
    style = _SYNTAX_STYLES.get(selected)
    if style is not None:
        return style
    return (SkynetCharcoalStyle if is_dark_theme(selected)
            else SkynetIvoryStyle)


MARKDOWN_BODY_PX = 14


def text_scale():
    app = QApplication.instance()
    return float(app.property("skynet_text_scale") or 1.0) if app else 1.0


def markdown_css(name=None):
    c = theme_colors(name)
    mono = _preferred_family(MONO_FONT)
    return (
        f"body {{ color: {c['text']}; font-size: {MARKDOWN_BODY_PX * text_scale():g}px; }} "
        f"p {{ line-height: 1.7; margin: 0 0 0.8em 0; }} "
        f"h1, h2, h3, h4 {{ color: {c['text']}; font-weight: 650; line-height: 1.3; "
        f"margin: 1.35em 0 0.45em 0; }} "
        f"h1 {{ font-size: 1.42em; }} h2 {{ font-size: 1.24em; }} h3 {{ font-size: 1.1em; }} "
        f"h4 {{ font-size: 1em; }} "
        f"a {{ color: {c['link']}; text-decoration: none; font-weight: 550; }} "
        f"strong {{ font-weight: 650; }} "
        f"pre, code {{ background-color: {c['code_bg']}; color: {c['text']}; "
        f"font-family: '{mono}', monospace; }} "
        f"code {{ padding: 1px 5px; border-radius: 5px; font-size: 0.92em; }} "
        f"blockquote {{ color: {c['text_muted']}; background-color: {c['surface_alt']}; "
        f"border-left: 3px solid {c['accent']}; border-radius: 0 6px 6px 0; "
        f"margin: 0.9em 0; padding: 6px 12px 6px 14px; }} "
        f"ul, ol {{ margin: 0.45em 0 0.85em 1.3em; }} "
        f"li {{ margin-bottom: 0.28em; line-height: 1.58; }} "
        f"hr {{ border: none; border-top: 1px solid {c['border']}; margin: 1.1em 0; }} "
        f"table {{ border-collapse: collapse; margin: 0.7em 0; width: auto; }} "
        f"th, td {{ border: 1px solid {c['border']}; padding: 6px 10px; }} "
        f"th {{ background: {c['surface_alt']}; font-weight: 650; }} "
        f"img {{ max-width: 100%; border-radius: 8px; }}"
    )


def _preferred_family(candidates):
    """Pick a single installed family; Qt treats a comma list as one family."""
    if QApplication.instance() is None:
        return candidates[0]
    try:
        families = set(QFontDatabase.families())
    except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
        # Headless environments may not expose a font database.
        return candidates[-1]
    for candidate in candidates:
        if candidate in families:
            return candidate
    return 'Sans Serif'


def mono_font_family():
    """Return the resolved monospace family used by themed widgets."""
    return _preferred_family(MONO_FONT[:3])


_STYLESHEET_CACHE: dict[tuple, str] = {}


def build_stylesheet(name=None):
    # Resolve colors once per theme so widget palettes cannot override them.
    selected_theme = normalize_theme_name(name) if name else theme_name()
    scale = text_scale()
    has_app = QApplication.instance() is not None
    cache_key = (selected_theme, round(scale, 4), has_app, _ui_font_family, _presentation_style)
    if has_app:
        cached = _STYLESHEET_CACHE.get(cache_key)
        if cached is not None:
            return cached
    ui_font = _ui_font_family or _preferred_family(UI_FONT)
    sheet = _THEME_TEMPLATE.substitute(
        ui_font=ui_font,
        mono_font=mono_font_family(),
        **theme_colors(selected_theme),
    )
    sheet += """
QWidget#historyPage QPushButton, QWidget#historyPage QPushButton:hover,
QWidget#historyPage QPushButton:checked,
QWidget#historyPage QComboBox, QWidget#historyPage QComboBox:hover,
QWidget#historyPage QLineEdit#historySearch, QWidget#historyPage QLineEdit#historySearch:hover { border: 1px solid transparent; }
"""
    sheet = re.sub(r'font-size: ([0-9.]+)px',
                   lambda match: f'font-size: {float(match[1]) * scale:g}px', sheet)
    if has_app:
        _STYLESHEET_CACHE[cache_key] = sheet
    extra = presentation_stylesheet(
        _presentation_style,
        {"mono_font": mono_font_family(), **theme_colors(selected_theme)},
    )
    if extra:
        sheet += extra
    return sheet


class SkynetStyle(QProxyStyle):
    """Fusion with theme-aware checkboxes and no keyboard focus indicators."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if (hint == QStyle.StyleHint.SH_ComboBox_Popup and isinstance(widget, QComboBox)):
            # Native menu popups add unstyled scroll-arrow strips around the list.
            return 0
        return super().styleHint(hint, option, widget, returnData)

    def polish(self, widget):
        # Focus is reserved for text entry; all other controls stay out of the
        # focus chain so Tab cannot move through the pointer-driven interface.
        enforce_focus_policy(widget)
        return super().polish(widget)

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return
        if element == QStyle.PrimitiveElement.PE_IndicatorTabClose:
            rect = option.rect
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            hovered = bool(option.state & (
                QStyle.StateFlag.State_MouseOver
                | QStyle.StateFlag.State_Sunken))
            danger = enabled and hovered
            body = rect.adjusted(3, 3, -3, -3)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if hovered:
                background = color('danger_bg') if danger else color('surface_hover')
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(background))
                painter.drawRoundedRect(body, 5, 5)
            ink = (color('danger') if danger else
                   color('text') if enabled else color('text_disabled'))
            pen = QPen(QColor(ink), 1.25)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            cx, cy = body.center().x(), body.center().y()
            span = max(2, min(4, body.width() // 3))
            painter.drawLine(cx - span, cy - span, cx + span, cy + span)
            painter.drawLine(cx + span, cy - span, cx - span, cy + span)
            painter.restore()
            return
        if element in (QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                       QStyle.PrimitiveElement.PE_IndicatorRadioButton):
            rect = option.rect.adjusted(0, 0, -1, -1)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            border = QColor(color('accent') if (hover and enabled) else
                            color('border_strong') if enabled else color('border'))
            fill = QColor(color('accent') if checked and enabled else
                          color('surface_alt') if enabled else color('surface'))
            painter.setPen(QPen(border, 1.2))
            painter.setBrush(fill)
            if element == QStyle.PrimitiveElement.PE_IndicatorRadioButton:
                painter.drawEllipse(rect)
                if checked:
                    inner = rect.adjusted(4, 4, -4, -4)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(color('accent_text')))
                    painter.drawEllipse(inner)
            else:
                painter.drawRoundedRect(rect, 4, 4)
                if checked:
                    mark = QPen(QColor(color('accent_text')), 1.9)
                    mark.setCapStyle(Qt.PenCapStyle.RoundCap)
                    mark.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(mark)
                    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
                    painter.drawLine(int(x + w * 0.25), int(y + h * 0.53),
                                     int(x + w * 0.44), int(y + h * 0.72))
                    painter.drawLine(int(x + w * 0.44), int(y + h * 0.72),
                                     int(x + w * 0.76), int(y + h * 0.30))
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)

    def drawControl(self, element, option, painter, widget=None):
        if element == QStyle.ControlElement.CE_FocusFrame:
            return
        super().drawControl(element, option, painter, widget)


# ---------------------------------------------------------------------------
# Inline vector icon set
# ---------------------------------------------------------------------------

_ICON_PATHS = {
    'home': '<path d="M3 10.7 12 3l9 7.7"/><path d="M5.5 9.2V21h13V9.2"/>',
    'history': '<path d="M3 11a9 9 0 1 0 2.6-6.4"/><path d="M3 4v5h5"/><path d="M12 7.5V12l3 2"/>',
    'agent': '<path d="m12 3 1.5 4.5L18 9l-4.5 1.5L12 15l-1.5-4.5L6 9l4.5-1.5L12 3Z"/><path d="m19 15 .7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7L19 15Z"/>',
    'settings': '<path d="M4 7h10"/><path d="M18 7h2"/><circle cx="16" cy="7" r="2"/><path d="M4 17h2"/><path d="M10 17h10"/><circle cx="8" cy="17" r="2"/>',
    'chat': '<path d="M20 15a3 3 0 0 1-3 3H9l-4 3v-6a3 3 0 0 1-1-2.2V7a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3Z"/>',
    'plus': '<path d="M12 5v14"/><path d="M5 12h14"/>',
    'search': '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
    'arrow-right': '<path d="M4 12h15"/><path d="m13 6 6 6-6 6"/>',
    'arrow-up-right': '<path d="M7 17 17 7"/><path d="M8 7h9v9"/>',
    'more': '<circle cx="5" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1" fill="currentColor" stroke="none"/>',
    'chevron-right': '<path d="m9 6 6 6-6 6"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    'chevron-up': '<path d="m6 15 6-6 6 6"/>',
    'copy': '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>',
    'popout': (
        '<g transform="scale(0.75)"><path fill="currentColor" stroke="none" '
        'd="M15.694 13.541l2.666 2.665 5.016-5.017 2.59 2.59 0.004-7.734'
        '-7.785-0.046 2.526 2.525-5.017 5.017zM25.926 16.945l-1.92-1.947 '
        '0.035 9.007-16.015 0.009 0.016-15.973 8.958-0.040-2-2h-7c-1.104 '
        '0-2 0.896-2 2v16c0 1.104 0.896 2 2 2h16c1.104 0 2-0.896 2-2l-0.074'
        '-7.056z"/></g>'
    ),
    'refresh': '<path d="M20 11a8 8 0 1 0-2.3 6.7"/><path d="M20 4v7h-7"/>',
    'pause': '<rect x="7" y="5" width="3.5" height="14" rx="1"/><rect x="13.5" y="5" width="3.5" height="14" rx="1"/>',
    'play': '<path d="M8 5v14l11-7Z" fill="currentColor" stroke="none"/>',
    'stop': '<rect x="6" y="6" width="12" height="12" rx="3"/>',
    'arrow-up': '<path d="M12 20V4m-6 6 6-6 6 6"/>',
    'send': '<path fill="currentColor" stroke="none" d="M14.33,21.41 C14.16,21.22 13.51,19.52 12.88,17.62 L11.74,14.19 L12.90,12.52 C13.54,11.61 14.54,10.17 15.12,9.34 L16.18,7.82 L14.43,9.03 C13.47,9.69 12.04,10.69 11.24,11.25 L9.80,12.26 L6.37,11.12 C4.47,10.49 2.78,9.84 2.59,9.67 C2.17,9.29 2.15,8.60 2.54,8.21 C2.69,8.05 3.26,7.78 3.79,7.61 C8.12,6.21 18.83,2.76 19.67,2.51 C20.62,2.22 20.76,2.21 21.12,2.42 C21.98,2.90 22.01,2.76 19.01,12.09 C17.48,16.86 16.13,20.94 16.02,21.16 C15.68,21.84 14.84,21.96 14.33,21.41 Z"/>',
    'attach': '<path d="m20 11-8.5 8.5a5 5 0 0 1-7-7L14 3a3.5 3.5 0 0 1 5 5l-9.2 9.2a2 2 0 0 1-2.8-2.8L15 6"/>',
    'notes': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    'folder': '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    'thinking': '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M8.5 14.5a6 6 0 1 1 7 0c-.8.6-1.5 1.4-1.5 2.5h-4c0-1.1-.7-1.9-1.5-2.5Z"/>',
    'tool': '<path d="M14.5 6.5a4 4 0 0 0-5.3 5L4 16.7V20h3.3l5.2-5.2a4 4 0 0 0 5-5.3l-2.3 2.3-2.7-.6-.6-2.7 2.6-2Z"/>',
    'check': '<path d="m5 12 4 4L19 6"/>',
    'x': '<path d="M6 6l12 12"/><path d="M18 6 6 18"/>',
    'alert': '<path d="M12 4 2.8 20h18.4L12 4Z"/><path d="M12 9v5"/><circle cx="12" cy="17.3" r=".6" fill="currentColor" stroke="none"/>',
    'help': '<circle cx="12" cy="12" r="9"/><path d="M9.4 9.1a2.7 2.7 0 1 1 3.7 2.5c-.8.3-1.1.9-1.1 1.8"/><circle cx="12" cy="17" r=".65" fill="currentColor" stroke="none"/>',
    'command': '<path d="M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3Z"/>',
    'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    'moon': '<path d="M20 15.2A8.2 8.2 0 0 1 8.8 4 8.5 8.5 0 1 0 20 15.2Z"/>',
    'star': '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9L12 3Z"/>',
    'pin': '<path d="M9 3h6l-1 5 3 3v2h-4v6l-1 2-1-2v-6H7v-2l3-3-1-5Z"/>',
    'trash': '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v5M14 11v5"/>',
    'download': '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 19h16"/>',
    'edit': '<path d="M4 20h4L20 8a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
    'external': '<path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    'terminal': '<path d="m5 7 5 5-5 5"/><path d="M13 17h6"/>',
    # Transcript copy-command glyph. Kept as its own functional drawing rather
    # than referencing the brand picker's terminal mark, so changing the brand
    # mark in the 4 x 4 menu cannot alter this action.
    'terminal-window': (
        '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/>'
        '<path d="M7 9.5 10.2 12 7 14.5M12 14.5h4.5"/>'
    ),
    'file': '<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v5h5"/>',
    'diff': '<path d="M6 4v16"/><path d="M18 4v16"/><path d="M3 8h6M3 16h6M15 8h6M15 16h6"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18Z"/>',
    'cpu': '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4"/>',
    'database': '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
    'wifi': '<path d="M2.5 8.5a15 15 0 0 1 19 0"/><path d="M5.5 12a10 10 0 0 1 13 0"/><path d="M8.5 15.5a5 5 0 0 1 7 0"/><circle cx="12" cy="19" r="1" fill="currentColor" stroke="none"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'panel-left': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    'message': '<path d="M20 15a3 3 0 0 1-3 3H9l-4 3v-6a3 3 0 0 1-1-2.2V7a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3Z"/>',
    'layers': '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5"/><path d="m3 16 9 5 9-5"/>',
    'shield': '<path d="M12 3 20 6v5c0 5-3.4 8.4-8 10-4.6-1.6-8-5-8-10V6l8-3Z"/><path d="m8.5 12 2.3 2.3 4.7-4.8"/>',
    'sliders': '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    'zap': '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>',
    'code': '<path d="m8 6-6 6 6 6M16 6l6 6-6 6M14 3l-4 18"/>',
    'bell': '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9"/><path d="M10 21h4"/>',
    'volume': '<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="M15 9a4 4 0 0 1 0 6"/><path d="M18 6a8 8 0 0 1 0 12"/>',
    'volume-x': '<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="m16 9 5 5"/><path d="m21 9-5 5"/>',
    'mic': '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v3"/><path d="M9 21h6"/>',
    'chart': '<path d="M4 20V11"/><path d="M10 20V5"/><path d="M16 20v-6"/><path d="M2.5 20h19"/>',
}

_PROVIDER_ICONS = {
    'Ollama': 'layers',
    'DeepSeek': 'zap',
    'Google Gemini': 'agent',
    'OpenCode API': 'terminal',
    'OpenCode Local': 'terminal',
    'OpenAI-compatible': 'cpu',
}


_ICON_PIXMAP_CACHE: dict[tuple, QPixmap] = {}
_ICON_CACHE: dict[tuple, QIcon] = {}


def _render_icon_pixmap(body, size, tint, dpr):
    body = body.replace('currentColor', str(tint))
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'width="{size}" height="{size}" fill="none" stroke="{tint}" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        f'{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode('utf-8')))
    scale = max(1.0, float(dpr))
    pixmap = QPixmap(int(size * scale), int(size * scale))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def icon_pixmap(name, size=18, tint=None, dpr=1.0):
    tint = tint or color('text_muted')
    key = ('icon', name, int(size), str(tint), round(float(dpr), 2))
    cached = _ICON_PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    body = _ICON_PATHS.get(name, _ICON_PATHS['file'])
    pixmap = _render_icon_pixmap(body, size, tint, dpr)
    _ICON_PIXMAP_CACHE[key] = pixmap
    return pixmap


def brand_icon_pixmap(name, size=18, tint=None, dpr=1.0):
    """Render a brand mark from its own resource table.

    Functional icons and brand marks are intentionally separate namespaces, so
    a brand selection cannot change any button or navigation glyph.
    """
    tint = tint or color('text_muted')
    key = ('brand', name, int(size), str(tint), round(float(dpr), 2))
    cached = _ICON_PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    body = _BRAND_MARK_PATHS.get(name, _BRAND_MARK_PATHS['brain'])
    pixmap = _render_icon_pixmap(body, size, tint, dpr)
    _ICON_PIXMAP_CACHE[key] = pixmap
    return pixmap


def icon(name, tint=None, size=18):
    tint = tint or color('text_muted')
    key = ('icon', name, int(size), str(tint))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    value = QIcon(icon_pixmap(name, size, tint))
    _ICON_CACHE[key] = value
    return value


def brand_icon(name, tint=None, size=18):
    tint = tint or color('text_muted')
    key = ('brand', name, int(size), str(tint))
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    value = QIcon(brand_icon_pixmap(name, size, tint))
    _ICON_CACHE[key] = value
    return value


def provider_icon(provider, tint=None, size=18):
    return icon(_PROVIDER_ICONS.get(provider, 'globe'), tint, size)


def icon_button(name, tooltip='', tint=None, size=17):
    from PySide6.QtWidgets import QPushButton
    button = QPushButton()
    button.setObjectName('iconButton')
    button.setIcon(icon(name, tint, size))
    button.setIconSize(QSize(size, size))
    button.setFixedSize(size + 16, size + 16)
    if tooltip:
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button
