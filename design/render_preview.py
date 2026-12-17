"""Render the brand-mark set to standalone SVGs and contact sheets.

The runtime glyphs live inline in ``skynet/ui/shared/theme`` so they can be
tinted at any size. This script exports the same geometry for design work and
renders light/dark previews for review.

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

from skynet.platform.brand import BRAND_ICON_CHOICES, BRAND_ICON_LABELS
from skynet.ui.shared.theme import brand_icon_pixmap
from skynet.ui.shared.theme.brand_marks import BRAND_MARK_PATHS

HERE = Path(__file__).resolve().parent / "brand"
HERE.mkdir(parents=True, exist_ok=True)
CELL = 150
COLUMNS = 4
ICON_SIZE = 84
SAMPLES = ((("#15171c", "#e8eaf0", "#8b93a1", "preview-dark.png")),
           (("#f3f4f7", "#1c1f26", "#5c6470", "preview-light.png")))


def _svg(body):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'width="24" height="24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>\n"
    )


def export_svgs():
    for name, body in BRAND_MARK_PATHS.items():
        (HERE / f"{name}.svg").write_text(_svg(body), encoding="utf-8")


def render_sheet(path, background, ink, muted):
    rows = (len(BRAND_ICON_CHOICES) + COLUMNS - 1) // COLUMNS
    image = QImage(COLUMNS * CELL, rows * CELL, QImage.Format.Format_ARGB32)
    image.fill(background)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont()
    font.setPixelSize(13)
    painter.setFont(font)
    for index, name in enumerate(BRAND_ICON_CHOICES):
        x = (index % COLUMNS) * CELL
        y = (index // COLUMNS) * CELL
        pixmap = brand_icon_pixmap(name, ICON_SIZE, ink)
        painter.drawPixmap(
            QRect(x + (CELL - ICON_SIZE) // 2, y + 20, ICON_SIZE, ICON_SIZE),
            pixmap, QRect(0, 0, ICON_SIZE, ICON_SIZE))
        small = brand_icon_pixmap(name, 24, ink)
        painter.drawPixmap(
            QRect(x + CELL - 38, y + CELL - 38, 24, 24),
            small, QRect(0, 0, 24, 24))
        painter.setPen(muted)
        painter.drawText(
            QRectF(x, y + 110, CELL, 24),
            Qt.AlignmentFlag.AlignHCenter,
            BRAND_ICON_LABELS[name])
    painter.end()
    image.save(str(HERE / path))


def main():
    QApplication.instance() or QApplication([])
    export_svgs()
    for background, ink, muted, filename in SAMPLES:
        render_sheet(filename, background, ink, muted)
    print(f"Wrote {len(BRAND_MARK_PATHS)} SVGs and {len(SAMPLES)} previews to {HERE}")


if __name__ == "__main__":
    main()
