"""Composer keyboard navigation at the bottom of a multi-line draft."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from skynet.ui.shared.widgets.composer import Composer

FIRST_LINE = "first line"


def _composer(qtbot, text):
    composer = Composer()
    qtbot.addWidget(composer)
    composer.setPlainText(text)
    return composer


def _put_cursor_on_last_line(composer):
    cursor = QTextCursor(composer.document().lastBlock())
    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
    composer.setTextCursor(cursor)


def test_down_on_last_line_of_multiline_draft_moves_to_end(qtbot):
    composer = _composer(qtbot, f"{FIRST_LINE}\nsecond line")
    _put_cursor_on_last_line(composer)

    QTest.keyClick(composer, Qt.Key.Key_Down)

    assert composer.textCursor().position() == composer.document().characterCount() - 1


def test_shift_down_on_last_line_of_multiline_draft_selects_to_end(qtbot):
    composer = _composer(qtbot, f"{FIRST_LINE}\nsecond line")
    _put_cursor_on_last_line(composer)

    QTest.keyClick(composer, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)

    cursor = composer.textCursor()
    assert cursor.position() == composer.document().characterCount() - 1
    assert cursor.hasSelection()
    assert cursor.selectionStart() == len(FIRST_LINE) + 1


def test_down_inside_multiline_draft_still_moves_to_the_next_line(qtbot):
    composer = _composer(qtbot, f"{FIRST_LINE}\nsecond line")
    composer.setTextCursor(QTextCursor(composer.document().firstBlock()))

    QTest.keyClick(composer, Qt.Key.Key_Down)

    assert composer.textCursor().position() == len(FIRST_LINE) + 1
