"""Large brain mark shown in the Dashboard empty state.

The mark mirrors the large New-chat mark's sizing and scene framing, but uses
the sidebar glyph's hover-driven frame morph instead of the quantum spacetime
warp.  Hovering the glyph plays the compact brain-to-accretion slideshow
forward and leaving eases it back; no quantum controller is created.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QSizePolicy

from skynet.ui.shared.widgets.brain_mark import (
    BrainMarkSurface,
    _HoverMorphMixin,
)

DASHBOARD_MARK_SIZE = 320
DASHBOARD_MARK_SCALE = 0.72
DASHBOARD_MARK_OPACITY = 1.0

# Match the New-chat hover target: pointer activation is limited to the glyph
# silhouette rather than the whole empty-state rectangle.
_HOVER_RX = 1.02
_HOVER_RY = 0.96


class DashboardEmptyMark(_HoverMorphMixin, BrainMarkSurface):
    """Large Dashboard empty-state brain with the sidebar hover morph."""

    _show_state_tooltip = False

    def __init__(
        self,
        parent=None,
        *,
        size=DASHBOARD_MARK_SIZE,
        motion=None,
        settings=None,
        settings_service=None,
    ):
        self._max_size = max(1, int(size))
        super().__init__(
            parent,
            motion=motion,
            settings=settings,
            settings_service=settings_service,
            mark_size=max(10, self._max_size),
        )
        self.setObjectName("dashboardEmptyMark")
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        # Reserve enough height for the same full-size glyph as the New chat
        # mark (mark_size at the 0.72 glyph scale).
        self.setMinimumHeight(round(self._max_size / DASHBOARD_MARK_SCALE))
        self.setMinimumWidth(0)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Skynet")

    @property
    def mark_size(self):
        return self._max_size

    def glyph_side(self):
        """Return the current on-screen glyph size, scaled to fit the canvas."""
        available = min(self.width(), self.height())
        if available <= 0:
            return 0
        scaled = round(available * DASHBOARD_MARK_SCALE)
        return max(1, min(self._max_size, scaled))

    def _paint_size(self):
        return float(self.glyph_side())

    def _scene_side(self):
        available = min(self.width(), self.height())
        if available <= 0:
            return 0.0
        return min(float(self.glyph_side()) * 1.5, available * 0.94)

    def _mark_opacity(self):
        return DASHBOARD_MARK_OPACITY

    def _paint_bloom(self, *args, **kwargs):
        # The reference slideshow renders only the morphing glyph itself; skip
        # the sidebar's static brain-shaped bloom halo so the large Dashboard
        # mark stays visually consistent with the morph frames.
        return

    def _hover_enabled(self):
        return True

    def _hover_active(self):
        return bool(self._hover_enabled() and self._hovered)

    def _pointer_inside_glyph(self, pos):
        glyph = self._paint_size()
        if glyph <= 0:
            return False
        half = glyph * 0.5
        nx = (pos.x() - self.width() * 0.5) / half
        ny = (pos.y() - self.height() * 0.5) / half
        return (nx / _HOVER_RX) ** 2 + (ny / _HOVER_RY) ** 2 <= 1.0

    @staticmethod
    def _event_position(event):
        position = getattr(event, "position", None)
        if callable(position):
            return QPointF(position())
        return QPointF(event.pos())

    def _sync_hover_event(self, event):
        try:
            pos = self._event_position(event)
        except (AttributeError, TypeError, ValueError):
            return
        self._set_hover_state(self._pointer_inside_glyph(pos))

    def event(self, event):
        kind = event.type()
        if kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            self._sync_hover_event(event)
        elif kind == QEvent.Type.HoverLeave:
            self._set_hover_state(False)
        return super().event(event)

    def enterEvent(self, event):
        self._sync_hover_event(event)
        super().enterEvent(event)

    def mouseMoveEvent(self, event):
        self._sync_hover_event(event)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_hover_state(False)
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._hovered = False
        self._morph_progress = 0.0
        super().hideEvent(event)
