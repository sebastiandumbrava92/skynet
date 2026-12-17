"""Shared highlight painters used by both live reveals and Settings cards."""

from __future__ import annotations

from bisect import bisect_right
from math import ceil, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

from skynet.settings import HighlightTheme, normalize_highlight

from .intensity import intensity_profile


def _clamp(value, low, high):
    return max(low, min(high, value))


def _envelope(progress):
    """Keep highlights present across generated text, then fade at the end.

    A pure sine envelope peaked halfway through the response, so late lines
    received almost no light and completed lines faded before the reader saw
    them. The plateau keeps the effect visible while text is arriving.
    """
    value = _clamp(progress, 0.0, 1.0)
    if value <= 0.10:
        return value / 0.10
    if value >= 0.90:
        return max(0.0, (1.0 - value) / 0.10)
    return 1.0


def _accent(color):
    return QColor(color) if color is not None else QColor(255, 255, 255)


def _alpha(color, alpha):
    value = QColor(color)
    value.setAlpha(int(_clamp(alpha, 0, 255)))
    return value


def _rand(seed):
    seed = (1103515245 * int(seed) + 12345) & 0x7FFFFFFF

    def next_value():
        nonlocal seed
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        return seed / 0x7FFFFFFF

    return next_value


def _lead_fraction(factor):
    """Share of the width used by the short fade ahead of the frontier."""
    return _clamp(0.035 + 0.004 * factor, 0.03, 0.09)


def _corner_radius(rect):
    return max(2.0, min(8.0, rect.height() * 0.35, rect.width() * 0.10))


def _render(painter, rect, kind, progress, strength, accent):
    """Paint one highlight at full opacity inside ``rect``."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setClipRect(rect)
    if kind == HighlightTheme.FLASH.value:
        _paint_flash(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.STATIC.value:
        _paint_static(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.PULSE.value:
        _paint_pulse(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.ELECTRICITY.value:
        _paint_electricity(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.WAVE.value:
        _paint_wave(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.CURTAIN.value:
        _paint_curtain(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.AURORA.value:
        _paint_aurora(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.EMBER.value:
        _paint_ember(painter, rect, progress, strength, accent)
    elif kind == HighlightTheme.HOLOGRAM.value:
        _paint_hologram(painter, rect, progress, strength, accent)
    painter.restore()


def _rgb_gradient(rect):
    """Return a horizontal RGB spectrum for the gradient coloring mode."""
    gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
    stops = (
        (0.0, QColor(255, 95, 109)),
        (0.25, QColor(255, 195, 113)),
        (0.5, QColor(71, 232, 145)),
        (0.75, QColor(79, 172, 254)),
        (1.0, QColor(196, 113, 237)),
    )
    for position, stop in stops:
        gradient.setColorAt(position, stop)
    return gradient


def _reveal_gradient(width, reveal, factor):
    """Return a mask that covers generated text up to the frontier.

    Earlier revisions used a long comet tail that faded toward the start of
    the line. On a fully generated line that left most of the copy unlit. The
    light now covers the whole generated span and only fades just ahead of the
    arrival edge.
    """
    _left, right, frontier = _reveal_window(width, reveal, factor)
    if right <= 0.0:
        return QLinearGradient(0.0, 0.0, 1.0, 0.0)
    gradient = QLinearGradient(0.0, 0.0, right, 0.0)
    gradient.setColorAt(0.0, QColor(255, 255, 255, 255))
    gradient.setColorAt(frontier / right, QColor(255, 255, 255, 255))
    gradient.setColorAt(1.0, QColor(255, 255, 255, 0))
    return gradient


def _round_corners(painter, rect):
    """Clip the mask to a rounded rectangle, preserving soft antialiasing."""
    radius = _corner_radius(rect)
    if radius <= 0.0:
        return
    outside = QPainterPath()
    outside.setFillRule(Qt.FillRule.OddEvenFill)
    outside.addRect(rect)
    outside.addRoundedRect(rect, radius, radius)
    painter.setCompositionMode(
        QPainter.CompositionMode.CompositionMode_DestinationOut)
    painter.fillPath(outside, QColor(0, 0, 0, 255))


def _reveal_window(width, reveal, factor):
    """Return the generated span's left, right, and frontier positions."""
    lead = max(1.0, width * _lead_fraction(factor))
    frontier = max(0.0, width - lead) * reveal
    return 0.0, min(width, frontier + lead), frontier


