"""Small snapshot overlay used by motion reveals."""

from __future__ import annotations

from bisect import bisect_right
from math import hypot, pi, sin

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import QWidget

from skynet.settings import (
    GLOW_COLOR,
    GRADIENT_COLOR,
    GlyphEffect,
    normalize_glyph_effect,
    normalize_motion_color,
)
from skynet.ui.shared.theme import color

from .character import (
    CHAR_ENTER_MS,
    CHAR_INTERVAL_MS,
    DECODE_GLYPHS,
    character_opacity,
    character_progress,
    scramble_beat,
    scramble_glyph,
    transform_character,
)
from .colors import motion_qcolor
from .easing import easing_value
from .glyph_paint import GlyphLayers, build_glyph_layers, gradient_color
from .highlight_paint import paint_character_highlights, paint_highlight
from .intensity import intensity_profile
from .timeline import RevealClock

_CHAR_ENTER_MS = CHAR_ENTER_MS
_CHAR_STAGGER_MS = CHAR_INTERVAL_MS
# Below this many cells, per-cell painting is cheap enough that a settled
# prefix pixmap would cost more memory than it saves.
_PREFIX_MIN_CELLS = 48


def _opaque_background(pixmap):
    """Return whether a snapshot contains an opaque surface behind the text.

    Code blocks and similarly styled widgets paint a filled background into the
    snapshot. Highlights drawn behind that snapshot would be completely hidden,
    so those targets need the light composited over the copy instead.
    """
    if pixmap.isNull():
        return False
    image = pixmap.toImage()
    width = max(1, image.width())
    height = max(1, image.height())
    for x, y in ((0, 0), (width - 1, 0), (0, height - 1),
                 (width - 1, height - 1), (width // 2, 0),
                 (width // 2, height - 1)):
        if image.pixelColor(x, y).alpha() > 0:
            return True
    # Text-only snapshots have transparent gutters and roughly 30% glyph
    # coverage. Filled surfaces (code blocks, table cells, quote panels) cross
    # a much larger share of the sampled grid.
    step = max(1, min(width, height) // 8)
    samples = covered = 0
    for y in range(0, height, step):
        for x in range(0, width, step):
            samples += 1
            if image.pixelColor(x, y).alpha() > 0:
                covered += 1
    return samples > 0 and covered / samples > 0.55


class _CellMetrics:
    """Center the card's glyph transform on a captured text-layout cell."""

    def __init__(self, height):
        self._height = height

    def ascent(self):
        return self._height / 2

    def descent(self):
        return self._height / 2

    def height(self):
        return max(1, round(self._height))


class SnapshotOverlay(QWidget):
    """Paint a snapshot above a widget without taking input."""

    def __init__(self, parent, pixmap: QPixmap, rect: QRect, mask_region=None):
        super().__init__(parent)
        self._pixmap = pixmap
        self._opaque_background = _opaque_background(pixmap)
        self._opacity = 1.0
        self._progress = 1.0
        self._kind = "fade"
        self._easing = "linear"
        self._offset = QPoint(0, 0)
        self._rect = QRect(rect)
        self._mask_rect = mask_region.boundingRect() if (
            mask_region is not None and not mask_region.isEmpty()) else None
        self._cells: list[QRectF] = []
        self._glyph_styles: list[tuple[QFont, QColor | None]] = []
        self._char_enter_ms = _CHAR_ENTER_MS
        self._char_stagger_ms = _CHAR_STAGGER_MS
        self._clock: RevealClock | None = None
        self._elapsed_ms = 0.0
        self._intensity = 1.0
        self._extreme = False
        self._highlight = "none"
        self._highlight_color_input = "accent"
        self._highlight_color = QColor(color("accent"))
        self._highlight_gradient = False
        self._highlight_glow = False
        self._highlight_strength = 1.0
        self._glyph_effect = GlyphEffect.NONE.value
        self._glyph_color_input = "accent"
        self._glyph_color = QColor(color("accent"))
        self._glyph_layers: GlyphLayers | None = None
        self._prefix_region: QRegion | None = None
        self._prefix_settled = 0
        self._profile = intensity_profile("fade", self._intensity)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(self._rect)
        if mask_region is not None and not mask_region.isEmpty():
            self.setMask(mask_region)
        self.show()
        self.raise_()

    def set_offset(self, offset):
        self._offset = QPoint(offset)
        self.setGeometry(self._rect.translated(self._offset))

    def set_highlight(self, highlight):
        self._highlight = str(highlight or "none")

    def _apply_highlight_color(self):
        normalized = self._highlight_color_input
        self._highlight_gradient = normalized == GRADIENT_COLOR
        self._highlight_glow = normalized == GLOW_COLOR
        anchor = "accent" if (
            self._highlight_gradient or self._highlight_glow) else normalized
        self._highlight_color = motion_qcolor(anchor)

    def set_highlight_color(self, highlight_color):
        self._highlight_color_input = normalize_motion_color(highlight_color)
        self._apply_highlight_color()

    def set_highlight_strength(self, strength):
        try:
            value = float(strength)
        except (TypeError, ValueError):
            value = 1.0
        self._highlight_strength = max(0.0, min(1.0, value))

    def set_glyph_effect(self, effect, glyph_color=None):
        self._glyph_effect = normalize_glyph_effect(effect)
        if glyph_color is not None:
            self._glyph_color_input = normalize_motion_color(glyph_color)
        self._glyph_color = motion_qcolor(self._glyph_color_input)
        self._glyph_layers = None
        self.update()

    def refresh_theme(self):
        """Resolve theme-symbolic colors again after a palette change."""
        self._apply_highlight_color()
        self._glyph_color = motion_qcolor(self._glyph_color_input)
        self._glyph_layers = None
        self.update()

    def _ensure_glyph_layers(self):
        if self._glyph_layers is None and self._glyph_effect != GlyphEffect.NONE.value:
            self._glyph_layers = build_glyph_layers(
                self._pixmap, self._glyph_effect, self._glyph_color,
                self._cells or None)
        return self._glyph_layers

    def _glyph_mask(self):
        if self._glyph_effect == GlyphEffect.NONE.value or not self._cells:
            return None
        layers = self._ensure_glyph_layers()
        return layers.mask if layers is not None else None

    def set_intensity(self, intensity, *, extreme=False):
        """Recompute this reveal's intensity-dependent parameters."""
        try:
            self._intensity = max(0.1, float(intensity))
        except (TypeError, ValueError):
            self._intensity = 1.0
        self._extreme = bool(extreme)
        self._refresh_profile()

    def _refresh_profile(self):
        self._profile = intensity_profile(
            self._kind, self._intensity, extreme=self._extreme)

    def set_char_cells(self, cells, *, enter_ms=_CHAR_ENTER_MS,
                       stagger_ms=_CHAR_STAGGER_MS, start_ms=0.0):
        """Animate the snapshot one character cell at a time."""
        self._cells = [QRectF(cell) for cell in (cells or ())]
        self._glyph_layers = None
        self._char_enter_ms = max(1.0, float(enter_ms))
        self._char_stagger_ms = max(0.0, float(stagger_ms))
        self._clock = RevealClock(
            enter_ms=self._char_enter_ms, cadence_ms=self._char_stagger_ms)
        self._clock.append(
            len(self._cells), now_ms=float(start_ms))
        self._elapsed_ms = float(start_ms)
        self._reset_prefix()
        self.update()

    def set_cell_layout(self, cells, *, now_ms=0.0, max_lead_ms=None,
                        streaming=False, enter_ms=None, stagger_ms=None):
        """Replace all cell geometry after a reflow and extend the clock.

        Character order is stable across a wrap, so the clock keeps the start
        time of every already-scheduled character and only new characters are
        appended. The caller captures a fresh snapshot so no stale cell rect
        can paint text from the new layout.
        """
        old_count = len(self._cells)
        new_cells = [QRectF(cell) for cell in (cells or ())]
        added = max(0, len(new_cells) - old_count)
        if max_lead_ms is not None:
            self._clock.compress(float(now_ms), float(max_lead_ms))
        # The card runs one continuous cadence across line wraps. Reflow
        # changes positions, never inserts pauses into that cadence.
        self._clock.breaks = set()
        if added:
            if streaming:
                # Spread the batch across the cadence chosen by the pacing
                # layer. Do not pull already-scheduled cells forward: that
                # makes a fast burst pop in instead of sweeping.
                self._clock.append(
                    added, now_ms=float(now_ms),
                    enter_ms=enter_ms, cadence_ms=stagger_ms, catchup=False)
            else:
                self._clock.append(added, now_ms=float(now_ms))
        elif len(new_cells) < old_count:
            # Markdown syntax can collapse rendering cells when a fence or
            # emphasis marker closes. Do not keep scheduling cells that no
            # longer exist; that would extend the reveal past its last glyph.
            self._clock.truncate(len(new_cells))
        self._cells = new_cells
        self._glyph_layers = None
        self._reset_prefix()
        self.update()

    def set_elapsed(self, elapsed_ms):
        """Advance a character reveal using real elapsed milliseconds."""
        self._elapsed_ms = max(0.0, float(elapsed_ms))
        if self._clock is not None:
            duration = max(0.001, self._clock.duration_ms())
            self._progress = max(0.0, min(1.0, self._elapsed_ms / duration))
        self.update()

    def is_finished(self, elapsed_ms=None):
        if self._clock is None:
            return True
        if elapsed_ms is None:
            elapsed_ms = self._elapsed_ms
        return self._clock.finished(float(elapsed_ms))

    def reveal_duration_ms(self):
        return self._clock.duration_ms() if self._clock is not None else 0.0

    def rebase(self, pixmap, rect, *, mask_region=None):
        """Replace the snapshot and geometry without resetting the clock.

        Live deltas extend a reveal by re-capturing the union of the old and new
        regions. Updating the overlay in place keeps already-visible characters
        continuous across that geometry change.
        """
        self._pixmap = pixmap
        self._opaque_background = _opaque_background(pixmap)
        self._rect = QRect(rect)
        self._mask_rect = mask_region.boundingRect() if (
            mask_region is not None and not mask_region.isEmpty()) else None
        self.setGeometry(self._rect.translated(self._offset))
        if mask_region is not None and not mask_region.isEmpty():
            self.setMask(mask_region)
        else:
            self.clearMask()
        self._glyph_layers = None
        self._reset_prefix()
        self.update()

    def shift_origin(self, dx, dy):
        """Follow a parent layout move without restarting the reveal."""
        if not dx and not dy:
            return
        self._rect = self._rect.translated(int(dx), int(dy))
        self.setGeometry(self._rect.translated(self._offset))

    def set_phase(self, kind, progress):
        self._kind = str(kind or "fade")
        self._progress = max(0.0, min(1.0, float(progress)))
        if self._clock is not None:
            self._elapsed_ms = self._progress * self._clock.duration_ms()
        self._refresh_profile()
        self._reset_prefix()
        self.update()

    def set_easing(self, easing):
        self._easing = str(easing)

    def _cell_progress(self, index, progress, elapsed_ms=None):
        if self._clock is not None:
            if elapsed_ms is None:
                elapsed_ms = self._elapsed_ms
            return easing_value(
                self._easing, self._clock.progress(index, elapsed_ms))
        total = (self._char_stagger_ms * (len(self._cells) - 1)
                 + self._char_enter_ms)
        elapsed = progress * total
        return max(0.0, min(
            1.0, (elapsed - index * self._char_stagger_ms) / self._char_enter_ms))

    def _reset_prefix(self):
        self._prefix_region = None
        self._prefix_settled = 0

    @property
    def _uses_prefix(self):
        return self._clock is not None and len(self._cells) >= _PREFIX_MIN_CELLS

    def _settled_count(self, elapsed_ms):
        """Return the number of cells that have completed their entrance."""
        if self._clock is None:
            return 0
        threshold = float(elapsed_ms) - self._clock.enter_ms
        # Floats from start + enter - enter can land a hair below the final
        # scheduled start; treat that cell as settled at the endpoint.
        return min(len(self._cells), bisect_right(
            self._clock.starts, threshold + 1e-6))

    def _ensure_prefix(self, elapsed_ms):
        """Return a cached clip region covering completed cells.

        Completed cells are identical to the snapshot at progress 1, so they
        can be drawn with one clipped pixmap blit instead of one draw call per
        cell. The region grows only as cells settle and is reset when a reflow
        or rebase changes the captured geometry.
        """
        settled = self._settled_count(elapsed_ms)
        if settled <= 0:
            return None
        if self._prefix_region is None:
            self._prefix_region = QRegion()
            self._prefix_settled = 0
        if settled > self._prefix_settled:
            bounds = QRectF(self.rect())
            region = self._prefix_region
            for index in range(self._prefix_settled, settled):
                rect = QRectF(self._cells[index]).intersected(bounds)
                if not rect.isEmpty():
                    region = region.united(QRegion(rect.toAlignedRect()))
            self._prefix_region = region
            self._prefix_settled = settled
        return self._prefix_region

    def _paint_cells(self, painter, kind, progress):
        elapsed = self._elapsed_ms
        if self._clock is not None:
            started = min(len(self._cells), self._clock.started_count(elapsed))
        else:
            started = len(self._cells)
        settled = 0
        if self._uses_prefix:
            region = self._ensure_prefix(elapsed)
            if region is not None and not region.isEmpty():
                painter.save()
                painter.setClipRegion(region)
                painter.drawPixmap(self.rect(), self._pixmap)
                painter.restore()
            settled = self._prefix_settled
        end = started
        if kind == "unscramble":
            end = min(self._unscramble_step(), len(self._cells))
        for index in range(settled, end):
            value = self._cell_progress(index, progress)
            if value > 0.0 or kind == "unscramble":
                self._paint_cell(painter, self._cells[index], value, kind, index)

    def _paint_cell(self, painter, cell, progress, kind, index):
        rect = QRectF(cell).intersected(QRectF(self.rect()))
        if rect.isEmpty():
            return
        ratio = self._pixmap.devicePixelRatio()
        if kind == "unscramble":
            step = self._unscramble_step()
            if index >= min(len(self._cells), step):
                return
            # A started cell is still entering. Stream batches schedule all
            # starts within 40 ms; locking at start erased the scrambling
            # before the next rendered batch, despite a longer entrance.
            locked = (self._settled_count(self._elapsed_ms)
                      if self._clock is not None else max(0, step - self._profile.scramble_lag))
            if index >= locked:
                self._paint_scrambled_cell(painter, rect, index, ratio)
                return
        source = QRectF(
            rect.x() * ratio, rect.y() * ratio,
            rect.width() * ratio, rect.height() * ratio)
        target = QRectF(rect)
        motion = character_progress(kind, progress)
        alpha = character_opacity(kind, progress)
        if kind == "glitch":
            step = min(1.0, max(0.0, int(progress * 3.0 + 0.5) / 3.0))
            if step < 1.0:
                strips = max(3, min(5, self._profile.strip_count // 2))
                strip_h = max(1.0, rect.height() / strips)
                shift = self._profile.shift_px * 0.45 * (1.0 - step)
                painter.save()
                painter.setOpacity(alpha)
                for strip in range(strips):
                    offset = shift if (index + strip) % 2 else -shift
                    target_strip = QRectF(
                        rect.x() + offset, rect.top() + strip * strip_h,
                        rect.width(), strip_h)
                    source_strip = QRectF(
                        source.x(), source.y() + strip * source.height() / strips,
                        source.width(), source.height() / strips)
                    painter.drawPixmap(target_strip, self._pixmap, source_strip)
                painter.restore()
                return
        if kind in ("wipe", "scanline"):
            fraction = max(0.001, motion)
            if kind == "wipe":
                target.setWidth(rect.width() * fraction)
                source.setWidth(source.width() * fraction)
            else:
                target.setHeight(rect.height() * fraction)
                source.setHeight(source.height() * fraction)
        painter.save()
        painter.setOpacity(alpha)
        self._transform_cell(painter, rect, motion, kind, index, self._profile)
        if kind == "decode" and progress < self._profile.glyph_hold:
            churn = int(self._elapsed_ms / 1000.0 * 40 * self._profile.churn)
            char = DECODE_GLYPHS[(index * 7 + churn) % len(DECODE_GLYPHS)]
            self._draw_scrambled_glyph(painter, rect, char, index)
            painter.restore()
            return
        self._draw_glyph_glow(painter, target, source, progress)
        painter.drawPixmap(target, self._pixmap, source)
        self._draw_glyph_tint(painter, target, source, progress)
        if kind == "shimmer" and progress < 1.0:
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_SourceAtop)
            painter.fillRect(
                target, self._sweep_color(int(70 * (1.0 - progress))))
        painter.restore()

    @staticmethod
    def _glyph_fade(progress):
        return max(0.0, min(1.0, (1.0 - float(progress)) * 1.25))

    def _draw_glyph_glow(self, painter, target, source, progress):
        layers = self._glyph_layers
        if layers is None or layers.glow is None:
            return
        fade = self._glyph_fade(progress)
        if fade <= 0.0:
            return
        painter.save()
        painter.setOpacity(painter.opacity() * 0.45 * fade)
        painter.drawImage(
            QRectF(target).adjusted(-2, -2, 2, 2), layers.glow, source)
        painter.restore()

    def _draw_glyph_tint(self, painter, target, source, progress):
        layers = self._glyph_layers
        if layers is None or layers.tint is None:
            return
        fade = self._glyph_fade(progress)
        if fade <= 0.0:
            return
        painter.save()
        painter.setOpacity(painter.opacity() * fade)
        painter.drawImage(target, layers.tint, source)
        painter.restore()

    def _unscramble_step(self):
        lag = self._profile.scramble_lag
        if self._clock is not None:
            # Cells start in order; the newest ``lag`` cells stay scrambled
            # while the ones before them are locked into their real glyphs.
            return min(len(self._cells), self._clock.started_count(
                self._elapsed_ms) + lag)
        total = len(self._cells) + lag
        return int(self._progress * total)

    def set_glyph_styles(self, styles):
        self._glyph_styles = list(styles)

    def _draw_scrambled_glyph(self, painter, rect, char, index):
        # Draw a glyph, as the card does, rather than shuffling rectangular
        # slices of unrelated words (which looked like a broken texture).
        font, pen = (self._glyph_styles[index] if index < len(self._glyph_styles)
                     else (self.font(), None))
        base = pen if pen is not None else QColor(color("text"))
        if self._glyph_effect != GlyphEffect.NONE.value:
            fraction = rect.left() / max(1.0, float(self.width()))
            if self._glyph_effect == GlyphEffect.GRADIENT.value:
                base = gradient_color(fraction, self._glyph_color)
            else:
                blended = QColor(base)
                tint = QColor(self._glyph_color)
                blended.setRed((blended.red() + tint.red()) // 2)
                blended.setGreen((blended.green() + tint.green()) // 2)
                blended.setBlue((blended.blue() + tint.blue()) // 2)
                base = blended
        painter.setFont(font)
        painter.setPen(base)
        metrics = painter.fontMetrics()
        baseline = rect.center().y() + (metrics.ascent() - metrics.descent()) / 2
        painter.drawText(QPointF(rect.left(), baseline), char)

    def _paint_scrambled_cell(self, painter, rect, index, ratio):
        beat = scramble_beat(index, self._elapsed_ms, self._profile.churn)
        char = scramble_glyph(index, beat)
        painter.save()
        painter.setOpacity(0.78)
        self._transform_cell(painter, rect, 1.0, "unscramble", index, self._profile)
        self._draw_scrambled_glyph(painter, rect, char, index)
        painter.restore()

    @staticmethod
    def _transform_cell(painter, rect, progress, kind, index, profile):
        if kind in ("wipe", "scanline"):
            # Snapshot source cropping above already implements the card clip.
            return
        transform_character(
            painter, rect.left(), rect.center().y(), rect.width(), kind,
            progress, index, _CellMetrics(rect.height()), profile)

    def paintEvent(self, _event):
        if self._pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        kind = self._kind
        progress = self._progress
        if progress >= 1.0:
            painter.drawPixmap(self.rect(), self._pixmap)
            return
        self._ensure_glyph_layers()
        if self._cells:
            # Light sits behind transparent text snapshots, matching the card
            # preview. Opaque snapshots (code blocks and filled surfaces)
            # would hide a rear layer completely, so composite the highlight
            # over those. Paint per line so a long line cannot be skipped by
            # another line's frontier.
            if self._opaque_background:
                self._paint_cells(painter, kind, progress)
                self._paint_highlights(painter, kind, progress)
            else:
                self._paint_highlights(painter, kind, progress)
                self._paint_cells(painter, kind, progress)
            if kind == "shimmer":
                self._paint_shimmer_band(painter, progress)
            return
        if kind in ("pop", "ink", "bloom", "fold"):
            deltas = {"pop": 0.04, "ink": 0.015, "bloom": 0.18, "fold": 0.18}
            delta = deltas[kind] * self._profile.scale_delta
            scale = 1.0 - (1.0 - progress) * delta
            scale += sin(progress * pi) * self._profile.overshoot
            source = QRectF(self._mask_rect) if self._mask_rect is not None else QRectF(self.rect())
            center = source.center()
            width = max(1.0, source.width() * scale)
            height = max(1.0, source.height() * scale)
            target = QRectF(
                center.x() - width / 2,
                center.y() - height / 2,
                width, height)
            painter.setOpacity(progress)
            ratio = self._pixmap.devicePixelRatio()
            pixels = QRectF(source.x() * ratio, source.y() * ratio,
                            source.width() * ratio, source.height() * ratio)
            painter.drawPixmap(target, self._pixmap, pixels)
        elif kind in ("wipe", "scanline", "type"):
            if kind == "scanline":
                clip = QRectF(0, 0, self.width(), self.height() * progress)
            elif kind == "type":
                # Read across each row before advancing to the next row.
                region = self.mask()
                rows = sorted(region, key=lambda rect: (rect.top(), rect.left())) if region else [self.rect()]
                remaining = sum(rect.width() for rect in rows) * progress
                path = QPainterPath()
                for rect in rows:
                    width = min(rect.width(), max(0.0, remaining))
                    path.addRect(QRectF(rect.x(), rect.y(), width, rect.height()))
                    remaining -= rect.width()
                painter.setClipPath(path)
                clip = None
            else:
                clip = QRectF(0, 0, self.width() * progress, self.height())
            if clip is not None:
                painter.setClipRect(clip)
            painter.drawPixmap(self.rect(), self._pixmap)
            if kind == "scanline" and progress < 1.0:
                painter.setClipping(False)
                painter.setPen(self._sweep_color(self._profile.sweep_alpha))
                y = int(self.height() * progress)
                painter.drawLine(0, y, self.width(), y)
        elif kind == "unscramble":
            self._paint_unscramble(painter, progress)
        elif kind == "converge":
            self._paint_converge(painter, progress)
        elif kind == "vortex":
            radius = hypot(self.width(), self.height()) * progress / 2.0
            path = QPainterPath()
            path.addEllipse(
                QRectF(self.width() / 2 - radius, self.height() / 2 - radius,
                       radius * 2, radius * 2))
            painter.setClipPath(path)
            painter.drawPixmap(self.rect(), self._pixmap)
        elif kind in ("glitch", "decode"):
            painter.setOpacity(0.35 + 0.65 * progress)
            strips = self._profile.strip_count
            shift = int((1.0 - progress) * self._profile.shift_px)
            for index in range(strips):
                top = index * self.height() / strips
                height = self.height() / strips
                offset = shift if index % 2 else -shift
                painter.drawPixmap(
                    QRectF(offset, top, self.width(), height),
                    self._pixmap,
                    QRectF(0, top * self._pixmap.devicePixelRatio(),
                           self._pixmap.width(), height * self._pixmap.devicePixelRatio()))
        elif kind == "shimmer":
            self._paint_shimmer(painter, progress)
        else:
            painter.setOpacity(progress)
            painter.drawPixmap(self.rect(), self._pixmap)
        self._paint_highlights(painter, kind, progress)

    def _highlight_reveal(self, progress):
        """Map the newest generated character to the highlight frontier.

        Cell entry takes real time per character, so using raw animation
        progress would let a short chunk's highlight race ahead of its text.
        Tracking the cells keeps the comet peak on the character that is
        currently arriving.
        """
        if not self._cells:
            return progress
        width = max(1.0, float(self.width()))
        if self._kind == "unscramble":
            # Unscramble unlocks whole cells in reading order rather than
            # fading each cell, so the frontier is the newest unlocked cell.
            step = min(len(self._cells), self._unscramble_step())
            if step <= 0:
                return 0.0
            return max(0.0, min(
                1.0, self._cells[step - 1].right() / width))
        elapsed_ms = self._elapsed_ms
        if (self._clock is not None
                and abs(float(progress) - self._progress) > 1e-9):
            elapsed_ms = float(progress) * self._clock.duration_ms()
        if self._clock is not None:
            # Starts are ordered, so the newest entering cell is the last one
            # at or before the elapsed time. This keeps the query O(log n)
            # instead of scanning the whole response on every frame.
            index = min(
                self._clock.started_count(elapsed_ms), len(self._cells)) - 1
            while index >= 0:
                value = self._cell_progress(index, progress, elapsed_ms)
                if value > 0.0:
                    cell = self._cells[index]
                    frontier = cell.left() + cell.width() * min(1.0, value)
                    return max(0.0, min(1.0, frontier / width))
                index -= 1
            return 0.0
        frontier = 0.0
        started = False
        for index, cell in enumerate(self._cells):
            value = self._cell_progress(index, progress, elapsed_ms)
            if value <= 0.0:
                break
            started = True
            frontier = cell.left() + cell.width() * min(1.0, value)
        if not started:
            return 0.0
        return max(0.0, min(1.0, frontier / width))

    def _highlight_rects(self, kind, progress):
        """Return one highlight rect and local frontier per text line.

        A single horizontal frontier across the overlay skips longer lines:
        line two can extend past the newest cell on line one. Grouping by line
        keeps every line's own left-to-right frontier.
        """
        if not self._cells:
            return []
        unscramble_end = (
            min(len(self._cells), self._unscramble_step())
            if kind == "unscramble" else None)
        lines = []
        for index, cell in enumerate(self._cells):
            rect = QRectF(cell)
            for line in lines:
                bounds = line[0]
                overlap = min(bounds.bottom(), rect.bottom()) - max(
                    bounds.top(), rect.top())
                if overlap >= 0.5 * min(bounds.height(), rect.height()):
                    line[0] = bounds.united(rect)
                    line[1].append((index, rect))
                    break
            else:
                lines.append([rect, [(index, rect)]])
        rects = []
        for bounds, items in lines:
            frontier = None
            for index, cell in items:
                if unscramble_end is not None:
                    if index >= unscramble_end:
                        break
                    frontier = cell.right()
                    continue
                if (self._clock is not None
                        and index >= len(self._clock.starts)):
                    # Clock.progress() treats out-of-range cells as finished.
                    # For a highlight frontier, an unscheduled cell must not
                    # drag the light ahead of the arrival order.
                    value = 0.0
                else:
                    value = self._cell_progress(
                        index, progress, self._elapsed_ms)
                if value > 0.0:
                    frontier = cell.left() + cell.width() * min(1.0, value)
            if frontier is None:
                continue
            reveal = max(0.0, min(
                1.0, (frontier - bounds.left()) / max(1.0, bounds.width())))
            rects.append((bounds, reveal))
        return rects

    def _paint_highlights(self, painter, kind, progress):
        if self._highlight == "none" or self._highlight_strength <= 0.0:
            return
        if not self._cells:
            self._paint_highlight_rect(
                painter, QRectF(self.rect()), progress,
                self._highlight_reveal(progress), glyph_mask=self._glyph_mask())
            return
        if self._clock is not None:
            paint_character_highlights(
                painter, self._cells, self._clock, self._elapsed_ms,
                self._highlight, self._intensity,
                strength=self._highlight_strength, extreme=self._extreme,
                color=self._highlight_color, gradient=self._highlight_gradient,
                glow=self._highlight_glow)
            return
        for rect, reveal in self._highlight_rects(kind, progress):
            self._paint_highlight_rect(painter, rect, progress, reveal)

    def _paint_highlight_rect(self, painter, rect, progress, reveal, *,
                              glyph_mask=None):
        # Cap each line to the part already generated so the highlight fades
        # in with the text rather than over the whole line at once.
        paint_highlight(
            painter, rect, self._highlight, progress,
            self._intensity * self._highlight_strength, extreme=self._extreme,
            color=self._highlight_color,
            reveal=reveal,
            glyph_mask=glyph_mask,
            gradient=self._highlight_gradient,
            glow=self._highlight_glow)

    def _paint_shimmer(self, painter, progress):
        painter.setOpacity(progress)
        painter.drawPixmap(self.rect(), self._pixmap)
        self._paint_shimmer_band(painter, progress)

    def _paint_shimmer_band(self, painter, progress):
        alpha = int(self._profile.band_alpha * (1.0 - progress))
        painter.save()
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceAtop)
        band = QLinearGradient(
            self.width() * (progress - 0.10), 0,
            self.width() * (progress + 0.10), 0)
        band.setColorAt(0.0, self._sweep_color(0))
        band.setColorAt(0.5, self._sweep_color(alpha))
        band.setColorAt(1.0, self._sweep_color(0))
        painter.fillRect(self.rect(), band)
        if self._profile.echo:
            echo = QLinearGradient(
                self.width() * (progress + 0.2), 0,
                self.width() * (progress + 0.55), 0)
            echo.setColorAt(0.0, self._sweep_color(0))
            echo.setColorAt(0.5, self._sweep_color(
                int(self._profile.band_alpha * 0.45 * (1.0 - progress))))
            echo.setColorAt(1.0, self._sweep_color(0))
            painter.fillRect(self.rect(), echo)
        painter.restore()

    @staticmethod
    def _sweep_color(alpha):
        """Return the theme accent at ``alpha`` for light-effect sweeps.

        Hardcoded white disappears on the light theme. The accent is the
        theme's own contrast color, so the same effect remains visible on
        both palettes.
        """
        value = QColor(color("accent"))
        value.setAlpha(max(0, min(255, int(alpha))))
        return value

    def _paint_converge(self, painter, progress):
        """Converge a grid of displaced snapshot fragments into place."""
        ratio = self._pixmap.devicePixelRatio()
        columns = max(6, min(12, self.width() // 24))
        rows = max(3, min(8, self.height() // 14))
        tile_width = self.width() / columns
        tile_height = self.height() / rows
        scatter = (1.0 - progress) ** 2
        painter.setOpacity(0.45 + 0.55 * progress)
        for row in range(rows):
            top = row * tile_height
            height = min(tile_height, self.height() - top)
            if height <= 0:
                continue
            for column in range(columns):
                left = column * tile_width
                width = min(tile_width, self.width() - left)
                if width <= 0:
                    continue
                seed = row * 31 + column * 17
                dx = ((seed % 23) - 11) * 1.4 * scatter * self._profile.distance_scale
                dy = ((seed % 11) - 5) * 0.9 * scatter * self._profile.distance_scale
                painter.drawPixmap(
                    QRectF(left + dx, top + dy, width, height),
                    self._pixmap,
                    QRectF(left * ratio, top * ratio,
                           width * ratio, height * ratio))

    def _paint_unscramble(self, painter, progress):
        """Resolve snapshot fragments left to right through scrambled stand-ins."""
        ratio = self._pixmap.devicePixelRatio()
        columns = max(4, min(14, self.width() // 18))
        rows = max(2, min(10, self.height() // 18))
        tile_width = self.width() / columns
        tile_height = self.height() / rows
        lag = self._profile.scramble_lag
        step = int(progress * (columns + lag))
        visible = min(columns, step)
        locked = max(0, step - lag)
        beat = int(progress * 28 * self._profile.churn)
        painter.setOpacity(1.0)
        for row in range(rows):
            top = row * tile_height
            height = min(tile_height, self.height() - top)
            if height <= 0:
                continue
            for column in range(columns):
                if column >= visible:
                    break
                left = column * tile_width
                width = min(tile_width, self.width() - left)
                if width <= 0:
                    continue
                target = QRectF(left, top, width, height)
                source = target
                if column >= locked:
                    seed = row * 37 + column * 19 + beat * 11
                    source_column = seed % columns
                    source_row = (seed // columns + row) % rows
                    source = QRectF(
                        source_column * tile_width,
                        source_row * tile_height,
                        min(tile_width,
                            self.width() - source_column * tile_width),
                        min(tile_height,
                            self.height() - source_row * tile_height))
                    if source.isEmpty():
                        source = target
                painter.save()
                painter.setClipRect(target)
                painter.drawPixmap(
                    QRectF(target.topLeft(), source.size()),
                    self._pixmap,
                    QRectF(source.x() * ratio, source.y() * ratio,
                           source.width() * ratio, source.height() * ratio))
                painter.restore()
