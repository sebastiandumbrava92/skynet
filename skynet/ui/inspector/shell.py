"""Chronological shell-command journal for the Inspect window."""

from __future__ import annotations

import json
from collections.abc import Mapping

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import ActivityTurn
from skynet.platform.files import write_private_text
from skynet.ui.inspector.activity_format import _entry_subject_summary
from skynet.ui.inspector.shell_command_block import (
    ACTIVE_STATES as ACTIVE_STATES,
)
from skynet.ui.inspector.shell_command_block import (
    EXPANDED_MAX_CHARS as EXPANDED_MAX_CHARS,
)
from skynet.ui.inspector.shell_command_block import (
    EXPANDED_MAX_HEIGHT as EXPANDED_MAX_HEIGHT,
)
from skynet.ui.inspector.shell_command_block import (
    PREVIEW_CHARS as PREVIEW_CHARS,
)
from skynet.ui.inspector.shell_command_block import (
    PREVIEW_LINES as PREVIEW_LINES,
)
from skynet.ui.inspector.shell_command_block import (
    PREVIEW_WRAP as PREVIEW_WRAP,
)
from skynet.ui.inspector.shell_command_block import (
    ShellCommandBlock as ShellCommandBlock,
)
from skynet.ui.inspector.shell_command_block import (
    ShellTurnHeader as ShellTurnHeader,
)
from skynet.ui.inspector.shell_command_block import (
    _block_state as _block_state,
)
from skynet.ui.inspector.shell_command_block import (
    _entry_signature as _entry_signature,
)
from skynet.ui.inspector.shell_command_block import (
    _exit_state as _exit_state,
)
from skynet.ui.inspector.shell_command_block import (
    _hard_wrap as _hard_wrap,
)
from skynet.ui.inspector.shell_command_block import (
    _normalize as _normalize,
)
from skynet.ui.inspector.shell_command_block import (
    _server_more as _server_more,
)
from skynet.ui.inspector.shell_export import (
    commands_script,
    commands_text,
    transcript_text,
)
from skynet.ui.inspector.shell_runner import ShellCommandRunner
from skynet.ui.inspector.snapshot import activity_snapshot
from skynet.ui.shared.theme import color, icon


