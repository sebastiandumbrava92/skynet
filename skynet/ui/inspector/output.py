"""Searchable, ANSI-aware output viewer for the Inspect window."""

from __future__ import annotations

import re

from PySide6.QtGui import (
    QColor,
    QFont,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from skynet.platform.files import write_private_text
from skynet.ui.shared.theme import color, icon, theme_colors
from skynet.ui.shared.widgets.components import copy_with_feedback, label

ANSI_RE = re.compile(
    r"\x1b\[([0-9;]*)m"
    r"|\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))"
)

ANSI_COLORS = {
    30: "#3b4048", 31: "#e06c75", 32: "#98c379", 33: "#e5c07b",
    34: "#61afef", 35: "#c678dd", 36: "#56b6c2", 37: "#dcdfe4",
    90: "#7b8496", 91: "#ff7b86", 92: "#b5e890", 93: "#ffd68a",
    94: "#7cc4ff", 95: "#e29bff", 96: "#7fd6e0", 97: "#ffffff",
}

# The sixteen ANSI slots resolve through the active theme so terminal output
# stays legible in light themes instead of rendering near-white on white.
ANSI_FOREGROUND_ROLES = (
    "text_faint", "danger", "success", "warning",
    "info", "accent", "accent_alt", "text",
)
ANSI_BACKGROUND_ROLES = (
    "surface", "danger_bg", "success_bg", "warning_bg",
    "info_bg", "accent_soft", "accent_alt_soft", "surface_raised",
)

DEFAULT_PAGE = 120_000
MAX_SEARCH_PAGE = 600_000
MAX_FOLLOW_PAGE = 600_000


def strip_ansi(text):
    """Remove terminal escape sequences for copying, saving, and reports."""
    return ANSI_RE.sub("", str(text or ""))


def _ends_mid_escape(text):
    """Return whether ``text`` ends inside a terminal escape sequence."""
    index = str(text or "").rfind("\x1b")
    return index >= 0 and ANSI_RE.match(text, index) is None


def _ansi_palette(colors=None):
    """Map the sixteen basic ANSI slots onto theme-aware colors."""
    colors = colors if isinstance(colors, dict) else theme_colors()
    palette = {}
    for index, role in enumerate(ANSI_FOREGROUND_ROLES):
        value = colors.get(role)
        if value:
            palette[30 + index] = value
            palette[90 + index] = value
    for index, role in enumerate(ANSI_BACKGROUND_ROLES):
        value = colors.get(role)
        if value:
            palette[40 + index] = value
            palette[100 + index] = value
    return palette


def _xterm_color(value, palette=None):
    palette = palette or {}
    value = max(0, min(255, value))
    if value < 8:
        return palette.get(30 + value, ANSI_COLORS.get(30 + value, ANSI_COLORS[37]))
    if value < 16:
        return palette.get(90 + value - 8, ANSI_COLORS.get(90 + value - 8, ANSI_COLORS[97]))
    if value < 232:
        value -= 16
        red, value = divmod(value, 36)
        green, blue = divmod(value, 6)
        return f"#{red * 51:02x}{green * 51:02x}{blue * 51:02x}"
    shade = 8 + (value - 232) * 10
    return f"#{shade:02x}{shade:02x}{shade:02x}"


def _extended_color(codes, index, palette=None):
    if index + 1 >= len(codes):
        return None, index
    mode = codes[index + 1]
    if mode == 5 and index + 2 < len(codes):
        return _xterm_color(codes[index + 2], palette), index + 2
    if mode == 2 and index + 4 < len(codes):
        red, green, blue = codes[index + 2:index + 5]
        return (f"#{max(0, min(255, red)):02x}"
                f"{max(0, min(255, green)):02x}"
                f"{max(0, min(255, blue)):02x}"), index + 4
    return None, index


class OutputViewer(QWidget):
    """Plain-text output with ANSI color, search, wrapping, and lazy chunks."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_text = ""
        self._rendered_text = ""
        self._ansi_state = {}
        self._visible_limit = DEFAULT_PAGE
        self._wrapped = False
        self._follow = False
        self._auto_scroll = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)
        self.search = QLineEdit()
        self.search.setObjectName("inspectorOutputSearch")
        self.search.setPlaceholderText("Find in output…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Find in output")
        self.search.returnPressed.connect(lambda: self.find(1))
        self.search.textChanged.connect(lambda *_: self._update_match_status())
        toolbar.addWidget(self.search, 1)
        self.match_status = label("", muted=True)
        self.match_status.setObjectName("inspectorOutputMatch")
        self.match_status.hide()
        toolbar.addWidget(self.match_status)
        self.prev_button = QPushButton()
        self.prev_button.setObjectName("quiet")
        self.prev_button.setIcon(icon("chevron-up", color("text_muted"), 12))
        self.prev_button.setAccessibleName("Previous output match")
        self.prev_button.setToolTip("Previous match")
        self.prev_button.clicked.connect(lambda: self.find(-1))
        toolbar.addWidget(self.prev_button)
        self.next_button = QPushButton()
        self.next_button.setObjectName("quiet")
        self.next_button.setIcon(icon("chevron-down", color("text_muted"), 12))
        self.next_button.setAccessibleName("Next output match")
        self.next_button.setToolTip("Next match")
        self.next_button.clicked.connect(lambda: self.find(1))
        toolbar.addWidget(self.next_button)
        self.wrap_button = QPushButton("Wrap")
        self.wrap_button.setObjectName("filterChip")
        self.wrap_button.setCheckable(True)
        self.wrap_button.setAccessibleName("Wrap output lines")
        self.wrap_button.setToolTip("Toggle line wrapping")
        self.wrap_button.toggled.connect(self.set_wrapped)
        toolbar.addWidget(self.wrap_button)
        self.follow_button = QPushButton("Follow")
        self.follow_button.setObjectName("filterChip")
        self.follow_button.setCheckable(True)
        self.follow_button.setAccessibleName("Follow new output")
        self.follow_button.setToolTip(
            "Keep the newest output in view while this activity updates")
        self.follow_button.toggled.connect(self.set_follow)
        toolbar.addWidget(self.follow_button)
        self.copy_button = QPushButton()
        self.copy_button.setObjectName("quiet")
        self.copy_button.setIcon(icon("copy", color("text_muted"), 13))
        self.copy_button.setAccessibleName("Copy all output")
        self.copy_button.setToolTip("Copy the full output to the clipboard")
        self.copy_button.clicked.connect(self.copy_all)
        toolbar.addWidget(self.copy_button)
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("quiet")
        self.save_button.setIcon(icon("notes", color("text_muted"), 13))
        self.save_button.setAccessibleName("Save output to a file")
        self.save_button.setToolTip("Save the full output to a file")
        self.save_button.clicked.connect(self.save)
        toolbar.addWidget(self.save_button)
        layout.addLayout(toolbar)

        self.pagination_row = QWidget()
        pagination = QHBoxLayout(self.pagination_row)
        pagination.setContentsMargins(0, 0, 0, 0)
        pagination.setSpacing(6)
        self.pagination_note = label("", muted=True)
        self.pagination_note.setWordWrap(True)
        pagination.addWidget(self.pagination_note, 1)
        self.load_more_button = QPushButton("Load more")
        self.load_more_button.setObjectName("quiet")
        self.load_more_button.setAccessibleName("Load the next output chunk")
        self.load_more_button.clicked.connect(self.load_more)
        pagination.addWidget(self.load_more_button)
        self.pagination_row.hide()
        layout.addWidget(self.pagination_row)

        self.view = QPlainTextEdit()
        self.view.setObjectName("inspectorOutputView")
        self.view.setAccessibleName("Tool output")
        self.view.setReadOnly(True)
        self.view.setUndoRedoEnabled(False)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.verticalScrollBar().valueChanged.connect(
            self._scroll_changed)
        layout.addWidget(self.view, 1)

    def apply_theme(self):
        self.prev_button.setIcon(
            icon("chevron-up", color("text_muted"), 12))
        self.next_button.setIcon(
            icon("chevron-down", color("text_muted"), 12))
        self.save_button.setIcon(
            icon("notes", color("text_muted"), 13))
        self.copy_button.setIcon(
            icon("copy", color("text_muted"), 13))
        if self._full_text:
            scroll = self.view.verticalScrollBar().value()
            self._render(preserve_selection=True)
            if self._follow:
                self._scroll_to_bottom()
            else:
                self._set_scroll(scroll)

    def set_content(self, text):
        text = str(text or "")
        if text == self._full_text and self.view.toPlainText():
            return
        previous = self._full_text
        appended = (bool(previous) and text.startswith(previous)
                    and not _ends_mid_escape(previous))
        scroll = self.view.verticalScrollBar().value()
        if not appended:
            self._visible_limit = DEFAULT_PAGE
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self._full_text = text
        if self._follow:
            self._visible_limit = max(
                self._visible_limit,
                min(len(text), MAX_FOLLOW_PAGE))
        if appended and text.startswith(self._rendered_text):
            self._append_rendered()
            if self._follow:
                self._scroll_to_bottom()
            else:
                self._set_scroll(scroll)
            self._update_match_status()
            return
        self._render(preserve_selection=appended)
        if not appended:
            self._set_scroll(0)
        elif self._follow:
            self._scroll_to_bottom()
        else:
            self._set_scroll(scroll)
        self._update_match_status()

    def clear(self):
        self._full_text = ""
        self._rendered_text = ""
        self._ansi_state = {}
        self._visible_limit = DEFAULT_PAGE
        self._follow = False
        self.follow_button.blockSignals(True)
        self.follow_button.setChecked(False)
        self.follow_button.blockSignals(False)
        self.view.clear()
        self.pagination_row.hide()
        self._update_match_status()

    def text(self):
        return self._full_text

    def set_wrapped(self, wrapped):
        wrapped = bool(wrapped)
        self._wrapped = wrapped
        self.wrap_button.blockSignals(True)
        self.wrap_button.setChecked(wrapped)
        self.wrap_button.blockSignals(False)
        self.view.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if wrapped
            else QPlainTextEdit.LineWrapMode.NoWrap)

    def is_wrapped(self):
        return self._wrapped

    def set_follow(self, follow):
        follow = bool(follow)
        self._follow = follow
        self.follow_button.blockSignals(True)
        self.follow_button.setChecked(follow)
        self.follow_button.blockSignals(False)
        if follow:
            target = min(len(self._full_text), MAX_FOLLOW_PAGE)
            if target > self._visible_limit:
                self._visible_limit = target
                if self._full_text.startswith(self._rendered_text):
                    self._append_rendered()
                else:
                    self._render(preserve_selection=True)
            self._scroll_to_bottom()
            self._update_match_status()

    def _scroll_to_bottom(self):
        bar = self.view.verticalScrollBar()
        self._auto_scroll = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scroll = False

    def _set_scroll(self, value):
        bar = self.view.verticalScrollBar()
        self._auto_scroll = True
        try:
            bar.setValue(min(max(0, value), bar.maximum()))
        finally:
            self._auto_scroll = False

    def _scroll_changed(self, value):
        if self._auto_scroll or not self._follow:
            return
        bar = self.view.verticalScrollBar()
        if value < bar.maximum() - 8:
            self.set_follow(False)

    def _render(self, preserve_selection=False):
        text = self._full_text[:self._visible_limit]
        palette = _ansi_palette()
        selection = self._selection_state() if preserve_selection else None
        previous_auto = self._auto_scroll
        self._auto_scroll = True
        self.view.setUpdatesEnabled(False)
        try:
            self.view.clear()
            cursor = self.view.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            self._ansi_state = self._insert_ansi(cursor, text, palette=palette)
            self._rendered_text = text
            if selection is not None:
                self._restore_selection(selection)
            else:
                cursor.movePosition(QTextCursor.MoveOperation.Start)
                self.view.setTextCursor(cursor)
        finally:
            self.view.setUpdatesEnabled(True)
            self._auto_scroll = previous_auto
        self._update_pagination()

    def _append_rendered(self):
        target = self._full_text[:self._visible_limit]
        if target == self._rendered_text:
            self._update_pagination()
            return
        if not target.startswith(self._rendered_text):
            self._render(preserve_selection=True)
            return
        segment = target[len(self._rendered_text):]
        if segment:
            cursor = QTextCursor(self.view.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self._ansi_state = self._insert_ansi(
                cursor, segment, state=self._ansi_state,
                palette=_ansi_palette())
            self._rendered_text = target
        self._update_pagination()

    def _update_pagination(self):
        shown = len(self._rendered_text)
        hidden = max(0, len(self._full_text) - shown)
        self.pagination_row.setVisible(hidden > 0)
        if not hidden:
            self.pagination_note.setText("")
            self.load_more_button.setEnabled(True)
            return
        capped = shown >= MAX_SEARCH_PAGE
        self.load_more_button.setEnabled(not capped)
        if capped:
            self.pagination_note.setText(
                f"Showing the first {shown:,} of "
                f"{len(self._full_text):,} characters · viewer limit reached.")
        else:
            self.pagination_note.setText(
                f"Showing {shown:,} of {len(self._full_text):,} "
                f"characters · {hidden:,} not loaded.")

    def _selection_state(self):
        cursor = self.view.textCursor()
        if not cursor.hasSelection():
            return None
        return cursor.position(), cursor.anchor()

    def _restore_selection(self, state):
        position, anchor = state
        length = max(0, self.view.document().characterCount() - 1)
        position = min(position, length)
        anchor = min(anchor, length)
        cursor = self.view.textCursor()
        cursor.setPosition(anchor)
        cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
        self.view.setTextCursor(cursor)

    def load_more(self):
        if len(self._full_text) <= self._visible_limit:
            return
        scroll = self.view.verticalScrollBar().value()
        self._visible_limit = min(
            len(self._full_text), MAX_SEARCH_PAGE, self._visible_limit + DEFAULT_PAGE)
        self._append_rendered()
        if self._follow:
            self._scroll_to_bottom()
        else:
            self._set_scroll(scroll)

    def _insert_ansi(self, cursor, text, state=None, palette=None):
        state = dict(state) if state else {
            "fg": None,
            "bg": None,
            "bold": False,
            "dim": False,
            "italic": False,
            "underline": False,
            "inverse": False,
        }
        palette = palette if palette is not None else _ansi_palette()
        position = 0
        for match in ANSI_RE.finditer(text):
            chunk = text[position:match.start()]
            if chunk:
                cursor.insertText(chunk, self._format(state))
            codes = match.group(1)
            if codes is not None:
                self._apply_sgr(state, codes, palette)
            position = match.end()
        tail = text[position:]
        if tail:
            cursor.insertText(tail, self._format(state))
        return state

    @staticmethod
    def _format(state):
        fmt = QTextCharFormat()
        foreground = state.get("fg")
        background = state.get("bg")
        if state.get("inverse"):
            foreground, background = (
                background or color("code_bg"),
                foreground or color("text"),
            )
        if foreground:
            fmt.setForeground(QColor(foreground))
        if background:
            fmt.setBackground(QColor(background))
        if state.get("bold"):
            fmt.setFontWeight(QFont.Weight.Bold)
        elif state.get("dim"):
            fmt.setFontWeight(QFont.Weight.Light)
        if state.get("italic"):
            fmt.setFontItalic(True)
        if state.get("underline"):
            fmt.setFontUnderline(True)
        return fmt

    @staticmethod
    def _apply_sgr(state, value, palette=None):
        palette = palette or {}
        if not value:
            codes = [0]
        else:
            try:
                codes = [int(part) if part else 0 for part in value.split(";")]
            except ValueError:
                return
        index = 0
        while index < len(codes):
            code = codes[index]
            if code == 0:
                state.update(
                    fg=None, bg=None, bold=False, dim=False,
                    italic=False, underline=False, inverse=False)
            elif code == 1:
                state["bold"] = True
            elif code == 2:
                state["dim"] = True
            elif code == 3:
                state["italic"] = True
            elif code == 4:
                state["underline"] = True
            elif code == 7:
                state["inverse"] = True
            elif code == 22:
                state["bold"] = False
                state["dim"] = False
            elif code == 23:
                state["italic"] = False
            elif code == 24:
                state["underline"] = False
            elif code == 27:
                state["inverse"] = False
            elif 30 <= code <= 37:
                state["fg"] = palette.get(code) or ANSI_COLORS.get(code)
            elif code == 39:
                state["fg"] = None
            elif 40 <= code <= 47:
                state["bg"] = palette.get(code) or ANSI_COLORS.get(code - 10)
            elif code == 49:
                state["bg"] = None
            elif 90 <= code <= 97:
                state["fg"] = palette.get(code) or ANSI_COLORS.get(code)
            elif 100 <= code <= 107:
                state["bg"] = palette.get(code) or ANSI_COLORS.get(code - 60)
            elif code in (38, 48):
                value_color, index = _extended_color(codes, index, palette)
                if value_color:
                    state["fg" if code == 38 else "bg"] = value_color
            index += 1

    def _update_match_status(self):
        query = self.search.text().strip()
        if not query or not self._full_text:
            self.match_status.hide()
            return
        total = strip_ansi(self._full_text[:MAX_SEARCH_PAGE]).casefold().count(query.casefold())
        if not total:
            self.match_status.setText("No matches")
        else:
            current = self._current_match_index(query)
            self.match_status.setText(
                f"{current} of {total}" if current else f"{total} matches")
        self.match_status.show()

    def _current_match_index(self, query):
        cursor = self.view.textCursor()
        if not cursor.hasSelection():
            return 0
        position = min(cursor.selectionStart(), cursor.position())
        plain = self.view.toPlainText()
        if plain[position:position + len(query)].casefold() != query.casefold():
            return 0
        return plain[:position].casefold().count(query.casefold()) + 1

    def find(self, direction):
        query = self.search.text()
        if not query or not self.view.toPlainText():
            self._update_match_status()
            return False
        flags = (QTextDocument.FindFlag.FindBackward if direction < 0
                 else QTextDocument.FindFlags())
        while True:
            found = self.view.find(query, flags)
            if found:
                self._update_match_status()
                return True
            if (len(self._full_text) <= self._visible_limit
                    or self._visible_limit >= MAX_SEARCH_PAGE):
                self._reset_find_cursor(direction)
                result = bool(self.view.find(query, flags))
                self._update_match_status()
                return result
            self._visible_limit = min(
                len(self._full_text), MAX_SEARCH_PAGE, self._visible_limit + DEFAULT_PAGE)
            self._append_rendered()
            self._reset_find_cursor(direction)

    def _reset_find_cursor(self, direction):
        cursor = self.view.textCursor()
        cursor.movePosition(
            QTextCursor.MoveOperation.Start if direction > 0
            else QTextCursor.MoveOperation.End)
        self.view.setTextCursor(cursor)

    def save(self):
        if not self._full_text:
            return
        path, _selected = QFileDialog.getSaveFileName(
            self, "Save output", "tool-output.txt",
            "Text (*.txt);;All files (*)")
        if not path:
            return
        try:
            write_private_text(path,
                strip_ansi(self._full_text))
        except OSError as exc:
            self.pagination_note.setText(f"Could not save output: {exc}")
            self.pagination_row.show()

    def copy_all(self):
        if self._full_text:
            copy_with_feedback(
                strip_ansi(self._full_text), self.copy_button)
