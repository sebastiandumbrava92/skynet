"""Glyph color layers and masks for text reveals.

The live overlay works from a snapshot pixmap, so glyph coloring is built by
colorizing that snapshot's alpha. The same alpha image doubles as the mask that
keeps highlights off the glyph pixels.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)

from skynet.settings import GlyphEffect, normalize_glyph_effect


@dataclass(slots=True)
class GlyphLayers:
    """Cached per-reveal glyph color layers."""

    mask: QImage | None = None
    tint: QImage | None = None
    glow: QImage | None = None


def _rect_path(cells) -> QPainterPath | None:
    if not cells:
        return None
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    for cell in cells:
        path.addRect(QRectF(cell))
    return path


def gradient_color(fraction, color: QColor) -> QColor:
    """Return the RGB-gradient colour at a horizontal fraction.

    Shared by the snapshot overlay and the character preview so a gradient
    reads the same in both surfaces.
    """
    base = QColor(color)
    if not base.isValid():
        base = QColor(120, 170, 255)
    if base.saturation() == 0:
        stops = (
            (0.0, QColor(90, 170, 255)),
            (0.33, QColor(120, 255, 190)),
            (0.66, QColor(255, 150, 210)),
            (1.0, base.lighter(130)),
        )
    else:
        second = QColor.fromHsv(
            (base.hue() + 120) % 360, max(120, base.saturation()), 255)
        third = QColor.fromHsv(
            (base.hue() + 240) % 360, max(120, base.saturation()), 255)
        stops = (
            (0.0, base),
            (0.33, second),
            (0.66, third),
            (1.0, base.lighter(125)),
        )
    value = max(0.0, min(1.0, float(fraction)))
    for index in range(1, len(stops)):
        left_pos, left = stops[index - 1]
        right_pos, right = stops[index]
        if value <= right_pos:
            span = max(1e-6, right_pos - left_pos)
            amount = (value - left_pos) / span
            return QColor.fromRgbF(
                left.redF() * (1.0 - amount) + right.redF() * amount,
                left.greenF() * (1.0 - amount) + right.greenF() * amount,
                left.blueF() * (1.0 - amount) + right.blueF() * amount,
                left.alphaF() * (1.0 - amount) + right.alphaF() * amount)
    return stops[-1][1]


def _gradient_brush(rect, color: QColor) -> QLinearGradient:
    gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
    base = QColor(color)
    if base.saturation() == 0:
        # Black/white anchors still get a visible spectrum so the RGB preset
        # remains distinct from a flat tint.
        gradient.setColorAt(0.0, QColor(90, 170, 255))
        gradient.setColorAt(0.33, QColor(120, 255, 190))
        gradient.setColorAt(0.66, QColor(255, 150, 210))
        gradient.setColorAt(1.0, base.lighter(130))
        return gradient
    second = QColor.fromHsv(
        (base.hue() + 120) % 360, max(120, base.saturation()), 255)
    third = QColor.fromHsv(
        (base.hue() + 240) % 360, max(120, base.saturation()), 255)
    gradient.setColorAt(0.0, base)
    gradient.setColorAt(0.33, second)
    gradient.setColorAt(0.66, third)
    gradient.setColorAt(1.0, base.lighter(125))
    return gradient


def build_glyph_layers(pixmap: QPixmap, effect, color: QColor,
                       cells=None) -> GlyphLayers:
    """Build a glyph alpha mask plus tint/glow layers for one reveal."""
    effect = normalize_glyph_effect(effect)
    if pixmap.isNull():
        return GlyphLayers()
    base = pixmap.toImage().convertToFormat(
        QImage.Format.Format_ARGB32_Premultiplied)
    if base.isNull():
        return GlyphLayers()
    # Work in physical pixels throughout this cache. Overlay source rectangles
    # are physical too; cell geometry arrives in logical widget coordinates.
    ratio = pixmap.devicePixelRatioF()
    base.setDevicePixelRatio(1.0)
    path = _rect_path(
        [QRectF(cell.x() * ratio, cell.y() * ratio,
                cell.width() * ratio, cell.height() * ratio)
         for cell in cells] if cells else None)
    if path is not None:
        clipped = QImage(base.size(), QImage.Format.Format_ARGB32_Premultiplied)
        clipped.fill(Qt.GlobalColor.transparent)
        painter = QPainter(clipped)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(path)
        painter.drawImage(0, 0, base)
        painter.end()
        base = clipped
    layers = GlyphLayers(mask=base)
    if effect == GlyphEffect.NONE.value:
        return layers

    tint = QImage(base.size(), QImage.Format.Format_ARGB32_Premultiplied)
    tint.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tint)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.drawImage(0, 0, base)
    painter.setCompositionMode(
        QPainter.CompositionMode.CompositionMode_SourceIn)
    if effect == GlyphEffect.GRADIENT.value:
        painter.fillRect(tint.rect(), _gradient_brush(tint.rect(), color))
    else:
        painter.fillRect(tint.rect(), color)
    painter.end()
    layers.tint = tint

    if effect == GlyphEffect.GLOW.value:
        width = max(1, tint.width())
        height = max(1, tint.height())
        small = tint.scaled(
            max(1, width // 4), max(1, height // 4),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        layers.glow = small.scaled(
            width, height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
    return layers