def _reveal_alpha(x, width, reveal, factor):
    """Return the mask alpha for one position relative to the rect left."""
    left, right, frontier = _reveal_window(width, reveal, factor)
    if x < left or x >= right:
        return 0.0
    if x <= frontier:
        return 1.0
    return (right - x) / max(1e-6, right - frontier)


def _reveal_brush(color, alpha, rect, reveal, factor):
    """Return a horizontal brush whose alpha covers the generated span."""
    width = max(1.0, rect.width())
    _left, right, frontier = _reveal_window(width, reveal, factor)

    def at(x):
        return _alpha(color, alpha * _reveal_alpha(
            x, width, reveal, factor))

    gradient = QLinearGradient(rect.left(), 0.0, rect.left() + right, 0.0)
    gradient.setColorAt(0.0, at(0.0))
    gradient.setColorAt(frontier / max(1.0, right), at(frontier))
    gradient.setColorAt(1.0, at(right))
    return QBrush(gradient)


def _reveal_pen(color, alpha, rect, reveal, factor, width,
                cap=Qt.PenCapStyle.RoundCap):
    return QPen(
        _reveal_brush(color, alpha, rect, reveal, factor), width,
        Qt.PenStyle.SolidLine, cap, Qt.PenJoinStyle.RoundJoin)


_DIRECT_KINDS = frozenset({
    HighlightTheme.FLASH.value,
    HighlightTheme.STATIC.value,
    HighlightTheme.PULSE.value,
    HighlightTheme.ELECTRICITY.value,
    HighlightTheme.WAVE.value,
    HighlightTheme.EMBER.value,
})
# Full-area washes are soft by nature. Rendering them at half resolution is
# visually indistinguishable after compositing and cuts their cost roughly 4x.
_SOFT_HIGHLIGHTS = frozenset({
    HighlightTheme.AURORA.value,
    HighlightTheme.CURTAIN.value,
    HighlightTheme.HOLOGRAM.value,
})


def paint_character_highlights(painter, cells, clock, elapsed_ms, kind,
                               intensity=1.0, *, strength=1.0, extreme=False,
                               color=None, gradient=False, glow=False):
    """Fade the selected highlight over each character's own entrance.

    A response-wide phase makes late text miss transient effects entirely.
    Both live output and Settings previews use this clock and painter so each
    new character gets the same complete highlight, then fades back to text.
    Only currently entering cells need painting, even during long streams.
    """
    kind = normalize_highlight(kind)
    if kind == HighlightTheme.NONE.value or strength <= 0.0 or not cells:
        return
    first = bisect_right(clock.starts, float(elapsed_ms) - clock.enter_ms + 1e-6)
    last = min(len(cells), clock.started_count(elapsed_ms))
    painter.save()
    painter.setOpacity(painter.opacity() * _clamp(strength, 0.0, 1.0))
    try:
        for index in range(first, last):
            phase = clock.progress(index, elapsed_ms)
            if 0.0 < phase < 1.0:
                paint_highlight(
                    painter, QRectF(cells[index]), kind, phase, intensity,
                    extreme=extreme, color=color, reveal=1.0,
                    gradient=gradient, glow=glow)
    finally:
        painter.restore()


def paint_highlight(painter, rect, kind, progress, intensity=1.0, *,
                    extreme=False, color=None, reveal=1.0, glyph_mask=None,
                    gradient=False, glow=False):
    """Paint one highlight over ``rect`` for a 0..1 reveal progress.

    ``reveal`` is the share of the text that has been generated so far. The
    highlight fades from left to right across that frontier so every effect
    reads as part of the text-generation animation rather than a separate
    overlay. Callers that paint a finished frame can leave it at ``1.0``.
    """
    kind = normalize_highlight(kind)
    if kind == HighlightTheme.NONE.value:
        return
    rect = QRectF(rect)
    if rect.isEmpty():
        return
    progress = _clamp(progress, 0.0, 1.0)
    reveal = _clamp(reveal, 0.0, 1.0)
    if reveal <= 0.0:
        return
    profile = intensity_profile("shimmer", intensity, extreme=extreme)
    strength = profile.band_alpha
    accent = _accent(color)
    factor = _clamp(profile.band_alpha / 80.0, 0.1, 10.0)
    if (kind in _DIRECT_KINDS and not gradient
            and (glyph_mask is None or glyph_mask.isNull())):
        # These effects draw directly with the reveal folded into each
        # element. That avoids a full-size offscreen image and three to five
        # full-image composition passes on every frame.
        _paint_direct(
            painter, rect, kind, progress, strength, accent,
            reveal, factor, glow)
        return
    _paint_offscreen(
        painter, rect, kind, progress, strength, accent, reveal, factor,
        gradient, glow, glyph_mask)


