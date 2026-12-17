"""File-change view for the Inspect window."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import ActivityEntry, is_changed_file
from skynet.ui.inspector.snapshot import activity_snapshot
from skynet.ui.shared.widgets.components import copy_with_feedback, label
from skynet.ui.shared.widgets.diff_widgets import DiffView
from skynet.ui.shared.widgets.selectors import Dropdown


class ChangesView(QWidget):
    """Per-turn local file changes with an optional server diff."""

    open_file = Signal(str)
    view_file = Signal(str, str)
    show_in_chat = Signal(int)
    server_changes_requested = Signal()

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.chat = {}
        self.request = None
        self.request_id = None
        self.server_values = []
        self.entries = {}
        self._cache_turns = []
        self._focus_path = ""
        self._shown_signature = None
        self._server_busy = False
        self._server_fetched_at = None
        self._server_error = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.scope = Dropdown()
        self.scope.setAccessibleName("Change scope")
        self.scope.setMinimumWidth(126)
        self.scope.addItem("Current turn", "current")
        self.scope.addItem("All turns", "all")
        self.scope.currentIndexChanged.connect(lambda *_: self.refresh())
        actions.addWidget(self.scope)
        self.source = Dropdown()
        self.source.setAccessibleName("Change source")
        self.source.addItem("Local", "local")
        self.source.addItem("Server", "server")
        self.source.currentIndexChanged.connect(self._source_changed)
        actions.addWidget(self.source)
        self.diff_mode = Dropdown()
        self.diff_mode.setAccessibleName("Diff layout")
        self.diff_mode.addItem("Unified", "unified")
        self.diff_mode.addItem("Side by side", "split")
        self.diff_mode.currentIndexChanged.connect(self._diff_mode_changed)
        actions.addWidget(self.diff_mode)
        self.word_diff_button = QPushButton("Word diff")
        self.word_diff_button.setObjectName("filterChip")
        self.word_diff_button.setCheckable(True)
        self.word_diff_button.setChecked(True)
        self.word_diff_button.setAccessibleName("Highlight changed words")
        self.word_diff_button.setToolTip(
            "Highlight the exact words that changed inside modified lines")
        actions.addWidget(self.word_diff_button)
        self.status = label("", muted=True)
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        self.open_button = QPushButton("View file")
        self.open_button.clicked.connect(self._open_selected)
        actions.addWidget(self.open_button)
        self.copy_button = QPushButton("Copy path")
        self.copy_button.setObjectName("quiet")
        self.copy_button.clicked.connect(self._copy_path)
        actions.addWidget(self.copy_button)
        self.show_chat_button = QPushButton("Show in chat")
        self.show_chat_button.setObjectName("quiet")
        self.show_chat_button.clicked.connect(self._show_selected_in_chat)
        actions.addWidget(self.show_chat_button)
        self.server_button = QPushButton("Server changes")
        self.server_button.clicked.connect(lambda: self.server_changes_requested.emit())
        actions.addWidget(self.server_button)
        layout.addLayout(actions)

        self.split = QSplitter(Qt.Orientation.Vertical)
        self.files = QListWidget()
        self.files.setObjectName("inspectorFileList")
        self.files.setAccessibleName("Changed files")
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.files.currentItemChanged.connect(self._show_file)
        self.split.addWidget(self.files)
        self.stack = QStackedWidget()
        self.diff = DiffView(expand=True)
        self.diff.set_word_level(self.word_diff_button.isChecked())
        self.word_diff_button.toggled.connect(self.diff.set_word_level)
        self.diff_scroll = QScrollArea()
        self.diff_scroll.setWidgetResizable(True)
        self.diff_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.diff_scroll.setWidget(self.diff)
        self.raw = QLabel("Select a file to see its patch.")
        self.raw.setObjectName("muted")
        self.raw.setWordWrap(True)
        self.raw.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.raw.setContentsMargins(12, 12, 12, 12)
        self.stack.addWidget(self.raw)
        self.stack.addWidget(self.diff_scroll)
        self.split.addWidget(self.stack)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 3)
        self.split.setSizes([180, 420])
        self.empty = label("", muted=True)
        self.empty.setObjectName("inspectorEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.empty.setContentsMargins(16, 24, 16, 24)
        self.content = QStackedWidget()
        self.content.addWidget(self.split)
        self.content.addWidget(self.empty)
        layout.addWidget(self.content, 1)

    def set_chat(self, chat, request=None, request_id=None):
        previous_id = self.chat.get("id")
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if previous_id != self.chat.get("id"):
            self.server_values = []
            self._focus_path = ""
            self._shown_signature = None
            self._server_busy = False
            self._server_fetched_at = None
            self._server_error = ""
            self.source.setCurrentIndex(0)
        self.refresh()

    def update_chat(self, chat, request=None, request_id=None):
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        self.refresh()

    def apply_theme(self):
        self.diff.apply_theme()
        self.refresh()

    def _diff_mode_changed(self):
        self.diff.set_side_by_side(
            self.diff_mode.currentData() == "split")
        self.refresh()

    def focus_path(self, path):
        self._focus_path = str(path or "")
        self._select_local()
        all_index = self.scope.findData("all")
        if all_index >= 0:
            self.scope.setCurrentIndex(all_index)
        self.refresh()

    def focus_message(self, message_index):
        self._focus_path = ""
        self._select_local()
        all_index = self.scope.findData("all")
        if all_index >= 0:
            self.scope.setCurrentIndex(all_index)
        self.refresh()
        for index in range(self.files.count()):
            item = self.files.item(index)
            value = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(value, ActivityEntry) and value.message_index == message_index:
                self.files.setCurrentRow(index)
                return True
        return False

    def focus_key(self, key):
        key = str(key or "")
        self._focus_path = ""
        if key.startswith("local:"):
            wanted = key[len("local:"):]
            self._select_local()
            self._select_all_scope()
            self.refresh()
            for index in range(self.files.count()):
                item = self.files.item(index)
                value = item.data(Qt.ItemDataRole.UserRole) if item else None
                if isinstance(value, ActivityEntry) and value.key == wanted:
                    self.files.setCurrentRow(index)
                    return True
            return False
        if key.startswith("server:"):
            try:
                index = int(key.split(":", 1)[1])
            except (TypeError, ValueError):
                return False
            self._select_server()
            self.refresh()
            if not 0 <= index < self.files.count():
                return False
            self.files.setCurrentRow(index)
            return True
        # Older search results stored a positional index.
        try:
            index = int(key)
        except (TypeError, ValueError):
            return False
        if not 0 <= index < self.files.count():
            return False
        self.files.setCurrentRow(index)
        return True

    def search_documents(self):
        documents = []
        for source, value, key in self._search_values():
            if isinstance(value, ActivityEntry):
                path = value.target
                text = "\n".join((
                    value.target, value.result, value.error, value.output,
                    str(value.metadata.get("patch")
                        or value.metadata.get("diff") or ""),
                ))
            else:
                path = str(value.get("file") or value.get("path") or "File")
                text = "\n".join((
                    path, str(value.get("summary") or ""),
                    str(value.get("patch") or value.get("diff") or ""),
                ))
            documents.append({
                "tab": "Files",
                "key": key,
                "title": self._label_for(value),
                "detail": (
                    "Server file changes" if source == "server"
                    else "Local file changes"),
                "text": text,
            })
        return documents

    def _search_values(self):
        """Every file change, regardless of the active scope or source."""
        values = []
        turns = activity_snapshot(
            self.chat, request=self.request, request_id=self.request_id)
        # ``_local_values`` only keeps the current turn when that scope is
        # active. Search always searches every turn, so label it from the full
        # projection instead of showing "Turn ?" for earlier changes.
        self._cache_turns = turns
        for turn in turns:
            for entry in turn.entries:
                if is_changed_file(entry):
                    values.append(("local", entry, f"local:{entry.key}"))
        for index, value in enumerate(self.server_values):
            if isinstance(value, dict):
                values.append(("server", value, f"server:{index}"))
        return values

    def _select_all_scope(self):
        index = self.scope.findData("all")
        if index < 0:
            return
        self.scope.blockSignals(True)
        self.scope.setCurrentIndex(index)
        self.scope.blockSignals(False)

    def _select_server(self):
        index = self.source.findData("server")
        if index < 0:
            return
        self.source.blockSignals(True)
        self.source.setCurrentIndex(index)
        self.source.blockSignals(False)

    def _select_local(self):
        index = self.source.findData("local")
        if index < 0:
            return
        self.source.blockSignals(True)
        self.source.setCurrentIndex(index)
        self.source.blockSignals(False)

    def set_server_changes(self, payload, fetched_at=None):
        values = payload.get("data", []) if isinstance(payload, dict) else payload
        self.server_values = [value for value in values or [] if isinstance(value, dict)]
        self._server_busy = False
        self._server_error = ""
        self._server_fetched_at = (
            fetched_at if isinstance(fetched_at, (int, float))
            else time.time())
        index = self.source.findData("server")
        if index >= 0:
            self.source.setCurrentIndex(index)
        self.refresh()

    def set_server_busy(self, busy):
        self._server_busy = bool(busy)
        self._update_server_status()

    def set_server_error(self, message):
        self._server_busy = False
        self._server_error = str(message or "")
        self._update_server_status()

    def _update_server_status(self):
        has_session = bool(self.chat.get("opencode_session_id"))
        server = self.source.currentData() == "server"
        self.server_button.setText(
            "Refreshing…" if self._server_busy else "Server changes")
        self.server_button.setEnabled(has_session and not self._server_busy)
        if not has_session or not server:
            text = ""
        elif self._server_busy:
            text = "Fetching server changes…"
        elif self._server_error:
            text = self._server_error
        elif self._server_fetched_at:
            text = "Fetched " + time.strftime(
                "%H:%M:%S", time.localtime(self._server_fetched_at))
        else:
            text = ""
        self.status.setText(text)

    def _source_changed(self, *_args):
        self.refresh()
        if (self.source.currentData() == "server" and not self.server_values
                and self.chat.get("opencode_session_id")):
            self.server_changes_requested.emit()

    def refresh(self):
        selected = self._selected_value()
        scroll = self.files.verticalScrollBar().value()
        self.files.blockSignals(True)
        self.files.clear()
        self.entries = {}
        server = self.source.currentData() == "server"
        has_session = bool(self.chat.get("opencode_session_id"))
        self.server_button.setVisible(server and has_session)
        values = self.server_values if server else self._local_values()
        for entry in values:
            item = QListWidgetItem(self._label_for(entry))
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(self._label_for(entry))
            self.files.addItem(item)
        self.files.blockSignals(False)
        self._update_server_status()
        if not values:
            if server:
                message = ("No server changes reported. Use Server changes to refresh."
                           if has_session else
                           "OpenCode session unavailable for this chat.")
            else:
                message = ("No file changes in this turn."
                           if self.scope.currentData() == "current"
                           else "No local file changes in this chat yet.")
            self.raw.setText(message)
            self.stack.setCurrentWidget(self.raw)
            self.empty.setText(message)
            self.content.setCurrentWidget(self.empty)
            self._shown_signature = None
            self.open_button.setEnabled(False)
            self.copy_button.setEnabled(False)
            self.show_chat_button.setEnabled(False)
            return
        self.content.setCurrentWidget(self.split)
        focus_entry = self._focus_entry(values)
        # A rail click must beat whatever row the Inspector previously had
        # selected, or the click appears to do nothing.
        target = (focus_entry or selected) if self._focus_path else selected
        if target is focus_entry and focus_entry is not None:
            self._focus_path = ""
        index = self._index_for(target, values)
        self.files.setCurrentRow(max(index, 0))
        self.files.verticalScrollBar().setValue(
            min(scroll, self.files.verticalScrollBar().maximum()))
        self.open_button.setEnabled(True)
        self.copy_button.setEnabled(True)

    def _label_for(self, value):
        entry = value if isinstance(value, ActivityEntry) else None
        if entry is not None:
            state = "" if entry.state == "completed" else f" · {entry.state_label}"
            return f"Turn {self._turn_number(entry)} · {entry.target or 'File'}{state}"
        path = str(value.get("file") or value.get("path") or "File")
        state = ""
        if value.get("_event_state") not in (None, "completed"):
            state = " · " + str(value["_event_state"]).replace("_", " ")
        if value.get("more") or value.get("truncated"):
            state += " · partial"
        return path + state

    def _turn_number(self, entry):
        for turn in getattr(self, '_cache_turns', []):
            if turn.key == entry.turn_key:
                return turn.index
        return "?"

    def _local_values(self):
        turns = activity_snapshot(
            self.chat, request=self.request, request_id=self.request_id)
        if self.scope.currentData() == "current" and turns:
            turns = turns[-1:]
        self._cache_turns = turns
        values = []
        for turn in turns:
            for entry in turn.entries:
                if is_changed_file(entry):
                    values.append(entry)
        return values

    def _selected_value(self):
        item = self.files.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _focus_entry(self, values):
        if not self._focus_path:
            return None
        wanted = self._normalize(self._focus_path)
        for entry in reversed(values):
            if isinstance(entry, ActivityEntry):
                path = self._normalize(entry.target)
            else:
                path = self._normalize(entry.get("file") or entry.get("path") or "")
            if path and path == wanted:
                return entry
        return None

    def _normalize(self, path):
        path = str(path or "")
        if not path:
            return ""
        root = str(self.chat.get("project_root") or "")
        try:
            candidate = Path(path)
            if not candidate.is_absolute() and root:
                candidate = Path(root) / candidate
            root_path = Path(root).resolve() if root else None
            resolved = candidate.resolve()
            if root_path is not None:
                try:
                    return resolved.relative_to(root_path).as_posix()
                except ValueError:
                    pass
            return resolved.as_posix()
        except (OSError, ValueError, RuntimeError):
            return path

    def _index_for(self, value, values):
        for index, item in enumerate(values):
            if item is value:
                return index
        if isinstance(value, ActivityEntry):
            for index, item in enumerate(values):
                if isinstance(item, ActivityEntry) and item.key == value.key:
                    return index
            wanted = self._normalize(value.target)
            if wanted:
                for index, item in enumerate(values):
                    if (isinstance(item, ActivityEntry)
                            and self._normalize(item.target) == wanted):
                        return index
        elif isinstance(value, dict):
            wanted = self._normalize(
                value.get("file") or value.get("path") or "")
            if wanted:
                for index, item in enumerate(values):
                    if isinstance(item, dict) and self._normalize(
                            item.get("file") or item.get("path") or "") == wanted:
                        return index
        return -1

    def _show_file(self, current=None, _previous=None):
        value = self._selected_value()
        if isinstance(value, ActivityEntry):
            patch = str(value.metadata.get("patch") or value.metadata.get("diff") or "")
            path = value.target
            summary = str(value.metadata.get("summary") or "")
            key = value.key
        else:
            value = value if isinstance(value, dict) else {}
            patch = str(value.get("patch") or value.get("diff") or "")
            path = str(value.get("file") or value.get("path") or "")
            summary = str(value.get("summary") or "")
            key = path
        signature = (key, path, patch, summary)
        if signature != self._shown_signature:
            self._shown_signature = signature
            if patch:
                self.diff.set_diff(patch, path)
                self.stack.setCurrentWidget(self.diff_scroll)
            else:
                self.raw.setText(summary or "No patch available.")
                self.stack.setCurrentWidget(self.raw)
        self.show_chat_button.setEnabled(
            isinstance(value, ActivityEntry) and value.message_index is not None)

    def _selected_path(self):
        value = self._selected_value()
        if isinstance(value, ActivityEntry):
            return value.target
        if isinstance(value, dict):
            return str(value.get("file") or value.get("path") or "")
        return ""

    def _selected_event_id(self):
        value = self._selected_value()
        if isinstance(value, ActivityEntry):
            return str(value.event_id or "")
        if isinstance(value, dict):
            return str(value.get("id") or value.get("event_id") or "")
        return ""

    def _open_selected(self):
        path = self._selected_path()
        if path:
            self.view_file.emit(path, self._selected_event_id())

    def _copy_path(self):
        path = self._selected_path()
        if path:
            copy_with_feedback(path, self.copy_button)

    def _show_selected_in_chat(self):
        value = self._selected_value()
        if isinstance(value, ActivityEntry) and value.message_index is not None:
            self.show_in_chat.emit(value.message_index)
