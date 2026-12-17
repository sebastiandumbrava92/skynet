"""Ordered execution-trace view for the Inspect window."""

from __future__ import annotations

import json
from collections.abc import Mapping

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    thinking_for_message,
    tool_events_for_message,
    transcript_execution_steps,
)
from skynet.ui.inspector.output import strip_ansi
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import copy_with_feedback, label
from skynet.ui.shared.widgets.selectors import Dropdown
from skynet.ui.shared.widgets.trace_widgets import ExecutionTrace


def _prompt_excerpt(messages, assistant_index):
    for index in range(assistant_index - 1, -1, -1):
        message = messages[index]
        if message.get("role") != "user":
            continue
        text = message.get("content")
        text = text if isinstance(text, str) else ""
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        return first[:80] + ("…" if len(first) > 80 else "")
    return ""


def _legacy_steps(message):
    steps = []
    thinking = thinking_for_message(message)
    if thinking:
        steps.append({"kind": "thinking", "text": thinking})
    events = [event for event in tool_events_for_message(message)
              if isinstance(event, dict)]
    if events:
        steps.append({"kind": "tools", "events": events})
    return steps


class TraceView(QWidget):
    """Reasoning, commentary, and tool batches for one captured turn."""

    open_subagent = Signal(str)
    view_file = Signal(str, str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.chat = {}
        self.request = None
        self.request_id = None
        self._entries = []
        self._saved_entries = []
        self._saved_signature = None
        self._turn_labels = None
        self._expanded = {}
        self._selected_key = None
        self._follow_live = True
        self._follow_trace = True
        self._auto_scrolling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(label("Execution trace", "sectionTitle"))
        self.turns = Dropdown()
        self.turns.setAccessibleName("Execution trace turn")
        # Turn labels can be long; keep the selector from crowding the hint.
        self.turns.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.turns.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.turns.setMaximumWidth(420)
        self.turns.currentIndexChanged.connect(lambda *_: self._render())
        self.turns.activated.connect(self._turn_activated)
        controls.addWidget(self.turns)
        controls.addStretch(1)
        self.expand_button = QPushButton("Expand all")
        self.expand_button.setObjectName("quiet")
        self.expand_button.setAccessibleName("Expand or collapse every trace row")
        self.expand_button.clicked.connect(self._toggle_expanded)
        controls.addWidget(self.expand_button)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setObjectName("quiet")
        self.copy_button.setIcon(icon("copy", color("text_muted"), 14))
        self.copy_button.setAccessibleName("Copy execution trace")
        self.copy_button.clicked.connect(self._copy)
        controls.addWidget(self.copy_button)
        layout.addLayout(controls)
        self.note = label("", muted=True)
        self.note.setObjectName("inspectTraceNote")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        self.stack = QStackedWidget()
        self.empty = label(
            "No execution trace is recorded for this chat yet. Reasoning, "
            "commentary, and tool batches appear here as the agent runs.",
            muted=True)
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(16, 24, 16, 24)
        self.empty.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.verticalScrollBar().valueChanged.connect(
            self._scroll_value_changed)
        self.trace = ExecutionTrace(
            interactive=False, expanded_keys=set(),
            scope="inspector-trace")
        self.trace.expanded_changed.connect(self._remember)
        self.trace.view_subagent_requested.connect(self.open_subagent)
        self.trace.open_file_requested.connect(self.view_file)
        self.scroll.setWidget(self.trace)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.scroll)
        layout.addWidget(self.stack, 1)

    def set_chat(self, chat, request=None, request_id=None):
        previous_id = self.chat.get("id")
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if previous_id != self.chat.get("id"):
            self._selected_key = None
            self._saved_entries = []
            self._saved_signature = None
            self._turn_labels = None
            self._follow_live = True
            self._follow_trace = True
            self._expanded.clear()
            self.trace.expanded_keys = set()
        self.refresh()

    def update_chat(self, chat, request=None, request_id=None):
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        self.refresh()

    def apply_theme(self):
        self.copy_button.setIcon(icon("copy", color("text_muted"), 14))
        self.refresh(force=True)

    def refresh(self, force=False):
        self._load_turns()
        self._render(force=force)

    def focus_message(self, message_index):
        return self.focus_key(f"message:{message_index}")

    def focus_key(self, key):
        key = str(key or "")
        index = self.turns.findData(key)
        if index < 0:
            return False
        # A search/focus request is a deliberate jump away from the live turn.
        # Keep it selected across refreshes instead of letting live auto-follow
        # pull the selector back to the newest turn.
        self._follow_live = key.startswith("live:")
        if self._follow_live:
            self._follow_trace = True
        self.turns.setCurrentIndex(index)
        self._render()
        return True

    def search_documents(self):
        if not self._entries:
            self._load_turns()
        documents = []
        for entry in self._entries:
            values = [entry["label"]]
            for step in entry["steps"]:
                if not isinstance(step, dict):
                    continue
                kind = step.get("kind")
                if kind in ("thinking", "text"):
                    values.append(str(step.get("text") or ""))
                elif kind == "tools":
                    for event in step.get("events") or []:
                        if isinstance(event, dict):
                            values.append(json.dumps(
                                event, ensure_ascii=False, default=str))
            documents.append({
                "tab": "Trace",
                "key": entry["key"],
                "title": entry["label"],
                "detail": "Execution trace",
                "text": "\n".join(values),
            })
        return documents

    def _settings(self):
        settings = getattr(self.host, "settings", {})
        return settings if isinstance(settings, dict) else {}

    def _message_steps(self, message):
        raw = message.get("execution_steps")
        steps = raw if isinstance(raw, list) else []
        clean = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            kind = step.get("kind")
            if kind in ("thinking", "text"):
                text = step.get("text")
                if isinstance(text, str) and text:
                    clean.append(step)
            elif kind == "tools":
                events = step.get("events")
                if isinstance(events, list) and any(
                        isinstance(event, dict) for event in events):
                    clean.append(step)
        if not clean:
            clean = _legacy_steps(message)
        return transcript_execution_steps(clean, self._settings())

    def _live_steps(self, request):
        if not isinstance(request, Mapping):
            return []
        steps = request.get("execution_steps")
        clean = [step for step in steps if isinstance(step, dict)] \
            if isinstance(steps, list) else []
        if not clean:
            events = [event for event in request.get("tool_events") or []
                      if isinstance(event, dict)]
            if events:
                clean = [{"kind": "tools", "events": events}]
        return transcript_execution_steps(clean, self._settings())

    def _turn_activated(self, _index):
        self._follow_live = str(self.turns.currentData() or "").startswith("live:")
        if self._follow_live:
            self._follow_trace = True

    def _scroll_value_changed(self, value):
        if self._auto_scrolling:
            return
        bar = self.scroll.verticalScrollBar()
        self._follow_trace = value >= bar.maximum() - 8

    def _scroll_to_bottom(self):
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scrolling = False

    def _load_turns(self):
        previous = (None if self._follow_live else
                    self._selected_key or self.turns.currentData())
        messages = [message for message in self.chat.get("messages") or []
                    if isinstance(message, dict)]
        try:
            from .snapshot import _message_signature
            message_signatures = tuple(
                _message_signature(message) for message in messages)
        except Exception:  # noqa: BLE001 - cache key must never block rendering
            message_signatures = tuple(id(message) for message in messages)
        signature = (
            tuple(bool(self._settings().get(key)) for key in (
                "chat_hide_thinking", "chat_hide_tool_calls", "chat_hide_shell_commands")),
            id(self.chat), len(messages),
            message_signatures,
        )
        if signature != self._saved_signature:
            entries = []
            ordinal = 0
            for index, message in enumerate(messages):
                if message.get("role") != "assistant":
                    continue
                # Count every assistant message so turn numbers match the
                # Activity tab even when this view has nothing to show for one.
                ordinal += 1
                steps = self._message_steps(message)
                if not steps:
                    continue
                title = _prompt_excerpt(messages, index) or "Agent turn"
                model = str(message.get("model") or "")
                label_text = f"Turn {ordinal} · {title}"
                if model:
                    label_text += f" · {model}"
                entries.append({
                    "key": f"message:{index}",
                    "label": label_text,
                    "message_index": index,
                    "steps": steps,
                    "live": False,
                })
            self._saved_entries = entries
            self._saved_signature = signature
        entries = list(self._saved_entries)
        live_steps = self._live_steps(self.request)
        if live_steps:
            ordinal = len(entries) + 1
            model = str(self.request.get("model") or "")
            label_text = "Current turn"
            if model:
                label_text += f" · {model}"
            entries.append({
                "key": f"live:{self.request_id or 'active'}",
                "label": label_text,
                "message_index": None,
                "steps": live_steps,
                "live": True,
            })
        if self._follow_live and entries:
            previous = entries[-1]["key"]
        self._entries = entries
        labels = tuple((entry["key"], entry["label"]) for entry in entries)
        if labels != self._turn_labels:
            self._turn_labels = labels
            self.turns.blockSignals(True)
            self.turns.clear()
            for entry in entries:
                self.turns.addItem(entry["label"], entry["key"])
            index = self.turns.findData(previous) if previous else -1
            self.turns.setCurrentIndex(
                index if index >= 0 else (len(entries) - 1 if entries else -1))
            self.turns.blockSignals(False)
            self.turns.setEnabled(bool(entries))
        entry = self._current_entry()
        self._selected_key = entry.get("key") if entry else None

    def _current_entry(self):
        key = self.turns.currentData()
        return next((entry for entry in self._entries
                     if entry.get("key") == key), None)

    def _expanded_for(self, entry_key):
        return self._expanded.setdefault(str(entry_key), set())

    def _remember(self, key, expanded):
        entry_key = str(self._selected_key or "")
        if not entry_key:
            return
        keys = self._expanded_for(entry_key)
        if expanded:
            keys.add(key)
        else:
            keys.discard(key)

    def _step_keys(self, entry):
        return {f"step:{index}" for index, step in enumerate(entry["steps"])
                if isinstance(step, dict)}

    def _toggle_expanded(self):
        entry = self._current_entry()
        if entry is None:
            return
        expanded = self._expanded_for(entry["key"])
        keys = self._step_keys(entry)
        if keys and keys.issubset(expanded):
            expanded.difference_update(keys)
            self.expand_button.setText("Expand all")
        else:
            expanded.update(keys)
            self.expand_button.setText("Collapse all")
        self._render(force=True)

    def _render(self, force=False):
        entry = self._current_entry()
        self._selected_key = entry.get("key") if entry else None
        if entry is None:
            self.note.setText("")
            self.expand_button.setVisible(False)
            self.copy_button.setEnabled(False)
            self.stack.setCurrentWidget(self.empty)
            self.trace.set_steps([], live=False)
            return
        steps = entry["steps"]
        expanded = self._expanded_for(entry["key"])
        all_keys = self._step_keys(entry)
        self.expand_button.setVisible(bool(all_keys))
        self.expand_button.setText(
            "Collapse all" if all_keys and all_keys.issubset(expanded)
            else "Expand all")
        self.copy_button.setEnabled(True)
        if entry["live"]:
            self.note.setText(
                "Live turn. Rows update as reasoning, commentary, and tool "
                "batches stream in.")
        else:
            self.note.setText(
                "Recorded after the turn completed. Hidden transcript rows "
                "stay collapsed but can be expanded here.")
        self.trace.expanded_keys = expanded
        self.trace.set_steps(steps, live=bool(entry["live"]))
        self.stack.setCurrentWidget(self.scroll)
        if entry["live"] and self._follow_trace:
            QTimer.singleShot(0, self._scroll_to_bottom)

    def _copy(self):
        entry = self._current_entry()
        if entry is None:
            return
        lines = [f"# {entry['label']}", ""]
        for step in entry["steps"]:
            kind = step.get("kind")
            if kind == "thinking":
                lines.extend(["## Thinking", str(step.get("text") or ""), ""])
            elif kind == "text":
                lines.extend([str(step.get("text") or ""), ""])
            elif kind == "tools":
                lines.append("## Tools")
                for event in step.get("events") or []:
                    if not isinstance(event, dict):
                        continue
                    state = str(event.get("state") or "unknown").replace("_", " ")
                    name = str(event.get("name") or event.get("kind") or "tool")
                    lines.append(f"- {name} ({state})")
                    output = event.get("output")
                    if isinstance(output, str) and output:
                        lines.extend([
                            "", "```", strip_ansi(output)[:60000], "```"])
                lines.append("")
        copy_with_feedback("\n".join(lines), self.copy_button)
