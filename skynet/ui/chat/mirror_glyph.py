"""Small Mirror affordance shown on the focused chat surface."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import QPushButton, QWidget

from skynet.ui.shared.theme import color, icon


MIRROR_GLYPH_SIZE = 33
MIRROR_GLYPH_RIGHT_MARGIN = 16
MIRROR_GLYPH_BOTTOM_MARGIN = 24
MIRROR_GLYPH_GAP = 8
# Horizontal right-side lane shared by the turn minimap and the Mirror button.
MIRROR_GLYPH_LANE_WIDTH = (
    MIRROR_GLYPH_RIGHT_MARGIN + MIRROR_GLYPH_SIZE + MIRROR_GLYPH_GAP)


class MirrorGlyph(QPushButton):
    """Open or focus a Mirror window for the current conversation."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mirrorGlyph")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(MIRROR_GLYPH_SIZE, MIRROR_GLYPH_SIZE)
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


class MirrorGlyphOverlay(QWidget):
    """Floating Mirror button anchored in the page's bottom-right side lane.

    The chat layout reserves this right-hand lane when the window contracts so
    both the turn minimap and the Mirror button remain in the side instead of
    drifting over the composer or its activity timer.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mirrorGlyphOverlay")
        self.glyph = MirrorGlyph(self)
        self.glyph.move(0, 0)
        self._reposition_timer = QTimer(self)
        self._reposition_timer.setSingleShot(True)
        self._reposition_timer.setInterval(0)
        self._reposition_timer.timeout.connect(self.reposition)
        if parent is not None:
            parent.installEventFilter(self)
        self.resize(self.glyph.size())

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() in (
                QEvent.Type.Move, QEvent.Type.Resize,
                QEvent.Type.Show, QEvent.Type.Hide):
            self.schedule_reposition()
        return super().eventFilter(watched, event)

    def schedule_reposition(self):
        if not self._reposition_timer.isActive():
            self._reposition_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.reposition()

    def reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        glyph = self.glyph
        glyph_w, glyph_h = glyph.width(), glyph.height()
        x = max(0, parent.width() - MIRROR_GLYPH_RIGHT_MARGIN - glyph_w)
        y = max(0, parent.height() - MIRROR_GLYPH_BOTTOM_MARGIN - glyph_h)
        self.setGeometry(x, y, glyph_w, glyph_h)
        self.raise_()
