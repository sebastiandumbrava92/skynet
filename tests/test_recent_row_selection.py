"""Active Recents rows stay visibly selected, including while hovered."""

from __future__ import annotations

from collections import Counter

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout, QWidget

from skynet.ui.shared.theme import (
    build_stylesheet,
    presentation_style,
    set_presentation_style,
    theme_colors,
)
from skynet.ui.shared.widgets.recents import RecentChatsPanel

ENTRY = {
    "id": "chat-1",
    "title": "Selected conversation",
    "meta": "project \u00b7 model",
    "time": "now",
    "status": "",
    "active": True,
}


def _dominant_color(image, rect):
    counts = Counter()
    for y in range(max(0, rect.top()), min(image.height(), rect.bottom() + 1)):
        for x in range(max(0, rect.left()), min(image.width(), rect.right() + 1)):
            counts[image.pixelColor(x, y).name()] += 1
    return counts.most_common(1)[0][0]


def _make_host(kind):
    if kind == "popup":
        host = QFrame()
        host.setObjectName("recentsPopup")
        host.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    else:
        host = QWidget()
        host.setObjectName("sidebar")
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    panel = RecentChatsPanel()
    panel.set_entries([dict(ENTRY)], 1)
    layout.addWidget(panel)
    layout.addStretch(1)
    return host, panel


def _active_row_rect(panel, host):
    row = panel.list.itemWidget(panel.list.item(0))
    rect = row.rect()
    rect.moveTopLeft(row.mapTo(host, QPoint(0, 0)))
    return row, rect


@pytest.mark.slow
def test_active_recent_row_stays_highlighted_through_hover(qtbot):
    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    colors = theme_colors("graphite")
    try:
        for style in ("classic", "layered", "capsule"):
            set_presentation_style(style)
            app.setStyleSheet(build_stylesheet("graphite"))
            for kind in ("sidebar", "popup"):
                host, panel = _make_host(kind)
                qtbot.addWidget(host)
                host.resize(260, 220)
                host.show()
                qtbot.wait(5)

                row, rect = _active_row_rect(panel, host)
                image = host.grab().toImage()
                background = image.pixelColor(5, host.height() - 5).name()
                idle = _dominant_color(image, rect)

                assert idle != background, (
                    f"{style}/{kind}: selected row blends into its background")
                assert idle != colors["surface_alt"], (
                    f"{style}/{kind}: selected row looks like an unselected hover")

                QTest.mouseMove(row, row.rect().center())
                qtbot.wait(5)
                hovered = _dominant_color(host.grab().toImage(), rect)

                assert hovered != background, (
                    f"{style}/{kind}: hover removes the selection highlight")
                assert hovered != colors["surface_alt"], (
                    f"{style}/{kind}: hovered selection looks unselected")
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)
