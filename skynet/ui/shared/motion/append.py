"""Append merging for the motion runtime.

A streaming delta keeps the reveal that is already running. This mixin owns the
snapshot re-capture and animation retiming needed to extend that reveal in place;
``MotionDirector`` keeps the public API and scheduling.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPoint,
    QRect,
    QRectF,
    QVariantAnimation,
)
from PySide6.QtGui import QRegion

from .intensity import intensity_profile
from .token import RevealMode

if TYPE_CHECKING:
    from PySide6.QtGui import QColor, QFont

    from .runtime import _RevealToken
    from .specs import ResolvedMotion

# Long final answers can exceed the old 1200 px cap. Falling back to a fresh
# overlay canceled the running reveal, so the highlight never reached the text
# that was still animating. Keep a higher bound for continuity; the physical
# pixel budget in the director still protects high-DPI captures.
_MERGE_REGION_LIMIT = 4000
# Keep the reveal close enough to the generation frontier to feel connected.
# Sustained backlog compresses future starts rather than skipping entrances.
_MAX_STREAM_LEAD_MS = 900.0


class AppendRevealMixin:
    """Extend an in-flight character reveal with newer cells."""

    _tokens: dict[object, _RevealToken]
    _resolved: ResolvedMotion

    if TYPE_CHECKING:
        def _capture_allowed(self, target, rect) -> bool: ...
        def _glyph_styles(
            self, local_cells, target, overlay_rect,
        ) -> list[tuple[QFont, QColor | None]]: ...
        def _restore_mask(self, target, previous_mask) -> None: ...
        def _apply_target_mask(self, target, region, previous_mask) -> None: ...
        def _flow_timing(self, count, profile, selected, slot) -> tuple | None: ...
        def _advance(self, entry: _RevealToken, start: QPoint, value: float) -> None: ...
        def _finish(self, key, entry: _RevealToken) -> None: ...

    def _extend_append(self, entry: _RevealToken, cells_all):
        """Reuse an in-flight reveal after a newer delta.

        A wrap moves earlier characters to new positions. Reusing their old
        rectangles would paint the new line with the previous line's progress,
        so every delta rebuilds the cell geometry from the current document and
        re-captures one snapshot. Character order is unchanged, so the reveal
        clock keeps its existing start times and only new characters join.
        """
        if (entry.overlay is None or not entry.char_mode or not cells_all
                or entry.capture_rect is None):
            return False
        target = entry.target
        overlay = entry.overlay
        if target is None:
            return False
        try:
            now_ms = time.monotonic() * 1000.0
            elapsed = now_ms - entry.started_ms
            if overlay.is_finished(elapsed):
                return False
            full_cells = [QRectF(cell) for cell in cells_all]
            reveal_cells = full_cells[entry.cell_offset:]
            clock = overlay._clock
            if clock is None or len(reveal_cells) < len(clock.starts):
                return False
            union = QRectF()
            for cell in reveal_cells:
                union = cell if union.isNull() else union.united(cell)
            capture = union.toAlignedRect().intersected(target.rect())
            if capture.isEmpty() or max(
                    capture.width(), capture.height()) > _MERGE_REGION_LIMIT:
                return False
            if not self._capture_allowed(target, capture):
                return False
            parent = target.parentWidget()
            if parent is None:
                return False
            key = self._key_for_entry(entry)
            source_mask = QRegion(entry.previous_mask) if entry.previous_mask is not None else None
            previous_mask = target.mask()
            target.clearMask()
            try:
                pixmap = target.grab(capture)
            finally:
                if self._tokens.get(key) is entry and entry.mode is RevealMode.ACTIVE:
                    target.setMask(previous_mask)
                elif not any(other.target is target for other in self._tokens.values()):
                    # grab() can deliver resize/hide events which cancel this
                    # reveal. Never reinstall a cancelled reveal's hidden area.
                    self._restore_mask(target, source_mask)
            if self._tokens.get(key) is not entry or entry.mode is not RevealMode.ACTIVE:
                return False
            if pixmap.isNull():
                return False
            origin = target.mapTo(parent, QPoint(0, 0))
            overlay_rect = QRect(
                origin.x() + capture.x(), origin.y() + capture.y(),
                capture.width(), capture.height())
            local_cells = [cell.translated(-capture.x(), -capture.y())
                           for cell in reveal_cells]
            # A wrapped append's bounding box can contain old words on its
            # first line. The snapshot paints only reveal cells, so its source
            # mask must use those same cells, never the entire capture box.
            region = QRegion()
            for cell in reveal_cells:
                region |= QRegion(cell.toAlignedRect())
            region &= QRegion(target.rect())
            overlay.rebase(pixmap, overlay_rect,
                           mask_region=region.translated(-capture.topLeft()))
            if self._tokens.get(key) is not entry:
                return False
            if entry.kind in ("decode", "unscramble"):
                overlay.set_glyph_styles(self._glyph_styles(local_cells, target, overlay_rect))
            selected = entry.spec or self._resolved.spec
            added = max(0, len(local_cells) - len(clock.starts))
            enter_ms = stagger_ms = None
            if added:
                extreme = self._resolved.intensity_level in ("max", "insane")
                profile = intensity_profile(
                    entry.kind,
                    self._resolved.intensity * selected.intensity,
                    extreme=extreme)
                pacing = self._flow_timing(
                    added, profile, selected, "append")
                if pacing is not None:
                    _span, stagger_ms, enter_ms = pacing
            overlay.set_cell_layout(
                local_cells, now_ms=elapsed,
                max_lead_ms=_MAX_STREAM_LEAD_MS, streaming=True,
                enter_ms=enter_ms, stagger_ms=stagger_ms)
            if self._tokens.get(key) is not entry:
                return False
            entry.origin = origin
            entry.capture_rect = capture
            entry.cells_target = full_cells
            total = max(elapsed + 1.0, overlay.reveal_duration_ms())
            overlay.set_elapsed(elapsed)
            self._restart_reveal_animation(entry, elapsed, total)
            if self._tokens.get(key) is not entry:
                return False
            entry.mask_region = region
            self._apply_target_mask(target, region, entry.previous_mask)
            return True
        except (RuntimeError, AttributeError, TypeError):
            return False

    def _restart_reveal_animation(self, entry: _RevealToken,
                                  elapsed_ms, total_ms):
        old = entry.animation
        if old is not None:
            try:
                old.stop()
                old.deleteLater()
            except RuntimeError:
                pass
        total = max(float(elapsed_ms) + 1.0, float(total_ms))
        progress = max(0.0, min(1.0, float(elapsed_ms) / total))
        animation = QVariantAnimation(cast("QObject", self))
        animation.setStartValue(progress)
        animation.setEndValue(1.0)
        animation.setDuration(max(1, int(total - elapsed_ms)))
        animation.setEasingCurve(QEasingCurve.Type.Linear)
        animation.valueChanged.connect(
            lambda value, entry=entry: self._advance(
                entry, QPoint(0, 0), float(value)))
        animation.finished.connect(
            lambda entry=entry: self._finish(
                self._key_for_entry(entry), entry))
        entry.animation = animation
        entry.total_ms = total
        animation.start()

    def _key_for_entry(self, entry):
        for key, value in self._tokens.items():
            if value is entry:
                return key
        return id(entry)
