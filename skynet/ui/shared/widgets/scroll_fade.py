"""Soft edge fades that show when a scrollable surface continues off-screen."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import presentation_style_spec


class ScrollEdgeFade(QWidget):
    """Paint a subtle fade over a scroll area's clipped top and bottom.

    A scrollbar thumb alone is easy to miss when rows happen to align with the
    viewport edge. These fades give the reader a continuous, position-
    independent signal that content continues above or below without stealing
    pointer events from the surface underneath.
    """

    def __init__(self, scroll_area, *, extent=28, parent=None):
        viewport = scroll_area.viewport()
        super().__init__(parent or viewport)
        self._area = scroll_area
        self._extent = max(1, int(extent))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Scroll edges")
        bar = scroll_area.verticalScrollBar()
        bar.valueChanged.connect(self._refresh)
        bar.rangeChanged.connect(self._refresh)
        viewport.installEventFilter(self)
        self._last_geometry = None
        self._last_edges = None
        self._refresh()

    def edges(self):
        """Return whether the top and bottom edges currently hide content."""
        bar = self._area.verticalScrollBar()
        return (bar.value() > bar.minimum(), bar.value() < bar.maximum())

    def _refresh(self, *_args):
        geometry = self._area.viewport().rect()
        edges = self.edges()
        geometry_changed = geometry != self._last_geometry
        if geometry_changed:
            self._last_geometry = geometry
            self.setGeometry(geometry)
            self.raise_()
        if geometry_changed or edges != self._last_edges:
            self._last_edges = edges
            self.update()

    def eventFilter(self, watched, event):
        if (watched is self._area.viewport()
                and event.type() in (QEvent.Type.Resize, QEvent.Type.Show)):
            self._refresh()
            if event.type() == QEvent.Type.Show:
                self.update()
        return super().eventFilter(watched, event)

    def changeEvent(self, event):
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self.update()
        super().changeEvent(event)

    def paintEvent(self, _event):
        top, bottom = self.edges()
        if not (top or bottom):
            return
        rect = self.rect()
        extent = min(self._extent, max(0, rect.height() // 2))
        if not extent:
            return
        bg_token = "canvas" if presentation_style_spec().id == "classic" else "surface"
        base = QColor(theme_color(bg_token))
        solid = QColor(base)
        solid.setAlpha(235)
        clear = QColor(base)
        clear.setAlpha(0)
        painter = QPainter(self)
        if top:
            gradient = QLinearGradient(0, 0, 0, extent)
            gradient.setColorAt(0.0, solid)
            gradient.setColorAt(1.0, clear)
            painter.fillRect(0, 0, rect.width(), extent, gradient)
        if bottom:
            gradient = QLinearGradient(0, rect.height() - extent, 0, rect.height())
            gradient.setColorAt(0.0, clear)
            gradient.setColorAt(1.0, solid)
            painter.fillRect(
                0, rect.height() - extent, rect.width(), extent, gradient)
