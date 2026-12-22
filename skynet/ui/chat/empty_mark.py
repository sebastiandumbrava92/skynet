"""Large brain mark shown in an empty chat transcript."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QSizePolicy

from skynet.ui.shared.widgets.brain_mark import BrainMarkSurface
from skynet.ui.shared.widgets.brain_morph_frames import (
    BRAIN_INFINITY_FRAME_COUNT,
    BRAIN_MORPH_FRAME_COUNT,
    INFINITY_LOOP_FRAME_SPAN,
    brain_infinity_blend_pixmap,
    brain_infinity_mask_pixmap,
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
# Slightly larger exit boundary avoids flicker when the pointer grazes the
# glyph silhouette.
_HOVER_EXIT_RX = 1.10
_HOVER_EXIT_RY = 1.04
_MASK_BLEND_STEPS = 16


class EmptyChatMark(BrainMarkSurface):
    """Centered animated brand mark for a New chat with no messages.

    Hovering the glyph runs a 12-second, four-stage timeline while keeping the
    brain crisp through QDL and GDL before morphing into the accretion disk
    and igniting Schrödinger-wave accretion smoke.  Pointer motion accelerates
    the stage clock up to 1.35x:

    - Stage 1 (0-3s): QDL -- quantum distortion lensing with seven internal
      Energy tiers, orbital wavepacket injection, Bohmian flow, wavefront
      pulses and a traveling quantum ripple.
    - Stage 2 (3-6s): GDL -- second-order pockets of gravitational lensing
      that condense on wave-acceleration crests, drift with the probability
      current, and bend the crisp brain into arcs, Einstein rings and
      companion inverted images.
    - Stage 3 (6-9s): Brain-to-accretion-disk slideshow morph -- the 21-frame
      slideshow crossfades the brain into the accretion disk while QDL and
      GDL remain active and crisp (no premature blur on the brain).
    - Stage 4 (9-12s and hold): QGDL -- accretion disk smoke propagating via
      Schrödinger's wave equation (incompressible Schrödinger's Smoke paired
      with the live TDSE wave field) while QDL and GDL remain active alongside
      the dreamy superposition finale (photon ring, interference fringes,
      and rotating corona arcs).
    - After Stage 4 completes (12s+): the Infinity Brain loop seals the top
      once and then wraps seamlessly forward from the final Seal Top frame
      back to the post-Seal-Top disk while the finale lensing stays active.
      Leaving rapidly reverses the loop from its current frame back into the
      unsealed open-top disk and then rewinds the stage timeline to the brain.

    The slideshow mask crossfades adjacent frames with Stage 3 progress and
    the loop position, while the QDL/GDL/QGDL lensing warp always acts on the
    active slideshow frame. Leaving rewinds the loop and all active stages
    smoothly back to the brain. The warp applies to glyph pixels and the
    existing bloom, with a small exit hysteresis around the glyph hit target
    so edge grazes don't flicker.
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
        self._quantum_hovered = False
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
    def qdl_level(self):
        """Return the current Quantum Distortion Lensing energy (0..1)."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.qdl_level

    @property
    def gdl_level(self):
        """Return the current Gravitational Distortion Lensing energy."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.gdl_level

    @property
    def qgdl_level(self):
        """Return the current Quantum Gravity Distortion Lensing energy."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.qgdl_level

    @property
    def lensing_stage(self):
        """Return total Energy stage count (0..21)."""
        if self._quantum is None or not self._motion_enabled():
            return 0
        return self._quantum.lensing_stage

    @property
    def lensing_effect(self):
        if self._quantum is None or not self._motion_enabled():
            return "idle"
        return self._quantum.lensing_effect

    @property
    def lensing_progress(self):
        """Return continuous QDL/GDL/QGDL lensing progress in 0..1."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return self._quantum.lensing_progress

    def morph_progress(self):
        """Return Stage 4 brain-to-accretion-disk slideshow progress (0..1)."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return max(0.0, min(1.0, float(self._quantum.morph_progress)))

    def morph_frame_index(self):
        """Return active 21-frame brain-to-singularity slideshow frame."""
        progress = self.morph_progress()
        if progress <= 0.001:
            return 0
        return round(progress * (BRAIN_MORPH_FRAME_COUNT - 1))

    def loop_position(self):
        """Return continuous Infinity Brain loop position (0..39)."""
        if self._quantum is None or not self._motion_enabled():
            return 0.0
        return max(0.0, min(
            float(INFINITY_LOOP_FRAME_SPAN),
            float(self._quantum.infinity_loop_position)))

    def loop_progress(self):
        """Return Infinity Brain loop progress in 0..1."""
        return self.loop_position() / float(INFINITY_LOOP_FRAME_SPAN)

    def loop_frame_index(self):
        """Return active 40-frame loop index (0..39), or 0 before the loop."""
        return round(self.loop_position())

    def animation_frame_index(self):
        """Return active combined 60-frame Infinity Brain frame index."""
        index, _blend = self._active_frame_state()
        return index

    @staticmethod
    def _frame_state_at(position, frame_count, quantize=None):
        index = int(position)
        if index >= frame_count - 1:
            return frame_count - 1, 0.0
        blend = position - index
        if blend <= 0.001:
            return index, 0.0
        if quantize:
            steps = max(1, int(quantize))
            blend = max(1, min(steps - 1, round(blend * steps))) / float(steps)
            if blend <= 0.001:
                return index, 0.0
            if blend >= 0.999:
                return index + 1, 0.0
        return index, blend

    def _morph_frame_state(self, quantize=None):
        """Return ``(frame_index, blend)`` for the continuous brain morph."""
        progress = self.morph_progress()
        if progress <= 0.001:
            return 0, 0.0
        position = progress * (BRAIN_MORPH_FRAME_COUNT - 1)
        return self._frame_state_at(
            position, BRAIN_MORPH_FRAME_COUNT, quantize)

    def _active_frame_state(self, quantize=None):
        """Return ``(frame_index, blend)`` for the combined V8 slideshow."""
        loop_position = self.loop_position()
        if loop_position > 1e-4:
            position = (BRAIN_MORPH_FRAME_COUNT - 1) + loop_position
            return self._frame_state_at(
                position, BRAIN_INFINITY_FRAME_COUNT, quantize)
        return self._morph_frame_state(quantize)

    def _mask_layers(self, mark_size, render_dpr):
        return ((
            self._brain_mask(mark_size, render_dpr), 1.0),)

    def _brain_mask(self, mark_size, render_dpr):
        index, blend = self._active_frame_state()
        if index <= 0 and blend <= 0.001:
            return super()._brain_mask(mark_size, render_dpr)
        if index >= BRAIN_INFINITY_FRAME_COUNT - 1:
            return brain_infinity_mask_pixmap(
                index, mark_size, render_dpr)
        if blend <= 0.001:
            if index <= 0:
                return super()._brain_mask(mark_size, render_dpr)
            return brain_infinity_mask_pixmap(index, mark_size, render_dpr)
        steps = _MASK_BLEND_STEPS
        blend = max(1, min(steps - 1, round(blend * steps))) / float(steps)
        if blend >= 0.999:
            return brain_infinity_mask_pixmap(
                index + 1, mark_size, render_dpr)
        return brain_infinity_blend_pixmap(
            index, index + 1, blend, mark_size, render_dpr)

    def _glow_frame_state(self):
        """Return ``(frame_index, half_step)`` for smooth slideshow bloom."""
        index, blend = self._active_frame_state()
        if blend >= 0.75 and index < BRAIN_INFINITY_FRAME_COUNT - 1:
            return index + 1, 0
        if blend >= 0.25 and index < BRAIN_INFINITY_FRAME_COUNT - 1:
            return index, 1
        return index, 0

    def _glow_frame_index(self):
        """Return the nearest slideshow frame for the soft bloom source."""
        index, blend = self._active_frame_state()
        if blend >= 0.5 and index < BRAIN_INFINITY_FRAME_COUNT - 1:
            index += 1
        return index

    def _glow_source_pixmap(self, size):
        index, blend = self._glow_blend_state()
        if blend > 0.001 and index < BRAIN_INFINITY_FRAME_COUNT - 1:
            return brain_infinity_blend_pixmap(
                index, index + 1, blend, size, 1.0)
        if index <= 0:
            return super()._glow_source_pixmap(size)
        return brain_infinity_mask_pixmap(index, size, 1.0)

    def _glow_blend_state(self):
        """Return the glow frame and its 1/32-quantized crossfade amount."""
        index, blend = self._active_frame_state()
        if blend <= 0.001 or index >= BRAIN_INFINITY_FRAME_COUNT - 1:
            return index, 0.0
        step = max(1, min(31, round(blend * 32.0)))
        return index, step / 32.0

    def _glow_variant_key(self):
        # Quantize the bloom crossfade independently of its cache key so the
        # glow tracks the actual slideshow frame instead of lagging a half
        # frame behind during fast transitions, while keeping the cache
        # bounded and preserving the legacy half-frame key shape.
        index, blend = self._glow_blend_state()
        if blend <= 0.0:
            return index
        step = round(blend * 32.0)
        if step == 16:
            return (index, 1)
        return (index, blend)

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

    def _apply_warps(self, image, distortion, tint=None,
                     dispersion_layer="glyph"):
        if dispersion_layer == "glyph":
            # Apply the lensing warp to the glyph without the glyph-local
            # incandescent highlights/ghost glow; the soft background bloom
            # still follows the active slideshow frame.
            quantum_warp = self._active_quantum_warp()
            if quantum_warp is not None:
                palette = self._dispersion_palette_for(tint)
                dispersion_scale = float(getattr(
                    quantum_warp,
                    f"{dispersion_layer}_dispersion_scale", 1.0))
                image = quantum_warp.warp(
                    image, tint,
                    dispersion_palette=palette,
                    dispersion_scale=dispersion_scale,
                    glyph_glow=False,
                )
            return self._warp_fisheye(image, distortion)
        return super()._apply_warps(
            image, distortion, tint, dispersion_layer=dispersion_layer)

    def _mark_pose(self, mark_px, anim_time, boop, done, error, enabled,
                   subtle):
        rotation, zoom, shake = super()._mark_pose(
            mark_px, anim_time, boop, done, error, enabled, subtle)
        if not enabled:
            return rotation, zoom, shake
        progress = self.morph_progress()
        if progress <= 0.90:
            return rotation, zoom, shake
        hold = max(0.0, min(1.0, (progress - 0.90) / 0.10))
        hold = hold * hold * (3.0 - 2.0 * hold)
        if hold <= 0.0:
            return rotation, zoom, shake
        scale = 0.58 if subtle else 1.0
        phase = anim_time * (0.90 if subtle else 1.0)
        warp = self._quantum
        flow_phase = 0.0
        motion = 0.0
        cursor_tilt = 0.0
        if warp is not None:
            flow_phase = (
                float(warp.center_x) * 1.5
                - float(warp.center_y) * 1.2
                + float(warp.spin) * 0.45
                + float(warp.motion_magnitude) * 0.4)
            motion = min(1.0, float(warp.motion_magnitude))
            cursor_tilt = max(
                -2.2,
                min(2.2, float(warp.center_x) * 2.4
                    - float(warp.center_y) * 0.8))
        rotation += hold * scale * (
            1.35 * math.sin(phase * 0.55 + flow_phase)
            + 0.28 * math.sin(phase * 0.31 + 1.3 - flow_phase * 0.6)
            + 0.35 * motion * math.sin(phase * 1.3 + flow_phase * 0.6)
            + cursor_tilt)
        zoom *= 1.0 + hold * scale * (
            0.014 * math.sin(phase * 0.8 + 0.7 + flow_phase * 0.8)
            + 0.010 * math.sin(phase * 0.37 + 2.1 - flow_phase * 0.5)
            + 0.008 * motion)
        return rotation, zoom, shake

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
        if not inside and self._quantum_hovered:
            inside = (
                (nx / _HOVER_EXIT_RX) ** 2 + (ny / _HOVER_EXIT_RY) ** 2
                <= 1.0
            )
        return nx * NORM_TO_WORLD, ny * NORM_TO_WORLD, inside

    def _update_quantum_pointer(self, pos):
        if self._quantum is None:
            return
        was_animating = self._quantum.should_animate
        if not self._motion_enabled():
            if was_animating:
                self._quantum.reset()
                self._quantum_hovered = False
                self.update()
            return
        world_x, world_y, inside = self._pointer_state(pos)
        self._quantum_hovered = inside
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
        self._quantum_hovered = False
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

    def event(self, event):
        kind = event.type()
        if kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            try:
                pos = self._event_position(event)
            except (AttributeError, TypeError, ValueError):
                pos = None
            if pos is not None:
                self._update_quantum_pointer(pos)
        elif kind == QEvent.Type.HoverLeave:
            self._clear_quantum_pointer()
        return super().event(event)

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