def _paint_offscreen(painter, rect, kind, progress, strength, accent,
                     reveal, factor, gradient, glow, glyph_mask):
    """Compose effects that need a mask, recolor, or soft full-area wash."""
    # Paint into an offscreen layer so a horizontal gradient and rounded mask
    # apply uniformly without special-casing each effect's geometry.
    ratio = 1.0
    device = painter.device()
    if device is not None:
        try:
            ratio = max(1.0, float(device.devicePixelRatioF()))
        except (AttributeError, TypeError, ValueError):
            ratio = 1.0
    width = max(1, ceil(rect.width() * ratio))
    height = max(1, ceil(rect.height() * ratio))
    render_ratio = ratio
    if kind in _SOFT_HIGHLIGHTS:
        render_ratio = max(0.5, ratio * 0.5)
        width = max(1, ceil(rect.width() * render_ratio))
        height = max(1, ceil(rect.height() * render_ratio))
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(render_ratio)
    layer = QPainter(image)
    layer.setRenderHint(QPainter.RenderHint.Antialiasing)
    layer.translate(-rect.left(), -rect.top())
    _render(layer, rect, kind, progress, strength, accent)
    layer.end()
    local = QRectF(0.0, 0.0, rect.width(), rect.height())
    if gradient:
        # Recolor the rendered light with a spectrum while preserving the
        # effect's alpha shape.
        recolor = QPainter(image)
        recolor.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn)
        recolor.fillRect(local, _rgb_gradient(local))
        recolor.end()
    masker = QPainter(image)
    masker.setRenderHint(QPainter.RenderHint.Antialiasing)
    masker.setCompositionMode(
        QPainter.CompositionMode.CompositionMode_DestinationIn)
    masker.fillRect(local, _reveal_gradient(rect.width(), reveal, factor))
    _round_corners(masker, local)
    masker.end()
    if glyph_mask is not None and not glyph_mask.isNull():
        # Keep the glyph fill pure when a glyph color layer is active. The
        # highlight remains in the negative space around the letters.
        glyph = QPainter(image)
        glyph.setRenderHint(QPainter.RenderHint.Antialiasing)
        glyph.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationOut)
        glyph.drawImage(
            QRectF(0.0, 0.0, rect.width(), rect.height()), glyph_mask)
        glyph.end()
    glow_image = None
    if glow and kind not in _SOFT_HIGHLIGHTS:
        small = image.scaled(
            max(1, image.width() // 4), max(1, image.height() // 4),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        glow_image = small.scaled(
            image.width(), image.height(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        glow_image.setDevicePixelRatio(render_ratio)
    painter.save()
    opacity = painter.opacity()
    if glow_image is not None:
        painter.setOpacity(opacity * 0.55)
        painter.drawImage(rect, glow_image)
        painter.setOpacity(opacity)
    painter.drawImage(rect, image)
    painter.restore()


def _paint_direct(painter, rect, kind, progress, strength, accent,
                  reveal, factor, glow):
    """Paint an effect directly, folding the reveal frontier into each element.

    The offscreen path is retained for gradient recoloring, glyph masks and
    the soft full-area washes. These six effects are line/particle based and
    can be drawn straight onto the target without a full-size layer.
    """
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    radius = _corner_radius(rect)
    if radius > 0.0:
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    if kind == HighlightTheme.FLASH.value:
        _direct_flash(painter, rect, progress, strength, accent, reveal, factor)
    elif kind == HighlightTheme.STATIC.value:
        _direct_static(painter, rect, progress, strength, accent, reveal,
                       factor, glow)
    elif kind == HighlightTheme.PULSE.value:
        _direct_pulse(painter, rect, progress, strength, accent, reveal,
                      factor, glow)
    elif kind == HighlightTheme.ELECTRICITY.value:
        _direct_electricity(painter, rect, progress, strength, accent, reveal,
                            factor, glow)
    elif kind == HighlightTheme.WAVE.value:
        _direct_wave(painter, rect, progress, strength, accent, reveal,
                     factor, glow)
    elif kind == HighlightTheme.EMBER.value:
        _direct_ember(painter, rect, progress, strength, accent, reveal,
                      factor, glow)
    painter.restore()


def _direct_flash(painter, rect, progress, strength, accent, reveal, factor):
    fade = max(0.0, 1.0 - progress / 0.38)
    if fade <= 0.0:
        return
    painter.fillRect(
        rect,
        _reveal_brush(accent, min(255, strength * 1.8) * fade,
                      rect, reveal, factor))


def _direct_static(painter, rect, progress, strength, accent, reveal, factor,
                   glow):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    beat = int(progress * 20)
    random_value = _rand(9173 + beat * 101)
    dots = 80 if not strength else max(40, min(160, strength))
    width = max(1.0, rect.width())
    for _ in range(dots):
        x = rect.left() + random_value() * rect.width()
        y = rect.top() + random_value() * rect.height()
        size = 1.0 + random_value() * 1.8
        alpha = (strength * envelope * (0.25 + 0.75 * random_value())
                 * _reveal_alpha(x - rect.left(), width, reveal, factor))
        if alpha <= 0.0:
            continue
        if glow:
            painter.fillRect(
                QRectF(x - size, y - size, size * 3.0, size * 3.0),
                _alpha(accent, alpha * 0.22))
        painter.fillRect(QRectF(x, y, size, size), _alpha(accent, alpha))
    painter.save()
    painter.setOpacity(painter.opacity() * 0.35 * envelope)
    painter.setPen(_reveal_pen(
        accent, strength * 0.6, rect, reveal, factor, 1.0))
    step = max(2.0, rect.height() / 8.0)
    y = rect.top() + (beat % 2) * step / 2.0
    while y < rect.bottom():
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        y += step
    painter.restore()


def _direct_pulse(painter, rect, progress, strength, accent, reveal, factor,
                  glow):
    envelope = _envelope(progress)
    beat = 0.5 + 0.5 * sin(progress * 6.0 * pi - pi / 2.0)
    alpha = strength * 0.9 * envelope * beat
    if alpha <= 0.0:
        return
    painter.fillRect(
        rect, _reveal_brush(accent, alpha, rect, reveal, factor))
    inset = rect.adjusted(1, 1, -1, -1)
    if glow:
        painter.setPen(_reveal_pen(
            accent, alpha * 0.25, rect, reveal, factor, 4.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(inset, 6, 6)
    painter.setPen(_reveal_pen(
        accent, alpha * 0.7, rect, reveal, factor, 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(inset, 6, 6)


def _electricity_paths(rect, progress):
    """Return continuously moving bolt paths.

    The previous implementation reseeded each bolt on a discrete beat, which
    read as a slideshow at high refresh rates. Multi-frequency waves keep the
    arcs alive while still looking electrical.
    """
    phase = progress * pi * 2.0
    paths = []
    for bolt in range(3):
        points = []
        y_base = rect.top() + rect.height() * (0.25 + bolt * 0.25)
        steps = 14
        for index in range(steps + 1):
            x = rect.left() + rect.width() * index / steps
            wave = (
                sin(phase * 9.0 + index * 1.7 + bolt * 2.1) * 0.55
                + sin(phase * 3.3 + index * 0.9 + bolt) * 0.30
                + sin(phase * 21.0 + index * 2.7) * 0.15)
            y = y_base + wave * rect.height() * 0.20
            points.append(QPointF(x, _clamp(
                y, rect.top(), rect.bottom())))
        path = QPainterPath(points[0])
        for point in points[1:]:
            path.lineTo(point)
        paths.append(path)
    return paths


def _direct_electricity(painter, rect, progress, strength, accent, reveal,
                        factor, glow):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    bolt_pen = _reveal_pen(
        accent.lighter(140), min(255, strength + 70) * envelope, rect, reveal, factor, 1.6)
    glow_pen = _reveal_pen(
        accent, strength * 0.25 * envelope, rect, reveal, factor,
        9.0 if glow else 6.0)
    for path in _electricity_paths(rect, progress):
        painter.setPen(glow_pen)
        painter.drawPath(path)
        painter.setPen(bolt_pen)
        painter.drawPath(path)


def _direct_wave(painter, rect, progress, strength, accent, reveal, factor,
                 glow):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    phase = progress * 2.0 * pi
    amplitude = max(2.0, rect.height() * 0.16)
    glow_pen = _reveal_pen(
        accent, strength * 0.22 * envelope, rect, reveal, factor,
        8.0 if glow else 6.0)
    color_pen = _reveal_pen(
        accent.lighter(120), strength * envelope, rect, reveal, factor, 2.0)
    for offset in (-1, 1):
        path = QPainterPath()
        steps = 32
        for index in range(steps + 1):
            x = rect.left() + rect.width() * index / steps
            y = (rect.center().y() + offset * amplitude * 0.55
                 + sin(index / steps * 2.0 * pi + phase) * amplitude)
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        painter.setPen(glow_pen)
        painter.drawPath(path)
        painter.setPen(color_pen)
        painter.drawPath(path)


def _ember_particles(rect, progress, strength, accent):
    """Return warm specks that drift upward over the reveal."""
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return []
    embers = max(18, min(70, int(strength * 0.35)))
    warm = accent.lighter(120) if accent.saturation() > 0 else QColor(255, 146, 74)
    particles = []
    for index in range(embers):
        random_value = _rand(4517 + index * 73)
        base_x = random_value()
        base_y = random_value()
        speed = 0.25 + random_value() * 0.85
        size = 1.0 + random_value() * 2.2
        brightness = 0.18 + 0.55 * random_value()
        travel = min(1.0, base_y + progress * speed)
        y = rect.bottom() - travel * rect.height()
        x = rect.left() + base_x * rect.width()
        x += sin(progress * 7.0 + index * 1.7) * 2.0
        alpha = strength * envelope * brightness
        particles.append((x, _clamp(y, rect.top(), rect.bottom()), size,
                          alpha, warm))
    return particles


def _direct_ember(painter, rect, progress, strength, accent, reveal, factor,
                  glow):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    width = max(1.0, rect.width())
    particles = _ember_particles(rect, progress, strength, accent)
    if not particles:
        return
    warm = particles[0][4]
    for x, y, size, alpha, particle_color in particles:
        alpha *= _reveal_alpha(x - rect.left(), width, reveal, factor)
        if alpha <= 0.0:
            continue
        point = QRectF(x, y, size, size)
        if glow:
            painter.fillRect(
                point.adjusted(-size, -size, size, size),
                _alpha(particle_color, alpha * 0.22))
        painter.fillRect(point, _alpha(particle_color, alpha))
    painter.save()
    painter.setOpacity(painter.opacity() * 0.18 * envelope)
    painter.setPen(_reveal_pen(
        warm, strength * 0.35, rect, reveal, factor, 1.0))
    for index in range(3):
        y = rect.top() + rect.height() * (0.2 + index * 0.3)
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
    painter.restore()


def _paint_flash(painter, rect, progress, strength, accent):
    fade = max(0.0, 1.0 - progress / 0.38)
    if fade <= 0.0:
        return
    painter.fillRect(
        rect, _alpha(accent, min(255, strength * 1.8) * fade))


def _paint_static(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    beat = int(progress * 20)
    random_value = _rand(9173 + beat * 101)
    dots = 80 if not strength else max(40, min(160, strength))
    for _ in range(dots):
        x = rect.left() + random_value() * rect.width()
        y = rect.top() + random_value() * rect.height()
        size = 1.0 + random_value() * 1.8
        alpha = strength * envelope * (0.25 + 0.75 * random_value())
        painter.fillRect(QRectF(x, y, size, size), _alpha(accent, alpha))
    painter.setOpacity(0.35 * envelope)
    painter.setPen(_alpha(accent, strength * 0.6))
    step = max(2.0, rect.height() / 8.0)
    y = rect.top() + (beat % 2) * step / 2.0
    while y < rect.bottom():
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        y += step
    painter.setOpacity(1.0)


def _paint_pulse(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    beat = 0.5 + 0.5 * sin(progress * 6.0 * pi - pi / 2.0)
    alpha = strength * 0.9 * envelope * beat
    if alpha <= 0.0:
        return
    painter.fillRect(rect, _alpha(accent, alpha))
    painter.setPen(QPen(_alpha(accent, alpha * 0.7), 1.5))
    inset = rect.adjusted(1, 1, -1, -1)
    painter.drawRoundedRect(inset, 6, 6)


def _paint_electricity(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    bolt_color = _alpha(accent.lighter(140), min(255, strength + 70) * envelope)
    glow_color = _alpha(accent, strength * 0.25 * envelope)
    for path in _electricity_paths(rect, progress):
        painter.setPen(QPen(glow_color, 6.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.setPen(QPen(bolt_color, 1.6, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)


def _paint_wave(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    phase = progress * 2.0 * pi
    amplitude = max(2.0, rect.height() * 0.16)
    glow = _alpha(accent, strength * 0.22 * envelope)
    color = _alpha(accent.lighter(120), strength * envelope)
    for offset in (-1, 1):
        path = QPainterPath()
        steps = 32
        for index in range(steps + 1):
            x = rect.left() + rect.width() * index / steps
            y = (rect.center().y() + offset * amplitude * 0.55
                 + sin(index / steps * 2.0 * pi + phase) * amplitude)
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        painter.setPen(QPen(glow, 8.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.setPen(QPen(color, 2.0, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)


def _paint_curtain(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    edge = rect.top() + rect.height() * progress
    band = QLinearGradient(
        rect.left(), edge - rect.height() * 0.55,
        rect.left(), edge + rect.height() * 0.10)
    band.setColorAt(0.0, _alpha(accent, 0))
    band.setColorAt(0.55, _alpha(accent, strength * 0.55 * envelope))
    band.setColorAt(0.82, _alpha(accent.lighter(140), strength * envelope))
    band.setColorAt(1.0, _alpha(accent, 0))
    painter.fillRect(rect, band)


def _paint_aurora(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    phase = progress * 2.0 * pi
    base_hue = accent.hue() if accent.saturation() > 0 else 190
    gradient = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
    for index, stop in enumerate((0.0, 0.3, 0.55, 0.8, 1.0)):
        hue = (base_hue + index * 58 + int(phase * 20)) % 360
        color = QColor.fromHsv(hue, 190, 255)
        color.setAlphaF(min(1.0, strength / 180.0) * envelope * 0.7)
        gradient.setColorAt(stop, color)
    painter.fillRect(rect, gradient)
    band = QLinearGradient(
        rect.left() + rect.width() * (progress - 0.18), 0.0,
        rect.left() + rect.width() * (progress + 0.18), 0.0)
    band.setColorAt(0.0, QColor(255, 255, 255, 0))
    band.setColorAt(0.5, _alpha(accent.lighter(150), strength * 0.5 * envelope))
    band.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillRect(rect, band)


def _paint_ember(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    particles = _ember_particles(rect, progress, strength, accent)
    if not particles:
        return
    warm = particles[0][4]
    for x, y, size, alpha, particle_color in particles:
        painter.fillRect(
            QRectF(x, y, size, size), _alpha(particle_color, alpha))
    painter.setOpacity(0.18 * envelope)
    painter.setPen(_alpha(warm, strength * 0.35))
    for index in range(3):
        y = rect.top() + rect.height() * (0.2 + index * 0.3)
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
    painter.setOpacity(1.0)


def _paint_hologram(painter, rect, progress, strength, accent):
    envelope = _envelope(progress)
    if envelope <= 0.0:
        return
    band_y = rect.top() + rect.height() * progress
    glow = QLinearGradient(
        rect.left(), band_y - rect.height() * 0.28,
        rect.left(), band_y + rect.height() * 0.12)
    glow.setColorAt(0.0, _alpha(accent, 0))
    glow.setColorAt(0.55, _alpha(accent.lighter(150), strength * 0.42 * envelope))
    glow.setColorAt(1.0, _alpha(accent, 0))
    painter.fillRect(rect, glow)
    painter.setOpacity(0.22 * envelope)
    painter.setPen(_alpha(accent.lighter(130), strength * 0.55))
    step = max(2.0, rect.height() / 12.0)
    offset = (progress * step) % step
    y = rect.top() + offset
    while y < rect.bottom():
        painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        y += step
    painter.setOpacity(1.0)
    painter.fillRect(
        QRectF(rect.left(), band_y - 1, rect.width(), 2),
        _alpha(accent.lighter(160), strength * 0.8 * envelope))
