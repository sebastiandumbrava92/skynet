"""File-edit and turn-summary cards."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    turn_completion_text,
    turn_summary_metrics_text,
)
from skynet.ui.shared.theme import color, icon_pixmap
from skynet.ui.shared.widgets.components import (
    CopyGlyphButton,
    ElidedLabel,
    _event_error,
    apply_event_icon,
    apply_state_style,
    event_kind,
    human_bytes,
    prepare_approval_reply,
    reserve_expand_space,
    save_duration,
    set_expand_icon,
)
from skynet.ui.shared.widgets.diff_widgets import DiffView
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch


class FileEditCard(QFrame):
    """A persistent, inspectable file-change event with a rendered diff."""

    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    expansion_changed = Signal(bool)
    open_file_requested = Signal(str, str)

    def __init__(self, event, parent=None, interactive=False):
        super().__init__(parent)
        self.setObjectName('eventCard')
        self._event = {}
        self._patch = None
        self._rendered_patch = None
        self._open_path = None
        self.interactive = bool(interactive)
        self._approval_expanded = False
        self._setting_checked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        self._build_header(layout)
        self._build_approval(layout)
        self._build_body(layout)
        self.toggle.toggled.connect(self._set_expanded)
        self.update_event(event)

    def _build_header(self, layout):
        header = QHBoxLayout()
        header.setSpacing(7)
        self.icon = QLabel()
        self.icon.setFixedWidth(14)
        self.title = QLabel()
        self.title.setObjectName('eventTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.path = QLabel()
        self.path.setObjectName('eventPath')
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stats = QLabel()
        self.stats.setTextFormat(Qt.TextFormat.RichText)
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.duration = QLabel()
        self.duration.setObjectName('eventMeta')
        self.duration.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_label = 'diff'
        self.toggle = QPushButton('Show diff')
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setVisible(False)
        set_expand_icon(self.toggle, False)
        header.addWidget(self.icon)
        header.addWidget(self.title)
        header.addWidget(self.path, 1)
        header.addWidget(self.stats)
        header.addWidget(self.state)
        header.addWidget(self.duration)
        header.addWidget(self.toggle)
        reserve_expand_space(self.toggle, header)
        layout.addLayout(header)

    def _build_approval(self, layout):
        self.approval_bar = QWidget()
        approval = QHBoxLayout(self.approval_bar)
        approval.setContentsMargins(0, 2, 0, 2)
        approval.setSpacing(7)
        self.approval_label = QLabel('This file change needs approval.')
        self.approval_label.setObjectName('approvalNote')
        self.approval_label.setWordWrap(True)
        self.approval_label.setTextFormat(Qt.TextFormat.PlainText)
        self.allow_button = QPushButton('Allow once')
        self.allow_button.setObjectName('primary')
        self.allow_button.setAutoDefault(False)
        self.allow_button.setAccessibleName('Allow this file change')
        self.allow_button.clicked.connect(lambda: self._reply(True))
        self.deny_button = QPushButton('Deny')
        self.deny_button.setAutoDefault(False)
        self.deny_button.setAccessibleName('Deny this file change')
        self.deny_button.clicked.connect(lambda: self._reply(False))
        self.always_button = QPushButton('Always allow')
        self.always_button.setAutoDefault(False)
        self.always_button.setToolTip('Always allow this tool in this project')
        self.always_button.setAccessibleName('Always allow this file tool in this project')
        self.always_button.clicked.connect(self._always_reply)
        approval.addWidget(self.approval_label, 1)
        approval.addWidget(self.deny_button)
        approval.addWidget(self.always_button)
        approval.addWidget(self.allow_button)
        self.approval_bar.hide()
        layout.addWidget(self.approval_bar)

    def _build_body(self, layout):
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 2, 0, 0)
        body.setSpacing(6)
        self.view = DiffView()
        self.view.hide()
        self.note = QLabel()
        self.note.setObjectName('muted')
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.hide()
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.copy_button = CopyGlyphButton(self, tooltip='Copy diff')
        self.copy_button.clicked.connect(self._copy_patch)
        self.open_button = QPushButton('View file')
        self.open_button.setObjectName('quiet')
        self.open_button.clicked.connect(self._open_file)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.open_button)
        body.addWidget(self.view)
        body.addWidget(self.note)
        body.addLayout(actions)
        self.body.hide()
        layout.addWidget(self.body)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            if expanded:
                self.update_event(self._event)
            self.body.setVisible(expanded)
            self.toggle.setText(
                f'Hide {self.detail_label}' if expanded
                else f'Show {self.detail_label}')
            set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _copy_patch(self):
        QApplication.clipboard().setText(self._patch or '')
        self.copy_button.flash()

    def _reply(self, allowed):
        if not prepare_approval_reply(self):
            return
        self.approval_reply.emit(str(self._event.get('id') or ''), allowed)

    def _always_reply(self):
        if not prepare_approval_reply(self, always=True):
            return
        self.approval_always.emit(str(self._event.get('id') or ''))

    def _open_file(self):
        if self._open_path is not None:
            self.open_file_requested.emit(
                str(self._open_path), str(self._event.get('id') or ''))

    def _update_state(self, state):
        apply_state_style(self.state, state)

    @staticmethod
    def _file_event_fields(name, metadata, arguments, status):
        operation = metadata.get('operation')
        if not isinstance(operation, str) or not operation:
            if name == 'write_file':
                operation = 'Created' if status == 'added' else 'Wrote'
            else:
                operation = 'Edited'
        path = metadata.get('file') or metadata.get('path') or arguments.get('path') or name
        return operation, str(path)

    def _update_stats(self, metadata):
        additions = metadata.get('additions')
        deletions = metadata.get('deletions')
        if isinstance(additions, int) and not isinstance(additions, bool) \
                and isinstance(deletions, int) and not isinstance(deletions, bool):
            self.stats.setText(
                f'<span style="color:{color("success")}">+{additions}</span> '
                f'<span style="color:{color("danger")}">−{deletions}</span>')
            self.stats.show()
        elif isinstance(metadata.get('before_bytes'), (int, float)) \
                and isinstance(metadata.get('after_bytes'), (int, float)):
            self.stats.setText(
                f'{human_bytes(metadata["before_bytes"])} → {human_bytes(metadata["after_bytes"])}')
            self.stats.show()
        else:
            self.stats.hide()

    def _update_patch_view(self, event, metadata, patch, path):
        self._patch = patch
        if self.toggle.isChecked() and self._rendered_patch != (patch, path):
            self._rendered_patch = (patch, path)
            self.view.set_diff(patch, path)
            self.view.setVisible(bool(patch))
        self.copy_button.setEnabled(bool(patch))
        project_root = event.get('project_root') or metadata.get('project_root')
        self._open_path = None
        if isinstance(project_root, str) and project_root and path:
            try:
                root = Path(project_root).expanduser().resolve()
                candidate = (root / path).resolve()
                if (root in candidate.parents or metadata.get('external') is True) and candidate.exists():
                    self._open_path = candidate
            except (OSError, ValueError):
                self._open_path = None
        self.open_button.setEnabled(self._open_path is not None)

    def _file_notes(self, event, metadata, error, state, patch, summary, warning):
        notes = []
        notes = []
        warning = event.get('warning') if isinstance(event.get('warning'), str) else ''
        if warning:
            notes.append(warning)
        elif metadata.get('external') is True:
            notes.append('This file is outside the project folder.')
        if metadata.get('truncated'):
            notes.append('Diff or output was truncated.')
        if error and state in ('failed', 'denied', 'cancelled'):
            notes.append(error)
        if not patch:
            if metadata.get('changed') is False:
                notes.append('No changes were required.')
            elif summary:
                notes.append(summary)
            elif metadata.get('status') == 'added' and metadata.get('after_bytes') == 0:
                notes.append('Created an empty file.')
            elif state in ('running', 'streaming'):
                notes.append('Waiting for file changes…')
            elif state == 'awaiting_approval':
                notes.append('Review the proposed change in the approval prompt.')
            else:
                notes.append('No textual diff was captured for this event.')
        return notes

    def _update_approval(self, state, warning, patch, notes):
        awaiting = state == 'awaiting_approval' and self.interactive
        self.approval_bar.setVisible(awaiting)
        if awaiting:
            self.allow_button.setEnabled(True)
            self.deny_button.setEnabled(True)
            self.always_button.setEnabled(True)
            self.approval_label.setText(warning or 'This file change needs approval.')
            if not self._approval_expanded and (patch or notes):
                self._approval_expanded = True
                self.set_expanded(True)

    def update_event(self, event):
        self._event = dict(event)
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        name = event.get('name') if isinstance(event.get('name'), str) and event.get('name') else 'file'
        state = event.get('state') if isinstance(event.get('state'), str) else 'running'
        status = metadata.get('status') if isinstance(metadata.get('status'), str) else ''
        operation, path = self._file_event_fields(name, metadata, arguments, status)
        apply_event_icon(self.icon, state, 'diff')
        self.title.setText(operation)
        self.path.setText(path)
        self.path.setToolTip(path)
        self._update_state(state)
        self.duration.setText(save_duration(event))
        self._update_stats(metadata)
        patch = metadata.get('patch') if isinstance(metadata.get('patch'), str) else ''
        summary = metadata.get('summary') if isinstance(metadata.get('summary'), str) else ''
        error = _event_error(event)
        self._update_patch_view(event, metadata, patch, path)
        warning = event.get('warning') if isinstance(event.get('warning'), str) else ''
        notes = self._file_notes(
            event, metadata, error, state, patch, summary, warning)
        self.note.setText('\n\n'.join(notes))
        self.note.setVisible(bool(notes))
        self.detail_label = 'diff' if patch else 'details'
        self.toggle.setText(
            f'Hide {self.detail_label}' if self.toggle.isChecked()
            else f'Show {self.detail_label}')
        set_expand_icon(self.toggle, self.toggle.isChecked())
        self.toggle.setVisible(bool(patch or notes))
        self.body.setVisible(not self.toggle.isHidden() and self.toggle.isChecked())
        self._update_approval(state, warning, patch, notes)

class TurnSummary(QFrame):
    """Compact per-response summary of tool activity and usage."""

    expansion_changed = Signal(bool)

    def __init__(self, message, parent=None, context_limit=None, hidden=False):
        super().__init__(parent)
        self.setObjectName('turnSummary')
        message = message if isinstance(message, dict) else {}
        events = message.get('tool_events')
        events = [event for event in events if isinstance(event, dict)] if isinstance(events, list) else []
        summary = self._collect_summary(events)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(5)
        self._reveal = None
        self._summary_body = None
        self._setting_checked = False
        summary_layout = layout
        if hidden:
            self._reveal = QPushButton('Turn summary')
            self._reveal.setObjectName('quiet')
            self._reveal.setCheckable(True)
            self._reveal.setAccessibleName('Turn summary')
            self._reveal.setToolTip('Show or hide the turn summary')
            set_expand_icon(self._reveal, False)
            layout.addWidget(self._reveal, 0, Qt.AlignmentFlag.AlignLeft)
            self._summary_body = QWidget()
            summary_layout = QVBoxLayout(self._summary_body)
            summary_layout.setContentsMargins(0, 0, 0, 0)
            summary_layout.setSpacing(5)
            layout.addWidget(self._summary_body)
            self._summary_body.hide()
            self._reveal.toggled.connect(self._set_summary_expanded)
        self._build_summary_header(
            summary_layout, message, context_limit, summary,
            show_title=not hidden)
        self._build_summary_body(
            summary_layout, summary['files'], summary['commands'])
        self.toggle.toggled.connect(self._set_expanded)

    @staticmethod
    def _collect_summary(events):
        files = {}
        commands = []
        failures = 0
        cancelled = 0
        additions = 0
        deletions = 0
        for event in events:
            metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
            kind = event_kind(event)
            state = event.get('state')
            if state in ('failed', 'denied'):
                failures += 1
            elif state == 'cancelled':
                cancelled += 1
            if (kind == 'file_edit' and state == 'completed'
                    and metadata.get('changed') is not False):
                path = metadata.get('file') or metadata.get('path')
                if isinstance(path, str) and path:
                    files[path] = metadata
                add = metadata.get('additions')
                delete = metadata.get('deletions')
                if isinstance(add, int) and not isinstance(add, bool):
                    additions += add
                if isinstance(delete, int) and not isinstance(delete, bool):
                    deletions += delete
            elif kind == 'shell' and state in ('completed', 'failed'):
                command = metadata.get('command')
                if isinstance(command, str) and command:
                    commands.append((command, metadata))
        return {
            'files': files, 'commands': commands, 'failures': failures,
            'cancelled': cancelled, 'additions': additions,
            'deletions': deletions, 'event_count': len(events),
        }

    def _build_summary_header(self, layout, message, context_limit, summary,
                              *, show_title=True):
        header = QHBoxLayout()
        header.setSpacing(7)
        if show_title:
            mark = QLabel()
            mark.setPixmap(icon_pixmap('layers', 14, color('accent'), 1.5))
            header.addWidget(mark)
            title = QLabel('Turn summary')
            title.setObjectName('eventTitle')
            title.setTextFormat(Qt.TextFormat.PlainText)
            header.addWidget(title)
        self.meta = QLabel()
        self.meta.setObjectName('eventMeta')
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.meta.setWordWrap(True)
        header.addWidget(self.meta, 1)
        self.toggle = QPushButton('Details')
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        set_expand_icon(self.toggle, False)
        header.addWidget(self.toggle)
        layout.addLayout(header)

        files = summary['files']
        commands = summary['commands']
        parts = []
        if files:
            parts.append(f"{len(files)} file{'s' if len(files) != 1 else ''}")
        if summary['additions'] or summary['deletions']:
            parts.append(f"+{summary['additions']} −{summary['deletions']}")
        if commands:
            parts.append(f"{len(commands)} command{'s' if len(commands) != 1 else ''}")
        if summary['event_count']:
            parts.append(f"{summary['event_count']} tool event{'s' if summary['event_count'] != 1 else ''}")
        if summary['cancelled']:
            parts.append(f"{summary['cancelled']} cancelled")
        if summary['failures']:
            parts.append(f"{summary['failures']} failed")
        usage = turn_summary_metrics_text(message.get('metrics') or {}, context_limit)
        if usage:
            parts.append(usage)
        completed = turn_completion_text(message)
        if completed:
            parts.append(f'Completed {completed}')
        self.meta.setText(' · '.join(parts) or 'No tool activity')

    def _build_summary_body(self, layout, files, commands):
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 3, 0, 0)
        body.setSpacing(3)
        if files:
            heading = QLabel('Files changed')
            heading.setObjectName('eventMeta')
            heading.setTextFormat(Qt.TextFormat.PlainText)
            body.addWidget(heading)
            for index, (path, metadata) in enumerate(files.items()):
                if index >= 8:
                    break
                add = metadata.get('additions')
                delete = metadata.get('deletions')
                stats = ''
                if isinstance(add, int) and isinstance(delete, int):
                    stats = f"  +{add} −{delete}"
                operation = metadata.get('operation') or 'Changed'
                text = f"{operation}  {path}{stats}"
                row = ElidedLabel(text, elide_mode=Qt.TextElideMode.ElideMiddle)
                row.setObjectName('eventPath')
                row.setTextFormat(Qt.TextFormat.PlainText)
                row.setToolTip(path)
                row.setAccessibleName(text)
                body.addWidget(row)
            if len(files) > 8:
                more = QLabel(f"… and {len(files) - 8} more files")
                more.setObjectName('eventMeta')
                more.setTextFormat(Qt.TextFormat.PlainText)
                body.addWidget(more)
        if commands:
            heading = QLabel('Commands')
            heading.setObjectName('eventMeta')
            heading.setTextFormat(Qt.TextFormat.PlainText)
            body.addWidget(heading)
            for index, (command, metadata) in enumerate(commands):
                if index >= 6:
                    break
                exit_code = metadata.get('exit_code')
                suffix = f"  exit {exit_code}" if isinstance(exit_code, int) else ''
                text = f"$ {command}{suffix}"
                row = ElidedLabel(f"$ {command[:180]}{suffix}",
                                  elide_mode=Qt.TextElideMode.ElideRight)
                row.setObjectName('eventPath')
                row.setTextFormat(Qt.TextFormat.PlainText)
                row.setToolTip(command)
                row.setAccessibleName(text)
                body.addWidget(row)
            if len(commands) > 6:
                more = QLabel(f"… and {len(commands) - 6} more commands")
                more.setObjectName('eventMeta')
                more.setTextFormat(Qt.TextFormat.PlainText)
                body.addWidget(more)
        if not files and not commands:
            note = QLabel('No file or command changes in this turn.')
            note.setObjectName('eventMeta')
            note.setTextFormat(Qt.TextFormat.PlainText)
            body.addWidget(note)
        self.body.hide()
        layout.addWidget(self.body)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            # Chat pauses follow before any height change.
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            self.body.setVisible(expanded)
            self.toggle.setText('Hide details' if expanded else 'Details')
            set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded):
        """Programmatic inner-details expansion without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _set_summary_expanded(self, expanded):
        if self._summary_body is None or self._reveal is None:
            return
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            self._summary_body.setVisible(expanded)
            set_expand_icon(self._reveal, expanded)

    def set_summary_expanded(self, expanded):
        """Programmatic outer-reveal expansion without user intent."""
        if self._reveal is None:
            return
        self._setting_checked = True
        try:
            self._reveal.setChecked(bool(expanded))
        finally:
            self._setting_checked = False


