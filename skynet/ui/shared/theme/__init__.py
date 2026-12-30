"""Design tokens, QSS, typography, and the built-in vector icon set."""
import re
import weakref
from functools import lru_cache

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QIcon,
    QIconEngine,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QProxyStyle,
    QStyle,
    QStyleOption,
)

from skynet.platform import appearance
from skynet.ui.shared.focus import enforce_focus_policy

# ---------------------------------------------------------------------------
# Design tokens and application theme
# ---------------------------------------------------------------------------
from .brain_icon import BRAIN as _BRAIN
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
# Theme-aware labels paint a cached pixmap, so theme switches update every
# registered label immediately. Icon() and friends use a QIconEngine that
# resolves symbolic roles while painting and therefore needs no cache sweep.
_THEMED_ICON_LABELS: weakref.WeakSet = weakref.WeakSet()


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


def set_theme_name(name, *, notify=True):
    global _current_theme
    selected = normalize_theme_name(name)
    changed = selected != _current_theme
    _current_theme = selected
    if notify:
        _refresh_theme_dependents(theme_changed=changed)
    return _current_theme


def register_themed_icon_widget(widget):
    """Track a label whose pixmap is derived from a theme token role."""
    try:
        _THEMED_ICON_LABELS.add(widget)
    except TypeError:
        pass


def _refresh_theme_dependents(*, theme_changed=True):
    """Recolor already-created glyphs after the active theme changed.

    Symbolic QIcons resolve their role at paint time, but labels and custom
    paint widgets cache colors/pixmaps. Refresh those centrally so callers do
    not need a per-window incantation to keep glyph colors consistent.
    """
    for widget in list(_THEMED_ICON_LABELS):
        _refresh_theme_label(widget)
    app = QApplication.instance()
    if app is None:
        return
    from PySide6.QtWidgets import QAbstractButton

    for top in list(app.topLevelWidgets()):
        refresh_themed_icons(top)
    if not theme_changed:
        return
    for widget in list(app.allWidgets()):
        if isinstance(widget, QAbstractButton):
            continue
        refresh = getattr(widget, "refresh_theme", None)
        if not callable(refresh):
            continue
        try:
            refresh()
        except RuntimeError:
            continue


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


class _ThemeColor(str):
    """Palette color string that remembers the design-token role it came from.

    Icon builders need the concrete hex value to render a pixmap, but theme
    refreshes also need to know which token should replace it after a palette
    change. Keeping the role on the string lets existing ``color("token")``
    call sites participate in that refresh automatically.
    """

    __slots__ = ("role",)

    def __new__(cls, value, role=None):
        instance = super().__new__(cls, value)
        instance.role = role
        return instance


_THEME_TOKEN_KEYS = frozenset(
    key for palette in THEMES.values() for key in palette
)


def resolve_tint(tint, default="text_muted"):
    """Return ``(css_color, token_role)`` for a token name or explicit colour.

    Theme tokens resolve against the active palette so switching themes can
    update them later; explicit colours remain literal and role-free. Accepting
    both forms here keeps ``icon()``, ``icon_pixmap()``, and themed labels
    consistent when callers pass ``color("accent")``, ``"accent"``, or a hex
    value.
    """
    if tint is None or tint == "":
        tint = default
    role = getattr(tint, "role", None)
    if role:
        if role in _THEME_TOKEN_KEYS:
            return str(color(role)), role
        return str(tint), None
    if isinstance(tint, str):
        if tint in _THEME_TOKEN_KEYS:
            return str(color(tint)), tint
        return tint, None
    if isinstance(tint, QColor):
        return tint.name(QColor.NameFormat.HexRgb), None
    return str(tint), None


@lru_cache(maxsize=512)
def _theme_color(theme, key):
    value = THEMES.get(theme, THEMES[appearance.DEFAULT_THEME]).get(
        key, THEMES[appearance.DEFAULT_THEME].get(key, '#000000'))
    return _ThemeColor(value, key)


