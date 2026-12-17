"""Clickable summary cards for the inspector activity dashboard."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class SummaryCard(QFrame):
    """One clickable count in the activity summary strip."""

    activated = Signal(str)

    def __init__(self, key, title, parent=None, interactive=True):
        super().__init__(parent)
        self.setObjectName("inspectorSummaryCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._interactive = bool(interactive)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if self._interactive
            else Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(title)
        self._key = key
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(1)
        self.value = QLabel("0")
        self.value.setObjectName("inspectorSummaryValue")
        self.label = QLabel(title)
        self.label.setObjectName("inspectorSummaryLabel")
        self.hint = QLabel("")
        self.hint.setObjectName("inspectorSummaryHint")
        layout.addWidget(self.value)
        layout.addWidget(self.label)
        layout.addWidget(self.hint)

    def update_value(self, value, hint=""):
        self.value.setText(str(value))
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))

    def mouseReleaseEvent(self, event):
        if (self._interactive
                and event.button() == Qt.MouseButton.LeftButton):
            self.activated.emit(self._key)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if (self._interactive
                and event.key() in (
                    Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)):
            self.activated.emit(self._key)
            event.accept()
            return
        super().keyPressEvent(event)
