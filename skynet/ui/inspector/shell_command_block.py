"""Shell command block and turn-header widgets."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
)

from skynet.ui.inspector.activity_format import (
    _duration_text,
    _entry_subject_summary,
)
from skynet.ui.inspector.output import strip_ansi
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.output_widgets import ansi_to_html

ACTIVE_STATES = frozenset({"running", "streaming", "awaiting_approval", "background"})
PREVIEW_LINES = 14
PREVIEW_CHARS = 2_600
PREVIEW_WRAP = 160
EXPANDED_MAX_HEIGHT = 420
EXPANDED_MAX_CHARS = 400_000


def _normalize(text):
    return (strip_ansi(str(text or ""))
            .replace("\r\n", "\n")
            .replace("\r", "\n"))


def _hard_wrap(line, width=PREVIEW_WRAP):
    """Keep unbroken tokens from forcing the journal wider than its viewport."""
    line = str(line)
    if len(line) <= width:
        return [line]
    return [line[index:index + width] for index in range(0, len(line), width)]


def _entry_signature(entry):
    metadata = entry.metadata if isinstance(entry.metadata, Mapping) else {}
    return (
        entry.target,
        entry.state,
        entry.result,
        entry.error,
        len(entry.output),
        entry.truncated,
        entry.background,
        entry.started,
        entry.finished,
        metadata.get("exit_code"),
        metadata.get("cwd"),
        metadata.get("duration_ms"),
        metadata.get("cursor"),
        metadata.get("size"),
        metadata.get("child_session_id"),
    )


def _block_state(entry):
    if entry.is_error:
        return "failed"
    if entry.state in ACTIVE_STATES:
        return "running"
    return "completed"


def _exit_state(entry):
    if entry.state in ACTIVE_STATES:
        return "running"
    if entry.is_error:
        return "failed"
    if str(entry.result or "").startswith("exit 0"):
        return "success"
    return "idle"


def _server_more(entry):
    metadata = entry.metadata if isinstance(entry.metadata, Mapping) else {}
    cursor = metadata.get("cursor")
    size = metadata.get("size")
    return (isinstance(cursor, (int, float)) and not isinstance(cursor, bool)
            and isinstance(size, (int, float)) and not isinstance(size, bool)
            and cursor < size)


class ShellCommandBlock(QFrame):
    """One command and its outcome, styled as a transcript block."""

    clicked = Signal(str)
    focused = Signal(str)
    navigate = Signal(str, int)
    show_in_chat = Signal(int)
    open_activity = Signal(str)
    open_subagent = Signal(str)
    load_output = Signal(str)
    more_output = Signal(str)
    rerun_requested = Signal(str, str)
    stop_requested = Signal(str)
    edit_rerun_requested = Signal(str, str)
    expanded_changed = Signal(str, bool)

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.setObjectName("shellCommandBlock")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._entry = None
        self._signature = None
        self._expanded = False
        self._compact = False
        self._wrap = True
        self._has_more = False
        self._browser = None
        self._browser_key = None
        self._preview_muted = False
        self._build()
        self.update_entry(entry)

    @property
    def key(self):
        return self._entry.key if self._entry is not None else ""

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 9)
        layout.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.cwd = QLabel()
        self.cwd.setObjectName("shellCwd")
        self.cwd.setTextFormat(Qt.TextFormat.PlainText)
        self.cwd.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.cwd.setMinimumWidth(0)
        self.meta = QLabel()
        self.meta.setObjectName("shellMeta")
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.rerun_button = QPushButton("Re-run")
        self.rerun_button.setObjectName("quiet")
        self.rerun_button.setAccessibleName("Re-run command")
        self.rerun_button.setToolTip("Re-run command in recorded working directory")
        self.rerun_button.clicked.connect(self._emit_rerun)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("quiet")
        self.stop_button.setAccessibleName("Stop command")
        self.stop_button.setToolTip("Stop running command")
        self.stop_button.clicked.connect(self._emit_stop)
        self.stop_button.hide()
        self.menu_button = QPushButton()
        self.menu_button.setObjectName("quiet")
        self.menu_button.setIcon(icon("more", color("text_muted"), 14))
        self.menu_button.setFixedSize(24, 24)
        self.menu_button.setAccessibleName("Command actions")
        self.menu_button.setToolTip("Command actions")
        self.menu_button.clicked.connect(self._show_menu)
        top.addWidget(self.cwd, 1)
        top.addWidget(self.meta)
        top.addWidget(self.rerun_button)
        top.addWidget(self.stop_button)
        top.addWidget(self.menu_button)
        layout.addLayout(top)

        command_row = QHBoxLayout()
        command_row.setSpacing(7)
        self.prompt = QLabel("$")
        self.prompt.setObjectName("shellPrompt")
        self.command = QLabel()
        self.command.setObjectName("shellCommandText")
        self.command.setTextFormat(Qt.TextFormat.PlainText)
        self.command.setWordWrap(True)
        self.command.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.command.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.exit = QLabel()
        self.exit.setObjectName("shellExit")
        self.exit.setTextFormat(Qt.TextFormat.PlainText)
        command_row.addWidget(
            self.prompt, 0, Qt.AlignmentFlag.AlignTop)
        command_row.addWidget(self.command, 1)
        command_row.addWidget(self.exit, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(command_row)

        self.output_frame = QFrame()
        self.output_frame.setObjectName("shellOutput")
        output_layout = QVBoxLayout(self.output_frame)
        output_layout.setContentsMargins(10, 8, 10, 8)
        output_layout.setSpacing(5)
        self.preview = QLabel()
        self.preview.setObjectName("shellOutputPreview")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.preview.setMinimumWidth(0)
        output_layout.addWidget(self.preview)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.note = QLabel()
        self.note.setObjectName("shellOutputNote")
        self.note.setWordWrap(True)
        self.more_button = QPushButton()
        self.more_button.setObjectName("quiet")
        self.more_button.clicked.connect(self._toggle_expanded)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(self.more_button)
        output_layout.addLayout(bottom)
        layout.addWidget(self.output_frame)
        self.output_frame.hide()

        for label_widget in (self.command, self.preview):
            label_widget.installEventFilter(self)

    # -- event handling -----------------------------------------------------

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.MouseButtonPress
                and obj in (self.command, self.preview)):
            self.clicked.emit(self.key)
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(event)

    def focusInEvent(self, event):
        self.focused.emit(self.key)
        super().focusInEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._browser is not None and self._browser.isVisible():
            QTimer.singleShot(0, self._fit_browser)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_K) and not modifiers:
            self.navigate.emit(self.key, -1)
            event.accept()
            return
        if key in (Qt.Key.Key_Down, Qt.Key.Key_J) and not modifiers:
            self.navigate.emit(self.key, 1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._toggle_expanded()
            event.accept()
            return
        if (key == Qt.Key.Key_C
                and modifiers == Qt.KeyboardModifier.ControlModifier):
            self._copy_selection_or_command()
            event.accept()
            return
        super().keyPressEvent(event)

    # -- data ---------------------------------------------------------------

    def update_entry(self, entry):
        signature = _entry_signature(entry)
        if signature == self._signature:
            return
        self._signature = signature
        self._entry = entry
        self._update_header()
        self._update_output()

    def _update_header(self):
        entry = self._entry
        if entry is None:
            return
        metadata = entry.metadata if isinstance(entry.metadata, Mapping) else {}
        cwd = str(metadata.get("cwd") or "~")
        self.cwd.setText(cwd)
        self.cwd.setToolTip(cwd)

        parts = []
        if entry.time_text:
            parts.append(entry.time_text)
        if entry.duration is not None:
            parts.append(_duration_text(entry.duration))
        if entry.source == "server":
            parts.append("server task")
        elif metadata.get("child_session_id"):
            parts.append("subagent")
        if entry.state not in ("completed", "unknown"):
            parts.append(entry.state_label)
        self.meta.setText(" · ".join(parts))

        self.command.setText(_entry_subject_summary(entry, 400))
        self.command.setToolTip(str(entry.subject or "")[:500])
        exit_text = str(entry.result or "")
        if not exit_text and entry.is_error:
            exit_text = entry.state_label
        self.exit.setText(exit_text)
        self.exit.setVisible(bool(exit_text))
        self._set_property(self.exit, "state", _exit_state(entry))
        self._set_property(self, "state", _block_state(entry))
        active = entry.state in ACTIVE_STATES
        self.stop_button.setVisible(active)
        self.rerun_button.setVisible(not active and bool(entry.subject))

    def _update_output(self):
        self._update_preview()
        self._apply_output_visibility()

    def _output_text(self):
        entry = self._entry
        if entry is None:
            return ""
        text = _normalize(entry.output)
        if not text.strip() and entry.error:
            text = _normalize(entry.error)
        return text

    def _update_preview(self):
        entry = self._entry
        if entry is None:
            return
        text = self._output_text()
        if not text.strip():
            self.preview.clear()
            self.note.clear()
            self.note.hide()
            self._has_more = bool(entry.truncated)
            self._set_preview_muted(entry.state in ACTIVE_STATES)
            if entry.state in ACTIVE_STATES:
                self.preview.setText("Waiting for output…")
            return

        lines = text.splitlines()
        total = len(lines)
        running = entry.state in ACTIVE_STATES
        if total > PREVIEW_LINES:
            shown = lines[-PREVIEW_LINES:] if running else lines[:PREVIEW_LINES]
        else:
            shown = lines
        wrapped = []
        for line in shown:
            wrapped.extend(_hard_wrap(line))
        body = "\n".join(wrapped)
        if len(body) > PREVIEW_CHARS:
            body = body[:PREVIEW_CHARS].rstrip() + "\n…"
        if total > PREVIEW_LINES:
            hidden = total - PREVIEW_LINES
            if running:
                body = f"… {hidden:,} earlier lines\n{body}"
            else:
                body = f"{body}\n… {hidden:,} more lines"
        self.preview.setText(body)
        self._set_preview_muted(False)
        self._has_more = (total > PREVIEW_LINES
                          or len(text) > PREVIEW_CHARS
                          or bool(entry.truncated))

        notes = []
        if entry.error and entry.output:
            notes.append(_normalize(entry.error))
        if entry.truncated:
            notes.append("Output was truncated at the tool limit.")
        if _server_more(entry):
            notes.append("Later output is not loaded. Use More output.")
        self.note.setText("\n".join(notes))
        self.note.setVisible(bool(notes))

    def _set_preview_muted(self, muted):
        muted = bool(muted)
        if muted == self._preview_muted:
            return
        self._preview_muted = muted
        self._set_property(self.preview, "muted", muted)

    def _more_text(self):
        entry = self._entry
        if entry is None:
            return ""
        text = self._output_text()
        lines = len(text.splitlines()) if text else 0
        if lines > PREVIEW_LINES:
            return f"Show all {lines:,} lines"
        return "Show all output"

    def _apply_output_visibility(self):
        entry = self._entry
        if entry is None:
            self.output_frame.hide()
            return
        has_output = (bool(self._output_text().strip())
                      or bool(entry.error)
                      or entry.state in ACTIVE_STATES)
        text_present = bool(self._output_text().strip())
        show = has_output and (not self._compact or self._expanded)
        self.output_frame.setVisible(show)
        if not show:
            if self._browser is not None:
                self._browser.hide()
            self.preview.hide()
            return
        if self._expanded and text_present:
            self.preview.hide()
            self._ensure_browser()
            self._browser.show()
            self._update_browser()
            self.more_button.setText("Collapse output")
            self.more_button.show()
        else:
            if self._browser is not None:
                self._browser.hide()
            self.preview.show()
            self.more_button.setText(self._more_text())
            self.more_button.setVisible(self._has_more)
        self.note.setVisible(bool(self.note.text()))

    def _ensure_browser(self):
        if self._browser is not None:
            return
        self._browser = QTextBrowser(self.output_frame)
        self._browser.setObjectName("shellOutputView")
        self._browser.setReadOnly(True)
        self._browser.setOpenLinks(False)
        self._browser.setFrameShape(QFrame.Shape.NoFrame)
        self._browser.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._browser.setMinimumHeight(80)
        self._browser.setMaximumHeight(EXPANDED_MAX_HEIGHT)
        layout = self.output_frame.layout()
        if layout is not None:
            layout.insertWidget(1, self._browser)

    def _update_browser(self):
        if self._browser is None:
            return
        text = self._output_text()
        if not text.strip():
            self._browser.clear()
            self._browser.hide()
            return
        if len(text) > EXPANDED_MAX_CHARS:
            text = (text[:EXPANDED_MAX_CHARS]
                    + "\n… output truncated for the shell view.")
        key = (len(text), hash(text), self._wrap)
        if key == self._browser_key:
            return
        bar = self._browser.verticalScrollBar()
        previous = bar.value()
        at_bottom = previous >= bar.maximum() - 4
        self._browser_key = key
        self._browser.setLineWrapMode(
            QTextEdit.LineWrapMode.WidgetWidth if self._wrap
            else QTextEdit.LineWrapMode.NoWrap)
        self._browser.setHtml(ansi_to_html(text, wrap=self._wrap))
        if at_bottom or (self._entry is not None
                         and self._entry.state in ACTIVE_STATES):
            bar.setValue(bar.maximum())
        else:
            bar.setValue(min(previous, bar.maximum()))
        QTimer.singleShot(0, self._fit_browser)

    def _fit_browser(self):
        if self._browser is None or not self._browser.isVisible():
            return
        width = max(160, self._browser.viewport().width())
        document = self._browser.document()
        document.setTextWidth(width)
        height = int(document.size().height()) + 12
        self._browser.setFixedHeight(max(80, min(EXPANDED_MAX_HEIGHT, height)))

    # -- state --------------------------------------------------------------

    def set_selected(self, selected):
        self._set_property(self, "selected", bool(selected))

    def set_compact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        self._apply_output_visibility()

    def set_wrap(self, wrap):
        wrap = bool(wrap)
        if wrap == self._wrap:
            return
        self._wrap = wrap
        self._browser_key = None
        if self._browser is not None and self._browser.isVisible():
            self._update_browser()

    def set_expanded(self, expanded):
        expanded = bool(expanded)
        if expanded == self._expanded:
            self._apply_output_visibility()
            return
        self._expanded = expanded
        self._apply_output_visibility()

    def _toggle_expanded(self):
        if not self._expanded and not self._output_text().strip():
            return
        self._expanded = not self._expanded
        self._apply_output_visibility()
        self.expanded_changed.emit(self.key, self._expanded)

    def apply_theme(self):
        self.menu_button.setIcon(icon("more", color("text_muted"), 14))
        self._browser_key = None
        if self._browser is not None and self._browser.isVisible():
            self._update_browser()
        self._set_property(self, "state", _block_state(self._entry)
                           if self._entry is not None else "completed")

    @staticmethod
    def _set_property(widget, name, value):
        if widget.property(name) == value:
            return
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # -- actions ------------------------------------------------------------

    def _show_menu(self):
        entry = self._entry
        if entry is None:
            return
        menu = QMenu(self)
        if entry.state in ACTIVE_STATES:
            menu.addAction("Stop command", self._emit_stop)
        elif entry.subject:
            menu.addAction("Re-run command", self._emit_rerun)
            menu.addAction("Edit && re-run", self._emit_edit_rerun)
        if entry.output or entry.error:
            menu.addAction("Copy output", self._copy_output)
        menu.addAction("Copy command", self._copy_command)
        if self._has_more or self._expanded or self._compact:
            menu.addAction(
                "Collapse output" if self._expanded else "Show full output",
                self._toggle_expanded)
        if entry.message_index is not None:
            menu.addAction("Show in chat", self._show_chat)
        if entry.event_id:
            menu.addAction(
                "Show in Activity",
                lambda: self.open_activity.emit(str(entry.event_id)))
        child = str(entry.metadata.get("child_session_id") or "") \
            if isinstance(entry.metadata, Mapping) else ""
        if child:
            menu.addAction(
                "Open subagent", lambda: self.open_subagent.emit(child))
        if entry.source == "server" and entry.event_id:
            if not entry.output:
                menu.addAction(
                    "Load output", lambda: self.load_output.emit(entry.event_id))
            elif _server_more(entry):
                menu.addAction(
                    "More output", lambda: self.more_output.emit(entry.event_id))
        menu.exec(self.menu_button.mapToGlobal(
            QPoint(0, self.menu_button.height())))

    def _selected_text(self):
        for widget in (self.command, self.preview):
            text = widget.selectedText()
            if text:
                return text
        return ""

    def _copy_selection_or_command(self):
        text = self._selected_text()
        QApplication.clipboard().setText(
            text or (self._entry.subject if self._entry is not None else ""))

    def _copy_command(self):
        if self._entry is not None:
            QApplication.clipboard().setText(str(self._entry.subject or ""))

    def _command_and_cwd(self):
        if self._entry is None:
            return "", ""
        metadata = self._entry.metadata if isinstance(self._entry.metadata, Mapping) else {}
        return str(self._entry.subject or ""), str(metadata.get("cwd") or "")

    def _emit_rerun(self):
        command, cwd = self._command_and_cwd()
        if command:
            self.rerun_requested.emit(command, cwd)

    def _emit_edit_rerun(self):
        command, cwd = self._command_and_cwd()
        if command:
            self.edit_rerun_requested.emit(command, cwd)

    def _emit_stop(self):
        if self._entry is not None:
            self.stop_requested.emit(str(self._entry.event_id or self._entry.key))

    def _copy_output(self):
        if self._entry is not None:
            QApplication.clipboard().setText(_normalize(self._entry.output))

    def _show_chat(self):
        if self._entry is not None and self._entry.message_index is not None:
            self.show_in_chat.emit(self._entry.message_index)


class ShellTurnHeader(QLabel):
    """A quiet divider that keeps the agent's turn narrative in view."""

    def __init__(self, turn, parent=None):
        super().__init__(parent)
        self.setObjectName("shellTurnHeader")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._signature = None
        self.update_turn(turn)

    def update_turn(self, turn):
        duration = turn.duration
        parts = [f"Turn {turn.index} · {turn.title}"]
        if duration is not None:
            parts.append(_duration_text(duration))
        count = len(turn.entries)
        if count:
            parts.append(f"{count} command{'s' if count != 1 else ''}")
        if turn.error_count:
            parts.append(
                f"{turn.error_count} failed"
                if turn.error_count != 1 else "1 failed")
        if turn.status == "running":
            parts.append("running")
        signature = tuple(parts)
        if signature == self._signature:
            return
        self._signature = signature
        self.setText(" · ".join(parts))
