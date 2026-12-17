"""The Recents scrollbar floats in a gutter instead of touching its rows."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget

from skynet.ui.shared.theme import (
    build_stylesheet,
    presentation_style,
    set_presentation_style,
)
from skynet.ui.shared.widgets.recents import RecentChatsPanel


def _entries(count=15):
    return [{
        "id": f"chat-{index}",
        "title": f"Conversation {index}",
        "meta": "project \u00b7 model",
        "time": "now",
        "status": "",
        "active": index == 0,
    } for index in range(count)]


def _make_host(qtbot, entries):
    host = QWidget()
    host.setObjectName("sidebar")
    host.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    panel = RecentChatsPanel()
    panel.set_entries(entries, len(entries))
    layout.addWidget(panel)
    layout.addStretch(1)
    qtbot.addWidget(host)
    host.resize(280, 420)
    return host, panel


@pytest.mark.slow
def test_recent_scrollbar_floats_in_its_own_gutter(qtbot):
    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    try:
        for style in ("classic", "layered", "capsule"):
            set_presentation_style(style)
            app.setStyleSheet(build_stylesheet("graphite"))

            host, panel = _make_host(qtbot, _entries())
            host.show()
            qtbot.wait(10)

            listing = panel.list
            bar = listing.verticalScrollBar()
            assert bar.objectName() == "recentChatsScrollBar"
            assert bar.maximum() > 0
            assert bar.isVisible()

            option = QStyleOptionSlider()
            bar.initStyleOption(option)
            slider = bar.style().subControlRect(
                QStyle.ComplexControl.CC_ScrollBar,
                option,
                QStyle.SubControl.SC_ScrollBarSlider,
                bar,
            )
            # Transparent margins keep the handle clear of both the capsule
            # edge and the sidebar edge.
            assert slider.left() >= 3
            assert bar.rect().right() - slider.right() >= 3
            host.deleteLater()
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)