def color(key):
    return _theme_color(_current_theme, key)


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


@lru_cache(maxsize=32)
def _markdown_css(selected, scale, mono):
    c = theme_colors(selected)
    return (
        f"body {{ color: {c['text']}; font-size: {MARKDOWN_BODY_PX * scale:g}px; }} "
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


def markdown_css(name=None):
    selected = normalize_theme_name(name or _current_theme)
    return _markdown_css(
        selected, text_scale(), _preferred_family(MONO_FONT))


def _preferred_family(candidates):
    """Pick a single installed family; Qt treats a comma list as one family."""
    if QApplication.instance() is None:
        return candidates[0]
    return _preferred_family_cached(candidates)


@lru_cache(maxsize=8)
def _preferred_family_cached(candidates):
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
    extra = presentation_stylesheet(
        _presentation_style,
        {"mono_font": mono_font_family(), **theme_colors(selected_theme)},
    )
    if extra:
        sheet += extra
    if has_app:
        _STYLESHEET_CACHE[cache_key] = sheet
    return sheet


class SkynetStyle(QProxyStyle):
    """Fusion with theme-aware checkboxes and no keyboard focus indicators."""

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if (hint == QStyle.StyleHint.SH_ComboBox_Popup and isinstance(widget, QComboBox)):
            # Native menu popups add unstyled scroll-arrow strips around the list.
            return 0
        return super().styleHint(hint, option, widget, returnData)

    _DIALOG_BUTTON_ICONS = frozenset({
        QStyle.StandardPixmap.SP_DialogOkButton,
        QStyle.StandardPixmap.SP_DialogCancelButton,
        QStyle.StandardPixmap.SP_DialogHelpButton,
        QStyle.StandardPixmap.SP_DialogOpenButton,
        QStyle.StandardPixmap.SP_DialogSaveButton,
        QStyle.StandardPixmap.SP_DialogCloseButton,
        QStyle.StandardPixmap.SP_DialogApplyButton,
        QStyle.StandardPixmap.SP_DialogResetButton,
        QStyle.StandardPixmap.SP_DialogDiscardButton,
        QStyle.StandardPixmap.SP_DialogYesButton,
        QStyle.StandardPixmap.SP_DialogNoButton,
    })

    def standardIcon(self, standard_pixmap, option=None, widget=None):
        """Keep platform-themed dialog glyphs out of our action buttons."""
        if standard_pixmap in self._DIALOG_BUTTON_ICONS:
            return QIcon()
        return super().standardIcon(standard_pixmap, option, widget)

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
    'history': (
        '<rect x="3" y="4" width="18" height="5" rx="1.2"/>'
        '<path d="M5 9v9.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V9"/>'
        '<path d="M10 13h4"/>'
    ),
    # Recent Chats uses a round chat bubble with clock hands so it stays
    # distinct from the generic clock status glyph and the History archive.
    'recents': (
        '<path d="M12 20a8 8 0 1 0-6.9-4L4 20l4.2-1.1A8 8 0 0 0 12 20Z"/>'
        '<path d="M12 7.5V12l3 1.8"/>'
    ),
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
    # Transcript copy-command glyph. Kept as its own functional drawing so it
    # stays independent of provider and navigation terminal glyphs.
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
_ICON_SPECS: dict[int, tuple] = {}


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
    pixmap = QPixmap(max(1, int(size * scale)), max(1, int(size * scale)))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


class _ThemedIconEngine(QIconEngine):
    """Render a vector glyph from live theme roles instead of baked pixels.

    A QIcon built from a QPixmap freezes the token color it was created with,
    which is why every theme switch needed a separate icon refresh pass and
    any missed widget kept the old ink. This engine resolves its token role
    (or explicit literal color) whenever Qt asks for a pixmap, so every icon
    follows the active theme automatically, including icons on hidden widgets,
    popup models, actions, and detached dialogs.
    """

    def __init__(self, entries, nominal_size):
        super().__init__()
        # ((mode, state), body, role or None, literal color)
        self._entries = tuple(entries)
        self._by_key = {key: (body, role, literal)
                        for key, body, role, literal in self._entries}
        self._nominal_size = max(1, int(nominal_size))
        self._fallback = self._entries[0][1:]

    def _pick(self, mode, state):
        for key in ((mode, state),
                    (QIcon.Mode.Normal, state),
                    (QIcon.Mode.Normal, QIcon.State.Off)):
            entry = self._by_key.get(key)
            if entry is not None:
                explicit = key == (mode, state)
                return entry, explicit
        return self._fallback, False

    @staticmethod
    def _entry_tint(role, literal):
        if role:
            return str(color(role))
        return str(literal)

    def _render(self, entry, side, mode, state, *, explicit=False, dpr=1.0):
        body_svg, role, literal = entry
        tint = self._entry_tint(role, literal)
        grayed = (not explicit and mode in (
            QIcon.Mode.Disabled, QIcon.Mode.Selected))
        cache_key = ('engine', body_svg, int(side), tint,
                     mode.value if grayed else -1, round(float(dpr), 2))
        cached = _ICON_PIXMAP_CACHE.get(cache_key)
        if cached is not None:
            return cached
        pixmap = _render_icon_pixmap(body_svg, side, tint, dpr)
        if grayed:
            style = QApplication.style()
            if style is not None:
                pixmap = style.generatedIconPixmap(
                    mode, pixmap, QStyleOption())
                pixmap.setDevicePixelRatio(max(1.0, float(dpr)))
        _ICON_PIXMAP_CACHE[cache_key] = pixmap
        return pixmap

    def _pixmap_for(self, size, mode, state, dpr=1.0):
        width = max(1, int(size.width()) or 1)
        height = max(1, int(size.height()) or 1)
        side = max(width, height)
        entry, explicit = self._pick(mode, state)
        return self._render(
            entry, side, mode, state, explicit=explicit, dpr=dpr)

    def pixmap(self, size, mode, state):
        return self._pixmap_for(size, mode, state)

    def scaledPixmap(self, size, mode, state, scale):
        try:
            factor = max(0.01, float(scale))
        except (TypeError, ValueError):
            factor = 1.0
        return self._pixmap_for(size, mode, state, dpr=factor)

    def paint(self, painter, rect, mode, state):
        target = (rect.toAlignedRect()
                  if hasattr(rect, "toAlignedRect") else rect)
        if target.width() <= 0 or target.height() <= 0:
            return
        device = painter.device()
        dpr = device.devicePixelRatioF() if device is not None else 1.0
        if not dpr or dpr <= 0:
            dpr = 1.0
        pixmap = self._pixmap_for(target.size(), mode, state, dpr=dpr)
        painter.drawPixmap(target, pixmap)

    def actualSize(self, size, mode, state):
        return QSize(
            max(1, min(int(size.width()) or 1, self._nominal_size)),
            max(1, min(int(size.height()) or 1, self._nominal_size)),
        )

    def availableSizes(self, mode=QIcon.Mode.Normal, state=QIcon.State.Off):
        return [QSize(self._nominal_size, self._nominal_size)]

    def clone(self):
        return _ThemedIconEngine(self._entries, self._nominal_size)

    def key(self):
        parts = []
        for (icon_mode, icon_state), body, role, literal in self._entries:
            parts.append(
                f'{icon_mode.value}:{icon_state.value}:{hash(body)}:'
                f'{role or ""}:{literal if role is None else ""}')
        return f'themed:{self._nominal_size}:{";".join(parts)}'

    def isNull(self):
        return False


def _tint_part(value, role):
    return ('role', role) if role else ('literal', value)


def _build_icon(entries, size, cache_key, spec):
    cached = _ICON_CACHE.get(cache_key)
    if cached is None:
        cached = QIcon(_ThemedIconEngine(entries, int(size)))
        _ICON_CACHE[cache_key] = cached
    _ICON_SPECS[cached.cacheKey()] = spec
    return cached


def icon_pixmap(name, size=18, tint=None, dpr=1.0):
    tint, role = resolve_tint(tint, "text_muted")
    # Keep role identity in the key as well as the resolved color: two tokens
    # can share a hex value in one palette but diverge in another, and they
    # must never share a cached pixmap/QIcon identity across the switch.
    key = ('icon', name, int(size), tint, role or '', round(float(dpr), 2))
    cached = _ICON_PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    body = _ICON_PATHS.get(name, _ICON_PATHS['file'])
    pixmap = _render_icon_pixmap(body, size, tint, dpr)
    _ICON_PIXMAP_CACHE[key] = pixmap
    return pixmap


def brain_icon_pixmap(size=18, tint=None, dpr=1.0):
    """Render the fixed Skynet brain mark.

    The brain is intentionally kept outside the functional icon table so it
    never replaces a button, card, or navigation glyph.
    """
    tint, role = resolve_tint(tint, "accent")
    key = ('brain', int(size), tint, role or '', round(float(dpr), 2))
    cached = _ICON_PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    pixmap = _render_icon_pixmap(_BRAIN, size, tint, dpr)
    _ICON_PIXMAP_CACHE[key] = pixmap
    return pixmap


def brain_mask_pixmap(size=18, dpr=1.0):
    """Render the fixed brain mark as an untinted alpha mask.

    Animated marks cache this mask locally and tint it per frame, so
    interpolation colors never accumulate in the process-wide icon cache.
    """
    return _render_icon_pixmap(
        _BRAIN, max(1, int(size)), color("text"), dpr)


def brain_icon(tint=None, size=18):
    tint_value, role = resolve_tint(tint, "accent")
    key = ('brain', int(size), 'role' if role else tint_value, role or '')
    entries = (((QIcon.Mode.Normal, QIcon.State.Off),
                _BRAIN, role, tint_value),)
    return _build_icon(
        entries, size, key, ('brain', int(size), role, tint_value))


def _icon_with_role(name, tint, size):
    tint_value, role = resolve_tint(tint, "text_muted")
    body = _ICON_PATHS.get(name, _ICON_PATHS['file'])
    entries = (((QIcon.Mode.Normal, QIcon.State.Off),
                body, role, tint_value),)
    key = ('icon', name, int(size), _tint_part(tint_value, role))
    return _build_icon(
        entries, size, key, ('icon', name, int(size), role, tint_value))


def icon(name, tint=None, size=18):
    return _icon_with_role(name, tint, size)


def state_icon(name, size=17, off_tint=None, on_tint=None):
    """Build a theme-reactive checkable icon with Off and On colors."""
    off_value, off_role = resolve_tint(off_tint, "text_muted")
    on_value, on_role = resolve_tint(on_tint, "accent")
    body = _ICON_PATHS.get(name, _ICON_PATHS['file'])
    entries = (
        ((QIcon.Mode.Normal, QIcon.State.Off),
         body, off_role, off_value),
        ((QIcon.Mode.Normal, QIcon.State.On),
         body, on_role, on_value),
    )
    key = (
        'states', name, int(size),
        _tint_part(off_value, off_role),
        _tint_part(on_value, on_role),
    )
    return _build_icon(
        entries, size, key,
        ('states', name, int(size), off_role, on_role,
         off_value, on_value))


def mode_icon(name, size=18, *, normal=None, disabled=None, active=None):
    """Build a theme-reactive icon with explicit per-mode inks."""
    body = _ICON_PATHS.get(name, _ICON_PATHS['file'])
    entries = []
    specs = {}
    for mode, tint, default in (
            (QIcon.Mode.Normal, normal, "text_muted"),
            (QIcon.Mode.Disabled, disabled, None),
            (QIcon.Mode.Active, active, None)):
        if tint is None and mode != QIcon.Mode.Normal:
            continue
        if tint is None:
            tint = default
        value, role = resolve_tint(tint, default or "text_muted")
        key = (mode, QIcon.State.Off)
        entries.append((key, body, role, value))
        specs[mode] = (role, value)
    entries = tuple(entries)
    cache_parts = tuple(
        (mode.name, _tint_part(value, role))
        for mode, (role, value) in specs.items()
    )
    return _build_icon(
        entries, size, ('modes', name, int(size), cache_parts),
        ('modes', name, int(size), specs))


def _refresh_registered_icon(icon_value):
    if icon_value is None or icon_value.isNull():
        return None
    spec = _ICON_SPECS.get(icon_value.cacheKey())
    if spec is None:
        return None
    if spec[0] == 'icon':
        _, name, size, role, tint_value = spec
        tint = color(role) if role else tint_value
        return icon(name, tint, size)
    if spec[0] == 'states':
        _, name, size, off_role, on_role, off_value, on_value = spec
        off_tint = color(off_role) if off_role else off_value
        on_tint = color(on_role) if on_role else on_value
        return state_icon(name, size, off_tint, on_tint)
    if spec[0] == 'modes':
        _, name, size, modes = spec
        inks = {}
        for mode, (role, value) in modes.items():
            if mode == QIcon.Mode.Normal:
                inks['normal'] = color(role) if role else value
            elif mode == QIcon.Mode.Disabled:
                inks['disabled'] = color(role) if role else value
            elif mode == QIcon.Mode.Active:
                inks['active'] = color(role) if role else value
        return mode_icon(name, size, **inks)
    if spec[0] == 'brain':
        _, size, role, tint_value = spec
        tint = color(role) if role else tint_value
        return brain_icon(tint, size)
    return None


def _refresh_icon_value(getter, setter):
    try:
        current = getter()
        if current is None or current.isNull():
            return
        refreshed = _refresh_registered_icon(current)
        if refreshed is not None and refreshed.cacheKey() != current.cacheKey():
            setter(refreshed)
    except RuntimeError:
        return


def _theme_collect(root, cls, *, include_root=False):
    items = []
    if include_root:
        try:
            if isinstance(root, cls):
                items.append(root)
        except (RuntimeError, AttributeError):
            pass
    try:
        items.extend(root.findChildren(cls))
    except (RuntimeError, AttributeError):
        pass
    return items


def _refresh_tab_owner(owner):
    for index in range(owner.count()):
        _refresh_icon_value(
            lambda i=index, w=owner: w.tabIcon(i),
            lambda value, i=index, w=owner: w.setTabIcon(i, value))


def _refresh_combo_items(root, combo_type):
    for combo in _theme_collect(root, combo_type, include_root=True):
        for index in range(combo.count()):
            _refresh_icon_value(
                lambda i=index, w=combo: w.itemIcon(i),
                lambda value, i=index, w=combo: w.setItemIcon(i, value))


def _refresh_list_items(root, list_type):
    for listing in _theme_collect(root, list_type, include_root=True):
        for index in range(listing.count()):
            item = listing.item(index)
            if item is not None:
                _refresh_icon_value(
                    item.icon,
                    lambda value, item=item: item.setIcon(value))


def _refresh_tree_items(root, tree_type):
    for tree in _theme_collect(root, tree_type, include_root=True):
        stack = [tree.topLevelItem(index)
                 for index in range(tree.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if item is None:
                continue
            for column in range(tree.columnCount()):
                _refresh_icon_value(
                    lambda i=column, it=item: it.icon(i),
                    lambda value, i=column, it=item: it.setIcon(i, value))
            stack.extend(
                item.child(index) for index in range(item.childCount()))


def _refresh_table_items(root, table_type):
    for table in _theme_collect(root, table_type, include_root=True):
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                if item is not None:
                    _refresh_icon_value(
                        item.icon,
                        lambda value, item=item: item.setIcon(value))


def _refresh_menu_actions(root, menu_type, action_type):
    for menu in _theme_collect(root, menu_type, include_root=True):
        for action in menu.actions():
            if isinstance(action, action_type):
                _refresh_icon_value(action.icon, action.setIcon)


def _refresh_theme_label(widget):
    try:
        name = widget.property("skynetIconName")
        if not name:
            return
        size = int(widget.property("skynetIconSize") or 16)
        raw_tint = str(widget.property("skynetIconTint") or "text_muted")
        dpr = float(widget.property("skynetIconDpr") or 1.5)
        tint, _role = resolve_tint(raw_tint, "text_muted")
        render_key = (str(name), size, tint, dpr)
        if widget.property("_skynetIconRenderKey") == render_key:
            return
        pixmap = icon_pixmap(name, size, tint, dpr)
        widget.setPixmap(pixmap)
        widget.setProperty("_skynetIconRenderKey", render_key)
    except (RuntimeError, TypeError, ValueError):
        return


def _refresh_line_edit_buttons(root, line_type, button_type):
    # QLineEdit's internal clear button owns a style-generated icon that keeps
    # the first palette it was polished with. Replace it with a registered
    # themed glyph so it follows every theme switch.
    for line_edit in _theme_collect(root, line_type, include_root=True):
        try:
            if not line_edit.isClearButtonEnabled():
                continue
            buttons = line_edit.findChildren(button_type)
        except RuntimeError:
            continue
        for button in buttons:
            try:
                action = button.defaultAction()
                current = action.icon() if action is not None else button.icon()
                if (current is not None and not current.isNull()
                        and current.cacheKey() in _ICON_SPECS):
                    if action is not None:
                        _refresh_icon_value(action.icon, action.setIcon)
                    else:
                        _refresh_icon_value(button.icon, button.setIcon)
                    continue
                replacement = icon('x', color('text_muted'), 14)
                if action is not None:
                    action.setIcon(replacement)
                else:
                    button.setIcon(replacement)
            except RuntimeError:
                continue


def refresh_themed_icons(root=None):
    """Recolor every theme-derived glyph below ``root`` for the active theme."""
    if root is None:
        return
    try:
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import (
            QAbstractButton,
            QComboBox,
            QLabel,
            QLineEdit,
            QListWidget,
            QMenu,
            QTabBar,
            QTableWidget,
            QTabWidget,
            QToolButton,
            QTreeWidget,
        )
    except ImportError:
        return
    for label in _theme_collect(root, QLabel, include_root=True):
        if label.property("skynetIconName"):
            register_themed_icon_widget(label)
            _refresh_theme_label(label)
    for button in _theme_collect(root, QAbstractButton, include_root=True):
        _refresh_icon_value(button.icon, button.setIcon)
        refresh = getattr(button, "refresh_theme", None)
        if callable(refresh):
            try:
                refresh()
            except RuntimeError:
                pass
    for action in _theme_collect(root, QAction, include_root=True):
        _refresh_icon_value(action.icon, action.setIcon)
    _refresh_menu_actions(root, QMenu, QAction)
    for tabs in _theme_collect(root, QTabWidget, include_root=True):
        _refresh_tab_owner(tabs)
    for bar in _theme_collect(root, QTabBar, include_root=True):
        _refresh_tab_owner(bar)
    _refresh_combo_items(root, QComboBox)
    _refresh_list_items(root, QListWidget)
    _refresh_tree_items(root, QTreeWidget)
    _refresh_table_items(root, QTableWidget)
    _refresh_line_edit_buttons(root, QLineEdit, QToolButton)
    return


def provider_icon_name(provider):
    return _PROVIDER_ICONS.get(provider, 'globe')


def provider_icon(provider, tint=None, size=18):
    return icon(provider_icon_name(provider), tint, size)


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