class ShellView(QWidget):
    """Read-only transcript of every shell command in one chat."""

    show_in_chat = Signal(int)
    open_activity = Signal(str)
    open_subagent = Signal(str)
    load_output = Signal(str)
    more_output = Signal(str)
    rerun_requested = Signal(str, str)
    stop_requested = Signal(str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self._init_state()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self._build_toolbar(layout)
        self._build_scroll(layout)
        self._build_runner(layout)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._render)

    def _init_state(self):
        self.chat = {}
        self.request = None
        self.request_id = None
        self.server_tasks = []
        self._all_turns = []
        self._visible_turns = []
        self._blocks = {}
        self._headers = {}
        self._order = []
        self._expanded = set()
        self._selected_key = None
        self._follow_live = True
        self._unseen_keys = set()
        self._known_keys = set()
        self._compact = False
        self._wrap = True
        self._auto_scrolling = False
        self._structure_signature = None

    def _build_toolbar(self, layout):
        row = QHBoxLayout()
        row.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter shell history…")
        self.search.setAccessibleName("Filter shell history")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(160)
        self.search.textChanged.connect(lambda *_: self._filter_changed())
        self.search.returnPressed.connect(self._apply_filter_now)
        row.addWidget(self.search, 1)

        self.clear_filters_button = QPushButton("Clear filters")
        self.clear_filters_button.setObjectName("quiet")
        self.clear_filters_button.setAccessibleName("Clear shell filters")
        self.clear_filters_button.clicked.connect(self.clear_filters)
        self.clear_filters_button.hide()
        row.addWidget(self.clear_filters_button)

        self.failures_button = QPushButton("Failures")
        self.failures_button.setObjectName("filterChip")
        self.failures_button.setCheckable(True)
        self.failures_button.setAccessibleName("Show failed commands only")
        self.failures_button.clicked.connect(lambda *_: self._render())
        row.addWidget(self.failures_button)

        self.compact_button = QPushButton("Compact")
        self.compact_button.setObjectName("filterChip")
        self.compact_button.setCheckable(True)
        self.compact_button.setAccessibleName("Hide command output previews")
        self.compact_button.setToolTip(
            "Show the command flow without output previews")
        self.compact_button.toggled.connect(self._set_compact)
        row.addWidget(self.compact_button)

        self.follow_button = QPushButton("Follow")
        self.follow_button.setObjectName("filterChip")
        self.follow_button.setCheckable(True)
        self.follow_button.setChecked(True)
        self.follow_button.setAccessibleName("Follow new shell activity")
        self.follow_button.setToolTip(
            "Keep the newest command in view as the agent runs")
        self.follow_button.toggled.connect(self._follow_toggled)
        row.addWidget(self.follow_button)

        self.new_button = QPushButton()
        self.new_button.setObjectName("filterChip")
        self.new_button.setAccessibleName("Jump to the newest command")
        self.new_button.clicked.connect(self._jump_to_latest)
        self.new_button.hide()
        row.addWidget(self.new_button)

        self.actions_button = QPushButton()
        self.actions_button.setObjectName("quiet")
        self.actions_button.setIcon(icon("more", color("text_muted"), 14))
        self.actions_button.setAccessibleName("Shell actions")
        self.actions_button.setToolTip("Copy or export the shell transcript")
        menu = QMenu(self.actions_button)
        menu.addAction("Copy transcript", self._copy_transcript)
        menu.addAction("Copy commands only", self._copy_commands)
        menu.addAction("Export commands as shell script…", self._export_commands)
        menu.addSeparator()
        self.wrap_action = menu.addAction("Wrap expanded output")
        self.wrap_action.setCheckable(True)
        self.wrap_action.setChecked(True)
        self.wrap_action.toggled.connect(self._set_wrap)
        menu.addAction(
            "Expand all outputs", lambda: self._set_all_expanded(True))
        menu.addAction(
            "Collapse all outputs", lambda: self._set_all_expanded(False))
        self.actions_button.setMenu(menu)
        row.addWidget(self.actions_button)
        layout.addLayout(row)

    def _build_scroll(self, layout):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_bar = self.scroll.verticalScrollBar()
        scroll_bar.valueChanged.connect(self._scroll_changed)
        # The transcript is laid out after set_chat returns, and for a tab that
        # was hidden the range only appears once it is shown. Re-anchor to the
        # newest command whenever that range grows while follow is active.
        scroll_bar.rangeChanged.connect(self._scroll_range_changed)
        self.container = QWidget()
        self.container.setObjectName("shellJournal")
        self.container.installEventFilter(self)
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(2, 2, 2, 2)
        self.container_layout.setSpacing(8)
        self.scroll.setWidget(self.container)
        layout.addWidget(self.scroll, 1)

    # -- public API ---------------------------------------------------------

    def set_chat(self, chat, request=None, request_id=None):
        chat = chat if isinstance(chat, dict) else {}
        changed = chat.get("id") != self.chat.get("id")
        self.chat = chat
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if changed:
            self.server_tasks = []
            self._selected_key = None
            self._expanded.clear()
            self._follow_live = True
            self._unseen_keys.clear()
            self._known_keys = set()
            self._structure_signature = None
            self.failures_button.blockSignals(True)
            self.failures_button.setChecked(False)
            self.failures_button.blockSignals(False)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self._sync_follow_button()
            self._update_new_button()
        self.refresh()

    def set_server_tasks(self, tasks):
        self.server_tasks = [
            task for task in tasks or [] if isinstance(task, dict)]
        self.refresh()

    def apply_theme(self):
        self.actions_button.setIcon(icon("more", color("text_muted"), 14))
        for block in self._blocks.values():
            block.apply_theme()

    def focus_key(self, key):
        key = str(key or "")
        if not key:
            return False
        if key not in self._blocks:
            self._reset_filters()
            self._render()
        if key not in self._blocks:
            return False
        return self._select_key(key, focus=True)

    def focus_event(self, event_id):
        event_id = str(event_id or "")
        if not event_id:
            return False
        for turn in self._all_turns:
            for entry in turn.entries:
                if entry.event_id == event_id or entry.key == event_id:
                    return self.focus_key(entry.key)
        return False

    def search_documents(self):
        documents = []
        for turn in self._all_turns:
            for entry in turn.entries:
                text = "\n".join((
                    entry.label, entry.subject, entry.state_label,
                    entry.result, entry.error, _normalize(entry.output),
                    json.dumps(entry.metadata, ensure_ascii=False, default=str),
                ))
                documents.append({
                    "tab": "Shell",
                    "key": entry.key,
                    "title": f"Command · {_entry_subject_summary(entry, 120)}",
                    "detail": f"Turn {turn.index} · {entry.state_label}",
                    "text": text,
                })
        return documents

    # -- data ---------------------------------------------------------------

    def refresh(self):
        turns = activity_snapshot(
            self.chat, request=self.request, request_id=self.request_id,
            server_tasks=self.server_tasks)
        self._all_turns = self._command_turns(turns)
        self._track_new()
        self._render()

    @staticmethod
    def _command_turns(turns):
        result = []
        for turn in turns or []:
            entries = [
                entry for entry in turn.entries
                if entry.category == "command"
            ]
            if not entries:
                continue
            result.append(ActivityTurn(
                key=turn.key,
                index=turn.index,
                title=turn.title,
                model=turn.model,
                message_index=turn.message_index,
                user_index=turn.user_index,
                started=turn.started,
                finished=turn.finished,
                status=turn.status,
                entries=entries,
            ))
        return result

    def _filtered_turns(self):
        query = self.search.text().strip()
        failures = self.failures_button.isChecked()
        result = []
        for turn in self._all_turns:
            entries = [
                entry for entry in turn.entries
                if (not failures or entry.is_error)
                and entry.matches(query, include_output=True)
            ]
            if not entries:
                continue
            result.append(ActivityTurn(
                key=turn.key,
                index=turn.index,
                title=turn.title,
                model=turn.model,
                message_index=turn.message_index,
                user_index=turn.user_index,
                started=turn.started,
                finished=turn.finished,
                status=turn.status,
                entries=entries,
            ))
        return result

    def _track_new(self):
        keys = {entry.key for turn in self._all_turns
                for entry in turn.entries}
        if not self._known_keys:
            self._known_keys = keys
            return
        new_keys = keys - self._known_keys
        self._known_keys = keys
        if not new_keys:
            return
        if self._follow_live:
            self._unseen_keys.clear()
        else:
            self._unseen_keys.update(new_keys)
        self._update_new_button()

    # -- rendering ----------------------------------------------------------

    def _render(self):
        visible = self._filtered_turns()
        self._visible_turns = visible
        if not visible:
            structure = ("empty", self._empty_text())
        else:
            structure = tuple(
                (turn.key, tuple(entry.key for entry in turn.entries))
                for turn in visible)
        if structure == self._structure_signature:
            self._refresh_in_place(visible)
        else:
            self._structure_signature = structure
            self._rebuild(visible)
        self._update_filters_ui()
        self._update_new_button()
        self._restore_scroll()

    def _rebuild(self, visible):
        scroll = self.scroll.verticalScrollBar().value()
        selected = self._selected_key
        self.container.setUpdatesEnabled(False)
        try:
            self._clear_layout()
            self._blocks = {}
            self._headers = {}
            self._order = []
            if not visible:
                self._add_empty()
            else:
                for turn in visible:
                    header = ShellTurnHeader(turn, self.container)
                    self.container_layout.addWidget(header)
                    self._headers[turn.key] = header
                    for entry in turn.entries:
                        block = ShellCommandBlock(entry, self.container)
                        block.clicked.connect(self._block_clicked)
                        block.focused.connect(self._block_focused)
                        block.navigate.connect(self._navigate)
                        block.show_in_chat.connect(self.show_in_chat)
                        block.open_activity.connect(self.open_activity)
                        block.open_subagent.connect(self.open_subagent)
                        block.load_output.connect(self.load_output)
                        block.more_output.connect(self.more_output)
                        block.rerun_requested.connect(self._rerun_command)
                        block.edit_rerun_requested.connect(
                            self._edit_rerun_command)
                        block.stop_requested.connect(self._stop_command)
                        block.expanded_changed.connect(self._expanded_changed)
                        block.set_compact(self._compact)
                        block.set_wrap(self._wrap)
                        block.set_expanded(entry.key in self._expanded)
                        self.container_layout.addWidget(block)
                        self._blocks[entry.key] = block
                        self._order.append(entry.key)
            self.container_layout.addStretch(1)
        finally:
            self.container.setUpdatesEnabled(True)
        if selected not in self._blocks:
            selected = self._order[-1] if self._order else None
        self._selected_key = selected
        for key, block in self._blocks.items():
            block.set_selected(key == self._selected_key)
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum() if self._follow_live
                         else min(scroll, bar.maximum()))
        finally:
            self._auto_scrolling = False

    def _refresh_in_place(self, visible):
        for turn in visible:
            header = self._headers.get(turn.key)
            if header is not None:
                header.update_turn(turn)
            for entry in turn.entries:
                block = self._blocks.get(entry.key)
                if block is None:
                    continue
                block.update_entry(entry)
                block.set_expanded(entry.key in self._expanded)

    def _clear_layout(self):
        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _add_empty(self):
        box = QWidget(self.container)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(8, 26, 8, 26)
        layout.setSpacing(5)
        if self._all_turns:
            title = "No matching commands"
            body = ("Try a different filter, or clear the filters to see the "
                    "whole shell flow.")
        else:
            title = "No shell commands yet"
            body = ("Commands the agent runs will appear here as a readable "
                    "transcript, grouped by turn.")
        heading = QLabel(title)
        heading.setObjectName("shellEmptyTitle")
        description = QLabel(body)
        description.setObjectName("shellEmpty")
        description.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(description)
        self.container_layout.addWidget(box)

    def _empty_text(self):
        if self._all_turns:
            return "No matching commands"
        return "No shell commands yet"

    def _update_filters_ui(self):
        active = bool(self.search.text().strip()
                      or self.failures_button.isChecked())
        self.clear_filters_button.setVisible(bool(self._all_turns) and active)

    # -- filtering ----------------------------------------------------------

    def _filter_changed(self):
        self._filter_timer.start()

    def _apply_filter_now(self):
        self._filter_timer.stop()
        self._render()

    def _reset_filters(self):
        self._filter_timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.failures_button.blockSignals(True)
        self.failures_button.setChecked(False)
        self.failures_button.blockSignals(False)

    def clear_filters(self):
        self._reset_filters()
        self._render()

    # -- follow and scroll --------------------------------------------------

    def _update_new_button(self):
        if not self._follow_live and self._unseen_keys:
            visible = {entry.key for turn in self._visible_turns
                       for entry in turn.entries}
            count = len(self._unseen_keys & visible)
        else:
            count = 0
        if count:
            suffix = "s" if count != 1 else ""
            self.new_button.setText(f"{count} new command{suffix} ↓")
            self.new_button.show()
        else:
            self.new_button.hide()

    def _sync_follow_button(self):
        self.follow_button.blockSignals(True)
        self.follow_button.setChecked(self._follow_live)
        self.follow_button.blockSignals(False)

    def _stop_following(self):
        if not self._follow_live:
            return
        self._follow_live = False
        self._sync_follow_button()
        self._update_new_button()

    def _follow_toggled(self, checked):
        if checked:
            self._jump_to_latest()
            return
        self._follow_live = False
        self._sync_follow_button()
        self._update_new_button()

    def _jump_to_latest(self):
        self._follow_live = True
        self._unseen_keys.clear()
        self._sync_follow_button()
        self._update_new_button()
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scrolling = False
        QTimer.singleShot(0, self, self._settle_bottom)

    def _settle_bottom(self):
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scrolling = False

    def _scroll_changed(self, value):
        if self._auto_scrolling:
            return
        bar = self.scroll.verticalScrollBar()
        at_bottom = bar.maximum() <= 0 or value >= bar.maximum() - 6
        if at_bottom == self._follow_live:
            return
        self._follow_live = at_bottom
        self._sync_follow_button()
        if at_bottom:
            self._unseen_keys.clear()
        self._update_new_button()

    def _scroll_range_changed(self, _minimum, _maximum):
        """Keep follow pinned to the newest command as layout grows."""
        if not self._follow_live or self._auto_scrolling:
            return
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scrolling = False

    def _restore_scroll(self):
        bar = self.scroll.verticalScrollBar()
        follow = self._follow_live
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum() if follow else bar.value())
        finally:
            self._auto_scrolling = False
        QTimer.singleShot(0, self, self._settle_bottom if follow else self._settle_scroll)

    def _settle_scroll(self):
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(min(bar.value(), bar.maximum()))
        finally:
            self._auto_scrolling = False

    # -- selection and navigation ------------------------------------------

    def _clear_selection(self):
        self._selected_key = None
        for other in self._blocks.values():
            other.set_selected(False)

    def eventFilter(self, obj, event):
        if obj is self.container and event.type() == QEvent.Type.MouseButtonPress:
            widget = self.container.childAt(event.position().toPoint())
            while widget is not None and widget is not self.container:
                if isinstance(widget, ShellCommandBlock):
                    break
                widget = widget.parentWidget()
            else:
                self._clear_selection()
        return super().eventFilter(obj, event)

    def _select_key(self, key, focus=False):
        block = self._blocks.get(key)
        if block is None:
            return False
        for other_key, other in self._blocks.items():
            other.set_selected(other_key == key)
        self._selected_key = key
        if self._order and key != self._order[-1]:
            self._stop_following()
        if focus:
            block.setFocus(Qt.FocusReason.MouseFocusReason)
            self.scroll.ensureWidgetVisible(block, 0, 16)
        return True

    def _block_clicked(self, key):
        self._select_key(key, focus=True)

    def _block_focused(self, key):
        if key != self._selected_key:
            self._select_key(key, focus=False)

    def _navigate(self, key, delta):
        if not self._order:
            return
        try:
            index = self._order.index(key)
        except ValueError:
            index = len(self._order) - 1
        index = max(0, min(len(self._order) - 1, index + delta))
        self._select_key(self._order[index], focus=True)

    def _expanded_changed(self, key, expanded):
        if expanded:
            self._expanded.add(key)
        else:
            self._expanded.discard(key)

    # -- density, copy, export ---------------------------------------------

    def _set_compact(self, compact):
        self._compact = bool(compact)
        scroll = self.scroll.verticalScrollBar().value()
        for block in self._blocks.values():
            block.set_compact(self._compact)
        QTimer.singleShot(0, self, lambda: self._restore_value(scroll))

    def _set_wrap(self, wrap):
        self._wrap = bool(wrap)
        if self.wrap_action.isChecked() != self._wrap:
            self.wrap_action.blockSignals(True)
            self.wrap_action.setChecked(self._wrap)
            self.wrap_action.blockSignals(False)
        for block in self._blocks.values():
            block.set_wrap(self._wrap)

    def _restore_value(self, value):
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(min(value, bar.maximum()))
        finally:
            self._auto_scrolling = False

    def _set_all_expanded(self, expanded):
        expanded = bool(expanded)
        keys = list(self._order)
        if expanded:
            self._expanded.update(keys)
        else:
            self._expanded.difference_update(keys)
        for key in keys:
            self._blocks[key].set_expanded(expanded)

    def _copy_transcript(self):
        QApplication.clipboard().setText(transcript_text(self._all_turns))

    def _copy_commands(self):
        QApplication.clipboard().setText(commands_text(self._all_turns))

    def _export_commands(self):
        if not self._all_turns:
            return
        path, _selected = QFileDialog.getSaveFileName(
            self, "Export shell commands", "commands.sh",
            "Shell script (*.sh);;All files (*)")
        if not path:
            return
        try:
            write_private_text(path, commands_script(self._all_turns))
        except OSError as exc:
            QMessageBox.warning(
                self, "Export shell commands",
                f"Could not save the script: {exc}")

    # -- inline command runner & stop ---------------------------------------

    def _build_runner(self, layout):
        self.runner = ShellCommandRunner(self)
        self.runner.build(layout)

    def _rerun_command(self, command, cwd):
        self.rerun_requested.emit(command, cwd)
        runner = getattr(self.host, "run_shell_command", None)
        if callable(runner):
            runner(command, cwd)
            return
        self.runner.run(command, cwd)

    def _edit_rerun_command(self, command, cwd):
        edited, ok = QInputDialog.getText(
            self, "Edit & re-run command",
            f"Working directory: {cwd or '~'}",
            QLineEdit.EchoMode.Normal, command)
        edited = edited.strip()
        if ok and edited:
            self._rerun_command(edited, cwd)

    def _stop_command(self, event_id):
        self.stop_requested.emit(event_id)
        stopper = getattr(self.host, "stop_command", None) or getattr(
            self.host, "cancel_command", None)
        if callable(stopper):
            stopper(event_id)
