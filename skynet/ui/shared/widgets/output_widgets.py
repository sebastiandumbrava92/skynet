"""Shell output and compact read/search/list event cards."""
import html
import json
import re
from functools import lru_cache
from pathlib import Path

from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_for_filename
from pygments.lexers.special import TextLexer
from pygments.util import ClassNotFound
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import (
    color,
    mono_font_family,
    syntax_style,
    theme_colors,
)
from skynet.ui.shared.widgets.components import (
    CopyGlyphButton,
    _event_error,
    apply_event_icon,
    apply_state_style,
    prepare_approval_reply,
    reserve_expand_space,
    save_duration,
    set_expand_icon,
)
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch

ANSI_COLORS = {
    30: '#777777', 31: '#ff8b80', 32: '#8fd6a8', 33: '#eed7a6',
    34: '#99c2f5', 35: '#d8a8e8', 36: '#8fd6d6', 37: '#f4f4f4',
    90: '#aaaaaa', 91: '#ffb8b0', 92: '#b7e0c7', 93: '#f2e0b0',
    94: '#c0d8f7', 95: '#e8c8f2', 96: '#b7e0e0', 97: '#ffffff',
}
ANSI_ESCAPE = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')


def strip_ansi(text):
    return ANSI_ESCAPE.sub('', text).replace('\r\n', '\n').replace('\r', '\n')


