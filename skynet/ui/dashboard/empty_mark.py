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
    _HOVER_MORPH_FORWARD_DURATION,
    BrainMarkSurface,
    _HoverMorphMixin,
)
from skynet.ui.shared.widgets.brain_morph_frames import (
    SUPERINFINITY_FRAME_SPAN,
    superinfinity_blend_pixmap,
    superinfinity_mask_pixmap,
)

DASHBOARD_MARK_SIZE = 320
DASHBOARD_MARK_SCALE = 0.72
DASHBOARD_MARK_OPACITY = 1.0

_EASTER_EGG_HOLD_DURATION = 5.0
_EASTER_EGG_FORWARD_DURATION = 9.0
_EASTER_EGG_REVERSE_DURATION = 1.4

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
        self._easter_hold_elapsed = 0.0
        self._easter_progress = 0.0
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

    def easter_hold_elapsed(self):
        """Return seconds held on the accretion disk before the easter egg."""
        return float(self._easter_hold_elapsed)

    def easter_progress(self):
        """Return Superinfinity Brain easter-egg progress in [0.0, 1.0]."""
        return float(self._easter_progress)

    def _should_animate(self):
        if not self._motion_enabled():
            return False
        if super()._should_animate():
            return True
        if self._hover_active():
            return self._morph_progress >= 1.0 and self._easter_progress < 1.0
        return self._easter_progress > 0.0

    def _tick(self, dt):
        if not self._motion_enabled():
            self._easter_hold_elapsed = 0.0
            self._easter_progress = 0.0
            super()._tick(dt)
            return
        step_dt = max(0.0, float(dt))
        if self._hover_active():
            prev_morph = self._morph_progress
            super()._tick(dt)
            if self._morph_progress >= 1.0:
                if prev_morph < 1.0:
                    to_full = (1.0 - prev_morph) * _HOVER_MORPH_FORWARD_DURATION
                    hold_dt = max(0.0, step_dt - to_full)
                else:
                    hold_dt = step_dt
                if self._easter_hold_elapsed < _EASTER_EGG_HOLD_DURATION:
                    total_hold = self._easter_hold_elapsed + hold_dt
                    overflow = max(0.0, total_hold - _EASTER_EGG_HOLD_DURATION)
                    self._easter_hold_elapsed = min(
                        _EASTER_EGG_HOLD_DURATION, total_hold)
                    if overflow > 0.0:
                        self._easter_progress = min(
                            1.0,
                            self._easter_progress
                            + overflow / _EASTER_EGG_FORWARD_DURATION,
                        )
                elif self._easter_progress < 1.0:
                    self._easter_progress = min(
                        1.0,
                        self._easter_progress
                        + hold_dt / _EASTER_EGG_FORWARD_DURATION,
                    )
        else:
            self._easter_hold_elapsed = 0.0
            if self._easter_progress > 0.0:
                new_prog = (
                    self._easter_progress
                    - step_dt / _EASTER_EGG_REVERSE_DURATION
                )
                if new_prog <= 0.0:
                    self._easter_progress = 0.0
                    rem_dt = max(
                        0.0, -new_prog * _EASTER_EGG_REVERSE_DURATION)
                    super()._tick(rem_dt)
                else:
                    self._easter_progress = new_prog
                    BrainMarkSurface._tick(self, dt)
            else:
                super()._tick(dt)

    def _refresh_motion(self):
        if not self._motion_enabled():
            self._easter_hold_elapsed = 0.0
            self._easter_progress = 0.0
        super()._refresh_motion()

    def _brain_mask(self, mark_size, render_dpr):
        if self._motion_enabled() and self._easter_progress > 0.0:
            pos = self._easter_progress * float(SUPERINFINITY_FRAME_SPAN)
            idx_a = int(pos)
            frac = pos - idx_a
            if frac <= 0.001 or idx_a >= SUPERINFINITY_FRAME_SPAN:
                return superinfinity_mask_pixmap(idx_a, mark_size, render_dpr)
            return superinfinity_blend_pixmap(
                idx_a, idx_a + 1, frac, mark_size, render_dpr)
        return super()._brain_mask(mark_size, render_dpr)

    def hideEvent(self, event):
        self._hovered = False
        self._morph_progress = 0.0
        self._easter_hold_elapsed = 0.0
        self._easter_progress = 0.0
        super().hideEvent(event)
