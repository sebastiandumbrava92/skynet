"""Syntax-highlighted code block widget."""

from collections import OrderedDict
from math import ceil
from typing import Any

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.lexers.special import TextLexer
from pygments.util import ClassNotFound
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontDatabase, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
)

from skynet.platform.perf import ENABLED as PERF_ENABLED
from skynet.platform.perf import perf_span
from skynet.ui.shared.theme import color, icon_pixmap, syntax_style
from skynet.ui.shared.widgets.components import CopyGlyphButton

_HTML_FORMATTERS: dict[str, HtmlFormatter] = {}

# Lexer instances and rendered HTML are reused across cards, chat switches, and
# theme changes. The HTML cache is bounded by entry count and source size so a
# long streaming code block cannot grow it without limit.
_LEXERS: dict[str, Any] = {}
_HIGHLIGHT_CACHE: OrderedDict[tuple[str, str | None, str], str] = OrderedDict()
_HIGHLIGHT_CACHE_LIMIT = 64
_HIGHLIGHT_CACHE_MAX_CODE = 16_384
CODE_HIGHLIGHT_LIMIT = 64_000


def _lexer_for(language):
    key = language or ''
    lexer = _LEXERS.get(key)
    if lexer is None:
        try:
            lexer = get_lexer_by_name(language) if language else TextLexer()
        except ClassNotFound:
            lexer = TextLexer()
        _LEXERS[key] = lexer
    return lexer


def _highlight_html(language, code):
    style = syntax_style()
    key = (style, language, code)
    cached = _HIGHLIGHT_CACHE.get(key)
    if cached is not None:
        _HIGHLIGHT_CACHE.move_to_end(key)
        return cached
    rendered = highlight(code, _lexer_for(language), _html_formatter())
    if len(code) <= _HIGHLIGHT_CACHE_MAX_CODE:
        _HIGHLIGHT_CACHE[key] = rendered
        while len(_HIGHLIGHT_CACHE) > _HIGHLIGHT_CACHE_LIMIT:
            _HIGHLIGHT_CACHE.popitem(last=False)
    return rendered



def _html_formatter():
    style = syntax_style()
    formatter = _HTML_FORMATTERS.get(style)
    if formatter is None:
        formatter = HtmlFormatter(noclasses=True, style=style, nowrap=False,
                                  linenos=False, nobackground=True)
        _HTML_FORMATTERS[style] = formatter
    return formatter



class CodeBlock(QFrame):
    def __init__(self, language, code, parent=None):
        super().__init__(parent)
        self.setObjectName('codeBlock')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 11)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 0)
        self.mark = QLabel()
        self.mark.setFixedSize(12, 12)
        self.mark.setPixmap(icon_pixmap('file', 12, color('text_faint'), 1.5))
        header.addWidget(self.mark)
        self.language = QLabel()
        self.language.setObjectName('eventMeta')
        header.addWidget(self.language)
        header.addStretch(1)
        self.copy_button = CopyGlyphButton(
            self, tooltip='Copy code', glyph_size=12, size=18)
        self.copy_button.clicked.connect(self._copy_code)
        header.addWidget(self.copy_button)
        layout.addLayout(header)
        self.view = QTextBrowser()
        self.view.setReadOnly(True)
        self.view.setOpenLinks(False)
        self.view.setOpenExternalLinks(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.view.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 5px; }}')
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.view)
        self._source = None
        self._streaming = False
        self.update_code(language, code)

    def _copy_code(self):
        QApplication.clipboard().setText(self.code)
        self.copy_button.flash()

    def apply_theme(self):
        """Re-highlight code with the active theme's syntax colors."""
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 5px; }}')
        self.mark.setPixmap(icon_pixmap('file', 12, color('text_faint'), 1.5))
        self.copy_button.refresh_theme()
        if self._streaming:
            # The open block is plain text until its fence closes; the final
            # render will highlight it with the new theme.
            return
        self._source = None
        self.update_code(getattr(self, '_language_source', ''), self.code)

    def update_code(self, language, code, streaming=False):
        streaming = bool(streaming)
        if self._source == (language, code, streaming):
            return
        self._source = (language, code, streaming)
        self._language_source = language
        self.code = code
        self._streaming = streaming
        self.language.setText(language or 'Plain text')
        self.language.setTextFormat(Qt.TextFormat.PlainText)
        line_count = max(1, code.count('\n') + (0 if code.endswith('\n') else 1))
        height = line_count * 19 + 28
        self.view.setFixedHeight(max(54, min(380, height)))
        if streaming:
            # Syntax highlighting an unfinished block is quadratic: Pygments
            # re-tokenizes the whole block on every chunk. Show plain text and
            # highlight once when the fence closes. Append only the new suffix
            # so Qt does not re-parse the whole document each chunk.
            previous = getattr(self, '_stream_code', None)
            if previous is None or not code.startswith(previous):
                self.view.setPlainText(code)
            else:
                delta = code[len(previous):]
                if delta:
                    cursor = self.view.textCursor()
                    cursor.movePosition(QTextCursor.MoveOperation.End)
                    cursor.insertText(delta)
            self._stream_code = code
            return
        self._stream_code = None
        if len(code) > CODE_HIGHLIGHT_LIMIT:
            # Very large blocks are usually logs or generated data; plain text
            # keeps the completion frame responsive.
            self.view.setPlainText(code)
        elif PERF_ENABLED:
            with perf_span("stream.code.highlight", chars=len(code), language=language):
                self.view.setHtml(_highlight_html(language, code))
        else:
            self.view.setHtml(_highlight_html(language, code))
        QTimer.singleShot(0, self._sync_height)

    def _sync_height(self):
        if getattr(self, '_syncing_height', False):
            return
        try:
            width = self.view.viewport().width()
        except RuntimeError:
            return
        if width <= 10:
            return
        self._syncing_height = True
        try:
            document = self.view.document()
            document.setTextWidth(width)
            height = document.size().height()
            scrollbar = 0
            if document.size().width() > width + 1:
                scrollbar = self.view.horizontalScrollBar().sizeHint().height()
            self.view.setFixedHeight(max(54, min(420, ceil(height) + 16 + scrollbar)))
        except RuntimeError:
            pass
        finally:
            self._syncing_height = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()


