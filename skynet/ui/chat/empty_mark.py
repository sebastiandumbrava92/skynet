"""Large brain mark shown in an empty chat transcript."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QSizePolicy

from skynet.ui.shared.widgets.brain_mark import BrainMarkSurface
from skynet.ui.shared.widgets.brain_morph_frames import (
    BRAIN_MORPH_FRAME_COUNT,
    brain_morph_mask_pixmap,
)
from skynet.ui.shared.widgets.quantum_warp import (
    NORM_TO_WORLD,
    QuantumHoverWarp,
)

EMPTY_CHAT_MARK_SIZE = 320
EMPTY_CHAT_MARK_SCALE = 0.72
EMPTY_CHAT_MARK_OPACITY = 1.0

# Normalized half-glyph ellipse used as the hover target (glyph pixel bounds
# are roughly +-0.96 x +-0.90 at the 24-unit glyph scale; add a small margin
# so the crown and base activate as comfortably as the centre).
_HOVER_RX = 1.02
_HOVER_RY = 0.96


class EmptyChatMark(BrainMarkSurface):
    """Centered animated brand mark for a New chat with no messages.

    Hovering the glyph drives an optional Schrödinger-based spacetime warp
    (see :mod:`skynet.ui.shared.widgets.quantum_warp`): a pointer-following
    attractive potential bends the glyph's coordinate map around the
    probability density, its curvature, Bohmian current and outgoing
    wavefront pulses, with spectral dispersion across colour channels.  Long
    dwell climbs a five-tier Orbital Resonance ladder that injects
    angular-momentum wavepackets around the pointer; the final tier opens
    geometric pinch-offs in the glyph and emits a collapse wavefront on
    release.  Energy II adds a smooth gravitational handoff with matching
    five-scale pull, and Energy III adds the singularity lens and stronger
    condensation into an edge-on lensed accretion disk form (band +
    upper/lower arches around an invisible empty centre) using anchor outlines
    from :mod:`skynet.ui.shared.widgets.accretion_disk`, completing the
    unified warp at 30 seconds without any cutting.
    There is no spin, no painted black hole, and no separate disk image or
    palette swap: the base glyph is always the image being warped by the same
    quantum coordinate pipeline. The glyph pixels themselves are pulled
    smoothly into the lensed form and return to the brain on release before
    the mark settles. The warp applies to glyph pixels and the existing bloom;
    it adds no other geometry.
    """

    _show_state_tooltip = False

    def __init__(
        self,
        parent=None,
        *,
        size=EMPTY_CHAT_MARK_SIZE,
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
        self.setObjectName("emptyChatMark")
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(0, 0)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Skynet")
        self._quantum = (
            QuantumHoverWarp(subtle=self._subtle())
            if QuantumHoverWarp.available else None
        )

    @property
    def mark_size(self):
        return self._max_size

    @property
    def quantum_warp(self):
        """Return the hover warp controller, or None when unavailable."""
        return self._quantum

    @property
    def accretion_level(self):
        """Return the current accretion-disk morph level (0..1)."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.accretion_level

    def _morph_progress(self):
        """Return effective slideshow morph progress (0=brain, 1=accretion disk)."""
        warp = self._active_quantum_warp()
        if warp is None:
            return 0.0
        return max(0.0, min(1.0, float(warp.accretion_level)))

    def morph_frame_index(self):
        """Return active brain-to-accretion-disk slideshow frame index."""
        progress = self._morph_progress()
        if progress <= 0.001:
            return 0
        return round(progress * (BRAIN_MORPH_FRAME_COUNT - 1))

    def _brain_mask(self, mark_size, render_dpr):
        frame_idx = self.morph_frame_index()
        if frame_idx <= 0:
            return super()._brain_mask(mark_size, render_dpr)
        return brain_morph_mask_pixmap(frame_idx, mark_size, render_dpr)

    def _quantum_accretion_pre_morphed(self, dispersion_layer):
        return dispersion_layer == "glyph" and self.morph_frame_index() > 0

    def glyph_side(self):
        """Return the current on-screen glyph size, scaled to fit the canvas."""
        available = min(self.width(), self.height())
        if available <= 0:
            return 0
        scaled = round(available * EMPTY_CHAT_MARK_SCALE)
        return max(1, min(self._max_size, scaled))

    def _paint_size(self):
        return float(self.glyph_side())

    def _scene_side(self):
        # Match the sidebar mark's proportions: its animation bounds are 1.5x
        # the glyph side, capped so effects stay inside a compact transcript.
        available = min(self.width(), self.height())
        if available <= 0:
            return 0.0
        return min(float(self.glyph_side()) * 1.5, available * 0.94)

    def _mark_opacity(self):
        return EMPTY_CHAT_MARK_OPACITY

    def _hover_enabled(self):
        # Legacy hover affordances stay off; the large mark uses its own
        # glyph-only hover target below.
        return False

    # -- hover-only quantum warp ------------------------------------------

    def _hover_active(self):
        warp = self._active_quantum_warp()
        return warp is not None

    def _active_quantum_warp(self):
        if (self._quantum is not None and self._motion_enabled()
                and self._quantum.active):
            return self._quantum
        return None

    def _quantum_should_animate(self):
        return bool(
            self._quantum is not None
            and self._motion_enabled()
            and self._quantum.should_animate
        )

    def _advance_quantum(self, dt):
        if self._quantum is None or not self._motion_enabled():
            return
        self._quantum.set_subtle(self._subtle())
        self._quantum.advance(dt)

    def _quantum_reset(self):
        if self._quantum is not None:
            self._quantum.reset()

    def _quantum_detail_level(self):
        warp = self._active_quantum_warp()
        return warp.detail_level if warp is not None else 0.0

    def _quantum_glow(self):
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.glow_level

    def _pointer_state(self, pos):
        """Map a widget position to (world_x, world_y, inside_glyph)."""
        glyph = self._paint_size()
        if glyph <= 0:
            return 0.0, 0.0, False
        half = glyph * 0.5
        nx = (pos.x() - self.width() * 0.5) / half
        ny = (pos.y() - self.height() * 0.5) / half
        inside = (nx / _HOVER_RX) ** 2 + (ny / _HOVER_RY) ** 2 <= 1.0
        return nx * NORM_TO_WORLD, ny * NORM_TO_WORLD, inside

    def _update_quantum_pointer(self, pos):
        if self._quantum is None:
            return
        was_animating = self._quantum.should_animate
        if not self._motion_enabled():
            if was_animating:
                self._quantum.reset()
                self.update()
            return
        world_x, world_y, inside = self._pointer_state(pos)
        self._quantum.set_pointer(world_x, world_y, inside)
        now_animating = self._quantum.should_animate
        if now_animating and not was_animating:
            self._sync_ticker()
        # Pointer moves across the empty transcript outside the glyph must
        # not repaint the resting mark.
        if now_animating or was_animating:
            self.update()

    def _clear_quantum_pointer(self, *, reset=False):
        if self._quantum is None:
            return
        was_animating = self._quantum.should_animate
        if reset:
            self._quantum.reset()
            return
        self._quantum.clear_hover()
        if was_animating:
            self.update()

    @staticmethod
    def _event_position(event):
        position = getattr(event, "position", None)
        if callable(position):
            return QPointF(position())
        return QPointF(event.pos())

    def enterEvent(self, event):
        self._update_quantum_pointer(self._event_position(event))
        super().enterEvent(event)

    def mouseMoveEvent(self, event):
        self._update_quantum_pointer(self._event_position(event))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._clear_quantum_pointer()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._clear_quantum_pointer(reset=True)
        super().hideEvent(event)
