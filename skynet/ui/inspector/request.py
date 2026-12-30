"""Request-input view for the Inspect window."""

from __future__ import annotations

import difflib
import json
import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.inspector.timing import TimingWaterfall
from skynet.ui.ports.host_adapters import HostPageActions
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import copy_with_feedback, label
from skynet.ui.shared.widgets.selectors import Dropdown


class RequestView(QWidget):
    """Captured request, next-message preview, and on-demand server context."""

    server_context_requested = Signal()

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.actions = HostPageActions(host)
        self.chat = {}
        self._state = {"messages": [], "tools": None, "snapshot": None}
        self._tools_text_source = None
        self._tools_text_cache = ""
        self._details_source = None
        self._details_text_cache = ""
        self._comparison_key = None
        self._comparison_cache = ""
        self._comparison_refs = ()
        self._server_context = None
        self._server_busy = False
        self._server_error = ""
        self._server_fetched_at = None
        self._turns = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(label("Request context", "sectionTitle"))
        self.source = Dropdown()
        self.source.setAccessibleName("Context source")
        self.source.addItem("Latest request", "latest")
        self.source.addItem("Next message (preview)", "preview")
        self.source.currentIndexChanged.connect(lambda *_: self._render())
        controls.addWidget(self.source)
        self.server_button = QPushButton("Server context")
        self.server_button.setAccessibleName("Fetch server context")
        self.server_button.clicked.connect(lambda: self.server_context_requested.emit())
        controls.addWidget(self.server_button)
        self.compare_button = QPushButton("Compare previous")
        self.compare_button.setObjectName("filterChip")
        self.compare_button.setCheckable(True)
        self.compare_button.setAccessibleName(
            "Compare this request with the previous captured turn")
        self.compare_button.setToolTip(
            "Show a unified diff of the system prompt, tools, and request "
            "details against the previous captured turn")
        self.compare_button.clicked.connect(lambda *_: self._render())
        controls.addWidget(self.compare_button)
        controls.addStretch(1)
        self.payload_button = QPushButton("Copy payload")
        self.payload_button.setObjectName("quiet")
        self.payload_button.setAccessibleName("Copy redacted request payload")
        self.payload_button.setToolTip(
            "Copy the selected request snapshot as redacted JSON")
        self.payload_button.clicked.connect(self._copy_payload)
        controls.addWidget(self.payload_button)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setObjectName("quiet")
        self.copy_button.setIcon(icon("copy", color("text_muted"), 14))
        self.copy_button.clicked.connect(self._copy)
        controls.addWidget(self.copy_button)
        layout.addLayout(controls)

        turn_row = QHBoxLayout()
        turn_row.setSpacing(6)
        turn_row.addWidget(label("Turn", "eventMeta"))
        self.turns = Dropdown()
        self.turns.setAccessibleName("Captured request turn")
        self.turns.currentIndexChanged.connect(lambda *_: self._render())
        turn_row.addWidget(self.turns)
        turn_row.addStretch(1)
        self.note = label("", muted=True)
        self.note.setObjectName("inspectContextNote")
        self.note.setWordWrap(True)
        turn_row.addWidget(self.note, 1)
        layout.addLayout(turn_row)

        self.prompt_row = QWidget()
        prompt_layout = QHBoxLayout(self.prompt_row)
        prompt_layout.setContentsMargins(0, 0, 0, 0)
        prompt_layout.setSpacing(6)
        prompt_layout.addWidget(label("Message", "eventMeta"))
        self.prompt = Dropdown()
        self.prompt.setAccessibleName("System or developer message")
        self.prompt.currentIndexChanged.connect(self._show_prompt)
        prompt_layout.addWidget(self.prompt)
        prompt_layout.addStretch(1)
        layout.addWidget(self.prompt_row)

        self.inputs = QTabWidget()
        self.inputs.setObjectName("inspectRequestInputs")
        self.inputs.setDocumentMode(True)
        self.inputs.tabBar().setDrawBase(False)
        self.system_prompt = QPlainTextEdit()
        self.system_prompt.setObjectName("inspectSystemPrompt")
        self.system_prompt.setAccessibleName("Exact system prompt")
        self.system_prompt.setReadOnly(True)
        self.system_prompt.setPlaceholderText(
            "No system prompt was captured for this source.")
        self.tools = QPlainTextEdit()
        self.tools.setObjectName("inspectToolDefinitions")
        self.tools.setAccessibleName("Exact tool definitions")
        self.tools.setReadOnly(True)
        self.tools.setPlaceholderText(
            "No tool definitions were captured for this source.")
        self.details = QPlainTextEdit()
        self.details.setObjectName("inspectRequestDetails")
        self.details.setAccessibleName("Request details")
        self.details.setReadOnly(True)
        self.details.setPlaceholderText(
            "No request details were captured for this source.")
        self.timing = TimingWaterfall()
        self.timing.setObjectName("inspectRequestTiming")
        self.timing.setAccessibleName("Request timing waterfall")
        self.compare_diff = QPlainTextEdit()
        self.compare_diff.setObjectName("inspectRequestDiff")
        self.compare_diff.setAccessibleName("Request comparison")
        self.compare_diff.setReadOnly(True)
        self.inputs.addTab(self.system_prompt, "System prompt")
        self.inputs.addTab(self.tools, "Tools")
        self.inputs.addTab(self.details, "Request details")
        self.inputs.addTab(self.timing, "Timing")
        self.inputs.currentChanged.connect(self._show_prompt)
        layout.addWidget(self.inputs, 1)

    def set_chat(self, chat):
        previous_id = self.chat.get("id")
        self.chat = chat if isinstance(chat, dict) else {}
        if previous_id != self.chat.get("id"):
            self._server_context = None
            self._remove_server_source()
        self.refresh()

    def _remove_server_source(self):
        index = self.source.findData("server")
        self.source.blockSignals(True)
        try:
            if index >= 0:
                self.source.removeItem(index)
            latest = self.source.findData("latest")
            self.source.setCurrentIndex(max(0, latest))
        finally:
            self.source.blockSignals(False)
        self._server_busy = False
        self._server_error = ""
        self._server_fetched_at = None

    def update_chat(self, chat):
        self.set_chat(chat)

    def set_server_context(self, payload, fetched_at=None):
        self._server_context = payload if isinstance(payload, dict) else {}
        self._server_busy = False
        self._server_error = ""
        if isinstance(fetched_at, (int, float)):
            self._server_fetched_at = fetched_at
        elif isinstance(self._server_context.get("fetched_at"), (int, float)):
            self._server_fetched_at = self._server_context["fetched_at"]
        else:
            self._server_fetched_at = time.time()
        index = self.source.findData("server")
        if index < 0:
            self.source.addItem("Server-reported context", "server")
            index = self.source.count() - 1
        self.source.setCurrentIndex(index)
        self._render()

    def set_server_busy(self, busy):
        self._server_busy = bool(busy)
        if busy:
            self._server_error = ""
        self._sync_server_button()

    def set_server_error(self, message):
        self._server_busy = False
        self._server_error = str(message or "")
        self._sync_server_button()
        self._render()

    def _sync_server_button(self):
        has_server = self.source.findData("server") >= 0
        self.server_button.setText(
            "Refreshing…" if self._server_busy
            else "Refresh server context" if has_server
            else "Server context")
        self.server_button.setEnabled(not self._server_busy)

    def _load_turns(self):
        chat_id = self.chat.get("id", "")
        turns = self.actions.inspector_request_turns(chat_id) if chat_id else []
        if turns == self._turns:
            return
        previous = self.turns.currentData()
        self._turns = turns
        self.turns.blockSignals(True)
        self.turns.clear()
        for turn in self._turns:
            self.turns.addItem(turn.get("label", "Turn"), turn.get("key", ""))
        index = self.turns.findData(previous) if previous else -1
        self.turns.setCurrentIndex(max(index, 0))
        self.turns.blockSignals(False)
        self.turns.setVisible(bool(self._turns))

    def refresh(self):
        self._load_turns()
        self._render()

    def focus_message(self, message_index):
        for index, turn in enumerate(self._turns):
            if turn.get("message_index") == message_index:
                self.source.setCurrentIndex(max(0, self.source.findData("latest")))
                self.turns.setCurrentIndex(index)
                self._render()
                return True
        return False

    def focus_section(self, key):
        key = str(key or "")
        if key == "system" or key.startswith("system:"):
            index = self.inputs.indexOf(self.system_prompt)
            if index < 0:
                return False
            self.inputs.setCurrentIndex(index)
            if key.startswith("system:"):
                try:
                    message_index = int(key.split(":", 1)[1])
                except (TypeError, ValueError):
                    return False
                if not 0 <= message_index < len(self._state["messages"]):
                    return False
                self.prompt.setCurrentIndex(message_index)
                self._show_prompt()
            return True
        widgets = {
            "tools": self.tools,
            "details": self.details,
            "timing": self.timing,
            "diff": self.compare_diff,
        }
        widget = widgets.get(key)
        if widget is None:
            return False
        index = self.inputs.indexOf(widget)
        if index < 0:
            return False
        self.inputs.setCurrentIndex(index)
        return True

    def search_documents(self):
        documents = []
        for index, message in enumerate(self._state.get("messages") or []):
            if not isinstance(message, dict):
                continue
            content = message.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, indent=2)
            documents.append({
                "tab": "Request",
                "key": f"system:{index}",
                "title": f"{str(message.get('role') or 'system').title()} "
                         f"message {index + 1}",
                "detail": "Request · system prompt",
                "text": content,
            })
        tools = self._state.get("tools")
        if isinstance(tools, list):
            documents.append({
                "tab": "Request",
                "key": "tools",
                "title": f"Tool definitions ({len(tools)})",
                "detail": "Request · tools",
                "text": json.dumps(
                    tools, ensure_ascii=False, indent=2, default=str),
            })
        details = self.details.toPlainText()
        if details:
            documents.append({
                "tab": "Request",
                "key": "details",
                "title": "Request details",
                "detail": "Request · captured snapshot",
                "text": details,
            })
        diff = self.compare_diff.toPlainText()
        if diff:
            documents.append({
                "tab": "Request",
                "key": "diff",
                "title": "Request comparison",
                "detail": "Request · changes",
                "text": diff,
            })
        documents.extend(self.timing.search_documents())
        return documents

    def _selected_turn(self):
        key = self.turns.currentData()
        return next((turn for turn in self._turns if turn.get("key") == key), None)

    def _source_snapshot(self):
        source = self.source.currentData()
        if source == "preview":
            return self.actions.inspector_preview_snapshot(self.chat.get("id", ""))
        if source == "server":
            return self._server_context or {}
        turn = self._selected_turn()
        message_index = turn.get("message_index") if turn else None
        return self.actions.inspector_request_context(
            self.chat.get("id", ""), message_index=message_index)

    @staticmethod
    def _system_messages(snapshot):
        if not isinstance(snapshot, dict):
            return []
        recorded = snapshot.get("system_messages")
        return ([message for message in recorded if isinstance(message, dict)
                 and message.get("role") in ("system", "developer")]
                if isinstance(recorded, list) else [])

    def _render(self):
        prompt_role, prompt_ordinal = self._prompt_identity()
        self.server_button.setVisible(True)
        snapshot = self._source_snapshot()
        source_name = snapshot.get("source") if isinstance(snapshot, dict) else ""
        messages = self._system_messages(snapshot)
        tools = snapshot.get("tools") if isinstance(snapshot, dict) else None
        if source_name == "preview":
            self.note.setText(
                "Preview of the next message using current settings; this is not a sent request.")
            self.turns.setVisible(False)
        elif source_name == "server":
            messages = self.actions.server_context_system_messages(snapshot)
            data = snapshot.get("data", snapshot) if isinstance(snapshot, dict) else {}
            tools = data.get("tools") if isinstance(data, dict) else None
            note = (
                "System messages reported by the server context endpoint."
                if messages else "Server context did not expose an exact system prompt.")
            if self._server_error:
                note = f"Server context failed: {self._server_error}"
            elif self._server_fetched_at:
                note += " Fetched " + time.strftime(
                    "%H:%M:%S", time.localtime(self._server_fetched_at)) + "."
            self.note.setText(note)
            self.turns.setVisible(bool(self._turns))
        elif source_name == "request_payload":
            self.note.setText(
                f"Captured from outgoing request · {snapshot.get('provider', '')} · "
                f"{snapshot.get('model', '')}.")
            self.turns.setVisible(bool(self._turns))
        elif source_name == "server_managed":
            self.note.setText(
                "The server builds the system prompt; Skynet cannot capture it locally.")
            self.turns.setVisible(bool(self._turns))
        elif source_name == "pending":
            self.note.setText("Waiting for the outgoing request snapshot.")
            self.turns.setVisible(bool(self._turns))
        else:
            self.note.setText(
                "No outgoing request snapshot is available. Use the preview to see "
                "what the next message will include.")
            self.turns.setVisible(bool(self._turns))
        previous_messages = self._state.get("messages")
        messages_same = messages == previous_messages
        self._state["messages"] = messages
        self._state["tools"] = tools if isinstance(tools, list) else None
        self._state["snapshot"] = snapshot
        if tools is self._tools_text_source:
            tool_text = self._tools_text_cache
        else:
            tool_text = (json.dumps(tools, ensure_ascii=False, indent=2)
                         if isinstance(tools, list) else "")
            self._tools_text_source = tools
            self._tools_text_cache = tool_text
        if self.tools.toPlainText() != tool_text:
            self.tools.setPlainText(tool_text)
        self.inputs.setTabText(1, f"Tools ({len(tools)})" if isinstance(tools, list) else "Tools")
        self.inputs.setTabEnabled(1, isinstance(tools, list))
        if not messages_same:
            self.prompt.blockSignals(True)
            self.prompt.clear()
            for index, message in enumerate(messages):
                self.prompt.addItem(
                    f"{message.get('role', 'system').title()} message {index + 1}")
            if messages:
                self.prompt.setCurrentIndex(
                    self._prompt_index(messages, prompt_role, prompt_ordinal))
            else:
                self.prompt.setCurrentIndex(-1)
            self.prompt.blockSignals(False)
        self._show_prompt()
        details = snapshot if isinstance(snapshot, dict) else {}
        if details is self._details_source:
            details_text = self._details_text_cache
        else:
            details_text = json.dumps(
                self.actions.redact(details), ensure_ascii=False, indent=2)
            self._details_source = details
            self._details_text_cache = details_text
        if self.details.toPlainText() != details_text:
            self.details.setPlainText(details_text)
        turn = self._selected_turn()
        message_index = turn.get("message_index") if turn else None
        chat_id = self.chat.get("id", "")
        _request_id, live_request = (
            self.actions.request_for_chat(chat_id) if chat_id else (None, None))
        if source_name in ("preview", "server"):
            self.timing.clear(
                "Timing is unavailable for preview and server-reported sources. "
                "Select a captured request turn instead.")
        else:
            self.timing.set_data(
                self.chat, request=live_request,
                message_index=message_index)
        self.payload_button.setEnabled(isinstance(snapshot, dict) and bool(snapshot))
        self._sync_server_button()
        self._render_comparison(snapshot)

    def _turn_label(self, message_index):
        turn = next(
            (item for item in self._turns
             if item.get("message_index") == message_index), None)
        return str(turn.get("label") or f"Message {message_index + 1}") if turn else ""

    def _comparison_payload(self, snapshot):
        if not isinstance(snapshot, dict):
            return None
        if snapshot.get("source") in ("preview", "server"):
            return None
        turns = [turn for turn in self._turns
                 if turn.get("message_index") is not None]
        if not turns:
            return None
        selected = self._selected_turn()
        current_index = (
            selected.get("message_index")
            if selected is not None and selected.get("message_index") is not None
            else turns[-1].get("message_index"))
        previous = next(
            (turn for turn in reversed(turns)
             if turn.get("message_index") is not None
             and turn.get("message_index") < current_index),
            None,
        )
        if previous is None:
            return None
        previous_snapshot = self.actions.inspector_request_context(
            self.chat.get("id", ""),
            message_index=previous.get("message_index"))
        if not isinstance(previous_snapshot, dict):
            return None
        return {
            "current": snapshot,
            "previous": previous_snapshot,
            "current_label": self._turn_label(current_index),
            "previous_label": self._turn_label(previous.get("message_index")),
        }

    def _comparison_sections(self, snapshot):
        values = self.actions.redact(snapshot)
        values = values if isinstance(values, dict) else {}
        details = dict(values)
        system_messages = details.pop("system_messages", None)
        tools = details.pop("tools", None)
        return "\n\n".join((
            "## System messages\n" + json.dumps(
                system_messages, ensure_ascii=False, indent=2),
            "## Tools\n" + json.dumps(
                tools, ensure_ascii=False, indent=2),
            "## Request details\n" + json.dumps(
                details, ensure_ascii=False, indent=2),
        ))

    def _render_comparison(self, snapshot):
        if not self.compare_button.isChecked():
            self._remove_compare_tab()
            return
        payload = self._comparison_payload(snapshot)
        if payload is None:
            key = None
            text = (
                "Comparison is unavailable for this source or turn. Select a "
                "captured request turn with an earlier captured turn.")
        else:
            key = (
                id(payload["current"]), id(payload["previous"]),
                payload["current_label"], payload["previous_label"],
            )
            if key == self._comparison_key:
                text = self._comparison_cache
            else:
                previous_text = self._comparison_sections(payload["previous"])
                current_text = self._comparison_sections(payload["current"])
                diff = list(difflib.unified_diff(
                    previous_text.splitlines(),
                    current_text.splitlines(),
                    fromfile=payload["previous_label"] or "Previous turn",
                    tofile=payload["current_label"] or "Current turn",
                    lineterm="",
                ))
                text = "\n".join(diff) if diff else (
                    "No differences in the system prompt, tools, or request "
                    "details compared with the previous captured turn.")
                self._comparison_key = key
                self._comparison_cache = text
                self._comparison_refs = (
                    payload["current"], payload["previous"])
        index = self.inputs.indexOf(self.compare_diff)
        if index < 0:
            self.inputs.addTab(self.compare_diff, "Changes")
        if self.compare_diff.toPlainText() != text:
            self.compare_diff.setPlainText(text)

    def _remove_compare_tab(self):
        index = self.inputs.indexOf(self.compare_diff)
        if index >= 0:
            self.inputs.removeTab(index)
        # Keep stale comparisons out of search/document results after Compare
        # is turned off or the source stops supporting comparisons.
        if self.compare_diff.toPlainText():
            self.compare_diff.clear()

    def _prompt_identity(self):
        index = self.prompt.currentIndex()
        messages = self._state.get("messages") or []
        if not 0 <= index < len(messages):
            return "", 0
        role = str(messages[index].get("role") or "")
        ordinal = sum(
            1 for offset in range(index + 1)
            if str(messages[offset].get("role") or "") == role) - 1
        return role, max(0, ordinal)

    @staticmethod
    def _prompt_index(messages, role, ordinal):
        seen = 0
        for index, message in enumerate(messages):
            if str(message.get("role") or "") != role:
                continue
            if seen == ordinal:
                return index
            seen += 1
        return 0

    def _selected_prompt(self):
        index = self.prompt.currentIndex()
        messages = self._state["messages"]
        value = messages[index].get("content", "") if 0 <= index < len(messages) else ""
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)

    def _show_prompt(self, *_args):
        index = self.inputs.currentIndex()
        self.prompt_row.setVisible(index == 0 and len(self._state["messages"]) > 1)
        if index == 0:
            text = self._selected_prompt()
            if self.system_prompt.toPlainText() != text:
                self.system_prompt.setPlainText(text)
        labels = (
            "Copy system prompt",
            "Copy tool definitions",
            "Copy request details",
            "Copy timing",
            "Copy request diff",
        )
        index = index if 0 <= index < len(labels) else 0
        self.copy_button.setAccessibleName(labels[index])
        self.copy_button.setToolTip(labels[index])
        self.copy_button.setEnabled(
            bool(self._state["messages"]) if index == 0
            else self._state["tools"] is not None if index == 1
            else bool(self.timing.rows) if index == 3
            else bool(self.compare_diff.toPlainText()) if index == 4
            else True)

    def _copy(self):
        index = self.inputs.currentIndex()
        if index == 0:
            text = self._selected_prompt()
        elif index == 1:
            text = json.dumps(self._state["tools"], ensure_ascii=False, indent=2)
        elif index == 3:
            text = self.timing.copy_text()
        elif index == 4:
            text = self.compare_diff.toPlainText()
        else:
            text = self.details.toPlainText()
        copy_with_feedback(text, self.copy_button)

    def _copy_payload(self):
        snapshot = self._source_snapshot()
        if not isinstance(snapshot, dict) or not snapshot:
            return
        text = json.dumps(
            self.actions.redact(snapshot), ensure_ascii=False, indent=2)
        copy_with_feedback(text, self.payload_button)
