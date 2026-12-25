"""Dashboard conversation and attention card widgets."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.widgets.components import BusySpinner, ElidedLabel, set_theme_icon
from skynet.ui.shared.widgets.composer import Composer


def _elapsed_text(seconds):
    if seconds is None:
        return ''
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError, OverflowError):
        return ''
    if seconds < 60:
        return f'{seconds}s'
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes}m {seconds:02d}s'
    hours, minutes = divmod(minutes, 60)
    return f'{hours}h {minutes:02d}m'


def _project_name(chat):
    root = str(chat.get('project_root') or '')
    if not root:
        return ''
    return Path(root).name or root


def _repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _distinct_activity(activity, state_label):
    """Return activity text unless it only repeats the state chip."""
    text = str(activity or '').strip()
    if not text:
        return ''
    state = str(state_label or '').strip()

    def core(value):
        return value.rstrip('…. ').strip().casefold()

    return '' if core(text) == core(state) else text


class ActiveConversationCard(QFrame):
    """One live agent lane: request state, activity, children, and controls."""

    open_requested = Signal(str)
    stop_requested = Signal(str)
    steer_requested = Signal(str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('activeConversation')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_id = ''
        self._delivery = 'prompt'
        outer = QVBoxLayout(self)
        outer.setContentsMargins(13, 11, 12, 11)
        outer.setSpacing(6)
        self._build_header(outer)
        self._build_context(outer)
        self._build_subagents(outer)
        self._build_footer(outer)
        self._build_editor(outer)
        self.open_button.setAccessibleName('Open agent conversation')
        self.steer_button.setAccessibleName('Message this agent')
        self.stop_button.setAccessibleName('Stop this agent')
        self.open_button.setToolTip('Open the conversation in Chat')
        self.steer_button.setToolTip('Send a steer or queued message without leaving the dashboard')
        self.stop_button.setToolTip('Stop the active response')

    def _build_header(self, outer):
        header = QHBoxLayout()
        header.setSpacing(7)
        self.spinner = BusySpinner(self)
        header.addWidget(self.spinner)
        self.title = ElidedLabel()
        self.title.setObjectName('activeConversationTitle')
        header.addWidget(self.title, 1)
        self.state = QLabel()
        self.state.setObjectName('activeConversationState')
        self.state.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        header.addWidget(self.state)
        outer.addLayout(header)

        self.meta = ElidedLabel()
        self.meta.setObjectName('activeConversationMeta')
        outer.addWidget(self.meta)

        self.activity = ElidedLabel()
        self.activity.setObjectName('activeConversationActivity')
        outer.addWidget(self.activity)

    def _build_context(self, outer):
        self.context_row = QWidget()
        context = QHBoxLayout(self.context_row)
        context.setContentsMargins(0, 0, 0, 0)
        context.setSpacing(7)
        self.context_label = QLabel()
        self.context_label.setObjectName('activeConversationContextText')
        self.context_label.setSizePolicy(QSizePolicy.Policy.Maximum,
                                         QSizePolicy.Policy.Fixed)
        context.addWidget(self.context_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.context_meter = QProgressBar()
        self.context_meter.setObjectName('activeConversationContextMeter')
        self.context_meter.setRange(0, 100)
        self.context_meter.setTextVisible(False)
        self.context_meter.setFixedHeight(3)
        self.context_meter.setFixedWidth(64)
        context.addWidget(self.context_meter, 0, Qt.AlignmentFlag.AlignVCenter)
        context.addStretch(1)
        outer.addWidget(self.context_row)

    def _build_subagents(self, outer):
        self.subagent_box = QWidget()
        subagents = QVBoxLayout(self.subagent_box)
        subagents.setContentsMargins(0, 1, 0, 0)
        subagents.setSpacing(1)
        self._subagent_labels = []
        for _index in range(3):
            row = ElidedLabel()
            row.setObjectName('activeConversationSubagent')
            subagents.addWidget(row)
            self._subagent_labels.append(row)
        self._subagent_more = QLabel()
        self._subagent_more.setObjectName('activeConversationSubagent')
        subagents.addWidget(self._subagent_more)
        outer.addWidget(self.subagent_box)

    def _build_footer(self, outer):
        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.queue_label = QLabel()
        self.queue_label.setObjectName('activeConversationQueue')
        self.queue_label.setSizePolicy(QSizePolicy.Policy.Maximum,
                                       QSizePolicy.Policy.Fixed)
        footer.addWidget(self.queue_label, 0, Qt.AlignmentFlag.AlignVCenter)
        footer.addStretch(1)
        self.open_button = QPushButton('Open')
        self.open_button.setObjectName('quiet')
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.clicked.connect(
            lambda: self._emit(self.open_requested, self._chat_id))
        footer.addWidget(self.open_button)
        self.steer_button = QPushButton('Steer')
        self.steer_button.setObjectName('quiet')
        self.steer_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.steer_button.clicked.connect(self._toggle_editor)
        footer.addWidget(self.steer_button)
        self.stop_button = QPushButton('Stop')
        self.stop_button.setObjectName('quiet')
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.clicked.connect(
            lambda: self._emit(self.stop_requested, self._chat_id))
        footer.addWidget(self.stop_button)
        outer.addLayout(footer)

    def _build_editor(self, outer):
        self.editor = QWidget()
        editor = QVBoxLayout(self.editor)
        editor.setContentsMargins(0, 4, 0, 0)
        editor.setSpacing(5)
        self.composer = Composer(self.editor)
        self.composer.setObjectName('activeConversationComposer')
        self.composer.setAccessibleName('Message this agent')
        self.composer.setPlaceholderText('Steer this agent…')
        self.composer.submitted.connect(self._submit)
        self.composer.queue_requested.connect(self._submit_queue)
        self.composer.escape_pressed.connect(self._toggle_editor)
        editor.addWidget(self.composer)
        controls = QHBoxLayout()
        controls.setSpacing(7)
        self.delivery_hint = QLabel('')
        self.delivery_hint.setObjectName('activeConversationDeliveryHint')
        controls.addWidget(self.delivery_hint, 1)
        self.send_button = QPushButton('Send')
        self.send_button.setObjectName('primary')
        self.send_button.clicked.connect(self._submit)
        controls.addWidget(self.send_button)
        editor.addLayout(controls)
        self.editor.hide()
        outer.addWidget(self.editor)

    @staticmethod
    def _emit(signal, *args):
        signal.emit(*args)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._chat_id:
            self.open_requested.emit(self._chat_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _toggle_editor(self):
        opening = self.editor.isHidden()
        self.set_editor_open(opening)
        if opening:
            self.composer.setFocus()

    def set_editor_open(self, opened):
        opened = bool(opened)
        self.editor.setVisible(opened)
        if self.steer_button.property('active') != opened:
            self.steer_button.setProperty('active', opened)
            _repolish(self.steer_button)
        self.updateGeometry()

    def _submit(self):
        self._emit_prompt(self._delivery)

    def _submit_queue(self):
        self._emit_prompt('queue')

    def _emit_prompt(self, delivery):
        text = self.composer.toPlainText().strip()
        if not text or not self._chat_id:
            return
        # The composer keeps its draft until the host confirms admission.
        self.steer_requested.emit(self._chat_id, text, delivery)

    def update_lane(self, lane):
        state = lane['state']
        self._chat_id = lane['id']
        self._delivery = lane['delivery']
        self.spinner.set_active(state == 'running')
        self.title.setText(lane['title'])
        self.title.setToolTip(lane['title'])
        self.state.setText(lane['state_label'])
        if self.state.property('state') != state:
            self.state.setProperty('state', state)
            _repolish(self.state)
        if self.property('state') != state:
            self.setProperty('state', state)
            _repolish(self)
        self.meta.setText(lane['meta'])
        self.meta.setToolTip(lane['tooltip'])
        activity = _distinct_activity(lane['activity'], lane['state_label'])
        self.activity.setText(activity)
        self.activity.setToolTip(activity)
        self.activity.setVisible(bool(activity))
        self.context_row.setVisible(bool(lane['context_text']))
        self.context_label.setText(lane['context_text'])
        self.context_meter.setValue(lane['context_percent'] or 0)
        self.context_meter.setVisible(lane['context_percent'] is not None)
        level = ('danger' if (lane['context_percent'] or 0) >= 90
                 else 'warn' if (lane['context_percent'] or 0) >= 75 else '')
        if self.context_meter.property('level') != level:
            self.context_meter.setProperty('level', level)
            _repolish(self.context_meter)
        subagents = lane['subagents']
        for index, row in enumerate(self._subagent_labels):
            if index < len(subagents):
                item = subagents[index]
                row.setText(f"↳ {item['title']} · {item['state']} · {item['elapsed']}")
                row.setToolTip(f"{item['agent']}: {item['title']}")
                row.show()
            else:
                row.hide()
        remainder = max(0, len(subagents) - len(self._subagent_labels))
        self._subagent_more.setText(f"+{remainder} more subagent{'s' if remainder != 1 else ''}"
                                    if remainder else '')
        self._subagent_more.setVisible(bool(remainder))
        self.subagent_box.setVisible(bool(subagents))
        queue_count = lane['queue_count']
        self.queue_label.setText(f"{queue_count} queued")
        self.queue_label.setVisible(bool(queue_count))
        self.stop_button.setVisible(bool(lane['request_id']))
        self.steer_button.setText('Steer' if lane['delivery'] == 'steer' else 'Queue'
                                  if lane['delivery'] == 'queue' else 'Message')
        self.composer.setPlaceholderText(
            'Steer this agent…' if lane['delivery'] == 'steer' else 'Queue a message…')
        self.composer.queue_shortcut_enabled = lane['delivery'] == 'queue'
        self.delivery_hint.setText(
            'Sent into the live turn · Ctrl+Tab queues' if lane['delivery'] == 'steer'
            else 'Delivered after the current turn · Ctrl+Tab queues')
        accessible_parts = (lane['title'], lane['state_label'], activity)
        self.setAccessibleName(' · '.join(part for part in accessible_parts if part))
        self.setToolTip(lane['tooltip'])

    def apply_theme(self):
        self.update()


class AttentionCard(QFrame):
    """One blocker that requires a human decision."""

    review_requested = Signal(str)
    stop_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('dashboardAttentionCard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._chat_id = ''
        self._variant = 'form'
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 8, 9, 8)
        layout.setSpacing(9)
        self.mark = QLabel()
        self.mark.setFixedSize(17, 17)
        layout.addWidget(self.mark)
        copy = QVBoxLayout()
        copy.setSpacing(1)
        self.title = ElidedLabel()
        self.title.setObjectName('dashboardAttentionTitle')
        copy.addWidget(self.title)
        self.detail = ElidedLabel()
        self.detail.setObjectName('dashboardAttentionDetail')
        copy.addWidget(self.detail)
        layout.addLayout(copy, 1)
        self.review_button = QPushButton('Review')
        self.review_button.setObjectName('primary')
        self.review_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.review_button.clicked.connect(
            lambda: self.review_requested.emit(self._chat_id))
        layout.addWidget(self.review_button)
        self.stop_button = QPushButton('Stop')
        self.stop_button.setObjectName('quiet')
        self.stop_button.clicked.connect(
            lambda: self.stop_requested.emit(self._chat_id))
        layout.addWidget(self.stop_button)

    def update_item(self, lane):
        self._chat_id = lane['id']
        self._variant = lane['attention_variant']
        critical = self._variant in ('approval', 'failure')
        icon_name = 'x' if self._variant == 'failure' else 'alert'
        tint = 'danger' if self._variant == 'failure' else 'warning'
        set_theme_icon(self.mark, icon_name, 16, tint, 1.5)
        if self.property('severity') != ('critical' if critical else 'normal'):
            self.setProperty('severity', 'critical' if critical else 'normal')
            _repolish(self)
        self.title.setText(lane['attention_title'])
        self.detail.setText(f"{lane['title']} · {lane['meta']}")
        self.detail.setToolTip(lane['tooltip'])
        self.review_button.setAccessibleName(f"Review {lane['title']}")
        self.stop_button.setVisible(bool(lane['request_id']))
        self.setAccessibleName(f"{lane['attention_title']}: {lane['title']}")

    def apply_theme(self):
        failure = self._variant == 'failure'
        set_theme_icon(
            self.mark, 'x' if failure else 'alert', 16,
            'danger' if failure else 'warning', 1.5)


