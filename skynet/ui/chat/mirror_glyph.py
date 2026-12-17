"""Small Mirror affordance shown on the focused chat surface."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QPushButton

from skynet.ui.shared.theme import color, icon


class MirrorGlyph(QPushButton):
    """Open or focus a Mirror window for the current conversation."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mirrorGlyph")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(33, 33)
        self.setIconSize(QSize(17, 17))
        self.setToolTip("Open this chat in a Mirror window.")
        self.setAccessibleName("Open Mirror window")
        self._has_mirror = False
        self.setProperty("mirrorActive", False)
        self.refresh_theme()
        self.hide()

    def refresh_theme(self) -> None:
        self.setIcon(icon(
            "popout", color("accent" if self._has_mirror else "text_muted"), 17))

    def set_state(self, *, visible: bool, has_mirror: bool) -> None:
        active = bool(has_mirror)
        if active != self._has_mirror:
            self._has_mirror = active
            self.setProperty("mirrorActive", active)
            self.setAccessibleName(
                "Focus Mirror window" if active else "Open Mirror window")
            self.setToolTip(
                "Focus this chat's Mirror window." if active
                else "Open this chat in a Mirror window.")
            style = self.style()
            if style is not None:
                style.unpolish(self)
                style.polish(self)
        self.refresh_theme()
        self.setVisible(bool(visible))

    def has_mirror(self) -> bool:
        return self._has_mirror
