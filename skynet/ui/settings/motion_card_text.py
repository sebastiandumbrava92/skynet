"""Character-level preview layer for motion cards."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
)
from PySide6.QtWidgets import QWidget

from skynet.settings import (
    GLOW_COLOR,
    GRADIENT_COLOR,
    GlyphEffect,
    normalize_glyph_color,
    normalize_glyph_effect,
    normalize_motion_color,
)
from skynet.ui.shared.motion.character import (
    CHAR_ENTER_MS as _CHAR_ENTER_MS,
)
from skynet.ui.shared.motion.character import (
    CHAR_INTERVAL_MS as _CHAR_INTERVAL_MS,
)
from skynet.ui.shared.motion.character import (
    DECODE_GLYPHS as _DECODE_GLYPHS,
)
from skynet.ui.shared.motion.character import (
    character_opacity,
    character_progress,
    scramble_beat,
    scramble_glyph,
    transform_character,
)
from skynet.ui.shared.motion.colors import motion_qcolor
from skynet.ui.shared.motion.glyph_paint import gradient_color
from skynet.ui.shared.motion.highlight_paint import paint_character_highlights
from skynet.ui.shared.motion.intensity import intensity_profile
from skynet.ui.shared.motion.timeline import RevealClock, plan_bulk
from skynet.ui.shared.theme import color

_GENERATION_HOLD_MS = 650
_GENERATION_TICK_MS = 16

class _MotionCardText(QWidget):
    """Transparent text layer that previews generated copy character by character."""

    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._preview_kind = None
        self._preview_highlight = None
        self._preview_loop = True
        self._intensity = 1.0
        self._extreme = False
        self._highlight_color_input = normalize_motion_color("accent")
        self._highlight_color = QColor(color("accent"))
        self._highlight_gradient = False
        self._highlight_glow = False
        self._highlight_strength = 1.0
        self._glyph_effect = GlyphEffect.NONE.value
        self._glyph_color_input = normalize_glyph_color("accent")
        self._glyph_color = QColor(color("accent"))
        self._motion_kind = "fade"
        self._enter_ms = _CHAR_ENTER_MS
        self._stagger_ms = _CHAR_INTERVAL_MS
        self._bulk_span_ms = 700
        self._started = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(_GENERATION_TICK_MS)
        self._timer.timeout.connect(self._tick)

    def start_generation(self, kind, *, loop=True, intensity=1.0, extreme=False,
                         color=None, glyph_effect="none", glyph_color=None,
                         enter_ms=None, stagger_ms=None, bulk_span_ms=None):
        if not self.isVisible():
            return
        self._preview_kind = str(kind or "fade")
        self._preview_highlight = None
        self._preview_loop = bool(loop)
        self._motion_kind = self._preview_kind
        self._enter_ms = max(1.0, float(enter_ms or _CHAR_ENTER_MS))
        self._stagger_ms = max(0.0, float(stagger_ms or _CHAR_INTERVAL_MS))
        self._bulk_span_ms = max(1.0, float(bulk_span_ms or 700))
        self._set_strength(intensity, extreme)
        self._set_colors(color, glyph_effect, glyph_color)
        self._started = time.monotonic()
        self._timer.start()
        self.update()

    def start_highlight(self, highlight, *, loop=True, intensity=1.0,
                        extreme=False, color=None, glyph_effect="none",
                        glyph_color=None, motion_kind="fade", enter_ms=None,
                        stagger_ms=None, bulk_span_ms=None, strength=1.0):
        if not self.isVisible():
            return
        self._preview_kind = None
        self._preview_highlight = str(highlight or "none")
        self._highlight_strength = max(0.0, min(1.0, float(strength)))
        self._preview_loop = bool(loop)
        self._motion_kind = str(motion_kind or "fade")
        self._enter_ms = max(1.0, float(enter_ms or _CHAR_ENTER_MS))
        self._stagger_ms = max(0.0, float(stagger_ms or _CHAR_INTERVAL_MS))
        self._bulk_span_ms = max(1.0, float(bulk_span_ms or 700))
        self._set_strength(intensity, extreme)
        self._set_colors(color, glyph_effect, glyph_color)
        self._started = time.monotonic()
        self._timer.start()
        self.update()

    def _apply_highlight_color(self):
        normalized = self._highlight_color_input
        self._highlight_gradient = normalized == GRADIENT_COLOR
        self._highlight_glow = normalized == GLOW_COLOR
        anchor = "accent" if (
            self._highlight_gradient or self._highlight_glow) else normalized
        self._highlight_color = motion_qcolor(anchor)

    def _apply_glyph_color(self):
        self._glyph_color = motion_qcolor(self._glyph_color_input)

    def _set_colors(self, color_value, glyph_effect, glyph_color):
        if color_value is not None:
            self._highlight_color_input = normalize_motion_color(color_value)
            self._apply_highlight_color()
        self._glyph_effect = normalize_glyph_effect(glyph_effect)
        if glyph_color is not None:
            self._glyph_color_input = normalize_glyph_color(glyph_color)
            self._apply_glyph_color()

    def refresh_theme(self):
        self._apply_highlight_color()
        self._apply_glyph_color()
        self.update()

    def _set_strength(self, intensity, extreme):
        try:
            self._intensity = max(0.1, float(intensity))
        except (TypeError, ValueError):
            self._intensity = 1.0
        self._extreme = bool(extreme)

    def stop_generation(self):
        if (self._preview_kind is None and self._preview_highlight is None
                and not self._timer.isActive()):
            return
        self._preview_kind = None
        self._preview_highlight = None
        self._timer.stop()
        self.update()

    def is_generating(self):
        active = self._preview_kind is not None or self._preview_highlight is not None
        return active and self._timer.isActive()

    def hideEvent(self, event):
        self.stop_generation()
        super().hideEvent(event)

    def _tick(self):
        if not self.is_generating():
            return
        if time.monotonic() - self._started >= self._cycle_seconds():
            if self._preview_loop:
                self._started = time.monotonic()
            else:
                self.stop_generation()
                return
        self.update()

    def _cycle_seconds(self):
        kind = self._preview_kind or self._motion_kind
        profile = intensity_profile(
            kind, self._intensity, extreme=self._extreme)
        clock = self._clock_for(self._lines(), profile)
        return (clock.duration_ms() + _GENERATION_HOLD_MS) / 1000.0

    def _lines(self):
        card = self.card
        rect = self.rect().adjusted(1, 1, -1, -1)

        title_font = QFont(card.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        title_font.setPointSize(max(8, title_font.pointSize() - 1))
        metrics = QFontMetrics(title_font)

        title_width = max(24, rect.width() - 28)
        title_rect = QRect(rect.left() + 14, rect.top() + 10, title_width, 18)
        title_text = metrics.elidedText(
            card.title, Qt.TextElideMode.ElideRight, title_width)

        note_font = QFont(card.font())
        note_font.setPointSize(max(7, note_font.pointSize() - 2))
        note_metrics = QFontMetrics(note_font)
        note_rect = QRect(
            rect.left() + 14, rect.top() + 33, rect.width() - 28, 17)
        note_text = note_metrics.elidedText(
            card.description, Qt.TextElideMode.ElideRight, note_rect.width())
        return (
            (title_text, title_rect, metrics, title_font,
             QColor(color("text"))),
            (note_text, note_rect, note_metrics, note_font,
             QColor(color("text_faint"))),
        )

    @staticmethod
    def _paint_lines(painter, lines):
        for text, rect, _metrics, font, pen in lines:
            painter.setFont(font)
            painter.setPen(pen)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text)

    def _highlight_cells(self, lines):
        """Use the same character advances as the preview's text painter."""
        cells = []
        for text, rect, metrics, _font, _pen in lines:
            x = float(rect.left())
            top = rect.center().y() - metrics.height() / 2
            for char in text:
                width = metrics.horizontalAdvance(char)
                cells.append(QRectF(x, top, width, metrics.height()))
                x += width
        return cells

    def _paint_text_highlights(self, painter, lines, clock, elapsed_ms, progress):
        del progress  # Each character owns its highlight phase.
        paint_character_highlights(
            painter, self._highlight_cells(lines), clock, elapsed_ms,
            self._preview_highlight, self._intensity,
            strength=self._highlight_strength, extreme=self._extreme,
            color=self._highlight_color, gradient=self._highlight_gradient,
            glow=self._highlight_glow)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        lines = self._lines()
        kind = self._preview_kind
        if kind is None and self._preview_highlight is None:
            self._paint_lines(painter, lines)
            painter.end()
            return
        if self._preview_highlight is not None:
            # Replay the selected text flow and the highlight on the same
            # clock, as live playback does.
            reveal_kind = self._motion_kind or "fade"
            profile = intensity_profile(
                reveal_kind, self._intensity, extreme=self._extreme)
            clock = self._clock_for(lines, profile)
            elapsed_ms = (time.monotonic() - self._started) * 1000.0
            reveal_ms = max(1.0, clock.duration_ms())
            progress = min(1.0, max(0.0, elapsed_ms / reveal_ms))
            # Light sits behind the copy so highlights never wash out glyphs.
            self._paint_text_highlights(painter, lines, clock, elapsed_ms, progress)
            start_index = 0
            for text, rect, metrics, font, pen in lines:
                self._paint_generated_line(
                    painter, text, rect, metrics, font, pen, reveal_kind,
                    start_index, clock, elapsed_ms, profile,
                    self._glyph_effect, self._glyph_color)
                start_index += len(text)
            painter.end()
            return
        profile = intensity_profile(kind, self._intensity, extreme=self._extreme)
        clock = self._clock_for(lines, profile)
        elapsed_ms = (time.monotonic() - self._started) * 1000.0
        start_index = 0
        for text, rect, metrics, font, pen in lines:
            self._paint_generated_line(
                painter, text, rect, metrics, font, pen, kind,
                start_index, clock, elapsed_ms, profile, self._glyph_effect,
                self._glyph_color)
            start_index += len(text)
        if kind == "shimmer":
            reveal_ms = max(1.0, clock.duration_ms())
            progress = min(1.0, max(0.0, elapsed_ms / reveal_ms))
            self._paint_shimmer_band(painter, lines, progress)
        painter.end()

    @staticmethod
    def _paint_shimmer_band(painter, lines, progress):
        painter.save()
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceAtop)
        for _text, rect, _metrics, _font, _pen in lines:
            width = max(1.0, rect.width())
            center = rect.left() + width * progress
            band = QLinearGradient(
                center - width * 0.10, 0.0, center + width * 0.10, 0.0)
            band.setColorAt(0.0, QColor(255, 255, 255, 0))
            band.setColorAt(0.5, QColor(255, 255, 255, 96))
            band.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, band)
        painter.restore()

    def _clock_for(self, lines, profile):
        total = sum(len(text) for text, *_rest in lines)
        enter = self._enter_ms * profile.char_enter_scale
        stagger = self._stagger_ms * profile.char_stagger_scale
        pacing = plan_bulk(
            total, enter, stagger, max_span_ms=self._bulk_span_ms)
        clock = RevealClock(
            enter_ms=pacing.enter_ms, cadence_ms=pacing.stagger_ms)
        clock.append(total, now_ms=0.0)
        return clock

    @staticmethod
    def _paint_generated_line(painter, text, rect, metrics, font, pen,
                              kind, start_index, clock, elapsed_ms, profile,
                              glyph_effect="none", glyph_color=None):
        if not text:
            return
        baseline = rect.center().y() + (metrics.ascent() - metrics.descent()) / 2
        x = float(rect.left())
        if kind == "unscramble":
            # Grow the line one character at a time. Each new slot arrives as a
            # random glyph and keeps churning for a few steps before locking
            # into its final character, so the prefix collapses first.
            locked = clock.started_count(elapsed_ms)
            step = min(len(clock), locked + profile.scramble_lag)
            for offset, char in enumerate(text):
                index = start_index + offset
                if index >= step:
                    break
                shown = char
                if index >= locked:
                    beat = scramble_beat(index, elapsed_ms, profile.churn)
                    shown = scramble_glyph(index, beat)
                width = metrics.horizontalAdvance(char)
                _MotionCardText._paint_character(
                    painter, shown, x, baseline, width, kind, 0.55,
                    index, elapsed_ms / 1000.0, pen, font, metrics, profile,
                    glyph_effect, glyph_color, opacity=0.78,
                    line_left=rect.left(), line_width=rect.width())
                x += width
            return
        for offset, char in enumerate(text):
            index = start_index + offset
            progress = clock.progress(index, elapsed_ms)
            if progress <= 0.0:
                break
            width = metrics.horizontalAdvance(char)
            _MotionCardText._paint_character(
                painter, char, x, baseline, width, kind, progress,
                index, elapsed_ms / 1000.0, pen, font, metrics, profile,
                glyph_effect, glyph_color,
                line_left=rect.left(), line_width=rect.width())
            x += width

    @staticmethod
    def _paint_character(painter, char, x, baseline, width, kind, progress,
                         index, elapsed, pen, font, metrics, profile,
                         glyph_effect="none", glyph_color=None, *,
                         opacity=None, line_left=0.0, line_width=0.0):
        painter.save()
        painter.setFont(font)
        eased = character_progress(kind, progress)
        alpha = (character_opacity(kind, progress)
                 if opacity is None else opacity)
        painter.setOpacity(alpha)
        fraction = ((x - line_left) / line_width
                    if line_width > 0.0 else 0.0)
        color, tint, fade, effect = _MotionCardText._glyph_color(
            pen, kind, progress, index, glyph_effect, glyph_color, profile,
            fraction)
        painter.setPen(color)
        if kind == "glitch":
            step = min(1.0, max(0.0, int(progress * 3.0 + 0.5) / 3.0))
            if step < 1.0:
                strips = max(3, min(5, profile.strip_count // 2))
                strip_h = max(1.0, metrics.height() / strips)
                shift = profile.shift_px * 0.45 * (1.0 - step)
                top = baseline - metrics.ascent()
                for strip in range(strips):
                    painter.save()
                    painter.setClipRect(QRectF(
                        x - abs(shift) - 2.0,
                        top + strip * strip_h,
                        width + abs(shift) * 2.0 + 4.0,
                        strip_h + 1.0))
                    painter.translate(
                        shift if (index + strip) % 2 else -shift, 0.0)
                    painter.drawText(QPointF(x, baseline), char)
                    painter.restore()
                painter.restore()
                return
        _MotionCardText._transform_character(
            painter, x, baseline, width, kind, eased, index,
            metrics, profile)
        if kind == "decode" and progress < profile.glyph_hold:
            char = _DECODE_GLYPHS[
                (index * 7 + int(elapsed * 40 * profile.churn))
                % len(_DECODE_GLYPHS)]
        if (effect == GlyphEffect.GLOW.value and tint is not None
                and fade > 0.0):
            glow = QColor(tint)
            glow.setAlphaF(min(1.0, fade * 0.22))
            painter.setPen(glow)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1),
                           (-1, -1), (1, 1), (-1, 1), (1, -1)):
                painter.save()
                painter.translate(dx, dy)
                painter.drawText(QPointF(x, baseline), char)
                painter.restore()
            painter.setPen(tint)
        painter.drawText(QPointF(x, baseline), char)
        painter.restore()

    @staticmethod
    def _glyph_color(pen, kind, progress, index, glyph_effect, glyph_color,
                     profile, fraction=0.0):
        if kind == "shimmer" and progress < 1.0:
            shade = int(max(110.0, min(
                240.0, 150.0 + 0.6 * (profile.band_alpha - 80))))
            color = pen.lighter(shade)
        else:
            color = pen
        effect = normalize_glyph_effect(glyph_effect)
        fade = max(0.0, min(1.0, (1.0 - float(progress)) * 1.25))
        tint = None
        if (effect != GlyphEffect.NONE.value and fade > 0.0
                and glyph_color is not None):
            anchor = QColor(glyph_color)
            if effect == GlyphEffect.GRADIENT.value:
                anchor = gradient_color(fraction, anchor)
            tint = _MotionCardText._blend(color, anchor, fade * 0.9)
            color = tint
        return color, tint, fade, effect

    _transform_character = staticmethod(transform_character)

    @staticmethod
    def _blend(base, tint, amount):
        amount = max(0.0, min(1.0, float(amount)))
        base = QColor(base)
        tint = QColor(tint)
        return QColor.fromRgbF(
            base.redF() * (1.0 - amount) + tint.redF() * amount,
            base.greenF() * (1.0 - amount) + tint.greenF() * amount,
            base.blueF() * (1.0 - amount) + tint.blueF() * amount,
            base.alphaF() * (1.0 - amount) + tint.alphaF() * amount)
