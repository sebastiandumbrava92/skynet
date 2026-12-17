"""Subagent-session tree for the Inspect window."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.status import SUBAGENT_ACTIVE_STATUSES
from skynet.ui.inspector.columns import enable_column_resize
from skynet.ui.inspector.formatting import duration_text as _duration_text
from skynet.ui.inspector.snapshot import activity_snapshot
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import label

STATUS_ICONS = {
    "completed": ("check", "success"),
    "failed": ("x", "danger"),
    "cancelled": ("stop", "text_muted"),
    "disconnected": ("x", "danger"),
    "starting": ("clock", "info"),
    "running": ("clock", "info"),
    "waiting": ("clock", "info"),
    "server_maybe_running": ("clock", "info"),
    "unknown": ("alert", "text_muted"),
}

STEP_ICONS = {
    "thinking": "thinking",
    "text": "message",
    "tools": "tool",
}


def _state_duration(state):
    started = state.get("started")
    finished = state.get("finished")
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return None
    if not isinstance(finished, (int, float)) or isinstance(finished, bool):
        if str(state.get("status") or "") in SUBAGENT_ACTIVE_STATUSES:
            finished = time.time()
        else:
            return None
    return max(0.0, float(finished) - float(started))


class SubagentsView(QWidget):
    """One expandable row per subagent session, including live step detail."""

    open_subagent = Signal(str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.chat = {}
        self.request = None
        self.request_id = None
        self.states = {}
        self._items = {}
        self._expanded = set()
        self._collapsed = set()
        self._updating = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(label("Subagent sessions", "sectionTitle"))
        self.note = label("", muted=True)
        self.note.setObjectName("inspectSubagentNote")
        self.note.setWordWrap(True)
        controls.addWidget(self.note, 1)
        self.open_button = QPushButton("Open transcript")
        self.open_button.setObjectName("quiet")
        self.open_button.setAccessibleName("Open selected subagent transcript")
        self.open_button.clicked.connect(self._open_selected)
        controls.addWidget(self.open_button)
        layout.addLayout(controls)

        self.tree = QTreeWidget()
        self.tree.setObjectName("inspectorSubagentTree")
        self.tree.setAccessibleName("Subagent sessions")
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(
            ("Subagent", "Agent / model", "Status", "Duration", "Parent turn"))
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        enable_column_resize(
            self.tree, (300, 210, 120, 100, 120), stretch_index=0)
        self.tree.currentItemChanged.connect(lambda *_: self._selection_changed())
        self.tree.itemDoubleClicked.connect(lambda *_: self._open_selected())
        self.tree.itemExpanded.connect(self._item_expanded)
        self.tree.itemCollapsed.connect(self._item_collapsed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.tree, 1)

    def set_chat(self, chat, request=None, request_id=None):
        previous_id = self.chat.get("id")
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if previous_id != self.chat.get("id"):
            self._items = {}
            self._expanded.clear()
            self._collapsed.clear()
        self.refresh()

    def update_chat(self, chat, request=None, request_id=None):
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        self.refresh()

    def apply_theme(self):
        self.refresh()

    def search_documents(self):
        documents = []
        for session_id, state in self.states.items():
            title = str(state.get("title") or "Subagent")
            status = str(state.get("status") or "unknown").replace("_", " ")
            detail = " · ".join(filter(None, (
                "Subagent", status,
                str(state.get("agent") or ""),
                str(state.get("model") or ""))))
            values = [title, detail, str(state.get("error") or "")]
            for step in state.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                values.append(str(step.get("text") or ""))
                for event in step.get("events") or []:
                    if isinstance(event, dict):
                        values.append(json.dumps(event, ensure_ascii=False))
            documents.append({
                "tab": "Subagents",
                "key": session_id,
                "title": title,
                "detail": detail,
                "text": "\n".join(values),
            })
        return documents

    def focus_session(self, session_id):
        session_id = str(session_id)
        item = self._items.get(session_id)
        if item is None:
            return False
        item.setExpanded(True)
        self._expanded.add(session_id)
        self._collapsed.discard(session_id)
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)
        return True

    def _item_expanded(self, item):
        if self._updating:
            return
        session_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not session_id:
            return
        session_id = str(session_id)
        self._expanded.add(session_id)
        self._collapsed.discard(session_id)

    def _item_collapsed(self, item):
        if self._updating:
            return
        session_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not session_id:
            return
        session_id = str(session_id)
        self._collapsed.add(session_id)
        self._expanded.discard(session_id)

    def refresh(self):
        selected = self._selected_session_id()
        scroll = self.tree.verticalScrollBar().value()
        self._items = {}
        self.states = self._collect_states()
        session_ids = set(self.states)
        self._expanded.intersection_update(session_ids)
        self._collapsed.intersection_update(session_ids)
        self._updating = True
        self.tree.blockSignals(True)
        self.tree.clear()
        if not self.states:
            item = QTreeWidgetItem([
                "No subagent sessions recorded for this chat.",
            ])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(item)
            self.note.setText(
                "Subagent sessions appear here when an OpenCode child session "
                "starts or a previous session is restored.")
            self.open_button.setEnabled(False)
            self.tree.blockSignals(False)
            self._updating = False
            return
        turn_labels = self._turn_labels()
        ordered = sorted(
            self.states.items(),
            key=lambda item: (
                not isinstance(item[1].get("started"), (int, float)),
                item[1].get("started") or 0.0,
                str(item[0]),
            ),
        )
        active = 0
        problems = 0
        for session_id, state in ordered:
            status = str(state.get("status") or "unknown").lower()
            session_id = str(session_id)
            if status in SUBAGENT_ACTIVE_STATUSES:
                active += 1
            if status in ("failed", "disconnected") or state.get("error"):
                problems += 1
            title = str(state.get("title") or "Subagent")
            agent = str(state.get("agent") or "")
            model = str(state.get("model") or "")
            agent_text = " · ".join(filter(None, (agent, model)))
            turn_label = turn_labels.get(
                str(state.get("parent_call_id") or ""), "")
            item = QTreeWidgetItem([
                title,
                agent_text,
                status.replace("_", " ").title(),
                _duration_text(_state_duration(state)),
                turn_label,
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, session_id)
            item.setToolTip(0, title)
            if state.get("error"):
                item.setToolTip(2, str(state["error"]))
            item.setIcon(0, self._status_icon(status))
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.tree.addTopLevelItem(item)
            self._items[session_id] = item
            self._add_step_rows(item, state)
            expanded = (
                session_id in self._expanded
                or (status in SUBAGENT_ACTIVE_STATUSES
                    and session_id not in self._collapsed)
            )
            item.setExpanded(expanded)
        self.note.setText(
            f"{len(ordered)} session{'s' if len(ordered) != 1 else ''}"
            + (f" · {active} active" if active else "")
            + (f" · {problems} problem{'s' if problems != 1 else ''}"
               if problems else ""))
        self.tree.blockSignals(False)
        self._updating = False
        if selected and selected in self._items:
            self.tree.setCurrentItem(self._items[selected])
        else:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.verticalScrollBar().setValue(
            min(scroll, self.tree.verticalScrollBar().maximum()))
        self._selection_changed()

    def _collect_states(self):
        chat_id = str(self.chat.get("id") or "")
        sources = [self.chat.get("subagents")]
        if isinstance(self.request, Mapping):
            sources.append(self.request.get("subagents"))
        follows = getattr(self.host, "subagent_follows", {})
        if isinstance(follows, dict):
            sources.append(follows.get(chat_id))
        merged = {}
        for source in sources:
            if not isinstance(source, dict):
                continue
            for session_id, state in source.items():
                if isinstance(session_id, str) and isinstance(state, dict):
                    merged[session_id] = state
        return merged

    def _turn_labels(self):
        labels = {}
        turns = activity_snapshot(
            self.chat, request=self.request, request_id=self.request_id)
        for turn in turns:
            for entry in turn.entries:
                if entry.event_id:
                    labels[entry.event_id] = f"Turn {turn.index}"
        return labels

    def _add_step_rows(self, parent, state):
        steps = state.get("steps")
        if not isinstance(steps, list):
            return
        for step in steps:
            if not isinstance(step, dict):
                continue
            kind = str(step.get("kind") or "")
            if kind == "tools":
                events = [event for event in step.get("events") or []
                          if isinstance(event, dict)]
                for event in events:
                    label_text = str(
                        event.get("name") or event.get("kind") or "tool")
                    target = str(event.get("name") or "")
                    state_text = str(event.get("state") or "").replace("_", " ")
                    child = QTreeWidgetItem([
                        f"Tool · {label_text}",
                        state_text.title(),
                        "",
                        _duration_text(self._step_duration(event)),
                        target,
                    ])
                    child.setIcon(0, icon("tool", color("text_muted"), 12))
                    child.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    parent.addChild(child)
                continue
            text = str(step.get("text") or "").strip()
            if not text:
                continue
            first = text.splitlines()[0][:120]
            child = QTreeWidgetItem([
                ("Thinking" if kind == "thinking" else "Commentary")
                + f" · {first}",
                "",
                "",
                _duration_text(self._step_duration(step)),
                "",
            ])
            child.setIcon(0, icon(
                STEP_ICONS.get(kind, "message"), color("text_faint"), 12))
            child.setToolTip(0, text[:4000])
            child.setFlags(Qt.ItemFlag.ItemIsEnabled)
            parent.addChild(child)

    @staticmethod
    def _step_duration(step):
        started = step.get("started")
        finished = step.get("finished")
        if not isinstance(started, (int, float)) or isinstance(started, bool):
            return None
        if not isinstance(finished, (int, float)) or isinstance(finished, bool):
            finished = time.time()
        return max(0.0, float(finished) - float(started))

    def _status_icon(self, status):
        name, tint = STATUS_ICONS.get(status, ("alert", "text_muted"))
        return icon(name, color(tint), 13)

    def _selected_session_id(self):
        item = self.tree.currentItem()
        if item is None:
            return ""
        value = item.data(0, Qt.ItemDataRole.UserRole)
        return str(value or "")

    def _selection_changed(self):
        self.open_button.setEnabled(bool(self._selected_session_id()))

    def _open_selected(self):
        session_id = self._selected_session_id()
        if session_id:
            self.open_subagent.emit(session_id)

    def _context_menu(self, position):
        item = self.tree.itemAt(position)
        if item is None:
            return
        session_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not session_id:
            return
        self.tree.setCurrentItem(item)
        state = self.states.get(str(session_id), {})
        menu = QMenu(self)
        menu.addAction(
            "Open transcript",
            lambda: self.open_subagent.emit(str(session_id)))
        menu.addAction(
            "Copy session ID",
            lambda: QApplication.clipboard().setText(str(session_id)))
        menu.addAction(
            "Copy summary",
            lambda: QApplication.clipboard().setText(json.dumps(
                state, ensure_ascii=False, indent=2, default=str)))
        menu.exec(self.tree.viewport().mapToGlobal(position))
