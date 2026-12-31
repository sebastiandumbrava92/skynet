"""Generic event, question, subagent, and tool-activity widgets."""

import json

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import (
    BusySpinner,
    event_kind,
    prepare_approval_reply,
    release_focus_before_removal,
    save_duration,
    set_theme_icon,
)
from skynet.ui.shared.widgets.event_helpers import event_card_signature
from skynet.ui.shared.widgets.output_widgets import OutputEventCard, ShellEventCard
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.tool_cards import FileEditCard
from skynet.ui.shared.widgets.tool_motion import ToolEventMotion


class GenericEventCard(QFrame):
    """Fallback card for tools that do not have a richer renderer yet."""

    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    expansion_changed = Signal(bool)
    open_chat_requested = Signal(str)

    def __init__(self, event, parent=None, interactive=False):
        super().__init__(parent)
        self.setObjectName('eventCard')
        self._event = {}
        self._chat_id = ''
        self.interactive = bool(interactive)
        self._approval_expanded = False
        self._setting_checked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(5)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.open_chat_button = QPushButton('Open chat')
        self.open_chat_button.setObjectName('quiet')
        self.open_chat_button.setToolTip('Open this conversation in Skynet')
        self.open_chat_button.hide()
        self.open_chat_button.clicked.connect(self._open_chat)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(220)
        self.details.hide()
        self.toggle.toggled.connect(self._set_expanded)
        layout.addWidget(self.toggle)
        layout.addWidget(self.open_chat_button, 0, Qt.AlignmentFlag.AlignLeft)

        self.approval_bar = QWidget()
        approval = QHBoxLayout(self.approval_bar)
        approval.setContentsMargins(0, 2, 0, 2)
        approval.setSpacing(7)
        self.approval_label = QLabel('This action needs approval.')
        self.approval_label.setObjectName('approvalNote')
        self.approval_label.setWordWrap(True)
        self.approval_label.setTextFormat(Qt.TextFormat.PlainText)
        self.allow_button = QPushButton('Allow once')
        self.allow_button.setObjectName('primary')
        self.allow_button.setAutoDefault(False)
        self.allow_button.setAccessibleName('Allow this action')
        self.allow_button.clicked.connect(lambda: self._reply(True))
        self.deny_button = QPushButton('Deny')
        self.deny_button.setAutoDefault(False)
        self.deny_button.setAccessibleName('Deny this action')
        self.deny_button.clicked.connect(lambda: self._reply(False))
        self.always_button = QPushButton('Always allow')
        self.always_button.setAutoDefault(False)
        self.always_button.setToolTip('Always allow this action')
        self.always_button.setAccessibleName('Always allow this action')
        self.always_button.clicked.connect(self._always_reply)
        approval.addWidget(self.approval_label, 1)
        approval.addWidget(self.deny_button)
        approval.addWidget(self.always_button)
        approval.addWidget(self.allow_button)
        self.approval_bar.hide()
        layout.addWidget(self.approval_bar)
        layout.addWidget(self.details)
        self.update_event(event)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            self.details.setVisible(expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _reply(self, allowed):
        if not prepare_approval_reply(self):
            return
        self.approval_reply.emit(str(self._event.get('id') or ''), allowed)

    def _always_reply(self):
        if not prepare_approval_reply(self, always=True):
            return
        self.approval_always.emit(str(self._event.get('id') or ''))

    def _open_chat(self, _checked=False):
        if self._chat_id:
            self.open_chat_requested.emit(self._chat_id)

    def update_event(self, event):
        self._event = dict(event)
        state = event.get('state') if isinstance(event.get('state'), str) else 'running'
        name = event.get('name') if isinstance(event.get('name'), str) and event.get('name') else 'tool'
        duration = save_duration(event)
        kind = event_kind(event)
        self.toggle.setIcon(icon(
            'agent' if kind == 'agent' else 'tool', color('text_faint'), 14))
        self.toggle.setIconSize(QSize(14, 14))
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        chat_id = metadata.get('chat_id')
        self._chat_id = chat_id if isinstance(chat_id, str) else ''
        self.open_chat_button.setVisible(bool(self._chat_id))
        self.toggle.setText(
            f"{name} · {state.replace('_', ' ')}"
            + (f" · {duration}" if duration else ''))
        parts = []
        arguments = event.get('arguments')
        if arguments:
            parts.append('Arguments\n' + json.dumps(arguments, indent=2, ensure_ascii=False))
        if metadata:
            parts.append('Metadata\n' + json.dumps(metadata, indent=2, ensure_ascii=False))
        if 'output' in event:
            parts.append('Result\n' + str(event.get('output', '')))
        self.details.setPlainText('\n\n'.join(parts))
        awaiting = state == 'awaiting_approval' and self.interactive
        self.approval_bar.setVisible(awaiting)
        if awaiting:
            self.allow_button.setEnabled(True)
            self.deny_button.setEnabled(True)
            self.always_button.setEnabled(True)
            self.approval_label.setText('This action needs approval.')
            if not self._approval_expanded:
                self._approval_expanded = True
                self.set_expanded(True)



class QuestionCard(QFrame):
    """Render one question tool call with its prompts and answers."""

    answer_requested = Signal()
    expansion_changed = Signal(bool)

    def __init__(self, event, parent=None, interactive=False):
        super().__init__(parent)
        self.setObjectName('eventCard')
        self._event = {}
        self.interactive = bool(interactive)
        self._initialized = False
        self._setting_checked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(5)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 3, 0, 0)
        self.body_layout.setSpacing(6)
        self.body.hide()
        self.toggle.toggled.connect(self._set_expanded)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)
        self.update_event(event)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            self.body.setVisible(expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    @staticmethod
    def _questions(event):
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        questions = arguments.get('questions') if isinstance(arguments.get('questions'), list) else []
        return [question for question in questions if isinstance(question, dict)]

    @staticmethod
    def _answers(event):
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        answers = metadata.get('answers') if isinstance(metadata.get('answers'), list) else []
        return answers

    @staticmethod
    def _answer_text(answer):
        if isinstance(answer, list):
            return ', '.join(str(item) for item in answer
                             if item is not None and str(item).strip())
        return '' if answer is None else str(answer)

    def _clear_body(self):
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                release_focus_before_removal(widget)
                widget.deleteLater()

    def _request_answer(self, _checked=False):
        self.answer_requested.emit()

    def update_event(self, event):
        self._event = dict(event)
        questions = self._questions(event)
        answers = self._answers(event)
        state = event.get('state') if isinstance(event.get('state'), str) else 'running'
        output = event.get('output') if isinstance(event.get('output'), str) else ''
        dismissed = 'dismissed' in output.casefold()
        display_state = 'dismissed' if dismissed else state
        duration = save_duration(event)
        count = len(questions)
        title = f"{count} question{'s' if count != 1 else ''}" if count else 'Question'
        self.toggle.setIcon(icon('message', color('text_faint'), 14))
        self.toggle.setIconSize(QSize(14, 14))
        self.toggle.setText(
            f"{title} · {display_state.replace('_', ' ')}"
            + (f" · {duration}" if duration else ''))
        self._clear_body()
        needs_answer = False
        if not questions:
            note = QLabel('Question details are unavailable for this tool call.')
            note.setObjectName('eventMeta')
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            self.body_layout.addWidget(note)
        else:
            for index, question in enumerate(questions):
                header = question.get('header') or question.get('question') or 'Question'
                text = question.get('question') or ''
                heading = QLabel(str(header))
                heading.setObjectName('eventTitle')
                heading.setWordWrap(True)
                heading.setTextFormat(Qt.TextFormat.PlainText)
                self.body_layout.addWidget(heading)
                if text and str(text) != str(header):
                    prompt = QLabel(str(text))
                    prompt.setObjectName('muted')
                    prompt.setWordWrap(True)
                    prompt.setTextFormat(Qt.TextFormat.PlainText)
                    self.body_layout.addWidget(prompt)
                answer = answers[index] if index < len(answers) else None
                answer_text = self._answer_text(answer)
                if not answer_text:
                    if dismissed or state == 'cancelled':
                        answer_text = 'Dismissed'
                    elif state in ('running', 'streaming', 'awaiting_approval'):
                        answer_text = ('Answer using the form below.' if self.interactive
                                       else 'Waiting for the user to answer…')
                        needs_answer = needs_answer or self.interactive
                    else:
                        answer_text = 'Unanswered'
                response = QLabel(f"Answer: {answer_text}")
                response.setWordWrap(True)
                response.setTextFormat(Qt.TextFormat.PlainText)
                self.body_layout.addWidget(response)
        if needs_answer:
            answer_button = QPushButton('Answer below', self.body)
            answer_button.setObjectName('quiet')
            answer_button.setCursor(Qt.CursorShape.PointingHandCursor)
            answer_button.setAccessibleName('Go to answer form')
            answer_button.clicked.connect(self._request_answer)
            self.body_layout.addWidget(answer_button, 0, Qt.AlignmentFlag.AlignLeft)
        if state == 'failed' and output and not dismissed:
            error = QLabel(output[:1200])
            error.setObjectName('eventMeta')
            error.setWordWrap(True)
            error.setTextFormat(Qt.TextFormat.PlainText)
            self.body_layout.addWidget(error)
        if answers and not self._initialized:
            self.set_expanded(True)
        self._initialized = True
        self.body.setVisible(self.toggle.isChecked())



class SubagentToolCard(QFrame):
    """Compact parent card for one spawned subagent session."""

    view_requested = Signal(str)
    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    expansion_changed = Signal(bool)

    def __init__(self, event, parent=None, interactive=False):
        super().__init__(parent)
        self.setObjectName('subagentToolCard')
        self._event = {}
        self.interactive = bool(interactive)
        self._setting_checked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)
        header = QHBoxLayout()
        header.setSpacing(7)
        self.icon = QLabel()
        self.icon.setFixedWidth(14)
        set_theme_icon(self.icon, 'agent', 14, 'accent', 1.0)
        header.addWidget(self.icon)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        header.addWidget(self.toggle, 1)
        self.view_button = QPushButton('View')
        self.view_button.setObjectName('toastAction')
        self.view_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.view_button.setAccessibleName('View subagent transcript')
        self.view_button.clicked.connect(self._view)
        self.view_button.hide()
        header.addWidget(self.view_button)
        layout.addLayout(header)
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)
        self.spinner = BusySpinner(self)
        self.spinner.setAccessibleName('Subagent is working')
        meta_row.addWidget(self.spinner)
        self.meta = QLabel()
        self.meta.setObjectName('subagentMeta')
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        meta_row.addWidget(self.meta, 1)
        layout.addLayout(meta_row)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(220)
        self.details.hide()
        self.toggle.toggled.connect(self._set_expanded)
        layout.addWidget(self.details)
        self.update_event(event)

    def _set_expanded(self, expanded):
        expanded = bool(expanded)
        if not self._setting_checked:
            self.expansion_changed.emit(expanded)
        with scroll_repaint_batch(self):
            self.details.setVisible(expanded)

    def set_expanded(self, expanded):
        """Programmatic expansion: updates visuals without user intent."""
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
        finally:
            self._setting_checked = False

    def _view(self):
        self.view_requested.emit(self._event.get('child_session_id', ''))

    def update_event(self, event):
        self._event = dict(event)
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        title = ''
        for key in ('description', 'prompt', 'task'):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                title = value.strip().splitlines()[0]
                break
        title = title or metadata.get('title') or 'Subagent'
        if len(title) > 90:
            title = title[:87].rstrip() + '…'
        agent = ''
        for key in ('agent', 'subagent_type', 'subagentType', 'type'):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                agent = value.strip()
                break
        agent = agent or metadata.get('agent') or ''
        raw_status = (metadata.get('child_status') or metadata.get('status')
                      or event.get('state', 'running'))
        status = str(raw_status).replace('_', ' ')
        duration = save_duration(event)
        self.toggle.setText(title)
        self.toggle.setAccessibleName(f'Subagent {title}')
        self.toggle.setIcon(icon('agent', color('text_muted'), 13))
        self.toggle.setIconSize(QSize(13, 13))
        meta = ' · '.join(part for part in (agent, status, duration) if part)
        self.meta.setText(meta)
        self.meta.setVisible(bool(meta))
        self.spinner.set_active(
            str(raw_status) in ('starting', 'running', 'waiting_for_approval',
                                'streaming', 'awaiting_approval'))
        child_id = (metadata.get('child_session_id')
                    or metadata.get('childID') or '')
        self._event['child_session_id'] = child_id
        self.view_button.setVisible(bool(child_id))
        parts = []
        if arguments:
            parts.append('Arguments\n' + json.dumps(arguments, indent=2, ensure_ascii=False))
        if metadata:
            parts.append('Metadata\n' + json.dumps(metadata, indent=2, ensure_ascii=False))
        if 'output' in event:
            parts.append('Result\n' + str(event.get('output', '')))
        self.details.setPlainText('\n\n'.join(parts))



