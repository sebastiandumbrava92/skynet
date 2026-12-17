"""Live agent-activity dashboard for the Inspect window."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import (
    ActivityTurn,
    activity_summary,
    current_turn,
)
from skynet.ui.inspector.activity_cards import SummaryCard
from skynet.ui.inspector.activity_detail import ActivityDetail
from skynet.ui.inspector.activity_format import (
    CATEGORY_ICONS,
    STATE_ICONS,
    _duration_text,
    _entry_display_result,
    _entry_subject_summary,
    _entry_tooltip,
)
from skynet.ui.inspector.columns import enable_column_resize
from skynet.ui.inspector.output import strip_ansi
from skynet.ui.inspector.snapshot import activity_snapshot
from skynet.ui.shared.focus import allow_keyboard_focus
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.selectors import Dropdown

FILTERS = (
    ("all", "All activity"),
    ("read", "Reads"),
    ("change", "Files"),
    ("command", "Commands"),
    ("explore", "Explore"),
    ("approval", "Approvals"),
    ("subagent", "Subagents"),
)


class ActivityDashboard(QWidget):
    """Summary, filters, turn-grouped timeline, and detail for one chat."""

    show_in_chat = Signal(int)
    open_file = Signal(str)
    view_file = Signal(str, str)
    open_subagent = Signal(str)
    load_output = Signal(str)
    more_output = Signal(str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self._init_state(host)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self._build_summary(layout)
        self._build_toolbar(layout)
        self._build_split(layout)

    def _init_state(self, host):
        self.host = host
        self.chat = {}
        self.request = None
        self.request_id = None
        self.server_tasks = []
        self.turns = []
        self.entries = {}
        self.expanded = set()
        self.collapsed = set()
        self._selected_key = None
        self._category = "all"
        self._errors_only = False
        self._follow_live = True
        self._new_count = 0
        self._unseen_entry_keys = set()
        self._known_entry_keys = set()
        self._auto_scrolling = False
        self._render_signature = None
        self._detail_signature = None
        self._tree_signature = None
        self._turn_items = {}
        self._entry_items = {}
        self._scroll_token = 0

    def _build_summary(self, layout):
        summary = QHBoxLayout()
        summary.setSpacing(0)
        self.cards = {}
        entries = (
            ("tool_calls", "Tool calls"),
            ("commands", "Commands"),
            ("reads", "Reads"),
            ("changed_files", "Files changed"),
            ("errors", "Errors"),
            ("elapsed", "Elapsed"),
        )
        for index, (key, title) in enumerate(entries):
            card = SummaryCard(key, title, interactive=key != "elapsed")
            if index == len(entries) - 1:
                card.setProperty("last", True)
            card.activated.connect(self._card_activated)
            summary.addWidget(card, 1)
            self.cards[key] = card
        layout.addLayout(summary)

    def _build_toolbar(self, layout):
        toolbar = QVBoxLayout()
        toolbar.setSpacing(6)
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.scope = Dropdown()
        self.scope.setAccessibleName("Activity scope")
        self.scope.addItem("All turns", "all")
        self.scope.addItem("Current turn", "current")
        self.scope.currentIndexChanged.connect(lambda *_: self._scope_changed())
        top_row.addWidget(self.scope)
        self.follow_button = QPushButton("Follow")
        self.follow_button.setObjectName("filterChip")
        self.follow_button.setCheckable(True)
        self.follow_button.setChecked(True)
        self.follow_button.setAccessibleName("Follow new activity")
        self.follow_button.setToolTip(
            "Keep the newest activity in view as the agent runs")
        self.follow_button.toggled.connect(self._follow_toggled)
        top_row.addWidget(self.follow_button)
        self.wrap_button = QPushButton("Wrap")
        self.wrap_button.setObjectName("filterChip")
        self.wrap_button.setCheckable(True)
        self.wrap_button.setAccessibleName("Wrap long activity targets")
        self.wrap_button.setToolTip(
            "Wrap long commands and paths instead of eliding them")
        self.wrap_button.toggled.connect(self._set_wrap)
        top_row.addWidget(self.wrap_button)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find command, path, state…")
        self.search.setAccessibleName("Find activity")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._filter_changed())
        self.search.returnPressed.connect(self._apply_filter_now)
        top_row.addWidget(self.search, 1)
        self.clear_filters_button = QPushButton("Clear filters")
        self.clear_filters_button.setObjectName("quiet")
        self.clear_filters_button.setAccessibleName("Clear activity filters")
        self.clear_filters_button.clicked.connect(self.clear_filters)
        self.clear_filters_button.hide()
        top_row.addWidget(self.clear_filters_button)
        toolbar.addLayout(top_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        for key, title in FILTERS:
            button = QPushButton(title)
            button.setObjectName("filterChip")
            button.setCheckable(True)
            button.setChecked(key == "all")
            button.setAccessibleName(title)
            button.clicked.connect(lambda checked=False, value=key: self._set_category(value))
            setattr(self, f"filter_{key}", button)
            filter_row.addWidget(button)
        self.errors_button = QPushButton("Errors")
        self.errors_button.setObjectName("filterChip")
        self.errors_button.setCheckable(True)
        self.errors_button.setAccessibleName("Show errors only")
        self.errors_button.clicked.connect(self._set_errors_only)
        filter_row.addWidget(self.errors_button)
        filter_row.addStretch(1)
        self.new_activity_button = QPushButton("New activity")
        self.new_activity_button.setObjectName("filterChip")
        self.new_activity_button.setAccessibleName("Jump to the newest activity")
        self.new_activity_button.setToolTip(
            "Jump to the newest activity and resume following")
        self.new_activity_button.clicked.connect(self._jump_to_latest)
        self.new_activity_button.hide()
        filter_row.addWidget(self.new_activity_button)
        toolbar.addLayout(filter_row)
        layout.addLayout(toolbar)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._render)

    def _build_split(self, layout):
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setObjectName("inspectorActivityTree")
        self.tree.setAccessibleName("Activity")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(("Activity", "Target", "Result", "Time"))
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        allow_keyboard_focus(self.tree)
        enable_column_resize(
            self.tree, (160, 380, 190, 100), stretch_index=1)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.currentItemChanged.connect(self._selection_changed)
        self.tree.itemExpanded.connect(self._item_expanded)
        self.tree.itemCollapsed.connect(self._item_collapsed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.verticalScrollBar().valueChanged.connect(self._scroll_changed)
        self.split.addWidget(self.tree)
        self.detail = ActivityDetail()
        self.detail.show_in_chat.connect(self.show_in_chat)
        self.detail.open_file.connect(self.open_file)
        self.detail.view_file.connect(self.view_file)
        self.detail.open_subagent.connect(self.open_subagent)
        self.detail.load_output.connect(self.load_output)
        self.detail.more_output.connect(self.more_output)
        self.split.addWidget(self.detail)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([420, 230])
        layout.addWidget(self.split, 1)

    def set_chat(self, chat, request=None, request_id=None):
        chat = chat if isinstance(chat, dict) else {}
        changed = chat.get("id") != self.chat.get("id")
        self.chat = chat
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if changed:
            self._selected_key = None
            self.expanded.clear()
            self.collapsed.clear()
            self.server_tasks = []
            self._render_signature = None
            self._detail_signature = None
            self._tree_signature = None
            self._turn_items = {}
            self._entry_items = {}
            self._follow_live = True
            self._new_count = 0
            self._unseen_entry_keys.clear()
            self._known_entry_keys = set()
            self._sync_follow_button()
            self._update_new_activity_button()
            self.detail.clear()
        self.refresh()

    def set_server_tasks(self, tasks):
        self.server_tasks = [task for task in tasks or [] if isinstance(task, dict)]
        self.refresh()

    def apply_theme(self):
        self.detail.apply_theme()
        self.refresh()

    def focus_commands(self):
        self._set_category("command")

    def select_event(self, event_id):
        event_id = str(event_id or "")
        if not event_id:
            return False
        key = next(
            (entry.key for turn in self.turns for entry in turn.entries
             if entry.event_id == event_id or entry.key == event_id),
            "",
        )
        if not key:
            return False
        return self._make_visible(key)

    def select_message(self, message_index):
        if not isinstance(message_index, int) or isinstance(message_index, bool):
            return False
        key = next(
            (entry.key for turn in self.turns for entry in turn.entries
             if entry.message_index == message_index),
            "",
        )
        if not key:
            return False
        return self._make_visible(key)

    def search_documents(self):
        documents = []
        for turn in self.turns:
            for entry in turn.entries:
                text = "\n".join((
                    entry.label, entry.subject, entry.state_label,
                    entry.result, entry.error, strip_ansi(entry.output),
                    json.dumps(entry.metadata, ensure_ascii=False, default=str),
                ))
                documents.append({
                    "tab": "Activity",
                    "key": entry.key,
                    "title": f"{entry.label} · {entry.subject}",
                    "detail": f"Turn {turn.index} · {entry.state_label}",
                    "text": text,
                })
        return documents

    def _make_visible(self, key):
        """Select a row, clearing only the filters that hide it."""
        if key not in self.entries:
            self._reset_filters()
        if key not in self.entries:
            return False
        self._selected_key = key
        if key != self._latest_entry_key():
            self._stop_following()
        self._select_key(key)
        return True

    def _latest_entry_key(self):
        for turn in reversed(self.turns):
            if turn.entries:
                return turn.entries[-1].key
        return ""

    def _stop_following(self):
        if not self._follow_live:
            return
        self._follow_live = False
        self._sync_follow_button()
        self._update_new_activity_button()

    def _context_menu(self, position):
        item = self.tree.itemAt(position)
        if item is None:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        entry = self.entries.get(key)
        if entry is None:
            return
        self.tree.setCurrentItem(item)
        menu = QMenu(self)
        if entry.message_index is not None:
            menu.addAction(
                "Show in chat",
                lambda: self.show_in_chat.emit(entry.message_index))
        if entry.target and entry.category in ("read", "change"):
            menu.addAction(
                "View file",
                lambda: self.view_file.emit(
                    entry.target, str(entry.event_id or "")))
        child = str(entry.metadata.get("child_session_id") or "")
        if child:
            menu.addAction(
                "Open subagent", lambda: self.open_subagent.emit(child))
        if menu.actions():
            menu.addSeparator()
        subject_label = (
            "Copy command" if entry.category == "command" else
            "Copy path" if entry.category in ("read", "change") else
            "Copy subject")
        if entry.subject:
            menu.addAction(
                subject_label,
                lambda: QApplication.clipboard().setText(entry.subject))
        if entry.output:
            menu.addAction(
                "Copy output",
                lambda: QApplication.clipboard().setText(
                    strip_ansi(entry.output)))
        menu.addAction(
            "Copy row as JSON",
            lambda: QApplication.clipboard().setText(json.dumps(
                asdict(entry), ensure_ascii=False, indent=2)))
        menu.addAction(
            "Copy row as Markdown",
            lambda: QApplication.clipboard().setText(self._entry_markdown(entry)))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    @staticmethod
    def _entry_markdown(entry):
        lines = [
            f"### {entry.label} · {entry.subject}",
            "",
            f"- State: {entry.state_label}",
        ]
        if entry.time_text:
            lines.append(f"- Time: {entry.time_text}")
        if entry.duration is not None:
            lines.append(f"- Duration: {_duration_text(entry.duration)}")
        if entry.result:
            lines.append(f"- Result: {entry.result}")
        if entry.error:
            lines.extend(["", "**Error**", "", "```", entry.error, "```"])
        if entry.output:
            lines.extend([
                "", "```", strip_ansi(entry.output)[:60000], "```"])
        return "\n".join(lines)

    def _reset_filters(self):
        self.scope.blockSignals(True)
        self.scope.setCurrentIndex(max(0, self.scope.findData("all")))
        self.scope.blockSignals(False)
        self._category = "all"
        for key, _title in FILTERS:
            getattr(self, f"filter_{key}").setChecked(key == "all")
        self._errors_only = False
        self.errors_button.setChecked(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._filter_timer.stop()
        self._update_summary()
        self._render()

    def clear_filters(self):
        self._reset_filters()

    def _track_new_activity(self):
        keys = {entry.key for turn in self.turns for entry in turn.entries}
        if not self._known_entry_keys:
            self._known_entry_keys = keys
            return
        new_keys = keys - self._known_entry_keys
        self._known_entry_keys = keys
        if not new_keys or self._follow_live:
            return
        self._unseen_entry_keys.update(new_keys)
        self._update_new_activity_button()

    def _visible_new_count(self, turns=None):
        if not self._unseen_entry_keys:
            return 0
        turns = self._filtered_turns() if turns is None else turns
        visible = {entry.key for turn in turns for entry in turn.entries}
        return len(self._unseen_entry_keys & visible)

    def _update_new_activity_button(self, turns=None):
        button = getattr(self, "new_activity_button", None)
        if button is None:
            return
        self._new_count = (
            0 if self._follow_live else self._visible_new_count(turns))
        if self._new_count > 0:
            suffix = "s" if self._new_count != 1 else ""
            button.setText(f"{self._new_count} new event{suffix} ↓")
            button.show()
        else:
            button.hide()

    def _filter_changed(self):
        self._filter_timer.start()

    def _apply_filter_now(self):
        self._filter_timer.stop()
        self._render()

    def _sync_follow_button(self):
        button = getattr(self, "follow_button", None)
        if button is None:
            return
        button.blockSignals(True)
        button.setChecked(self._follow_live)
        button.blockSignals(False)

    def _follow_toggled(self, checked):
        if checked:
            self._jump_to_latest()
            return
        self._follow_live = False
        self._sync_follow_button()
        self._update_new_activity_button()

    def _scroll_changed(self, value):
        if self._auto_scrolling:
            return
        bar = self.tree.verticalScrollBar()
        at_bottom = bar.maximum() <= 0 or value >= bar.maximum() - 4
        if at_bottom == self._follow_live:
            return
        self._follow_live = at_bottom
        self._sync_follow_button()
        if at_bottom:
            self._unseen_entry_keys.clear()
        self._update_new_activity_button()

    def _jump_to_latest(self):
        self._follow_live = True
        self._new_count = 0
        self._unseen_entry_keys.clear()
        self._sync_follow_button()
        self._update_new_activity_button()
        bar = self.tree.verticalScrollBar()
        self._restore_scroll(bar.maximum(), True)

    def _scope_changed(self):
        self._update_summary()
        self._render()

    def _set_wrap(self, wrapped):
        wrapped = bool(wrapped)
        self.tree.setWordWrap(wrapped)
        self.tree.setUniformRowHeights(not wrapped)
        self.tree.setTextElideMode(
            Qt.TextElideMode.ElideNone if wrapped
            else Qt.TextElideMode.ElideRight)
        self.tree.doItemsLayout()

    def column_state(self):
        return {
            "widths": [self.tree.columnWidth(index) for index in range(4)],
            "wrap": self.wrap_button.isChecked(),
            "output_wrap": self.detail.preview.is_wrapped(),
        }

    def restore_column_state(self, state):
        if not isinstance(state, dict):
            return
        for index in range(4):
            self.tree.setColumnHidden(index, False)
        widths = state.get("widths")
        if isinstance(widths, (list, tuple)) and len(widths) == 4:
            for index, value in enumerate(widths):
                try:
                    width = int(value)
                except (TypeError, ValueError):
                    continue
                if width > 0:
                    self.tree.setColumnWidth(index, width)
        wrap = bool(state.get("wrap"))
        self.wrap_button.blockSignals(True)
        self.wrap_button.setChecked(wrap)
        self.wrap_button.blockSignals(False)
        self._set_wrap(wrap)
        self.detail.preview.set_wrapped(bool(state.get("output_wrap")))

    def refresh(self):
        self.turns = activity_snapshot(
            self.chat, request=self.request, request_id=self.request_id,
            server_tasks=self.server_tasks)
        self._track_new_activity()
        self._update_summary()
        signature = self._activity_signature()
        if signature == self._render_signature:
            return
        self._render_signature = signature
        self._render()

    @staticmethod
    def _activity_signature_for(turns):
        return tuple(
            (turn.key, turn.index, turn.title, turn.model, turn.status,
             turn.started, turn.finished,
             tuple((
                 entry.key, entry.label, entry.subject, entry.state,
                 entry.target, entry.result, entry.error, entry.time_text,
                 len(entry.output), entry.truncated,
                 len(str(entry.metadata.get("patch") or "")),
             ) for entry in turn.entries))
            for turn in turns
        )

    def _activity_signature(self):
        return self._activity_signature_for(self.turns)

    def _scope_turns(self):
        if not self.turns:
            return []
        if self.scope.currentData() == "current":
            turn = current_turn(self.turns)
            return [turn] if turn is not None else []
        return list(self.turns)

    def _update_summary(self):
        summary = activity_summary(self._scope_turns())
        self.cards["tool_calls"].update_value(summary.tool_calls)
        self.cards["commands"].update_value(
            summary.commands, f"{summary.commands_failed} failed" if summary.commands_failed else "")
        self.cards["reads"].update_value(
            summary.reads, f"{summary.unique_reads} files" if summary.unique_reads else "")
        self.cards["changed_files"].update_value(
            summary.changed_files,
            f"+{summary.additions} -{summary.deletions}" if summary.additions or summary.deletions else "")
        self.cards["errors"].update_value(
            summary.errors,
            f"{summary.attention} waiting" if summary.attention else "")
        self.cards["elapsed"].update_value(
            _duration_text(summary.elapsed) if summary.elapsed is not None else "—")

    def _card_activated(self, key):
        if key == "errors":
            self.errors_button.setChecked(not self.errors_button.isChecked())
            self._set_errors_only(self.errors_button.isChecked())
            return
        mapping = {
            "tool_calls": "all",
            "commands": "command",
            "reads": "read",
            "changed_files": "change",
        }
        self._set_category(mapping.get(key, "all"))

    def _set_category(self, category):
        self._category = category if category in dict(FILTERS) else "all"
        for key, _title in FILTERS:
            button = getattr(self, f"filter_{key}")
            button.setChecked(key == self._category)
        self._render()

    def _set_errors_only(self, checked):
        self._errors_only = bool(checked)
        self.errors_button.setChecked(self._errors_only)
        self._render()

    def _filtered_turns(self):
        query = self.search.text().strip().casefold()
        category = self._category
        turns = []
        for turn in self._scope_turns():
            entries = [
                entry for entry in turn.entries
                if (category == "all" or entry.category == category)
                and (not self._errors_only or entry.is_error)
                and entry.matches(query, include_output=False)
            ]
            if entries:
                turns.append(ActivityTurn(
                    key=turn.key, index=turn.index, title=turn.title,
                    model=turn.model, message_index=turn.message_index,
                    user_index=turn.user_index, started=turn.started,
                    finished=turn.finished, status=turn.status, entries=entries))
        return turns

    @staticmethod
    def _turn_header_text(turn):
        parts = [f"Turn {turn.index} · {turn.title}"]
        duration = turn.duration
        if duration is not None:
            parts.append(_duration_text(duration))
        if turn.activity_count:
            parts.append(
                f"{turn.activity_count} action"
                f"{'s' if turn.activity_count != 1 else ''}")
        if turn.error_count:
            parts.append(
                f"{turn.error_count} error"
                f"{'s' if turn.error_count != 1 else ''}")
        if turn.status == "running":
            parts.append("running")
        elif turn.status in ("failed", "stopped", "cancelled"):
            parts.append(turn.status)
        return " · ".join(parts)

    @staticmethod
    def _turn_tooltip(turn):
        return "\n".join(filter(None, (turn.title, turn.model, turn.status)))

    @staticmethod
    def _detail_signature_for(entry):
        if entry is None:
            return None
        return (
            entry.key, entry.label, entry.subject, entry.category,
            entry.state, entry.result, entry.error,
            len(entry.output), entry.truncated,
            entry.metadata.get("cursor"), entry.metadata.get("size"),
            len(str(entry.metadata.get("patch") or "")),
        )

    def _refresh_selected_detail(self):
        entry = self.entries.get(self._selected_key)
        signature = self._detail_signature_for(entry)
        if signature == self._detail_signature:
            return
        self._detail_signature = signature
        self.detail.set_entry(entry)

    def _update_rows_in_place(self, turns):
        active = current_turn(self.turns)
        current_key = active.key if active is not None else ""
        for turn in reversed(turns):
            for entry in turn.entries:
                self.entries[entry.key] = entry
                item = self._entry_items.get(entry.key)
                if item is None:
                    continue
                result = _entry_display_result(entry)
                subject = _entry_subject_summary(entry)
                item.setText(0, entry.label)
                item.setText(1, subject)
                item.setText(2, result)
                item.setText(3, entry.time_text)
                item.setToolTip(0, _entry_tooltip(entry))
                item.setToolTip(1, subject)
                item.setToolTip(2, result)
                item.setIcon(0, self._entry_icon(entry))
            header = self._turn_items.get(turn.key)
            if header is None:
                continue
            header.setText(0, self._turn_header_text(turn))
            header.setToolTip(0, self._turn_tooltip(turn))
            if (turn.key == current_key
                    and turn.key not in self.collapsed
                    and self.scope.currentData() != "current"):
                header.setExpanded(True)

    def _render(self):
        selected = self._selected_key
        bar = self.tree.verticalScrollBar()
        scroll = bar.value()
        at_bottom = bar.maximum() > 0 and scroll >= bar.maximum() - 4
        turns = self._filtered_turns()
        self._update_new_activity_button(turns)
        has_activity = bool(self.turns)
        self.clear_filters_button.setVisible(has_activity and not turns)
        structure = tuple(
            (turn.key, tuple(entry.key for entry in turn.entries))
            for turn in turns)
        if structure and structure == self._tree_signature:
            self.entries = {}
            self._update_rows_in_place(turns)
            self._refresh_selected_detail()
            self._restore_scroll(scroll, at_bottom)
            return
        self._tree_signature = structure or None
        self.entries = {}
        self._turn_items = {}
        self._entry_items = {}
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        self.tree.clear()
        if not turns:
            if has_activity:
                message = "No activity matches the current filters."
            else:
                message = ("No activity in this chat yet. Tool calls, "
                           "commands, and file access will appear here as they run.")
            item = QTreeWidgetItem([message])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(item)
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            self._detail_signature = None
            self.detail.clear()
            self._restore_scroll(scroll, at_bottom)
            return
        active = current_turn(self.turns)
        current_key = active.key if active is not None else ""
        for turn in turns:
            header = QTreeWidgetItem([self._turn_header_text(turn)])
            header.setFlags(Qt.ItemFlag.ItemIsEnabled)
            header.setFirstColumnSpanned(True)
            header.setToolTip(0, self._turn_tooltip(turn))
            self.tree.addTopLevelItem(header)
            self._turn_items[turn.key] = header
            header.setExpanded(
                turn.key not in self.collapsed
                and (turn.key in self.expanded
                     or turn.key == current_key
                     or self.scope.currentData() == "current"))
            for entry in turn.entries:
                self.entries[entry.key] = entry
                result = _entry_display_result(entry)
                subject = _entry_subject_summary(entry)
                item = QTreeWidgetItem([
                    entry.label,
                    subject,
                    result,
                    entry.time_text,
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, entry.key)
                item.setToolTip(0, _entry_tooltip(entry))
                item.setToolTip(1, subject)
                item.setToolTip(2, result)
                item.setIcon(0, self._entry_icon(entry))
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                header.addChild(item)
                self._entry_items[entry.key] = item
        self.tree.blockSignals(False)
        self.tree.setUpdatesEnabled(True)
        if selected in self.entries:
            self._select_key(selected)
        else:
            latest = self.tree.topLevelItem(self.tree.topLevelItemCount() - 1)
            if latest is not None and latest.childCount():
                self._auto_scrolling = True
                try:
                    self.tree.setCurrentItem(latest.child(0))
                finally:
                    self._auto_scrolling = False
            else:
                self._detail_signature = None
                self.detail.clear()
        self._restore_scroll(scroll, at_bottom)

    def _restore_scroll(self, scroll, at_bottom):
        """Keep the reader's place despite item selection/layout side effects."""
        # Follow is explicit: unfollowing pins the reader to their current
        # position even if they were at the bottom before new rows arrived.
        at_bottom = bool(self._follow_live)
        bar = self.tree.verticalScrollBar()
        target = bar.maximum() if at_bottom else min(scroll, bar.maximum())
        self._auto_scrolling = True
        try:
            bar.setValue(target)
        finally:
            self._auto_scrolling = False
        self._scroll_token += 1
        token = self._scroll_token

        def settle():
            if token != self._scroll_token:
                return
            self._auto_scrolling = True
            try:
                bar.setValue(bar.maximum() if at_bottom else min(scroll, bar.maximum()))
            except RuntimeError:
                pass
            finally:
                self._auto_scrolling = False

        # QTreeWidget can scroll the current item into view during its first
        # layout pass, after our synchronous restore. Reapply once on the next
        # event-loop turn so live updates never yank a paused reader.
        QTimer.singleShot(0, settle)

    @staticmethod
    def _entry_icon(entry):
        name, tint = STATE_ICONS.get(entry.state, ("alert", "text_muted"))
        if entry.state == "completed":
            name = CATEGORY_ICONS.get(entry.category, name)
            tint = "text_muted"
        return icon(name, color(tint), 13)

    def _select_key(self, key):
        for index in range(self.tree.topLevelItemCount()):
            header = self.tree.topLevelItem(index)
            for child_index in range(header.childCount()):
                child = header.child(child_index)
                if child.data(0, Qt.ItemDataRole.UserRole) == key:
                    self._auto_scrolling = True
                    try:
                        if not header.isExpanded():
                            self.tree.expandItem(header)
                        self.tree.setCurrentItem(child)
                    finally:
                        self._auto_scrolling = False
                    return

    def _selection_changed(self, current, _previous):
        if current is None:
            self._detail_signature = None
            self.detail.clear()
            return
        key = current.data(0, Qt.ItemDataRole.UserRole)
        if not key:
            self._detail_signature = None
            self.detail.clear()
            return
        self._selected_key = key
        if not self._auto_scrolling and key != self._latest_entry_key():
            # Clicking an older row is a deliberate move out of live follow.
            self._stop_following()
        self._refresh_selected_detail()

    def _item_expanded(self, item):
        if item.childCount():
            key = self._turn_key_for_header(item)
            self.expanded.add(key)
            self.collapsed.discard(key)

    def _item_collapsed(self, item):
        if item.childCount():
            key = self._turn_key_for_header(item)
            self.expanded.discard(key)
            self.collapsed.add(key)

    def _turn_key_for_header(self, item):
        if item is None or item.childCount() == 0:
            return ""
        key = item.child(0).data(0, Qt.ItemDataRole.UserRole)
        entry = self.entries.get(key)
        return entry.turn_key if entry else ""
