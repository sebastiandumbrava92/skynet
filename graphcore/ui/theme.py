"""Theme engine shared by Mesh and NetScope.

The applications keep their own token palettes, category colours, and QSS
templates; this module owns the switching logic, palette construction, avatar
colour derivation, and the Fusion-derived style proxy. Keeping the templates
app-local is deliberate: the two shells have diverged in font sizes and object
names, and a shared template would flatten that identity.

Qt is imported here, so this module belongs to ``graphcore.ui`` and is optional
for model-only consumers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QProxyStyle,
    QStyle,
    QWidget,
)

DEFAULT_FONT_FAMILIES: tuple[str, ...] = (
    "Inter", "Noto Sans", "Segoe UI", "Liberation Sans",
)


@dataclass(frozen=True, slots=True)
class ThemeSpec:
    """One theme: its token palette and the domain accents layered on top."""

    key: str
    label: str
    dark: bool
    tokens: dict[str, str]
    category_keys: tuple[str, ...] = ()
    kind_colors: Mapping[str, str] = field(default_factory=dict)
    org_palette: tuple[str, ...] = ()
    font_families: tuple[str, ...] = DEFAULT_FONT_FAMILIES


class ThemeManager:
    """Switch themes and derive colours, palettes, and stylesheets."""

    def __init__(
        self,
        specs: Mapping[str, ThemeSpec] | Iterable[ThemeSpec],
        *,
        default: str = "",
        ui_font: str = "",
        mono_font: str = "",
    ) -> None:
        if isinstance(specs, Mapping):
            self.specs: dict[str, ThemeSpec] = dict(specs)
        else:
            self.specs = {spec.key: spec for spec in specs}
        if not self.specs:
            raise ValueError("ThemeManager needs at least one ThemeSpec.")
        self.default = default if default in self.specs else next(iter(self.specs))
        self._current = self.default
        self.ui_font = ui_font
        self.mono_font = mono_font

    # -- switching ------------------------------------------------------
    def set_theme_name(self, name: str) -> str:
        self._current = name if name in self.specs else self.default
        return self._current

    def theme_name(self) -> str:
        return self._current

    def spec(self, name: str | None = None) -> ThemeSpec:
        return self.specs.get(name or self._current, self.specs[self.default])

    def theme_label(self, name: str | None = None) -> str:
        return self.spec(name).label

    def is_dark(self, name: str | None = None) -> bool:
        return self.spec(name).dark

    # -- colours --------------------------------------------------------
    def colors(self, name: str | None = None) -> dict[str, str]:
        return self.spec(name).tokens

    def color(self, key: str, name: str | None = None) -> str:
        """Look up a token in ``name`` (default: current), with safe fallbacks."""
        fallback = self.specs[self.default].tokens.get(key, "#000000")
        return self.colors(name).get(key, fallback)

    def category_color(self, category: str) -> str:
        current = self.spec()
        return self.color(
            category if category in current.category_keys else "other")

    def kind_color(self, kind: str) -> str:
        return self.spec().kind_colors.get(kind, self.color("text_muted"))

    def org_color(self, name: str) -> str:
        """Return a stable, low-chroma tone for an organization or ASN name."""
        if not name:
            return self.color("text_faint")
        index = 0
        for char in name:
            index = (index * 31 + ord(char)) & 0xFFFF
        palette = self.spec().org_palette
        if not palette:
            palette = (
                "#b6b6b6", "#9e9e9e", "#c8c8c8", "#8b8b8b",
                "#aaaaaa", "#d0d0d0", "#969696", "#bdbdbd",
            ) if self.is_dark() else (
                "#4f4f4f", "#666666", "#3b3b3b", "#777777",
                "#5b5b5b", "#2f2f2f", "#828282", "#474747",
            )
        return palette[index % len(palette)]

    def avatar_colors(self, org: str) -> tuple[str, str]:
        """Return (background, foreground) for an initial avatar."""
        background = QColor(self.org_color(org))
        luminance = (
            0.2126 * background.redF()
            + 0.7152 * background.greenF()
            + 0.0722 * background.blueF()
        )
        foreground = "#141414" if luminance > 0.58 else "#f8f8f8"
        tinted = QColor(background)
        tinted.setAlpha(48 if self.is_dark() else 38)
        return tinted.name(QColor.NameFormat.HexArgb), foreground

    # -- Qt integration --------------------------------------------------
    def palette(self, name: str | None = None) -> QPalette:
        c = self.colors(name)
        result = QPalette()
        roles = (
            (QPalette.ColorRole.Window, "sidebar"),
            (QPalette.ColorRole.WindowText, "text"),
            (QPalette.ColorRole.Base, "surface"),
            (QPalette.ColorRole.AlternateBase, "surface_alt"),
            (QPalette.ColorRole.Button, "surface_alt"),
            (QPalette.ColorRole.ButtonText, "text"),
            (QPalette.ColorRole.Text, "text"),
            (QPalette.ColorRole.Highlight, "selection"),
            (QPalette.ColorRole.HighlightedText, "text"),
            (QPalette.ColorRole.ToolTipBase, "overlay"),
            (QPalette.ColorRole.ToolTipText, "text"),
            (QPalette.ColorRole.PlaceholderText, "text_faint"),
            (QPalette.ColorRole.Link, "link" if "link" in c else "text"),
        )
        for role, key in roles:
            result.setColor(role, QColor(self.color(key, name)))
        disabled = QColor(self.color("text_disabled", name))
        result.setColor(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled)
        result.setColor(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled)
        return result

    def application_font(self, name: str | None = None) -> QFont:
        font = QFont()
        font.setFamilies(list(self.spec(name).font_families))
        font.setPointSizeF(10.0)
        font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        return font

    def build_stylesheet(
        self, template: str | Template, name: str | None = None
    ) -> str:
        values = dict(self.colors(name))
        values.setdefault("ui_font", self.ui_font)
        values.setdefault("mono_font", self.mono_font)
        compiled = template if isinstance(template, Template) else Template(template)
        for key in compiled.get_identifiers():
            if key not in values:
                values[key] = self.color(key, name)
        return compiled.safe_substitute(values)


class GraphStyle(QProxyStyle):
    """Fusion with theme-aware indicators and no focus rectangles."""

    def __init__(self, manager: ThemeManager, *args) -> None:
        self._manager = manager
        super().__init__(*args)

    def styleHint(self, hint, option=None, widget=None, return_data=None):
        if hint == QStyle.StyleHint.SH_ComboBox_Popup and isinstance(widget, QComboBox):
            return 0
        return super().styleHint(hint, option, widget, return_data)

    def drawControl(
        self, element, option, painter: QPainter, widget: QWidget | None = None
    ):
        if element == QStyle.ControlElement.CE_FocusFrame:
            return
        super().drawControl(element, option, painter, widget)

    def drawPrimitive(
        self, element, option, painter: QPainter, widget: QWidget | None = None
    ):
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return
        if element in (
            QStyle.PrimitiveElement.PE_IndicatorCheckBox,
            QStyle.PrimitiveElement.PE_IndicatorRadioButton,
        ):
            rect = option.rect.adjusted(0, 0, -1, -1)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            border = QColor(
                self._manager.color("accent") if (hover and enabled)
                else self._manager.color("border_strong") if enabled
                else self._manager.color("border")
            )
            fill = QColor(
                self._manager.color("accent") if (checked and enabled)
                else self._manager.color("surface_alt") if enabled
                else self._manager.color("surface")
            )
            painter.setPen(QPen(border, 1.2))
            painter.setBrush(fill)
            if element == QStyle.PrimitiveElement.PE_IndicatorRadioButton:
                painter.drawEllipse(rect)
                if checked:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(self._manager.color("accent_text")))
                    painter.drawEllipse(rect.adjusted(4, 4, -4, -4))
            else:
                painter.drawRoundedRect(rect, 4, 4)
                if checked:
                    mark = QPen(
                        QColor(self._manager.color("accent_text")), 1.9)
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
