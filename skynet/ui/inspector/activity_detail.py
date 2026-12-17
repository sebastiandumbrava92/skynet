"""Detail pane for the selected inspector activity row."""

from __future__ import annotations

import json
from dataclasses import asdict

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
)

from skynet.chat import ActivityEntry
from skynet.ui.inspector.activity_format import (
    _duration_text,
    _entry_subject_summary,
)
from skynet.ui.inspector.output import OutputViewer, strip_ansi
from skynet.ui.shared.widgets.components import ElidedLabel, copy_with_feedback, label
from skynet.ui.shared.widgets.diff_widgets import DiffView


class ActivityDetail(QFrame):
    """Detail and read-only actions for the selected activity row."""

    show_in_chat = Signal(int)
    open_file = Signal(str)
    view_file = Signal(str, str)
    open_subagent = Signal(str)
    load_output = Signal(str)
    more_output = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("inspectorDetail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._entry = None
        self._entry_key = None
        self._patch = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        # Activity subjects can be whole shell scripts. Keep the header to one
        # elided line so it cannot dictate the detail pane's height.
        self.title = ElidedLabel("Select an activity to see details.")
        self.title.setObjectName("inspectorDetailTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title)
        self.meta = QLabel("")
        self.meta.setObjectName("eventMeta")
        self.meta.setWordWrap(True)
        layout.addWidget(self.meta)

        self.stack = QStackedWidget()
        self.empty = label(
            "Commands, file reads, edits, approvals, and subagent work appear "
            "here as the agent runs.", muted=True)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(4, 8, 4, 8)
        self.text_tabs = QTabWidget()
        self.text_tabs.setObjectName("inspectorDetailTabs")
        self.text_tabs.setDocumentMode(True)
        self.text_tabs.tabBar().setDrawBase(False)
        self.preview = OutputViewer()
        self.preview.setObjectName("inspectorOutputPreview")
        self.metadata = QPlainTextEdit()
        self.metadata.setReadOnly(True)
        self.metadata.setObjectName("monoEditor")
        self.metadata.setAccessibleName("Activity metadata")
        self.json_view = QPlainTextEdit()
        self.json_view.setReadOnly(True)
        self.json_view.setObjectName("monoEditor")
        self.json_view.setAccessibleName("Activity JSON")
        self.text_tabs.addTab(self.preview, "Preview")
        self.text_tabs.addTab(self.metadata, "Metadata")
        self.text_tabs.addTab(self.json_view, "JSON")
        self.text_tabs.currentChanged.connect(lambda *_: self._sync_copy_button())
        self.diff = DiffView(expand=True)
        self.diff_scroll = QScrollArea()
        self.diff_scroll.setWidgetResizable(True)
        self.diff_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.diff_scroll.setWidget(self.diff)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.text_tabs)
        self.stack.addWidget(self.diff_scroll)
        layout.addWidget(self.stack, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.show_chat_button = QPushButton("Show in chat")
        self.show_chat_button.setObjectName("quiet")
        self.show_chat_button.clicked.connect(self._show_chat)
        self.open_file_button = QPushButton("View file")
        self.open_file_button.setObjectName("quiet")
        self.open_file_button.clicked.connect(self._open_file)
        self.open_subagent_button = QPushButton("Open subagent")
        self.open_subagent_button.setObjectName("quiet")
        self.open_subagent_button.clicked.connect(self._open_subagent)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setObjectName("quiet")
        self.copy_button.clicked.connect(self._copy)
        self.load_output_button = QPushButton("Load output")
        self.load_output_button.setObjectName("quiet")
        self.load_output_button.clicked.connect(self._load_output)
        self.more_output_button = QPushButton("More output")
        self.more_output_button.setObjectName("quiet")
        self.more_output_button.clicked.connect(self._more_output)
        actions.addWidget(self.show_chat_button)
        actions.addWidget(self.open_file_button)
        actions.addWidget(self.open_subagent_button)
        actions.addWidget(self.load_output_button)
        actions.addWidget(self.more_output_button)
        actions.addStretch(1)
        actions.addWidget(self.copy_button)
        layout.addLayout(actions)
        self.clear()

    def apply_theme(self):
        self.preview.apply_theme()

    def clear(self):
        self._entry = None
        self._entry_key = None
        self._patch = ""
        self.title.setText("Select an activity to see details.")
        self.meta.setText("")
        self.preview.clear()
        self.metadata.clear()
        self.json_view.clear()
        self.stack.setCurrentWidget(self.empty)
        for button in (self.show_chat_button, self.open_file_button,
                       self.open_subagent_button, self.copy_button,
                       self.load_output_button, self.more_output_button):
            button.hide()

    def set_entry(self, entry):
        previous_key = self._entry_key
        self._entry = entry if isinstance(entry, ActivityEntry) else None
        if self._entry is None:
            self.clear()
            return
        entry = self._entry
        self._entry_key = entry.key
        self.title.setText(
            f"{entry.label} · {_entry_subject_summary(entry)}")
        meta = [entry.state_label]
        if entry.time_text:
            meta.append(entry.time_text)
        if entry.duration is not None:
            meta.append(_duration_text(entry.duration))
        if entry.source == "server":
            meta.append("server task")
        if entry.truncated:
            meta.append("partial")
        self.meta.setText(" · ".join(meta))
        self._patch = str(entry.metadata.get("patch") or "")
        if self._patch:
            self.diff.set_diff(self._patch, entry.target)
            self.stack.setCurrentWidget(self.diff_scroll)
        else:
            if previous_key != entry.key:
                self.preview.set_follow(
                    entry.background
                    or entry.state in (
                        "running", "streaming", "awaiting_approval", "background"))
            self.preview.set_content(self._detail_text(entry))
            metadata = entry.metadata
            self.metadata.setPlainText(
                json.dumps(metadata, ensure_ascii=False, indent=2, default=str)
                if metadata else "No metadata recorded for this activity.")
            self.json_view.setPlainText(
                json.dumps(
                    asdict(entry), ensure_ascii=False, indent=2, default=str))
            self.stack.setCurrentWidget(self.text_tabs)
        self.show_chat_button.setVisible(entry.message_index is not None)
        self.open_file_button.setVisible(bool(entry.target) and entry.category in ("read", "change"))
        self.open_subagent_button.setVisible(bool(entry.metadata.get("child_session_id")))
        server_task = entry.source == "server" and bool(entry.event_id)
        cursor = entry.metadata.get("cursor")
        size = entry.metadata.get("size")
        has_output = bool(entry.output)
        self.load_output_button.setVisible(server_task and not has_output)
        self.more_output_button.setVisible(
            server_task and has_output
            and isinstance(cursor, (int, float)) and not isinstance(cursor, bool)
            and isinstance(size, (int, float)) and not isinstance(size, bool)
            and cursor < size)
        self._sync_copy_button()

    def _sync_copy_button(self):
        self.copy_button.setVisible(bool(self._copy_text()))

    @staticmethod
    def _detail_text(entry):
        lines = []
        if entry.target:
            lines.append(entry.target)
        if entry.result:
            lines.append(entry.result)
        if entry.error:
            lines.append("")
            lines.append(entry.error)
        if entry.category == "command":
            cwd = str(entry.metadata.get("cwd") or "")
            if cwd:
                lines.append(f"Working directory: {cwd}")
        if entry.output:
            lines.append("")
            lines.append(entry.output)
        if not lines:
            lines.append("No additional detail was recorded for this activity.")
        return "\n".join(lines)

    def _copy_text(self):
        if self._entry is None:
            return ""
        if self._patch:
            return self._patch
        if self.stack.currentWidget() is self.text_tabs:
            index = self.text_tabs.currentIndex()
            if index == 1:
                return self.metadata.toPlainText()
            if index == 2:
                return self.json_view.toPlainText()
        if self._entry.output:
            return strip_ansi(self._entry.output)
        return self.preview.text() or self._detail_text(self._entry)

    def _show_chat(self):
        if self._entry is not None and self._entry.message_index is not None:
            self.show_in_chat.emit(self._entry.message_index)

    def _open_file(self):
        if self._entry is not None and self._entry.target:
            self.view_file.emit(
                self._entry.target, str(self._entry.event_id or ""))

    def _open_subagent(self):
        if self._entry is not None:
            child = str(self._entry.metadata.get("child_session_id") or "")
            if child:
                self.open_subagent.emit(child)

    def _load_output(self):
        if self._entry is not None and self._entry.source == "server":
            self.load_output.emit(self._entry.event_id)

    def _more_output(self):
        if self._entry is not None and self._entry.source == "server":
            self.more_output.emit(self._entry.event_id)

    def _copy(self):
        text = self._copy_text()
        if text:
            copy_with_feedback(text, self.copy_button)
