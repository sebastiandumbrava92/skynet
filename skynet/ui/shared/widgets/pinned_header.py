"""Sticky ghost header for an expanded transcript block."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QPushButton


class PinnedRowHeader(QPushButton):
    """A compact clone of an expanded row's header.

    The chat page owns placement and visibility; this widget only mirrors one
    source row's label and icon. Keeping it visually identical makes the
    hand-off read as the real header coming to rest at the top edge.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pinnedRowHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("text-align: left;")
        self.setIconSize(QSize(12, 12))
        self._row = None
        self._hiding = False
        self._scroll_area = None
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(1.0)
        self.setGraphicsEffect(self._effect)
        self.hide()

    def set_scroll_area(self, area):
        """Let the wheel keep scrolling the transcript under the ghost."""
        self._scroll_area = area

    def wheelEvent(self, event):
        area = self._scroll_area
        if area is not None:
            QApplication.sendEvent(area.viewport(), event)
            event.accept()
            return
        super().wheelEvent(event)

    @property
    def row(self):
        """Return the transcript row this ghost currently mirrors."""
        return self._row

    @property
    def hiding(self):
        """Return whether the ghost is fading out."""
        return self._hiding

    def show_row(self, row):
        """Mirror ``row``'s header without changing visibility."""
        self._row = row
        toggle = row.toggle
        label = toggle.text()
        if self.text() != label:
            self.setText(label)
        self.setIcon(toggle.icon())
        if self.iconSize() != toggle.iconSize():
            self.setIconSize(toggle.iconSize())
        self.setToolTip(
            f"{toggle.toolTip()} · Collapse" if toggle.toolTip()
            else (f"Collapse · {label}" if label else "Collapse activity"))
        self.setAccessibleName(f"Collapse {label}".strip())
        self.setAccessibleDescription(
            "Collapses the expanded activity block. Escape also collapses it.")

    def reveal(self, motion=None):
        """Fade the ghost in at its new position."""
        self._hiding = False
        self.setEnabled(True)
        if not self.isVisible():
            self._effect.setOpacity(0.0)
        self.show()
        self.raise_()
        self._animate(1.0, motion)

    def clear_row(self, motion=None):
        """Fade the ghost out and forget its source row."""
        self._row = None
        if self._hiding:
            return
        if not self.isVisible():
            self._hiding = False
            self._effect.setOpacity(1.0)
            return
        self._hiding = True
        self.setEnabled(False)
        self._animate(0.0, motion, hide=True)

    def _animate(self, target, motion, *, hide=False):
        animate = getattr(motion, "animate_value", None)
        if animate is None or self._reduced(motion):
            self._effect.setOpacity(target)
            if hide:
                self.hide()
            return
        animate(
            ("pinned-header", id(self)), self._effect.opacity(), target,
            self._effect.setOpacity,
            on_finished=self.hide if hide else None)

    @staticmethod
    def _reduced(motion):
        resolved = getattr(motion, "resolved", None)
        if resolved is not None:
            return not bool(getattr(resolved, "interface_enabled", False))
        app = QApplication.instance()
        return bool(app.property("skynet_reduced_motion")) if app else True
