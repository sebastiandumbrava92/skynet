"""Transcript selection must leave copy shortcuts working."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.chat.selection import TranscriptMarginSelection
from skynet.ui.shared.focus import enforce_focus_policy


def _drag(widget, start, end):
    """Drag on ``widget`` with the left button held for the whole gesture."""
    QTest.mousePress(
        widget, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier, start)
    move = QMouseEvent(
        QEvent.Type.MouseMove, QPointF(end), QPointF(widget.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, move)
    QTest.mouseRelease(
        widget, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier, end)


def test_direct_selection_keeps_copy_shortcuts_working(qtbot):
    """Selecting prompt text directly must not leave focus in the composer."""
    root = QWidget()
    root.resize(520, 120)
    content = QWidget(root)
    content.setGeometry(200, 0, 280, 120)
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 0, 0)
    prompt = QLabel("prompt text", content)
    prompt.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    prompt.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    # The application style polishes every widget and must not strip focus
    # from a view that can hold a text selection.
    enforce_focus_policy(prompt)
    layout.addWidget(prompt)
    composer = QLineEdit(root)
    composer.setGeometry(0, 90, 160, 24)
    qtbot.addWidget(root)
    root.show()
    qtbot.waitExposed(root)

    composer.setFocus()
    QApplication.clipboard().setText("unchanged")

    _drag(prompt, QPoint(4, 12), QPoint(120, 12))

    assert prompt.selectedText()
    assert root.focusWidget() is prompt

    QTest.keyClick(
        root.focusWidget(), Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == prompt.selectedText()


def test_margin_selection_focuses_the_text_for_copy(qtbot):
    root = QWidget()
    root.resize(520, 120)
    content = QWidget(root)
    content.setGeometry(200, 0, 280, 120)
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 0, 0)
    prompt = QLabel("prompt text", content)
    prompt.setAlignment(
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    prompt.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    layout.addWidget(prompt)
    composer = QLineEdit(root)
    composer.setGeometry(0, 90, 160, 24)
    selection = TranscriptMarginSelection(content, root)
    qtbot.addWidget(root)
    root.show()
    qtbot.waitExposed(root)

    composer.setFocus()
    QApplication.clipboard().setText("unchanged")

    # Start in the gutter left of the reading column and drag onto the prompt.
    _drag(root, QPoint(190, 12), QPoint(250, 12))

    assert prompt.selectedText()
    assert root.focusWidget() is prompt

    QTest.keyClick(
        root.focusWidget(), Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == prompt.selectedText()
    assert selection is not None


def test_margin_selection_focuses_a_scroll_area_text_view(qtbot):
    root = QWidget()
    root.resize(520, 120)
    content = QWidget(root)
    content.setGeometry(200, 0, 280, 120)
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 0, 0)
    reply = QTextBrowser(content)
    reply.setPlainText("assistant reply text")
    layout.addWidget(reply)
    composer = QLineEdit(root)
    composer.setGeometry(0, 90, 160, 24)
    selection = TranscriptMarginSelection(content, root)
    qtbot.addWidget(root)
    root.show()
    qtbot.waitExposed(root)

    composer.setFocus()
    QApplication.clipboard().setText("unchanged")

    _drag(root, QPoint(190, 12), QPoint(270, 12))

    assert reply.textCursor().selectedText()
    assert root.focusWidget() is reply

    QTest.keyClick(
        root.focusWidget(), Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == reply.textCursor().selectedText()
    assert selection is not None
