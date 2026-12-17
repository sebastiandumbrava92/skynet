"""Small Mirror affordance shown on the focused chat surface."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer
from PySide6.QtWidgets import QPushButton, QWidget

from skynet.ui.shared.theme import color, icon


MIRROR_GLYPH_RIGHT_MARGIN = 16
MIRROR_GLYPH_BOTTOM_MARGIN = 24
MIRROR_GLYPH_GAP = 8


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


class MirrorGlyphOverlay(QWidget):
    """Floating Mirror button that yields the composer when space is tight.

    At wide widths the button sits in the bottom-right page corner outside the
    composer. When contracting the window removes that right-hand gutter, the
    button docks just above the composer instead of drifting over its controls.
    """

    def __init__(self, parent=None, composer_shell=None, bottom_widgets=()):
        super().__init__(parent)
        self.setObjectName("mirrorGlyphOverlay")
        self.glyph = MirrorGlyph(self)
        self.glyph.move(0, 0)
        self._bottom_widgets = [
            widget for widget in (composer_shell, *bottom_widgets)
            if widget is not None
        ]
        self._watched = []
        self._reposition_timer = QTimer(self)
        self._reposition_timer.setSingleShot(True)
        self._reposition_timer.setInterval(0)
        self._reposition_timer.timeout.connect(self.reposition)
        self._watch(parent)
        for widget in self._bottom_widgets:
            self._watch(widget)
        self.resize(self.glyph.size())

    def _watch(self, widget):
        if widget is None:
            return
        widget.installEventFilter(self)
        self._watched.append(widget)

    def eventFilter(self, watched, event):
        if event.type() in (
                QEvent.Type.Move, QEvent.Type.Resize,
                QEvent.Type.Show, QEvent.Type.Hide,
                QEvent.Type.LayoutRequest):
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
        bottom_right = None
        bottom_top = None
        for widget in self._bottom_widgets:
            try:
                if not widget.isVisible():
                    continue
                origin = widget.mapTo(parent, QPoint(0, 0))
                right = origin.x() + widget.width()
                top = origin.y()
            except (AttributeError, RuntimeError):
                continue
            bottom_right = right if bottom_right is None else max(
                bottom_right, right)
            bottom_top = top if bottom_top is None else min(bottom_top, top)
        if (bottom_right is not None and bottom_top is not None
                and x < bottom_right + MIRROR_GLYPH_GAP):
            # No gutter beside the composer: dock above the bottom stack and
            # align the glyph's right edge with that stack.
            x = max(0, min(parent.width(), bottom_right) - glyph_w)
            y = max(0, min(y, bottom_top - MIRROR_GLYPH_GAP - glyph_h))
        self.setGeometry(x, y, glyph_w, glyph_h)
        self.raise_()