class ToolActivity(QWidget):
    """Render individual tool calls with type-specific cards."""

    expanded_changed = Signal(str, bool)
    view_subagent_requested = Signal(str)
    open_file_requested = Signal(str, str)
    open_chat_requested = Signal(str)
    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    answer_requested = Signal()

    def __init__(self, parent=None, expanded_keys=None, interactive=False,
                 motion=None, scope=None):
        super().__init__(parent)
        self.motion = ToolEventMotion(self, motion, scope)
        self.rows = {}
        self._event_signatures = {}
        self.expanded_keys = set(expanded_keys or ())
        self.interactive = bool(interactive)
        self.cards_layout = QVBoxLayout(self)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(6)

    def _expansion_changed(self, key, expanded):
        if expanded:
            self.expanded_keys.add(key)
        else:
            self.expanded_keys.discard(key)
        self.expanded_changed.emit(key, expanded)

    def show_approval(self, call_id):
        card = self.rows.get(str(call_id))
        if card is None or not hasattr(card, 'approval_bar'):
            return False
        with scroll_repaint_batch(self):
            self.motion.release(str(call_id))
            card.interactive = True
            if isinstance(card, FileEditCard):
                # Approval auto-expansion is programmatic, not user intent.
                # Expand before revealing the approval bar: ``set_expanded``
                # refreshes the card from its last event, whose state may be
                # ``running`` when the generic worker signals approval
                # directly, and that refresh hides the bar.
                setter = getattr(card, 'set_expanded', None)
                if callable(setter):
                    setter(True)
                else:
                    card.toggle.setChecked(True)
            card.approval_bar.show()
            card.allow_button.setEnabled(True)
            card.deny_button.setEnabled(True)
            card.always_button.setEnabled(True)
            if isinstance(card, FileEditCard):
                warning = card._event.get('warning') if isinstance(card._event.get('warning'), str) else ''
                card.approval_label.setText(warning or 'This file change needs approval.')
            elif isinstance(card, ShellEventCard):
                card.approval_label.setText('This command needs approval.')
            else:
                card.approval_label.setText('This action needs approval.')
            # Approval arrives from a background worker. Reveal the controls but
            # leave the user's focus alone; focus is not ours to take while they
            # may be typing in the composer or editing another card.
            return True

    def _bind_card(self, key, card):
        # Prefer the card's guarded intent signal when it has one, so
        # programmatic ``setChecked`` restoration never looks like a user
        # toggle. Cards without the signal keep the legacy toggle wiring.
        intent = getattr(card, 'expansion_changed', None)
        if intent is not None:
            intent.connect(
                lambda expanded, row_key=key: self._expansion_changed(row_key, expanded))
        else:
            card.toggle.toggled.connect(
                lambda expanded, row_key=key: self._expansion_changed(row_key, expanded))
        if hasattr(card, 'approval_reply'):
            card.approval_reply.connect(self.approval_reply.emit)
        if hasattr(card, 'approval_always'):
            card.approval_always.connect(self.approval_always.emit)
        if hasattr(card, 'view_requested'):
            card.view_requested.connect(self.view_subagent_requested.emit)
        if hasattr(card, 'open_file_requested'):
            card.open_file_requested.connect(self.open_file_requested.emit)
        if hasattr(card, 'open_chat_requested'):
            card.open_chat_requested.connect(self.open_chat_requested.emit)
        if hasattr(card, 'answer_requested'):
            card.answer_requested.connect(self.answer_requested.emit)
        if key in self.expanded_keys:
            setter = getattr(card, 'set_expanded', None)
            if callable(setter):
                setter(True)
            else:
                card.toggle.setChecked(True)
        elif card.toggle.isChecked():
            # The card auto-expanded during construction (approval or an
            # answered question). Remember it for restoration without
            # emitting user-expansion intent.
            self.expanded_keys.add(key)

    def set_events(self, events, *, live=False):
        with scroll_repaint_batch(self):
            self._set_events(events, live=live)

    def _set_events(self, events, *, live=False):
        self.motion.live = bool(live)
        if not live:
            self.motion.release()
        keys = set()
        for index, event in enumerate(events):
            if not isinstance(event, dict):
                continue
            key = str(event.get('id') or index)
            keys.add(key)
            kind = event_kind(event)
            expected = (FileEditCard if kind == 'file_edit'
                        else ShellEventCard if kind == 'shell'
                        else OutputEventCard if kind in ('read', 'search', 'list')
                        else SubagentToolCard if kind == 'subagent'
                        else QuestionCard if kind == 'question'
                        else GenericEventCard)
            card = self.rows.get(key)
            replace = card is not None and not isinstance(card, expected)
            if (card is not None and isinstance(card, OutputEventCard)
                    and expected is OutputEventCard and card.kind != kind):
                replace = True
            signature = event_card_signature(event)
            if (card is not None and not replace
                    and self._event_signatures.get(key) == signature):
                # The same event object often rides along in every streamed
                # trace snapshot. Skip its card and motion work entirely.
                continue
            previous = self.motion.before_update(key, card)
            if replace:
                previous = None
                release_focus_before_removal(card)
                self.cards_layout.removeWidget(card)
                card.hide()
                card.deleteLater()
                card = None
            if card is None:
                if expected is OutputEventCard:
                    card = OutputEventCard(event, kind, parent=self)
                elif expected in (FileEditCard, ShellEventCard, SubagentToolCard,
                                  QuestionCard, GenericEventCard):
                    card = expected(event, parent=self, interactive=self.interactive)
                else:
                    card = expected(event, parent=self)
                self.rows[key] = card
                self.cards_layout.addWidget(card)
                self._bind_card(key, card)
                self.motion.bind(key, card)
            else:
                card.update_event(event)
            self._event_signatures[key] = signature
            self.motion.after_update(key, card, previous)
        for key in list(self.rows):
            if key not in keys:
                card = self.rows.pop(key)
                self._event_signatures.pop(key, None)
                self.motion.release(key)
                self.cards_layout.removeWidget(card)
                release_focus_before_removal(card)
                card.hide()
                card.deleteLater()
