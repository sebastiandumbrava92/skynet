"""Scroll-edge affordance coverage for scrollable conversation pages."""

from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QScrollArea, QWidget

from skynet.ui.shared.widgets.conversation_list import ConversationPage
from skynet.ui.shared.widgets.scroll_fade import ScrollEdgeFade


def test_scrollable_page_tracks_content_beyond_both_edges(qtbot):
    page = ConversationPage(scrollable=True)
    qtbot.addWidget(page)
    page.content.setMinimumHeight(2000)
    page.resize(500, 250)
    page.show()
    qtbot.wait(20)

    bar = page.scroll_area.verticalScrollBar()
    assert bar.maximum() > 0
    assert page.scroll_fade.edges() == (False, True)

    bar.setValue(bar.maximum() // 2)
    assert page.scroll_fade.edges() == (True, True)

    bar.setValue(bar.maximum())
    assert page.scroll_fade.edges() == (True, False)


def test_edge_fade_does_not_paint_over_the_rest_of_the_viewport(qtbot):
    class Canvas(QWidget):
        def paintEvent(self, _event):
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor('#1b1b1b'))

    canvas = Canvas()
    qtbot.addWidget(canvas)
    canvas.resize(400, 300)
    area = QScrollArea(canvas)
    area.setWidgetResizable(True)
    area.setGeometry(0, 0, 400, 300)
    area.setStyleSheet(
        "QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget "
        "{ background: transparent; border: none; }")
    content = QWidget()
    content.setMinimumHeight(900)
    area.setWidget(content)
    ScrollEdgeFade(area)
    canvas.show()
    qtbot.wait(20)

    center = area.viewport().mapTo(canvas, area.viewport().rect().center())
    pixel = canvas.grab().toImage().pixelColor(center)
    assert pixel.getRgb()[:3] == (27, 27, 27)


def test_non_scrollable_page_does_not_install_an_edge_fade(qtbot):
    page = ConversationPage()
    qtbot.addWidget(page)

    assert page.scroll_area is None
    assert page.scroll_fade is None
