"""Export the fixed Skynet brain mark and contact sheets.

The runtime glyph lives inline in ``skynet/ui/shared/theme/brain_icon.py`` so it
can be tinted and animated. This script exports the same geometry for design
work and renders light/dark previews at the sizes used by the app.

Run from the repository root::

    QT_QPA_PLATFORM=offscreen python design/render_preview.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from skynet.ui.shared.theme import brain_icon_pixmap
from skynet.ui.shared.theme.brain_icon import BRAIN

HERE = Path(__file__).resolve().parent / "brand"
HERE.mkdir(parents=True, exist_ok=True)
CELL = 150
SIZES = (24, 36, 64, 112)
SAMPLES = (
    ("#15171c", "#e8eaf0", "#8b93a1", "preview-dark.png"),
    ("#f3f4f7", "#1c1f26", "#5c6470", "preview-light.png"),
)


def _svg(body):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'width="24" height="24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>\n"
    )


def export_svgs():
    (HERE / "brain.svg").write_text(_svg(BRAIN), encoding="utf-8")


def render_sheet(path, background, ink, muted):
    image = QImage(CELL * len(SIZES), CELL, QImage.Format.Format_ARGB32)
    image.fill(background)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    font = QFont()
    font.setPixelSize(11)
    painter.setFont(font)
    for index, size in enumerate(SIZES):
        x = index * CELL
        pixmap = brain_icon_pixmap(size, ink)
        painter.drawPixmap(
            QRect(x + (CELL - size) // 2, (CELL - size) // 2, size, size),
            pixmap, QRect(0, 0, size, size))
        painter.setPen(muted)
        painter.drawText(
            QRectF(x, CELL - 27, CELL, 20),
            Qt.AlignmentFlag.AlignHCenter,
            f"{size} px")
    painter.end()
    image.save(str(HERE / path))


def main():
    QApplication.instance() or QApplication([])
    export_svgs()
    for background, ink, muted, filename in SAMPLES:
        render_sheet(filename, background, ink, muted)
    print(f"Wrote brain.svg and {len(SAMPLES)} previews to {HERE}")


if __name__ == "__main__":
    main()
