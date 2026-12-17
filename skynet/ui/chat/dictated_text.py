"""Composer text replacement for one live dictation segment."""

from __future__ import annotations

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor

from skynet.domain.speech import bounded_dictation_context
from skynet.ui.shared.theme import color as theme_color


class LiveDictatedRange:
    """Own segment anchors, live formatting, and replacement text state."""

    def __init__(self) -> None:
        self._composer = None
        self._segment_start: QTextCursor | None = None
        self._segment_end: QTextCursor | None = None
        self._live_ranges: list[tuple[QTextCursor, QTextCursor]] = []
        self._current_segment_text = ""
        self._dictation_context = ""

    def attach(self, composer) -> None:
        self._composer = composer

    @property
    def segment_start(self) -> QTextCursor | None:
        return self._segment_start

    @segment_start.setter
    def segment_start(self, value: QTextCursor | None) -> None:
        self._segment_start = value

    @property
    def segment_end(self) -> QTextCursor | None:
        return self._segment_end

    @segment_end.setter
    def segment_end(self, value: QTextCursor | None) -> None:
        self._segment_end = value

    @property
    def live_ranges(self) -> list[tuple[QTextCursor, QTextCursor]]:
        return self._live_ranges

    @live_ranges.setter
    def live_ranges(self, value: list[tuple[QTextCursor, QTextCursor]]) -> None:
        self._live_ranges = value

    @property
    def current_segment_text(self) -> str:
        return self._current_segment_text

    @current_segment_text.setter
    def current_segment_text(self, value: str) -> None:
        self._current_segment_text = value

    @property
    def dictation_context(self) -> str:
        return self._dictation_context

    @dictation_context.setter
    def dictation_context(self, value: str) -> None:
        self._dictation_context = value

    def reset_session(self) -> None:
        self._live_ranges = []
        self._current_segment_text = ""
        self._dictation_context = ""

    def reset(self) -> None:
        self._segment_start = None
        self._segment_end = None
        self._current_segment_text = ""
        self._dictation_context = ""

    def begin_segment(self) -> None:
        self._current_segment_text = ""
        if self._composer is None:
            return
        cursor = self._composer.textCursor()
        if cursor.hasSelection():
            cursor.setPosition(cursor.selectionEnd())
            self._composer.setTextCursor(cursor)
        position = cursor.position()
        document = self._composer.document()
        self._segment_start = QTextCursor(document)
        self._segment_start.setPosition(position)
        self._segment_end = QTextCursor(document)
        self._segment_end.setPosition(position)

    def commit_segment(self) -> None:
        if self._segment_end is None:
            return
        if (self._segment_start is not None
                and self._segment_start.position() != self._segment_end.position()):
            self._live_ranges.append(
                (self._segment_start, self._segment_end))
        if self._current_segment_text.strip():
            previous = self._dictation_context
            combined = (previous + " " + self._current_segment_text).strip()
            self._dictation_context = bounded_dictation_context(combined)
        self._current_segment_text = ""
        self._segment_start = QTextCursor(self._segment_end)
        self._segment_end = QTextCursor(self._segment_end)

    @staticmethod
    def qt_text_units(text: str) -> int:
        return len(text.encode("utf-16-le")) // 2

    @staticmethod
    def common_prefix_length(old: str, new: str) -> int:
        limit = min(len(old), len(new))
        index = 0
        while index < limit and old[index] == new[index]:
            index += 1
        return index

    @staticmethod
    def common_suffix_length(old: str, new: str, prefix: int) -> int:
        limit = min(len(old) - prefix, len(new) - prefix)
        index = 0
        while (index < limit
               and old[len(old) - 1 - index] == new[len(new) - 1 - index]):
            index += 1
        return index

    def dictation_format(self) -> QTextCharFormat:
        fmt = QTextCharFormat()
        ink = QColor(theme_color("text_muted"))
        ink.setAlpha(180)
        fmt.setForeground(ink)
        return fmt

    def clear_live_formatting(self) -> None:
        ranges = list(self._live_ranges)
        if (self._segment_start is not None
                and self._segment_end is not None):
            ranges.append((self._segment_start, self._segment_end))
        self._live_ranges = []
        if not ranges or self._composer is None:
            return
        document = self._composer.document()
        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        for start_cursor, end_cursor in ranges:
            start = min(start_cursor.position(), end_cursor.position())
            end = max(start_cursor.position(), end_cursor.position())
            if end <= start:
                continue
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(QTextCharFormat())
        cursor.endEditBlock()

    def replace_segment(self, text: str) -> None:
        text = str(text or "")
        if not text or self._segment_start is None or self._segment_end is None:
            return
        if self._composer is None:
            return
        start = min(self._segment_start.position(), self._segment_end.position())
        end = max(self._segment_start.position(), self._segment_end.position())
        document = self._composer.document()
        cursor = QTextCursor(document)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        old_text = (
            cursor.selectedText().replace("\u2029", "\n")
            if cursor.hasSelection() else "")
        if old_text == text:
            self._current_segment_text = text
            return
        prefix = self.common_prefix_length(old_text, text)
        suffix = self.common_suffix_length(old_text, text, prefix)
        old_middle = old_text[prefix:len(old_text) - suffix] if suffix else old_text[prefix:]
        new_middle = text[prefix:len(text) - suffix] if suffix else text[prefix:]
        prefix_units = self.qt_text_units(old_text[:prefix])
        old_middle_units = self.qt_text_units(old_middle)
        cursor.setPosition(start + prefix_units)
        if old_middle_units:
            cursor.setPosition(
                start + prefix_units + old_middle_units,
                QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        if old_middle_units and not new_middle:
            cursor.removeSelectedText()
        elif new_middle:
            cursor.insertText(new_middle, self.dictation_format())
        cursor.endEditBlock()
        new_end = start + self.qt_text_units(text)
        self._segment_start = QTextCursor(document)
        self._segment_start.setPosition(start)
        self._segment_end = QTextCursor(document)
        self._segment_end.setPosition(new_end)
        self._current_segment_text = text
