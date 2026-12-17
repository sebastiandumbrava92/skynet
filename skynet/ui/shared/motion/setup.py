"""Snapshot setup helpers for the motion runtime."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QGraphicsOpacityEffect

from .intensity import intensity_profile
from .overlay import SnapshotOverlay


class RevealSetupMixin:
    """Create overlays and translate cell geometry for one reveal."""

    @staticmethod
    def _restore_mask(target, previous_mask):
        try:
            if previous_mask is not None and not previous_mask.isEmpty():
                target.setMask(previous_mask)
            else:
                target.clearMask()
        except RuntimeError:
            pass

    @staticmethod
    def _restore_target(entry):
        """Restore the live target after a reveal owns its source."""
        target = entry.target
        if target is not None:
            try:
                if entry.masked:
                    RevealSetupMixin._restore_mask(
                        target, entry.previous_mask)
                elif (entry.effect is not None
                      and target.graphicsEffect() is entry.effect):
                    target.setGraphicsEffect(None)
            except RuntimeError:
                pass
        entry.effect = None
        entry.masked = False
        entry.previous_mask = None

    @staticmethod
    def _apply_target_mask(target, region, previous_mask):
        """Hide only pixels owned by the overlay, including after growth."""
        visible = (previous_mask if previous_mask is not None
                   and not previous_mask.isEmpty() else QRegion(target.rect()))
        visible = visible.subtracted(region)
        target.setMask(visible if not visible.isEmpty() else QRegion(-2, -2, 1, 1))

    @staticmethod
    def _begin_target(slot, target, region):
        """Hide the source before the snapshot overlay takes over."""
        if slot == "append" or region is not None:
            # Hide only the area owned by the snapshot. Append reveals use the
            # changed lines; a clipped entrance uses the visible slice so the
            # rest of a tall widget stays readable while it scrolls.
            previous_mask = target.mask()
            RevealSetupMixin._apply_target_mask(target, region, previous_mask)
            return True, previous_mask, None
        effect = QGraphicsOpacityEffect(target)
        target.setGraphicsEffect(effect)
        effect.setOpacity(0.0)
        return False, None, effect

    def _build_overlay(self, spec, parent, pixmap, overlay_rect,
                       overlay_region, key, slot, cells, target, *, selected=None):
        """Create and configure the snapshot overlay for one reveal."""
        overlay = SnapshotOverlay(parent, pixmap, overlay_rect,
                                  mask_region=overlay_region)
        try:
            return self._configure_overlay(
                overlay, spec, parent, overlay_rect, key, slot, cells, target,
                selected or self._resolved.spec)
        except Exception:  # boundary: best-effort
            overlay.hide()
            overlay.deleteLater()
            raise

    def _configure_overlay(self, overlay, spec, parent, overlay_rect,
                           key, slot, cells, target, selected):
        extreme = self._resolved.intensity_level in ("max", "insane")
        intensity = self._resolved.intensity * selected.intensity
        overlay.set_intensity(intensity, extreme=extreme)
        overlay.set_highlight(self._highlight_for(key, slot))
        overlay.set_highlight_color(self._resolved.highlight_color)
        overlay.set_highlight_strength(self._resolved.highlight_strength)
        overlay.set_glyph_effect(
            self._resolved.glyph_effect, self._resolved.glyph_color)
        overlay.set_phase(spec.kind, 0.0)
        # Card entrances advance linearly; easing the local phase again makes
        # movement snap into place before its entrance has been seen.
        overlay.set_easing("linear" if cells else spec.easing)
        local_cells = (self._local_cells(cells, target, parent, overlay_rect)
                       if cells else [])
        if spec.kind in ("decode", "unscramble"):
            overlay.set_glyph_styles(self._glyph_styles(local_cells, target, overlay_rect))
        profile = intensity_profile(
            spec.kind, intensity, extreme=extreme)
        duration = self._duration(spec, profile)
        timing = self._char_timing(
            len(local_cells), duration, profile, selected, slot)
        if timing is not None:
            duration, stagger, enter = timing
            overlay.set_char_cells(
                local_cells, enter_ms=enter, stagger_ms=stagger)
            # The complete card-style schedule owns the animation duration;
            # every character must finish before the live source is restored.
            duration = overlay.reveal_duration_ms()
        start_offset = QPoint(0, 0)
        if timing is None and spec.kind in ("rise", "drop"):
            start_offset = QPoint(0, max(0, int(spec.distance_px * profile.distance_scale)))
            if spec.kind == "drop":
                start_offset.setY(-start_offset.y())
        elif timing is None and spec.kind == "slide":
            start_offset = QPoint(max(0, int(spec.distance_px * profile.distance_scale)), 0)
        overlay.set_offset(start_offset)
        return overlay, duration, timing, start_offset

    @staticmethod
    def _glyph_styles(local_cells, target, overlay_rect):
        """Retain rich-text font and color while drawing temporary glyphs."""
        view = target.parentWidget()
        if not callable(getattr(view, "cursorForPosition", None)):
            return []
        offset = overlay_rect.topLeft() - target.mapTo(view, QPoint(0, 0))
        styles = []
        for cell in local_cells:
            point = QPoint(round(cell.left() + offset.x() + 1),
                           round(cell.center().y() + offset.y()))
            cursor = view.cursorForPosition(point)
            fmt = cursor.charFormat()
            font = fmt.font().resolve(view.document().defaultFont())
            brush = fmt.foreground()
            pen = brush.color() if brush.style() != Qt.BrushStyle.NoBrush else None
            styles.append((font, pen))
        return styles

    @staticmethod
    def _cell_offset(cells, first_cell):
        """Find where the current reveal starts inside the full cell list."""
        target = QRectF(first_cell)
        for index, cell in enumerate(cells):
            if (abs(cell.x() - target.x()) < 0.6
                    and abs(cell.y() - target.y()) < 0.6
                    and abs(cell.width() - target.width()) < 0.6):
                return index
        return max(0, len(cells) - 1)

    @staticmethod
    def _local_cells(cells, target, parent, overlay_rect):
        """Translate viewport character cells into overlay coordinates."""
        try:
            origin = target.mapTo(parent, QPoint(0, 0))
        except RuntimeError:
            return []
        offset = overlay_rect.topLeft() - origin
        bounds = QRectF(0, 0, overlay_rect.width(), overlay_rect.height())
        local = []
        for cell in cells:
            rect = QRectF(cell).translated(-offset.x(), -offset.y())
            rect = rect.intersected(bounds)
            if not rect.isEmpty():
                local.append(rect)
        return local
