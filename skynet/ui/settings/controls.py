"""Small, reusable controls for the Settings pages."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    GLYPH_EFFECT_CHOICES,
    MOTION_COLOR_CHOICES,
    normalize_glyph_effect,
    normalize_motion_color,
)
from skynet.ui.shared.widgets.components import label, theme_icon_label


class ChoiceChips(QWidget):
    """An exclusive row of compact text choices."""

    changed = Signal(object)

    def __init__(self, options, current=None, parent=None):
        super().__init__(parent)
        self._buttons = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for title, value in options:
            button = QPushButton(str(title), self)
            button.setObjectName("choiceChip")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(str(title))
            button.setProperty("choiceValue", value)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(
                lambda checked=False, selected=value: self._choose(selected))
            self._group.addButton(button)
            self._buttons[value] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.set_current(current)

    def _choose(self, value):
        self.set_current(value)
        self.changed.emit(value)

    def set_current(self, value, *, emit=False):
        button = self._buttons.get(value)
        if button is None:
            return
        button.setChecked(True)
        if emit:
            self.changed.emit(value)

    def current(self):
        for value, button in self._buttons.items():
            if button.isChecked():
                return value
        return None

    def buttons(self):
        """Expose choices for accessibility tests and signal wiring."""
        return dict(self._buttons)


class FeatureToggleRow(QWidget):
    """A checkbox row with an optional icon and explanatory text.

    Nested rows indent beneath a parent toggle and omit the icon.
    """

    toggled = Signal(bool)

    def __init__(self, icon_name, title, description, checked=False,
                 nested=False, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        # Nested rows sit under their parent toggle and align with the parent
        # title text. The parent offset includes a 22px icon plus 10px spacing;
        # the checkbox indicator and label spacing follow that.
        if nested:
            style = self.style()
            indent = (
                32
                + style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)
                + style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing)
            )
            layout.setContentsMargins(indent, 0, 0, 2)
        else:
            layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(10)
        if not nested:
            mark = theme_icon_label(icon_name, 16, "text_muted", 1.5)
            mark.setParent(self)
            mark.setFixedSize(22, 22)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        self.check = QCheckBox(title, self)
        if not nested:
            self.check.setObjectName("featureToggleTitle")
        self.check.setChecked(bool(checked))
        self.check.toggled.connect(self.toggled.emit)
        text.addWidget(self.check)
        text.addWidget(label(description, muted=True))
        layout.addLayout(text, 1)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)

    def isChecked(self):
        return self.check.isChecked()

    def setChecked(self, checked):
        self.check.setChecked(bool(checked))

    def setEnabled(self, enabled):
        super().setEnabled(enabled)
        self.check.setEnabled(enabled)


class MotionColorPicker(QWidget):
    """Choose how the animation is colored, not a raw color value."""

    changed = Signal(str)

    def __init__(self, value="accent", parent=None):
        super().__init__(parent)
        self._current = normalize_motion_color(value)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._buttons = {}
        for title, choice in MOTION_COLOR_CHOICES:
            button = QPushButton(title, self)
            button.setObjectName("choiceChip")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(f"{title} animation coloring")
            button.clicked.connect(
                lambda checked=False, selected=choice: self._choose(selected))
            self._group.addButton(button)
            self._buttons[choice] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.set_current(self._current)

    def _choose(self, value):
        self.set_current(value)
        self.changed.emit(self._current)

    def set_current(self, value, *, emit=False):
        self._current = normalize_motion_color(value)
        if self._current not in self._buttons:
            # Legacy white/black/custom values map back to the flat tint mode.
            self._current = next(iter(self._buttons), self._current)
        self._buttons[self._current].setChecked(True)
        if emit:
            self.changed.emit(self._current)

    def current(self):
        return self._current

    def buttons(self):
        return dict(self._buttons)


class MotionEffectPicker(QWidget):
    """Choose the special coloring treatment for the text motion itself."""

    changed = Signal(str)

    def __init__(self, value="none", parent=None):
        super().__init__(parent)
        self._current = normalize_glyph_effect(value)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._buttons = {}
        for title, choice in GLYPH_EFFECT_CHOICES:
            button = QPushButton(title, self)
            button.setObjectName("choiceChip")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(f"{title} text motion effect")
            button.clicked.connect(
                lambda checked=False, selected=choice: self._choose(selected))
            self._group.addButton(button)
            self._buttons[choice] = button
            layout.addWidget(button)
        layout.addStretch(1)
        self.set_current(self._current)

    def _choose(self, value):
        self.set_current(value)
        self.changed.emit(self._current)

    def set_current(self, value, *, emit=False):
        self._current = normalize_glyph_effect(value)
        card = self._buttons.get(self._current)
        if card is not None:
            card.setChecked(True)
        if emit:
            self.changed.emit(self._current)

    def current(self):
        return self._current

    def buttons(self):
        return dict(self._buttons)
