"""Dashboard conversation card widget."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import BusySpinner, DismissButton, ElidedLabel, label
from skynet.ui.shared.widgets.composer import Composer
from skynet.ui.shared.widgets.conversation_list import ConversationCard


class DashboardItemDelegate(QStyledItemDelegate):
    """Dashboard rows are item widgets; suppress the delegate's painted text."""

    def paint(self, painter, option, index):
        pass


class DashboardHistoryCard(ConversationCard):
    """A compact dashboard conversation row.

    The same widget instance updates in place so refreshes never replace a
    row's editor, focus, or draft when the newest conversation changes.
    """

    prompt_submitted = Signal(str, str)
    dismissed = Signal()
    editor_toggled = Signal(bool)
    size_changed = Signal()

    def __init__(self, title, metadata, preview, status, active_opencode, active_request,
                 editor_open=False, draft='', short_metadata=None, parent=None, featured=False,
                 time_text='', time_tooltip=''):
        super().__init__(parent)
        self.featured = bool(featured)
        self._featured = None
        self.setObjectName('dashboardHistoryRow')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self._init_labels(title, metadata, preview, short_metadata)
        self._init_actions()
        self._init_context()
        self._init_editor(active_request, draft, editor_open)
        self._init_layout()
        self.set_hover_widgets([self.prompt_button, self.dismiss_button])
        self.update_summary(title, metadata, preview, status, active_opencode, active_request,
                            short_metadata, time_text, time_tooltip)
        self.set_featured(featured)
        self._init_timers()

    def _init_labels(self, title, metadata, preview, short_metadata):
        self.spinner = BusySpinner(self)
        self.title_label = ElidedLabel(title)
        self.title_label.setObjectName('dashboardRowTitle')
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.preview_label = ElidedLabel(preview)
        self.preview_label.setObjectName('dashboardRowPreview')
        self.preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.metadata_label = ElidedLabel(short_metadata or metadata)
        self.metadata_label.setObjectName('dashboardMeta')
        self.metadata_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.metadata_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.status_label = QLabel('')
        self.status_label.setObjectName('dashboardStatus')
        self.status_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.status_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.time_label = QLabel('')
        self.time_label.setObjectName('dashboardTime')
        self.time_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.time_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def _init_actions(self):
        self.prompt_button = QPushButton()
        self.prompt_button.setObjectName('iconButton')
        self.prompt_button.setFixedSize(24, 24)
        self.prompt_button.setIcon(icon('chat', theme_color('text_muted'), 13))
        self.prompt_button.setToolTip('Prompt or steer from dashboard')
        self.prompt_button.setAccessibleName('Open dashboard prompt')
        self.prompt_button.clicked.connect(self._toggle_editor)
        self.dismiss_button = DismissButton(glyph_size=12)
        self.dismiss_button.setFixedSize(24, 24)
        self.dismiss_button.setToolTip('Dismiss from dashboard')
        self.dismiss_button.setAccessibleName('Dismiss conversation from dashboard')
        self.dismiss_button.clicked.connect(self.dismissed)

    def _init_context(self):
        self.context_row = QWidget(self)
        context_layout = QHBoxLayout(self.context_row)
        context_layout.setContentsMargins(0, 0, 0, 0)
        context_layout.setSpacing(6)
        self.context_meter = QProgressBar()
        self.context_meter.setObjectName('dashboardContextMeter')
        self.context_meter.setRange(0, 100)
        self.context_meter.setTextVisible(False)
        self.context_meter.setAccessibleName('Context usage')
        self.context_meter.setFixedWidth(72)
        self.context_meter.setFixedHeight(4)
        self.context_label = QLabel("")
        self.context_label.setObjectName('dashboardContextText')
        self.context_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        context_layout.addWidget(self.context_label, 0, Qt.AlignmentFlag.AlignVCenter)
        context_layout.addWidget(self.context_meter, 0, Qt.AlignmentFlag.AlignVCenter)
        for widget in (self.context_row, self.context_label, self.context_meter):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.context_row.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.update_context()

    def _init_editor(self, active_request, draft, editor_open):
        self.editor = QWidget()
        self.editor.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        editor_layout = QVBoxLayout(self.editor)
        editor_layout.setContentsMargins(0, 6, 0, 0)
        editor_layout.setSpacing(5)
        self.composer = Composer(self.editor)
        self.composer.setObjectName('dashboardInlineComposer')
        self.composer.setAccessibleName('Dashboard message')
        self.composer.setPlaceholderText('Message this conversation…')
        self.composer.queue_shortcut_enabled = bool(active_request)
        self.composer.setPlainText(draft)
        self.composer.submitted.connect(lambda: self._submit(self.default_delivery))
        self.composer.queue_requested.connect(self._queue)
        self.composer.escape_pressed.connect(self._toggle_editor)
        editor_layout.addWidget(self.composer)
        controls = QHBoxLayout()
        controls.addStretch(1)
        self.queue_button = QPushButton('Queue · Ctrl+Tab')
        self.queue_button.setObjectName('quiet')
        self.queue_button.setAccessibleName('Queue dashboard message')
        self.queue_button.setVisible(bool(active_request))
        self.queue_button.clicked.connect(lambda: self._submit('queue'))
        controls.addWidget(self.queue_button)
        send = self.send_button = QPushButton()
        send.setObjectName('primary')
        send.setAccessibleName('Send or steer dashboard message')
        send.clicked.connect(lambda: self._submit(self.default_delivery))
        controls.addWidget(send)
        editor_layout.addLayout(controls)
        self.editor.setVisible(editor_open)

    def _init_layout(self):
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 9, 12, 9)
        self._layout.setSpacing(3)
        self._heading = QHBoxLayout()
        self._heading.setSpacing(8)
        self.overline = label('CONTINUE', 'dashboardFeatureOverline')
        self._heading.addWidget(self.spinner)
        self._heading.addWidget(self.overline)
        self._heading.addWidget(self.title_label, 1)
        self._heading.addWidget(self.status_label)
        self._heading.addWidget(self.time_label)
        self._heading.addWidget(self.prompt_button)
        self._heading.addWidget(self.dismiss_button)
        self._layout.addLayout(self._heading)
        self.footer = QWidget(self)
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(12)
        footer_layout.addWidget(self.preview_label, 1)
        footer_layout.addWidget(self.metadata_label)
        footer_layout.addWidget(self.context_row, 0, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addWidget(self.footer)
        self._layout.addWidget(self.editor)

    def _init_timers(self):
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.timeout.connect(self.size_changed)
        self.composer.textChanged.connect(lambda: self._size_timer.start(0))
        self.composer.document().documentLayout().documentSizeChanged.connect(
            lambda *_: self._size_timer.start(0))

    def set_featured(self, featured):
        """Switch between the prominent resume card and a dense list row."""
        featured = bool(featured)
        if self._featured == featured:
            return
        self._featured = featured
        self.featured = featured
        self.setObjectName('dashboardFeatureCard' if featured else 'dashboardHistoryRow')
        self.title_label.setObjectName(
            'dashboardFeatureTitle' if featured else 'dashboardRowTitle')
        self.preview_label.setObjectName(
            'dashboardFeaturePreview' if featured else 'dashboardRowPreview')
        self.metadata_label.setObjectName(
            'dashboardFeatureMeta' if featured else 'dashboardMeta')
        self._sync_metadata_text()
        self.overline.setVisible(featured)
        size = 28 if featured else 24
        self.prompt_button.setFixedSize(size, size)
        self.dismiss_button.setFixedSize(size, size)
        self.prompt_button.setIcon(icon('chat', theme_color('text_muted'),
                                        15 if featured else 13))
        self.dismiss_button.setIconSize(QSize(13, 13) if featured else QSize(12, 12))
        self.context_meter.setFixedWidth(96 if featured else 72)
        margins = (20, 16, 16, 16) if featured else (14, 11, 14, 12)
        self._layout.setContentsMargins(*margins)
        self._layout.setSpacing(7 if featured else 3)
        self._heading.setSpacing(8)
        self._adapt_to_width()
        self.updateGeometry()
        for widget in (self, self.title_label, self.preview_label, self.metadata_label):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def apply_theme(self):
        """Refresh build-time icon pixmaps after a theme change."""
        self.prompt_button.setIcon(icon(
            'chat', theme_color('text_muted'), 15 if self._featured else 13))
        self.update()

    def update_summary(self, title, metadata, preview, status, active_opencode, active_request,
                       short_metadata=None, time_text='', time_tooltip=''):
        self.setAccessibleName(title)
        self.title_label.setText(title)
        self._full_metadata = metadata
        self._short_metadata = short_metadata or metadata
        self._sync_metadata_text()
        self.metadata_label.setToolTip(metadata)
        self.preview_label.setText(preview)
        self.preview_label.setToolTip(preview)
        display_status = status.split(' · ', 1)[0] if status else ''
        self.status_label.setText(f'● {display_status}' if display_status else '')
        self.status_label.setAccessibleName(display_status)
        self.status_label.setToolTip(status)
        self.time_label.setText(time_text)
        self.time_label.setToolTip(time_tooltip or time_text)
        state = ('attention' if display_status == 'Needs answer'
                 else 'active' if display_status else '')
        if self.status_label.property('state') != state:
            self.status_label.setProperty('state', state)
            self.status_label.style().unpolish(self.status_label)
            self.status_label.style().polish(self.status_label)
        self.default_delivery = 'steer' if active_opencode else 'queue' if active_request else 'prompt'
        self.composer.queue_shortcut_enabled = bool(active_request)
        self.queue_button.setVisible(bool(active_request))
        self.send_button.setText('Steer' if active_opencode else 'Queue' if active_request else 'Send')
        self.setToolTip(status)
        self._adapt_to_width()

    def _sync_metadata_text(self):
        text = self._full_metadata if self._featured else self._short_metadata
        self.metadata_label.setText(text)

    def _adapt_to_width(self):
        """Drop secondary text before it crowds a compact row."""
        featured = bool(getattr(self, '_featured', True))
        width = self.width()
        self.preview_label.setVisible(bool(self.preview_label.text())
                                      and (featured or width >= 520))
        if featured:
            self.metadata_label.setVisible(True)
            self.status_label.setVisible(bool(self.status_label.text()))
            self.time_label.setVisible(bool(self.time_label.text()))
            return
        self.metadata_label.setVisible(bool(self.metadata_label.text()) and width >= 420)
        self.status_label.setVisible(bool(self.status_label.text()) and width >= 320)
        self.time_label.setVisible(bool(self.time_label.text()) and width >= 300)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt_to_width()
        timer = getattr(self, '_size_timer', None)
        if timer is not None:
            timer.start(0)

    def update_context(self, text="", percent=None, show_meter=None,
                       tooltip="", meter_tooltip="", *, visible=None):
        """Show the agent's context window usage, live while it is running."""
        if visible is None:
            visible = bool(text)
        self.context_row.setVisible(visible)
        self.context_label.setText(text)
        self.context_label.setToolTip(tooltip)
        self.context_meter.setValue(percent if percent is not None else 0)
        self.context_meter.setToolTip(meter_tooltip)
        self.context_meter.setVisible(
            bool(show_meter if show_meter is not None else percent is not None))
        level = 'danger' if (percent or 0) >= 90 else 'warn' if (percent or 0) >= 75 else ''
        if self.context_meter.property('level') != level:
            self.context_meter.setProperty('level', level)
            self.context_meter.style().unpolish(self.context_meter)
            self.context_meter.style().polish(self.context_meter)

    def _toggle_editor(self):
        opening = self.editor.isHidden()
        self.editor.setVisible(opening)
        self.editor_toggled.emit(opening)
        self.size_changed.emit()
        if opening:
            self.composer.setFocus()

    def _submit(self, delivery):
        text = self.composer.toPlainText().strip()
        if text:
            self.prompt_submitted.emit(text, delivery)

    def _queue(self):
        if self.composer.queue_shortcut_enabled:
            self._submit('queue')