def ansi_to_html(text, wrap=False):
    """Convert basic ANSI SGR color/bold sequences into safe HTML."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    pieces = []
    buffer = []
    color = None
    bold = False

    def flush():
        if not buffer:
            return
        chunk = html.escape(''.join(buffer))
        buffer.clear()
        styles = []
        if color:
            styles.append(f'color:{color}')
        if bold:
            styles.append('font-weight:700')
        if styles:
            pieces.append(f'<span style="{";".join(styles)}">{chunk}</span>')
        else:
            pieces.append(chunk)

    index = 0
    while index < len(text):
        if text[index] == '\x1b' and index + 1 < len(text) and text[index + 1] == '[':
            end = index + 2
            while end < len(text) and not ('@' <= text[end] <= '~'):
                end += 1
            if end < len(text) and text[end] == 'm':
                flush()
                parameters = text[index + 2:end]
                codes = [int(value) for value in parameters.split(';')
                         if value.isdigit()] or [0]
                for code in codes:
                    if code == 0:
                        color, bold = None, False
                    elif code == 1:
                        bold = True
                    elif code == 22:
                        bold = False
                    elif code == 39:
                        color = None
                    elif code in ANSI_COLORS:
                        color = ANSI_COLORS[code]
                index = end + 1
                continue
            index = end + 1
            continue
        buffer.append(text[index])
        index += 1
    flush()
    white_space = "pre-wrap" if wrap else "pre"
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             f"white-space:{white_space}; color:{theme_colors()['terminal_text']};")
    return f'<pre style="{style}">{"".join(pieces) or "&nbsp;"}</pre>'


@lru_cache(maxsize=32)
def _code_formatter(style):
    return HtmlFormatter(nowrap=True, noclasses=True, style=style)


@lru_cache(maxsize=128)
def _path_lexer(path):
    try:
        return get_lexer_for_filename(path or 'text.txt')
    except ClassNotFound:
        return TextLexer()


def _code_html(text, path=''):
    lexer = _path_lexer(path or 'text.txt')
    try:
        body = highlight(
            text, lexer, _code_formatter(syntax_style())).rstrip('\n')
    except Exception:  # noqa: BLE001 - boundary: surface failure without crashing
        # Fall back to escaped text when the lexer rejects the input.
        body = html.escape(text)
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             f"white-space:pre; color:{color('text')};")
    return f'<pre style="{style}">{body or "&nbsp;"}</pre>'


def _search_html(output):
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        payload = None
    matches = payload.get('matches') if isinstance(payload, dict) else None
    if not isinstance(matches, list):
        return f'<pre style="margin:0; white-space:pre;">{html.escape(str(output))}</pre>'
    if not matches:
        return f'<pre style="margin:0; color:{color("text_muted")};">No matches.</pre>'
    lines = []
    last_path = None
    for match in matches:
        if not isinstance(match, dict):
            continue
        path = str(match.get('path') or '')
        line = match.get('line')
        text = str(match.get('text') or '')
        if path != last_path:
            lines.append(
                f'<span style="color:{color("info")}; font-weight:600;">{html.escape(path)}</span>')
            last_path = path
        lines.append(
            f'  <span style="color:{color("text_faint")};">{line!s:>6}</span>  {html.escape(text)}')
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             f"white-space:pre; color:{color('text')};")
    return f'<pre style="{style}">{chr(10).join(lines)}</pre>'


def _list_html(output):
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        payload = None
    files = payload.get('files') if isinstance(payload, dict) else None
    if not isinstance(files, list):
        return f'<pre style="margin:0; white-space:pre;">{html.escape(str(output))}</pre>'
    if not files:
        return f'<pre style="margin:0; color:{color("text_muted")};">No files found.</pre>'
    style = (f"margin:0; font-family:'{mono_font_family()}',monospace; "
             f"white-space:pre; color:{color('text')};")
    return f'<pre style="{style}">{chr(10).join(html.escape(str(path)) for path in files)}</pre>'


def _search_text(output):
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return str(output)
    matches = payload.get('matches') if isinstance(payload, dict) else None
    if not isinstance(matches, list):
        return str(output)
    if not matches:
        return 'No matches.'
    lines = []
    last_path = None
    for match in matches:
        if not isinstance(match, dict):
            continue
        path = str(match.get('path') or '')
        if path != last_path:
            lines.append(path)
            last_path = path
        lines.append(f"  {match.get('line', '')}: {match.get('text', '')}")
    return '\n'.join(lines)


def _list_text(output):
    try:
        payload = json.loads(output)
    except (ValueError, TypeError):
        return str(output)
    files = payload.get('files') if isinstance(payload, dict) else None
    if not isinstance(files, list):
        return str(output)
    return '\n'.join(str(path) for path in files) if files else 'No files found.'


class ShellEventCard(QFrame):
    """A command card with live output, exit status, and duration."""

    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    expansion_changed = Signal(bool)

    def __init__(self, event, parent=None, interactive=False):
        super().__init__(parent)
        self.setObjectName('eventCard')
        self._event = {}
        self._output = None
        self._copy_source = ''
        self._copy_text = ''
        self._command_text = ''
        self._setting_checked = False
        self.interactive = bool(interactive)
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
        self.title = QLabel('Shell')
        self.title.setObjectName('eventTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.command = QLabel()
        self.command.setObjectName('eventPath')
        self.command.setTextFormat(Qt.TextFormat.PlainText)
        self.command.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.command.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.exit_status = QLabel()
        self.exit_status.setObjectName('eventMeta')
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.duration = QLabel()
        self.duration.setObjectName('eventMeta')
        self.duration.setTextFormat(Qt.TextFormat.PlainText)
        self.toggle = QPushButton('Show output')
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setVisible(False)
        set_expand_icon(self.toggle, False)
        header.addWidget(self.icon)
        header.addWidget(self.title)
        header.addWidget(self.command, 1)
        header.addWidget(self.exit_status)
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
        self.approval_label = QLabel('This command needs approval.')
        self.approval_label.setObjectName('approvalNote')
        self.approval_label.setWordWrap(True)
        self.approval_label.setTextFormat(Qt.TextFormat.PlainText)
        self.allow_button = QPushButton('Allow once')
        self.allow_button.setObjectName('primary')
        self.allow_button.setAutoDefault(False)
        self.allow_button.setAccessibleName('Allow this command')
        self.allow_button.clicked.connect(lambda: self._reply(True))
        self.deny_button = QPushButton('Deny')
        self.deny_button.setAutoDefault(False)
        self.deny_button.setAccessibleName('Deny this command')
        self.deny_button.clicked.connect(lambda: self._reply(False))
        self.always_button = QPushButton('Always allow')
        self.always_button.setAutoDefault(False)
        self.always_button.setToolTip('Always allow commands in this project')
        self.always_button.setAccessibleName('Always allow commands in this project')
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
        self.view = QTextBrowser()
        self.view.setReadOnly(True)
        self.view.setOpenLinks(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.view.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("terminal_bg")}; border: none; padding: 8px; }}')
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.earlier = QLabel()
        self.earlier.setObjectName('eventMeta')
        self.earlier.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.earlier.hide()
        self.view.verticalScrollBar().valueChanged.connect(self._update_earlier_lines)
        self.note = QLabel()
        self.note.setObjectName('muted')
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.copy_command = CopyGlyphButton(
            self, tooltip='Copy command', glyph='terminal-window')
        self.copy_command.clicked.connect(self._copy_command_text)
        self.copy_output = CopyGlyphButton(self, tooltip='Copy output')
        self.copy_output.clicked.connect(self._copy_output_text)
        actions.addWidget(self.copy_command)
        actions.addWidget(self.copy_output)
        body.addWidget(self.earlier)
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
            self.toggle.setText('Hide output' if expanded else 'Show output')
            set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _copy_command_text(self):
        QApplication.clipboard().setText(
            self._command_text or self.command.text())
        self.copy_command.flash()

    def _copy_output_text(self):
        if self._copy_text is None:
            self._copy_text = strip_ansi(self._copy_source or '')
        QApplication.clipboard().setText(self._copy_text or '')
        self.copy_output.flash()

    def _update_earlier_lines(self, *_args):
        try:
            if not self._output:
                self.earlier.hide()
                return
            bar = self.view.verticalScrollBar()
            hidden = round(bar.value() / 18)
            if hidden > 0:
                self.earlier.setText(
                    f'{hidden} earlier line' + ('s' if hidden != 1 else ''))
                self.earlier.show()
            else:
                self.earlier.hide()
        except RuntimeError:
            pass

    def _reply(self, allowed):
        if not prepare_approval_reply(self):
            return
        self.approval_reply.emit(str(self._event.get('id') or ''), allowed)

    def _always_reply(self):
        if not prepare_approval_reply(self, always=True):
            return
        self.approval_always.emit(str(self._event.get('id') or ''))

    def _update_state(self, state):
        apply_state_style(self.state, state)

    def _shell_data(self, event):
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        output = metadata.get('output')
        exit_code = metadata.get('exit_code')
        error = metadata.get('error')
        if not isinstance(output, str) and isinstance(event.get('output'), str):
            try:
                payload = json.loads(event['output'])
            except (ValueError, TypeError):
                payload = None
            if isinstance(payload, dict):
                output = payload.get('output')
                if exit_code is None:
                    exit_code = payload.get('exit_code')
                if not error:
                    error = payload.get('error')
        return metadata, output if isinstance(output, str) else '', exit_code, error

    def apply_theme(self):
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("terminal_bg")}; border: none; padding: 8px; }}')
        bar = self.view.verticalScrollBar()
        old_value = bar.value()
        was_at_bottom = old_value >= bar.maximum() - 4
        self._output = None
        self.copy_command.refresh_theme()
        self.copy_output.refresh_theme()
        if self._event:
            self.update_event(self._event)
        if not was_at_bottom:
            bar.setValue(min(old_value, bar.maximum()))

    def update_event(self, event):
        self._event = dict(event)
        metadata, output, exit_code, error = self._shell_data(event)
        state = event.get('state') if isinstance(event.get('state'), str) else 'running'
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        command = metadata.get('command') or arguments.get('command') or 'command'
        command = str(command)
        self._command_text = command
        apply_event_icon(self.icon, state, 'terminal', tint=color('text_muted'))
        self.command.setText(command.replace('\n', ' ')[:220])
        tooltip = command
        if metadata.get('cwd'):
            tooltip += f"\nWorking directory: {metadata['cwd']}"
        if metadata.get('timeout_seconds'):
            tooltip += f"\nTimeout: {metadata['timeout_seconds']} seconds"
        self.command.setToolTip(tooltip)
        self._update_state(state)
        self.duration.setText(save_duration(event))
        if state == 'cancelled':
            self.exit_status.setText('')
        elif isinstance(error, str) and 'time limit' in error:
            self.exit_status.setText('timeout')
        elif isinstance(exit_code, int) and not isinstance(exit_code, bool):
            self.exit_status.setText(f'exit {exit_code}')
        else:
            self.exit_status.setText('')
        if output != self._copy_source or self._copy_text is None:
            self._copy_source = output
            self._copy_text = None
        self.copy_output.setEnabled(bool(output))
        if self.toggle.isChecked() and output != self._output:
            was_at_bottom = True
            bar = self.view.verticalScrollBar()
            old_value = bar.value()
            if self._output is not None:
                was_at_bottom = old_value >= bar.maximum() - 4
            self._output = output
            if output:
                self.view.setHtml(ansi_to_html(output))
                lines = output.count('\n') + 1
                self.view.setFixedHeight(max(80, min(360, lines * 18 + 20)))
                self.view.show()
                bar.setValue(bar.maximum() if was_at_bottom
                             else min(old_value, bar.maximum()))
            else:
                self.view.clear()
                self.view.hide()
                self.earlier.hide()
        self._update_earlier_lines()
        notes = []
        if isinstance(error, str) and error:
            notes.append(error)
        if metadata.get('truncated'):
            notes.append('Output was truncated at the tool output limit.')
        self.note.setText('\n\n'.join(notes))
        self.note.setVisible(bool(notes))
        self.toggle.setVisible(bool(output or notes))
        self.body.setVisible(not self.toggle.isHidden() and self.toggle.isChecked())
        awaiting = state == 'awaiting_approval' and self.interactive
        self.approval_bar.setVisible(awaiting)
        if awaiting:
            self.allow_button.setEnabled(True)
            self.deny_button.setEnabled(True)
            self.always_button.setEnabled(True)
            self.approval_label.setText('This command needs approval.')


class OutputEventCard(QFrame):
    """Card for read, search, and list results."""

    open_file_requested = Signal(str, str)
    expansion_changed = Signal(bool)

    def __init__(self, event, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.detail_word = 'content' if kind == 'read' else ('results' if kind == 'search' else 'files')
        self._content = None
        self._event = {}
        self._copy_source = ''
        self._copy_text = ''
        self._open_path = None
        self._setting_checked = False
        self.setObjectName('eventCard')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(7)
        self.icon = QLabel()
        self.icon.setFixedWidth(14)
        self.title = QLabel()
        self.title.setObjectName('eventTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.subject = QLabel()
        self.subject.setObjectName('eventPath')
        self.subject.setTextFormat(Qt.TextFormat.PlainText)
        self.subject.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.subject.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta = QLabel()
        self.meta.setObjectName('eventMeta')
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.duration = QLabel()
        self.duration.setObjectName('eventMeta')
        self.duration.setTextFormat(Qt.TextFormat.PlainText)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setVisible(False)
        header.addWidget(self.icon)
        header.addWidget(self.title)
        header.addWidget(self.subject, 1)
        header.addWidget(self.meta)
        header.addWidget(self.state)
        header.addWidget(self.duration)
        header.addWidget(self.toggle)
        reserve_expand_space(self.toggle, header)
        layout.addLayout(header)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 2, 0, 0)
        body.setSpacing(6)
        self.view = QTextBrowser()
        self.view.setReadOnly(True)
        self.view.setOpenLinks(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.view.setWordWrapMode(QTextOption.WrapMode.NoWrap)
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 8px; }}')
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.note = QLabel()
        self.note.setObjectName('muted')
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.copy_button = CopyGlyphButton(self, tooltip='Copy content')
        self.copy_button.clicked.connect(self._copy_content)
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
        self.toggle.toggled.connect(self._set_expanded)
        self.update_event(event)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            if expanded:
                self.update_event(self._event)
            self.body.setVisible(expanded)
            self.toggle.setText(
                f'Hide {self.detail_word}' if expanded
                else f'Show {self.detail_word}')
            set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _copy_content(self):
        if self._copy_text is None:
            if self.kind == 'read':
                self._copy_text = self._copy_source
            elif self.kind == 'search':
                self._copy_text = _search_text(self._copy_source)
            else:
                self._copy_text = _list_text(self._copy_source)
        QApplication.clipboard().setText(self._copy_text or '')
        self.copy_button.flash()

    def _open_file(self):
        if self._open_path is not None:
            self.open_file_requested.emit(
                str(self._open_path), str(self._event.get('id') or ''))

    def _update_state(self, state):
        apply_state_style(self.state, state)

    def apply_theme(self):
        self.view.setStyleSheet(
            f'QTextBrowser {{ background: {color("code_bg")}; border: none; padding: 8px; }}')
        bar = self.view.verticalScrollBar()
        old_value = bar.value()
        was_at_bottom = old_value >= bar.maximum() - 4
        self._output = None
        self.copy_button.refresh_theme()
        if self._event:
            self.update_event(self._event)
        if not was_at_bottom:
            bar.setValue(min(old_value, bar.maximum()))

    def update_event(self, event):
        self._event = dict(event)
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        state = event.get('state') if isinstance(event.get('state'), str) else 'running'
        output = event.get('output') if isinstance(event.get('output'), str) else ''
        fallback = 'file' if self.kind == 'read' else 'search' if self.kind == 'search' else 'folder'
        apply_event_icon(self.icon, state, fallback)
        self._update_state(state)
        self.duration.setText(save_duration(event))
        self._open_path = None
        if self.kind == 'read':
            self._apply_read_event(event, metadata, arguments, output)
            path = str(metadata.get('file') or arguments.get('path') or '')
            html_text = _code_html(output, path) if self.toggle.isChecked() else None
        elif self.kind == 'search':
            self._apply_search_event(metadata, arguments, output)
            html_text = _search_html(output) if self.toggle.isChecked() else None
        else:
            self._apply_list_event(metadata, arguments, output)
            html_text = _list_html(output) if self.toggle.isChecked() else None
        if output != self._copy_source or self._copy_text is None:
            self._copy_source = output
            self._copy_text = None
        if html_text is not None and html_text != self._content:
            self._content = html_text
            self.view.setHtml(html_text)
            self.view.setFixedHeight(self._content_height(output))
        self.copy_button.setEnabled(bool(output))
        self.open_button.setVisible(self.kind == 'read')
        self.open_button.setEnabled(self._open_path is not None)
        notes = self._event_notes(event, metadata, output, state)
        self.note.setText('\n\n'.join(notes))
        self.note.setVisible(bool(notes))
        self._update_detail_labels(output, notes)
        self.meta.setToolTip(self.meta.text())

    def _apply_read_event(self, event, metadata, arguments, output):
        path = metadata.get('file') or arguments.get('path') or 'file'
        self.title.setText('Read')
        self.subject.setText(str(path))
        self.subject.setToolTip(str(path))
        range_text = ''
        start_line = metadata.get('start_line') or arguments.get('start_line')
        end_line = metadata.get('end_line') or arguments.get('end_line')
        if start_line or end_line:
            range_text = f" · lines {start_line or 1}–{end_line or '…'}"
        byte_count = metadata.get('bytes')
        line_count = metadata.get('lines')
        if not isinstance(byte_count, int) or isinstance(byte_count, bool):
            byte_count = len(output.encode('utf-8'))
        if not isinstance(line_count, int) or isinstance(line_count, bool):
            line_count = len(output.splitlines())
        self.meta.setText(f"{byte_count:,} bytes · {line_count:,} lines{range_text}")
        self.toggle.setText('Show content')
        self.copy_button.set_label('Copy content')
        project_root = event.get('project_root')
        if isinstance(project_root, str) and project_root:
            try:
                root = Path(project_root).expanduser().resolve()
                candidate = (root / str(path)).resolve()
                if root in candidate.parents and candidate.exists():
                    self._open_path = candidate
            except (OSError, ValueError):
                pass

    def _apply_search_event(self, metadata, arguments, output):
        query = metadata.get('query') or arguments.get('query') or 'search'
        pattern = metadata.get('pattern') or arguments.get('pattern') or '**/*'
        self.title.setText('Search')
        self.subject.setText(str(query))
        self.subject.setToolTip(f'{query} · {pattern}')
        count = metadata.get('match_count')
        if not isinstance(count, int) or isinstance(count, bool):
            try:
                payload = json.loads(output)
            except (ValueError, TypeError):
                payload = None
            matches = payload.get('matches') if isinstance(payload, dict) else None
            count = len(matches) if isinstance(matches, list) else 0
        self.meta.setText(
            f"{count} {'match' if count == 1 else 'matches'}"
            + (' · truncated' if metadata.get('truncated') else ''))
        self.toggle.setText('Show results')
        self.copy_button.set_label('Copy results')

    def _apply_list_event(self, metadata, arguments, output):
        pattern = metadata.get('pattern') or arguments.get('pattern') or '**/*'
        self.title.setText('List files')
        self.subject.setText(str(pattern))
        self.subject.setToolTip(str(pattern))
        count = metadata.get('file_count')
        if not isinstance(count, int) or isinstance(count, bool):
            try:
                payload = json.loads(output)
            except (ValueError, TypeError):
                payload = None
            files = payload.get('files') if isinstance(payload, dict) else None
            count = len(files) if isinstance(files, list) else 0
        self.meta.setText(
            f"{count} {'file' if count == 1 else 'files'}"
            + (' · truncated' if metadata.get('truncated') else ''))
        self.toggle.setText('Show files')
        self.copy_button.set_label('Copy paths')

    def _content_height(self, output):
        if self.kind == 'read':
            lines = max(1, (output.count('\n') + 1) if output else 1)
        elif self.kind == 'search':
            lines = max(1, output.count('\n') + 1)
            try:
                payload = json.loads(output)
            except (ValueError, TypeError):
                payload = None
            matches = payload.get('matches') if isinstance(payload, dict) else None
            if isinstance(matches, list):
                paths = {str(match.get('path') or '') for match in matches
                         if isinstance(match, dict)}
                lines = max(1, len(matches) + len(paths))
        else:
            lines = max(1, output.count('\n') + 1)
            try:
                payload = json.loads(output)
            except (ValueError, TypeError):
                payload = None
            files = payload.get('files') if isinstance(payload, dict) else None
            if isinstance(files, list):
                lines = max(1, len(files))
        return max(80, min(360, lines * 18 + 20))

    def _event_notes(self, event, metadata, output, state):
        notes = []
        if self.kind == 'read' and not output:
            notes.append('File is empty.')
        if metadata.get('truncated'):
            notes.append('Content was truncated.' if self.kind == 'read' else 'Results were truncated.')
        if state in ('failed', 'denied', 'cancelled'):
            error = _event_error(event)
            if error:
                notes.append(error)
        self.note.setText('\n\n'.join(notes))
        return notes

    def _update_detail_labels(self, output, notes):
        self.detail_word = ('content' if self.kind == 'read'
                            else ('results' if self.kind == 'search' else 'files'))
        self.toggle.setText(
            f'Hide {self.detail_word}' if self.toggle.isChecked()
            else f'Show {self.detail_word}')
        set_expand_icon(self.toggle, self.toggle.isChecked())
        self.toggle.setVisible(bool(output or notes))
        self.body.setVisible(not self.toggle.isHidden() and self.toggle.isChecked())

