"""Read-only code text with a line-number gutter for File Viewer."""

from __future__ import annotations

from pygments import lex
from pygments.lexers import get_lexer_for_filename
from pygments.lexers.special import TextLexer
from pygments.token import Token
from pygments.util import ClassNotFound
from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QPainter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from skynet.ui.shared.theme import color, syntax_style, theme_colors


class _LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)


class _OverviewArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAccessibleName('File overview')
        self.setToolTip('Changed lines and search matches')
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.editor.overview_area_width(), 0)

    def paintEvent(self, event):
        self.editor.overview_paint_event(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor.overview_press(int(event.position().y()))
            event.accept()
            return
        super().mousePressEvent(event)


class FileTextView(QPlainTextEdit):
    """A bounded, read-only file pane with line numbers and changed-line cues."""

    search_changed = Signal()
    tab_switch_requested = Signal(int)
    _MATCH_LIMIT = 2000
    _SYNTAX_LIMIT = 512 * 1024
    _OVERVIEW_WIDTH = 10
    _OVERVIEW_PADDING = 2

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('fileViewerText')
        self.setAccessibleName('File content')
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._font_size = max(6, self.font().pointSize())
        self._path = ''
        self._syntax_tokens = []
        self._changed_lines: set[int] = set()
        self._search_lines: set[int] = set()
        self._search_query = ''
        self._search_case = False
        self._search_word = False
        self._search_regex = False
        self._search_valid = True
        self._search_matches: list[tuple[int, int]] = []
        self._search_index = -1
        self._search_truncated = False
        self._line_number_area = _LineNumberArea(self)
        self._overview_area = _OverviewArea(self)
        self.blockCountChanged.connect(self._update_line_number_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.verticalScrollBar().valueChanged.connect(
            lambda *_: self._line_number_area.update())
        self._update_line_number_width()

    def line_number_area_width(self):
        digits = len(str(max(1, self.blockCount())))
        return max(38, 12 + self.fontMetrics().horizontalAdvance('9') * digits)

    def overview_area_width(self):
        return self._OVERVIEW_WIDTH

    def _update_line_number_width(self, *_args):
        self.setViewportMargins(
            self.line_number_area_width(), 0, self.overview_area_width(), 0)
        self._position_areas()
        self._overview_area.update()

    def _position_areas(self):
        contents = self.contentsRect()
        self._line_number_area.setGeometry(QRect(
            contents.left(), contents.top(),
            self.line_number_area_width(), contents.height()))
        self._overview_area.setGeometry(QRect(
            contents.right() - self.overview_area_width() + 1,
            contents.top(),
            self.overview_area_width(),
            contents.height()))

    def _update_line_number_area(self, rect, dy):
        if dy:
            self._line_number_area.scroll(0, dy)
        else:
            self._line_number_area.update(
                0, rect.y(), self._line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_number_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_areas()

    def line_number_area_paint_event(self, event):
        painter = QPainter(self._line_number_area)
        try:
            painter.fillRect(event.rect(), QColor(color('code_bg')))
            text_color = QColor(color('text_faint'))
            changed_marker = QColor(color('diff_add_text'))
            block = self.firstVisibleBlock()
            number = block.blockNumber()
            top = round(self.blockBoundingGeometry(block).translated(
                self.contentOffset()).top())
            bottom = top + round(self.blockBoundingRect(block).height())
            width = self._line_number_area.width()
            height = self.fontMetrics().height()
            while block.isValid() and top <= event.rect().bottom():
                if block.isVisible() and bottom >= event.rect().top():
                    painter.setPen(text_color)
                    painter.drawText(
                        0, top, width - 7, height,
                        Qt.AlignmentFlag.AlignRight, str(number + 1))
                    if number + 1 in self._changed_lines:
                        painter.fillRect(
                            QRect(2, top, 2, max(2, height)), changed_marker)
                block = block.next()
                top = bottom
                bottom = (top + round(self.blockBoundingRect(block).height())
                          if block.isValid() else top)
                number += 1
        finally:
            painter.end()

    def overview_paint_event(self, event):
        painter = QPainter(self._overview_area)
        try:
            painter.fillRect(event.rect(), QColor(color('code_bg')))
            width = self._overview_area.width()
            height = self._overview_area.height()
            if width <= 0 or height <= 0:
                return
            pad = self._OVERVIEW_PADDING
            painter.fillRect(
                QRect(width // 2, pad, 1, max(0, height - 2 * pad)),
                QColor(color('border')))
            line_count = max(1, self.blockCount())
            span = max(1, line_count - 1)
            available = max(1, height - 2 * pad)
            marker_width = max(2, width // 2 - 1)
            for lines, tint, x in (
                    (self._changed_lines, color('diff_add_text'), 1),
                    (self._search_lines, color('warning'),
                     width - marker_width - 1)):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(tint))
                for line in sorted(lines):
                    line = max(1, min(line_count, line))
                    y = pad + int((line - 1) * available / span)
                    painter.fillRect(QRect(x, y, marker_width, 2), tint)
        finally:
            painter.end()

    def overview_press(self, y):
        line_count = max(1, self.blockCount())
        pad = self._OVERVIEW_PADDING
        available = max(1, self._overview_area.height() - 2 * pad)
        ratio = (y - pad) / available
        line = 1 + round(max(0.0, min(1.0, ratio)) * (line_count - 1))
        self.scroll_to_line(max(1, min(line_count, line)))

    def set_path(self, path):
        self._path = str(path or '')

    def set_plain_text(self, text, changed_lines=None, *, syntax_highlight=True):
        text = text if isinstance(text, str) else ''
        self.setPlainText(text)
        self._rebuild_syntax(text, syntax_highlight)
        self._update_search(move=False)
        self.set_changed_lines(changed_lines or ())
        self._update_line_number_width()

    def set_changed_lines(self, lines):
        changed = set()
        for value in lines or ():
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                changed.add(value)
        self._changed_lines = changed
        self._apply_highlights()
        self._line_number_area.update()
        self._overview_area.update()

    def _rebuild_syntax(self, text, enabled):
        self._syntax_tokens = []
        if not enabled or not text or len(text) > self._SYNTAX_LIMIT:
            return
        try:
            lexer = get_lexer_for_filename(self._path or 'text.txt')
        except ClassNotFound:
            lexer = TextLexer()
        try:
            tokens = []
            position = 0
            for ttype, value in lex(text, lexer):
                if not value:
                    continue
                length = (len(value) if value.isascii()
                          else len(value.encode('utf-16-le')) // 2)
                if length <= 0:
                    continue
                tokens.append((position, length, ttype))
                position += length
        except Exception:  # noqa: BLE001 - boundary: optional highlighting
            tokens = []
        self._syntax_tokens = tokens
        self._apply_syntax()

    @staticmethod
    def _syntax_format(entry):
        if not entry:
            return None
        char_format = QTextCharFormat()
        changed = False
        if entry.get('color'):
            char_format.setForeground(QColor(f"#{entry['color']}"))
            changed = True
        if entry.get('bold'):
            char_format.setFontWeight(QFont.Weight.Bold)
            changed = True
        if entry.get('italic'):
            char_format.setFontItalic(True)
            changed = True
        if entry.get('underline'):
            char_format.setFontUnderline(True)
            changed = True
        return char_format if changed else None

    def _apply_syntax(self):
        if not self._syntax_tokens:
            return
        style = syntax_style()
        cursor = QTextCursor(self.document())
        formats = {}
        cursor.beginEditBlock()
        try:
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.setCharFormat(QTextCharFormat())
            span_start = span_end = None
            span_format = None

            def flush_span():
                nonlocal span_start, span_end, span_format
                if span_format is not None:
                    cursor.setPosition(span_start)
                    cursor.setPosition(
                        span_end, QTextCursor.MoveMode.KeepAnchor)
                    cursor.mergeCharFormat(span_format)
                span_start = span_end = span_format = None

            for start, length, ttype in self._syntax_tokens:
                if ttype in Token.Text:
                    flush_span()
                    continue
                if ttype not in formats:
                    formats[ttype] = self._syntax_format(
                        style.style_for_token(ttype))
                char_format = formats[ttype]
                if char_format is None:
                    flush_span()
                    continue
                end = start + length
                if (span_format is not None and span_format is char_format
                        and span_end == start):
                    span_end = end
                    continue
                flush_span()
                span_start, span_end, span_format = start, end, char_format
            flush_span()
        finally:
            cursor.endEditBlock()

    def _apply_highlights(self):
        selections = []
        if self._changed_lines:
            background = QColor(
                theme_colors().get('change_bg', color('selection')))
            document = self.document()
            for line in sorted(self._changed_lines):
                block = document.findBlockByNumber(line - 1)
                if not block.isValid():
                    continue
                selection = QTextEdit.ExtraSelection()
                selection.format.setBackground(background)
                selection.format.setProperty(
                    QTextFormat.Property.FullWidthSelection, True)
                selection.cursor = QTextCursor(block)
                selections.append(selection)
        selections.extend(self._search_selections())
        self.setExtraSelections(selections)

    def _search_selections(self):
        if not self._search_matches:
            return []
        normal = QColor(theme_colors().get('selection', color('selection')))
        current_bg = QColor(theme_colors().get('accent', color('selection')))
        current_fg = QColor(theme_colors().get('accent_text', color('text')))
        selections = []
        for index, (start, end) in enumerate(self._search_matches):
            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            if index == self._search_index:
                selection.format.setBackground(current_bg)
                selection.format.setForeground(current_fg)
            else:
                selection.format.setBackground(normal)
            selections.append(selection)
        return selections

    @property
    def search_valid(self):
        return self._search_valid

    @property
    def match_count(self):
        return len(self._search_matches)

    @property
    def match_limit_reached(self):
        return self._search_truncated

    @property
    def current_match(self):
        if 0 <= self._search_index < len(self._search_matches):
            return self._search_index + 1
        return 0

    @property
    def font_size(self):
        return self._font_size

    def set_font_size(self, size):
        try:
            size = max(6, min(48, int(size)))
        except (TypeError, ValueError):
            return self._font_size
        if size != self._font_size:
            self._font_size = size
            font = QFont(self.font())
            font.setPointSize(size)
            self.setFont(font)
            self._update_line_number_width()
            contents = self.contentsRect()
            self._line_number_area.setGeometry(QRect(
                contents.left(), contents.top(),
                self.line_number_area_width(), contents.height()))
            self._line_number_area.update()
        return self._font_size

    def adjust_font_size(self, delta):
        return self.set_font_size(self._font_size + int(delta))

    def set_search(self, query, *, case_sensitive=False, whole_words=False,
                   regex=False, move=True):
        self._search_query = str(query or '')
        self._search_case = bool(case_sensitive)
        self._search_word = bool(whole_words)
        self._search_regex = bool(regex)
        self._update_search(move=bool(move))

    def clear_search(self):
        self.set_search('', move=False)

    def _update_search(self, move):
        self._search_valid = True
        self._search_matches = []
        self._search_index = -1
        self._search_truncated = False
        if self._search_query:
            matches, error, truncated = self._collect_matches()
            if error:
                self._search_valid = False
            else:
                self._search_matches = matches
                self._search_truncated = truncated
        document = self.document()
        self._search_lines = {
            document.findBlock(start).blockNumber() + 1
            for start, _end in self._search_matches
        }
        if move and self._search_matches:
            self._search_index = self._index_from_cursor(include_current=True)
            self._select_match(self._search_index)
        self._apply_highlights()
        self._overview_area.update()
        self.search_changed.emit()

    def _collect_matches(self):
        document = self.document()
        matches = []
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        if self._search_regex:
            pattern = QRegularExpression(self._search_query)
            if not pattern.isValid():
                return [], 'Invalid regular expression', False
            options = pattern.patternOptions()
            if not self._search_case:
                options |= QRegularExpression.PatternOption.CaseInsensitiveOption
            if self._search_word:
                pattern.setPattern(f'\\b(?:{pattern.pattern()})\\b')
            pattern.setPatternOptions(options)
            finder = pattern
            flags = QTextDocument.FindFlags()
        else:
            finder = self._search_query
            flags = QTextDocument.FindFlags()
            if self._search_case:
                flags |= QTextDocument.FindFlag.FindCaseSensitively
            if self._search_word:
                flags |= QTextDocument.FindFlag.FindWholeWords
        while True:
            found = document.find(finder, cursor, flags)
            if found.isNull():
                break
            start = found.selectionStart()
            end = found.selectionEnd()
            if end <= start:
                if not cursor.movePosition(
                        QTextCursor.MoveOperation.NextCharacter):
                    break
                continue
            matches.append((start, end))
            if len(matches) >= self._MATCH_LIMIT:
                return matches, '', True
            cursor.setPosition(end)
        return matches, '', False

    def _index_from_cursor(self, backward=False, include_current=False):
        if not self._search_matches:
            return -1
        cursor = self.textCursor()
        if backward:
            # Exclude the current selection so Shift+F3 steps off the match
            # that Enter/F3 just selected.
            boundary = (cursor.selectionStart() if cursor.hasSelection()
                        else cursor.position())
            for index in range(len(self._search_matches) - 1, -1, -1):
                if self._search_matches[index][1] <= boundary:
                    return index
            return len(self._search_matches) - 1
        if cursor.hasSelection():
            boundary = (cursor.selectionStart() if include_current
                        else cursor.selectionEnd())
        else:
            boundary = cursor.position()
        for index, (start, _end) in enumerate(self._search_matches):
            if start >= boundary:
                return index
        return 0

    def _select_match(self, index):
        if not 0 <= index < len(self._search_matches):
            return
        start, end = self._search_matches[index]
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        self.centerCursor()

    def find_next(self, backward=False):
        if not self._search_query or not self._search_matches:
            return False
        cursor = self.textCursor()
        if self._search_index >= 0:
            start, end = self._search_matches[self._search_index]
            if (cursor.selectionStart(), cursor.selectionEnd()) != (start, end):
                self._search_index = -1
        if self._search_index < 0:
            self._search_index = self._index_from_cursor(backward=backward)
        else:
            step = -1 if backward else 1
            self._search_index = (
                self._search_index + step) % len(self._search_matches)
        self._select_match(self._search_index)
        self._apply_highlights()
        self.search_changed.emit()
        return True

    def set_wrapped(self, wrapped):
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if wrapped
            else QPlainTextEdit.LineWrapMode.NoWrap)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.adjust_font_size(1 if delta > 0 else -1)
                event.accept()
                return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            key = event.key()
            if key == Qt.Key.Key_PageDown:
                self.tab_switch_requested.emit(1)
                event.accept()
                return
            if key == Qt.Key.Key_PageUp:
                self.tab_switch_requested.emit(-1)
                event.accept()
                return
            if key == Qt.Key.Key_Tab:
                step = (-1 if event.modifiers()
                        & Qt.KeyboardModifier.ShiftModifier else 1)
                self.tab_switch_requested.emit(step)
                event.accept()
                return
        super().keyPressEvent(event)

    def scroll_to_line(self, line):
        if not isinstance(line, int) or isinstance(line, bool) or line < 1:
            return
        block = self.document().findBlockByNumber(line - 1)
        if not block.isValid():
            return
        cursor = QTextCursor(block)
        self.setTextCursor(cursor)
        self.centerCursor()

    def apply_theme(self):
        self._apply_syntax()
        self._apply_highlights()
        self._line_number_area.update()
        self._overview_area.update()
