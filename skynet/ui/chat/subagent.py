"""Read-only sidecar UI for OpenCode subagent child sessions."""
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import visible_scrollbar_width
from skynet.domain.chat_data import transcript_execution_steps
from skynet.domain.status import (
    SUBAGENT_ACTIVE_STATUSES as _ACTIVE,
)
from skynet.domain.status import (
    SUBAGENT_CLOSED_STATUSES as _TERMINAL,
)
from skynet.platform.constants import (
    SIDE_RAIL_HEIGHT_MARGIN,
    SIDE_RAIL_INSET,
    SUBAGENT_RAIL_WIDTH,
)
from skynet.ui.shared.theme import color, icon, icon_button
from skynet.ui.shared.widgets.components import (
    BusySpinner,
    release_focus_before_removal,
    set_theme_icon,
)
from skynet.ui.shared.widgets.markdown import MarkdownView
from skynet.ui.shared.widgets.trace_widgets import ExecutionTrace


def _status_text(status):
    labels = {
        'starting': 'starting',
        'running': 'running',
        'waiting_for_approval': 'needs approval',
        'completed': 'completed',
        'failed': 'failed',
        'cancelled': 'cancelled',
        'interrupted': 'interrupted',
        'server_maybe_running': 'running on server',
        'unavailable': 'unavailable',
    }
    value = str(status or 'running')
    return labels.get(value, value.replace('_', ' '))


def _status_tone(status):
    value = str(status or '').lower()
    if value == 'waiting_for_approval':
        return 'waiting'
    if value in _ACTIVE:
        return 'running'
    if value == 'completed':
        return 'completed'
    if value in ('failed', 'disconnected'):
        return 'danger'
    return 'muted'


def _repolish(widget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _elapsed(state):
    started = state.get('started')
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return ''
    finished = state.get('finished')
    if not isinstance(finished, (int, float)) or isinstance(finished, bool):
        if state.get('status') in _TERMINAL:
            # Never keep a clock running for a finished card whose persisted
            # payload predates explicit finish timestamps.
            return ''
        finished = time.time()
    seconds = max(0, int(finished - started))
    if seconds < 60:
        return f'{seconds}s'
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes}m {seconds:02d}s'


def _title(state):
    title = state.get('title')
    if isinstance(title, str) and title.strip():
        title = title.strip().splitlines()[0]
        return title[:87].rstrip() + '…' if len(title) > 90 else title
    return 'Subagent'


def _trace_steps(state, settings=None):
    steps = state.get('steps') if isinstance(state, dict) else None
    steps = steps if isinstance(steps, list) else []
    clean = [step for step in steps
             if isinstance(step, dict)
             and step.get('kind') in ('thinking', 'text', 'tools')]
    return transcript_execution_steps(clean, settings or {})


class SubagentCard(QFrame):
    """One compact subagent card in the overlay lane."""

    activated = Signal(str)
    dismissed = Signal(str)

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setObjectName('subagentCard')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._state = dict(state)
        self._active = False
        self.setProperty('active', False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 7, 9, 7)
        layout.setSpacing(3)
        header = QHBoxLayout()
        header.setSpacing(7)
        self.icon = QLabel()
        set_theme_icon(self.icon, 'agent', 14, 'accent', 1.0)
        self.icon.setFixedWidth(14)
        header.addWidget(self.icon)
        self.spinner = BusySpinner(self)
        self.spinner.setAccessibleName('Subagent is working')
        header.addWidget(self.spinner)
        self.title = QLabel()
        self.title.setObjectName('subagentTitle')
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.title, 1)
        self.unread = QLabel('•')
        self.unread.setObjectName('subagentUnread')
        self.unread.setToolTip('New subagent activity')
        header.addWidget(self.unread)
        self.dismiss_button = icon_button('x', 'Dismiss subagent', color('text_faint'), 11)
        self.dismiss_button.clicked.connect(self._dismiss)
        header.addWidget(self.dismiss_button)
        layout.addLayout(header)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.meta = QLabel()
        self.meta.setObjectName('subagentMeta')
        self.meta.setTextFormat(Qt.TextFormat.PlainText)
        meta_row.addWidget(self.meta, 1)
        self.status_chip = QLabel()
        self.status_chip.setObjectName('subagentStatusChip')
        self.status_chip.setTextFormat(Qt.TextFormat.PlainText)
        meta_row.addWidget(self.status_chip)
        layout.addLayout(meta_row)
        self.update_state(state)

    def set_active(self, active):
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        self.setProperty('active', active)
        _repolish(self)

    def _apply_status_tone(self, status):
        tone = _status_tone(status)
        if self.status_chip.property('tone') == tone:
            return
        self.status_chip.setProperty('tone', tone)
        _repolish(self.status_chip)

    def _dismiss(self):
        self.dismissed.emit(self._state.get('id', ''))

    def _activate(self):
        sid = self._state.get('id', '')
        if sid:
            self.activated.emit(sid)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._activate()
        super().mouseReleaseEvent(event)

    def _activity(self, state):
        if state.get('status') not in ('starting', 'running', 'waiting_for_approval'):
            return ''
        tools = state.get('tool_events') or []
        if not tools:
            return ''
        event = tools[-1]
        if not isinstance(event, dict):
            return ''
        name = event.get('name') or 'tool'
        metadata = event.get('metadata') if isinstance(event.get('metadata'), dict) else {}
        arguments = event.get('arguments') if isinstance(event.get('arguments'), dict) else {}
        target = (metadata.get('file') or metadata.get('query')
                  or arguments.get('filePath') or arguments.get('path')
                  or arguments.get('pattern') or '')
        return f'{name} {target}'.strip()

    def update_state(self, state):
        self._state = dict(state)
        self.title.setText(_title(self._state))
        agent = self._state.get('agent') or ''
        elapsed = _elapsed(self._state)
        self.meta.setText(' · '.join(part for part in (agent, elapsed) if part))
        status = self._state.get('status')
        self.status_chip.setText(_status_text(status))
        self._apply_status_tone(status)
        self.unread.setVisible(bool(self._state.get('unread')))
        self.spinner.set_active(status in _ACTIVE)
        terminal = status in _TERMINAL
        self.dismiss_button.setVisible(terminal)
        activity = self._activity(self._state)
        self.setAccessibleName(
            f"Subagent {_title(self._state)} · {_status_text(status)}"
            + (f' · {elapsed}' if elapsed else ''))
        self.setToolTip(activity or 'Open subagent transcript')

    def refresh_elapsed(self):
        state = self._state
        agent = state.get('agent') or ''
        elapsed = _elapsed(state)
        self.meta.setText(' · '.join(part for part in (agent, elapsed) if part))
        self.setAccessibleName(
            f"Subagent {_title(state)} · {_status_text(state.get('status'))}"
            + (f' · {elapsed}' if elapsed else ''))


class SubagentPanel(QFrame):
    """Expanded, read-only transcript for one child session."""

    interrupt_requested = Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        self.setObjectName('subagentPanel')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._state = {}
        self._settings = settings if isinstance(settings, dict) else {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(11, 8, 9, 10)
        layout.setSpacing(7)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 2, 0, 0)
        self.body_layout.setSpacing(9)
        self.trace = ExecutionTrace(parent=self.body, interactive=False)
        self.body_layout.addWidget(self.trace)
        self.markdown = MarkdownView(self.body)
        self.body_layout.addWidget(self.markdown)
        self.body_layout.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName('sideRailScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        self.scroll.verticalScrollBar().setObjectName('sideRailScrollBar')
        self.scroll.verticalScrollBar().valueChanged.connect(self._scroll_changed)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._scroll_range_changed)
        self._follow = True
        self._auto_scrolling = False
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.setInterval(0)
        self._scroll_timer.timeout.connect(self._scroll_to_bottom)
        layout.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.footer_note = QLabel()
        self.footer_note.setObjectName('subagentMeta')
        self.footer_note.setTextFormat(Qt.TextFormat.PlainText)
        footer.addWidget(self.footer_note, 1)
        self.interrupt_button = QPushButton('Interrupt')
        self.interrupt_button.setObjectName('danger')
        self.interrupt_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.interrupt_button.setAccessibleName('Interrupt subagent')
        self.interrupt_button.clicked.connect(self.interrupt_requested)
        self.interrupt_button.hide()
        footer.addWidget(self.interrupt_button)
        layout.addLayout(footer)

    def _scroll_changed(self, value):
        if self._auto_scrolling:
            return
        bar = self.scroll.verticalScrollBar()
        at_bottom = value >= bar.maximum() - 4
        self._follow = at_bottom
        if not at_bottom:
            # A streamed update may already have queued a follow scroll. Drop it
            # so it cannot snap the reader back down after they scrolled up.
            self._scroll_timer.stop()

    def _scroll_range_changed(self, _minimum, _maximum):
        if not self._follow or self._auto_scrolling:
            return
        self._schedule_scroll_to_bottom()

    def set_settings(self, settings):
        self._settings = settings if isinstance(settings, dict) else {}
        if self._state:
            self.set_state(self._state)

    def set_state(self, state):
        previous_id = self._state.get('id') if isinstance(self._state, dict) else None
        if str(state.get('id') or '') != str(previous_id or ''):
            # Opening a different child starts at the live end of its transcript
            # even if the previous child was left scrolled up.
            self._scroll_timer.stop()
            self._follow = True
        self._state = dict(state)
        steps = _trace_steps(self._state, self._settings)
        self.trace.set_steps(steps, live=self._state.get('status') not in _TERMINAL)
        has_text_steps = any(
            step.get('kind') == 'text' and isinstance(step.get('text'), str)
            and step['text'].strip() for step in steps)
        content = self._state.get('content')
        content = content if isinstance(content, str) and not has_text_steps else ''
        self.markdown.setVisible(bool(content.strip()))
        if content.strip():
            self.markdown.set_markdown(content)
        running = self._state.get('status') in (
            'starting', 'running', 'waiting_for_approval')
        self.interrupt_button.setVisible(running)
        self.footer_note.setText(
            'Transcript truncated.' if self._state.get('truncated') else '')
        self.refresh_elapsed()
        if self._follow:
            self._schedule_scroll_to_bottom()

    def refresh_elapsed(self):
        # Keep an open reasoning row ticking once per second. The trace only
        # refreshes its newest thinking row, so finished rows stay frozen.
        self.trace.refresh_live(_trace_steps(self._state, self._settings))

    def _schedule_scroll_to_bottom(self):
        if self._follow and not self._scroll_timer.isActive():
            self._scroll_timer.start()

    def _scroll_to_bottom(self):
        if not self._follow:
            return
        bar = self.scroll.verticalScrollBar()
        self._auto_scrolling = True
        try:
            bar.setValue(bar.maximum())
        finally:
            self._auto_scrolling = False


class SubagentToast(QFrame):
    """Transient attention notice anchored to the overlay."""

    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('subagentToast')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(8)
        self.message = QLabel()
        self.message.setObjectName('subagentToastText')
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message, 1)
        self.action = QPushButton('View')
        self.action.setObjectName('toastAction')
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.clicked.connect(self._run)
        layout.addWidget(self.action)
        self.close_button = icon_button('x', 'Dismiss notification',
                                        color('text_faint'), 11)
        self.close_button.clicked.connect(self.dismiss)
        layout.addWidget(self.close_button)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self._callback = None
        self.hide()

    def show_message(self, text, callback=None, timeout=5000):
        self.message.setText(text)
        self._callback = callback
        self.action.setVisible(bool(callback))
        self.timer.stop()
        self.show()
        if timeout:
            self.timer.start(int(timeout))

    def dismiss(self):
        self.timer.stop()
        self._callback = None
        self.hide()
        self.dismissed.emit()

    def _run(self):
        callback = self._callback
        self.dismiss()
        if callback:
            callback()


class SubagentOverlay(QWidget):
    """Adaptive overlay that shows subagent cards, toast, and one panel."""

    interrupt_requested = Signal(str)

    def __init__(self, parent, scrollbar=None, settings=None):
        super().__init__(parent)
        self.setObjectName('subagentOverlay')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scrollbar = scrollbar
        install = getattr(scrollbar, 'installEventFilter', None)
        if callable(install):
            install(self)
        self._settings = settings if isinstance(settings, dict) else {}
        self._states = {}
        self._cards = {}
        self._order = []
        self._dismissed = set()
        self._panel_child = ''
        self._start_collapsed = bool(
            self._settings.get('chat_subagents_start_collapsed', False))
        self._collapsed = self._start_collapsed
        # Responsive state: collapse to the count pill whenever the chat area
        # is too narrow for the rail. An explicit expand/collapse choice by the
        # user wins, matching the Files changed rail.
        self._rail_room = True
        self._manual_choice = None
        self._surface_enabled = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.toast = SubagentToast(self)
        self.toast.dismissed.connect(self._fit)
        layout.addWidget(self.toast)
        self.shell = QFrame(self)
        self.shell.setObjectName('sideRail')
        self.shell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(9, 9, 9, 9)
        shell_layout.setSpacing(6)
        self.stack_header = QWidget(self.shell)
        self.stack_header.setObjectName('sideRailHeader')
        header_layout = QHBoxLayout(self.stack_header)
        header_layout.setContentsMargins(2, 0, 2, 4)
        header_layout.setSpacing(5)
        self.stack_title = QLabel('SUBAGENTS')
        self.stack_title.setObjectName('sideRailTitle')
        header_layout.addWidget(self.stack_title)
        self.stack_count = QLabel('0')
        self.stack_count.setObjectName('sideRailCount')
        self.stack_count.setAccessibleName('Subagent count')
        header_layout.addWidget(self.stack_count)
        self.stack_summary = QLabel('')
        self.stack_summary.setObjectName('sideRailSummary')
        self.stack_summary.setTextFormat(Qt.TextFormat.PlainText)
        header_layout.addWidget(self.stack_summary)
        header_layout.addStretch(1)
        self.hide_button = icon_button('chevron-up', 'Hide subagent cards',
                                       color('text_faint'), 12)
        self.hide_button.clicked.connect(self._user_hide_stack)
        header_layout.addWidget(self.hide_button)
        shell_layout.addWidget(self.stack_header)
        # Match the Files changed rail: keep the header fixed and put the rows
        # (cards plus the expanded transcript) in a scroll area. Without this,
        # a long stack is clipped by the viewport and controls at the bottom of
        # an expanded card, such as Interrupt, become unreachable.
        self.scroll = QScrollArea(self.shell)
        self.scroll.setObjectName('sideRailScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred,
                                  QSizePolicy.Policy.Expanding)
        self.scroll.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.verticalScrollBar().setObjectName('sideRailScrollBar')
        self.stack = QWidget(self.scroll)
        self.stack.setObjectName('subagentRows')
        self.stack_layout = QVBoxLayout(self.stack)
        self.stack_layout.setContentsMargins(0, 0, 0, 0)
        self.stack_layout.setSpacing(0)
        self.scroll.setWidget(self.stack)
        shell_layout.addWidget(self.scroll, 1)
        layout.addWidget(self.shell)
        self.pill = QPushButton()
        self.pill.setObjectName('sideRailPill')
        self.pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill.setIcon(icon('agent', color('text_muted'), 12))
        self.pill.setIconSize(QSize(12, 12))
        self.pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.pill.clicked.connect(self._user_show_cards)
        self.pill.hide()
        layout.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignRight)
        self.panel = None
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(60)
        self._fit_timer.timeout.connect(self._fit)
        self.shell.setVisible(not self._collapsed)
        self.scroll.setVisible(not self._collapsed)
        self.stack.setVisible(not self._collapsed)
        self.stack_header.setVisible(not self._collapsed)
        self.hide()

    # -- state -------------------------------------------------------

    def set_surface_enabled(self, enabled):
        """Show or hide the lane without discarding stored child state."""
        enabled = bool(enabled)
        if enabled == self._surface_enabled:
            return
        self._surface_enabled = enabled
        if not enabled:
            self._fit_timer.stop()
            self._clock.stop()
            self.hide()
            return
        self._apply_rail_room()
        self._sync_clock()
        self._fit()

    def surface_enabled(self):
        return self._surface_enabled

    def occupies_right_rail(self):
        """Whether the rail or a toast currently needs the right gutter.

        A collapsed lane keeps only its small count pill, which sits at the far
        right and must not reserve the full rail width against the minimap.
        """
        if not self._surface_enabled:
            return False
        try:
            return bool(self.shell.isVisible() or self.toast.isVisible())
        except RuntimeError:
            return False

    def set_rail_room(self, room):
        """Apply the responsive rail decision for the current chat width."""
        self._rail_room = bool(room)
        self._apply_rail_room()

    def _apply_rail_room(self):
        if not self._surface_enabled:
            return
        if self._manual_choice == 'expanded':
            if self._collapsed:
                self.show_cards()
            return
        if self._manual_choice == 'collapsed':
            if not self._collapsed:
                self.hide_stack()
            return
        if self._collapsed:
            if self._rail_room and not self._start_collapsed and self._order:
                self.show_cards()
        elif not self._rail_room or self._start_collapsed:
            # No room beside the reading column: keep the count pill visible
            # and leave the transcript unobstructed.
            self.hide_stack()

    def _user_hide_stack(self):
        self._manual_choice = 'collapsed'
        self.hide_stack()

    def _user_show_cards(self):
        self._manual_choice = 'expanded'
        self.show_cards()

    def set_start_collapsed(self, collapsed):
        """Change the lane's default collapse state and preview it now."""
        collapsed = bool(collapsed)
        if collapsed == self._start_collapsed:
            return
        self._start_collapsed = collapsed
        # A global default change replaces any older per-chat manual choice.
        self._manual_choice = None
        if not self._order:
            self._collapsed = collapsed or not self._rail_room
            visible = not self._collapsed
            self.shell.setVisible(visible)
            self.scroll.setVisible(visible)
            self.stack.setVisible(visible)
            self.stack_header.setVisible(visible)
            self._fit()
            return
        self._apply_rail_room()

    def set_settings(self, settings):
        self._settings = settings if isinstance(settings, dict) else {}
        if self.panel is not None:
            self.panel.set_settings(self._settings)
        # Apply the new preference immediately. ``set_start_collapsed`` keeps
        # a manual open/collapse state when the preference itself is unchanged.
        self.set_start_collapsed(bool(
            self._settings.get('chat_subagents_start_collapsed', False)))

    def upsert_child(self, state):
        sid = state.get('id') if isinstance(state, dict) else ''
        if not isinstance(sid, str) or not sid:
            return
        if sid in self._dismissed:
            status = str(state.get('status') or '').lower()
            if status in _ACTIVE:
                # A dismissed child that becomes active again (for example a
                # server_maybe_running follow-up) must reappear in the rail.
                self._dismissed.discard(sid)
            else:
                return
        if not self._surface_enabled:
            return
        new = sid not in self._states
        self._states[sid] = state
        if state.get('status') in _TERMINAL and self._panel_child != sid:
            state['unread'] = True
        if new:
            self._order.append(sid)
            card = SubagentCard(state, self.stack)
            card.activated.connect(self.show_child)
            card.dismissed.connect(self.remove_child)
            self._cards[sid] = card
            self.stack_layout.addWidget(card)
        card = self._cards.get(sid)
        if card is not None:
            card.update_state(state)
        if self._panel_child == sid:
            self._refresh_panel()
        self._update_pill()
        if (not self._collapsed and self._panel_child == ''
                and self._rail_room):
            self.show_cards()
        self._sync_clock()
        self._schedule_fit()

    def _schedule_fit(self):
        if not self._fit_timer.isActive():
            self._fit_timer.start()

    def _sync_clock(self):
        """Run the elapsed-time clock only while a child is active."""
        active = any(
            self._states.get(sid, {}).get('status') in _ACTIVE
            for sid in self._order)
        if active:
            if not self._clock.isActive():
                self._clock.start()
        else:
            self._clock.stop()

    def notify_attention(self, state):
        if not self._surface_enabled:
            return
        if state.get('status') != 'waiting_for_approval':
            return
        sid = state.get('id', '')
        self.toast.show_message(
            f"Subagent needs permission · {_title(state)}",
            lambda: self.show_child(sid), timeout=7000)
        # Showing the toast changes the overlay height, and the overlay may
        # still be hidden when only a dismissed child needs attention.
        self._fit()

    def remove_child(self, sid):
        self._dismissed.add(sid)
        card = self._cards.pop(sid, None)
        if card is not None:
            release_focus_before_removal(card, self)
            card.hide()
            card.deleteLater()
        self._states.pop(sid, None)
        if sid in self._order:
            self._order.remove(sid)
        if self._panel_child == sid:
            self.show_cards()
        else:
            self._sync_active_rows()
        self._update_pill()
        self._sync_clock()
        self._fit()

    def clear(self):
        self._fit_timer.stop()
        self._clock.stop()
        self.toast.dismiss()
        for card in self._cards.values():
            release_focus_before_removal(card, self)
            card.hide()
            card.deleteLater()
        self._cards = {}
        self._states = {}
        self._order = []
        self._panel_child = ''
        self._manual_choice = None
        self._collapsed = self._start_collapsed or not self._rail_room
        self._detach_panel()
        self.pill.hide()
        self.shell.setVisible(not self._collapsed)
        self.scroll.setVisible(not self._collapsed)
        self.stack.setVisible(not self._collapsed)
        self.stack_header.setVisible(not self._collapsed)
        self._sync_active_rows()
        self._clock.stop()
        self.hide()

    # -- interactions ------------------------------------------------

    def _ensure_panel(self):
        if self.panel is None:
            self.panel = SubagentPanel(self.stack, settings=self._settings)
            self.panel.interrupt_requested.connect(self._request_interrupt)
            self.panel.setMinimumHeight(180)
            self.panel.setMaximumHeight(420)
            self.panel.setSizePolicy(QSizePolicy.Policy.Preferred,
                                     QSizePolicy.Policy.Expanding)
            self.panel.hide()
        return self.panel

    def _detach_panel(self):
        panel = self.panel
        if panel is None:
            return
        release_focus_before_removal(panel, self)
        if panel.parentWidget() is self.stack:
            self.stack_layout.removeWidget(panel)
        elif panel.parentWidget() is self:
            self.layout().removeWidget(panel)
        panel.hide()

    def _card_index(self, sid):
        card = self._cards.get(sid)
        index = self.stack_layout.indexOf(card) if card is not None else -1
        return index if index >= 0 else max(0, len(self._order) - 1)

    def _sync_active_rows(self):
        for sid, card in self._cards.items():
            card.set_active(sid == self._panel_child)

    def show_child(self, sid):
        if not self._surface_enabled or sid not in self._states:
            return False
        if (self._panel_child == sid and self.panel is not None
                and self.panel.isVisible() and not self._collapsed):
            # Second activation on the same card collapses it in place.
            self.show_cards()
            return True
        state = self._states[sid]
        state['unread'] = False
        card = self._cards.get(sid)
        if card is not None:
            card.update_state(state)
        self._manual_choice = 'expanded'
        self._panel_child = sid
        self._collapsed = False
        panel = self._ensure_panel()
        self._detach_panel()
        self.stack_layout.insertWidget(self._card_index(sid) + 1, panel, 1)
        self.shell.show()
        self.scroll.show()
        self.stack.show()
        self.stack_header.show()
        self._sync_active_rows()
        panel.show()
        self.toast.dismiss()
        self._refresh_panel()
        self._update_pill()
        panel.setFocus()
        self._fit()
        return True

    def show_cards(self):
        if not self._surface_enabled:
            return
        self._panel_child = ''
        self._collapsed = False
        self._detach_panel()
        self.shell.show()
        self.scroll.show()
        self.stack.show()
        self.stack_header.show()
        self._sync_active_rows()
        self._update_pill()
        self._fit()

    def hide_stack(self):
        self._collapsed = True
        self._panel_child = ''
        self._detach_panel()
        self.shell.hide()
        self.scroll.hide()
        self.stack.hide()
        self.stack_header.hide()
        self._sync_active_rows()
        self._update_pill()
        self._fit()

    def _request_interrupt(self):
        if self._panel_child and self.panel is not None:
            self.interrupt_requested.emit(self._panel_child)

    def _refresh_panel(self):
        if self.panel is None:
            return
        sid = self._panel_child
        state = self._states.get(sid)
        if state is None:
            self.show_cards()
            return
        self.panel.set_state(state)

    def _update_pill(self):
        total = len(self._order)
        running = sum(1 for sid in self._order
                      if self._states.get(sid, {}).get('status')
                      in ('starting', 'running', 'waiting_for_approval'))
        text = f'{total} subagent{"s" if total != 1 else ""}'
        if running:
            text += f' · {running} running'
        self.pill.setText(text)
        self.pill.setVisible(
            bool(total and self._collapsed and self._surface_enabled))
        self.stack_count.setText(str(total))
        self.stack_count.setAccessibleName(
            f'{total} subagent{"s" if total != 1 else ""}')
        self.stack_summary.setText(f'{running} running' if running else '')
        if not total:
            self.hide()

    def _tick(self):
        for sid in self._order:
            state = self._states.get(sid)
            if state is None:
                continue
            card = self._cards.get(sid)
            if card is not None:
                card.refresh_elapsed()
        if self._panel_child and self.panel is not None:
            self.panel.refresh_elapsed()

    # -- geometry ----------------------------------------------------

    def eventFilter(self, watched, event):
        if (watched is self._scrollbar and event.type() in (
                QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Resize)):
            self._schedule_fit()
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        # Reposition when the chat page becomes visible again: the scrollbar
        # and parent geometry may have changed while the overlay was hidden.
        if self._surface_enabled:
            self.reposition()

    def _fit(self):
        if not self._surface_enabled:
            self.hide()
            return
        if not self._order:
            if self.toast.isHidden():
                self.hide()
                return
            # A permission toast can outlive the last card (for example when
            # the child was dismissed); show only the toast, not an empty rail.
            self.shell.hide()
            self.scroll.hide()
            self.stack.hide()
            self.stack_header.hide()
        self.show()
        self.raise_()
        self.reposition()

    def reposition(self):
        if not self._surface_enabled:
            self.hide()
            return
        if not self._order and self.toast.isHidden():
            return
        parent = self.parentWidget()
        if parent is None:
            return
        available = max(200, parent.width() - 32)
        width = min(SUBAGENT_RAIL_WIDTH, available)
        self.setFixedWidth(width)
        # Inserting or removing the transcript panel changes the stack's size
        # hint. Refresh the cached hints before measuring, otherwise the
        # overlay keeps its previous (taller) fixed height and the remaining
        # cards stretch to fill the gap. Refresh the scroll area too because
        # QScrollArea caches the hint it captured when its widget was set.
        self.stack.updateGeometry()
        self.scroll.updateGeometry()
        self.shell.updateGeometry()
        self.updateGeometry()
        self.layout().activate()
        self.shell.layout().activate()
        height = min(self.sizeHint().height(),
                     max(120, parent.height() - SIDE_RAIL_HEIGHT_MARGIN))
        self.setFixedHeight(max(40, height))
        scrollbar = 0
        if self._scrollbar is not None:
            scrollbar = visible_scrollbar_width(self._scrollbar)
            if scrollbar:
                scrollbar += 4
        x = max(8, parent.width() - width - scrollbar - SIDE_RAIL_INSET)
        self.move(x, SIDE_RAIL_INSET)
        self.raise_()

    def sizeHint(self):
        hint = super().sizeHint()
        if not self._collapsed:
            hint.setHeight(self._height_hint())
        return hint

    def _height_hint(self):
        """Expanded content height that ignores QScrollArea's cached hint."""
        layout = self.layout()
        margins = layout.contentsMargins()
        height = margins.top() + margins.bottom()
        toast_visible = self.toast.isVisible()
        if toast_visible:
            height += self.toast.sizeHint().height()
        if not self.shell.isVisible():
            return height
        if toast_visible:
            height += layout.spacing()
        shell_layout = self.shell.layout()
        shell_margins = shell_layout.contentsMargins()
        height += shell_margins.top() + shell_margins.bottom()
        height += self.stack_header.sizeHint().height()
        height += shell_layout.spacing()
        if self.scroll.isVisible():
            # QScrollArea caches its size hint from when its widget was set, so
            # adding or removing cards while the rail is shown leaves the
            # cached value stale. Size from the stack instead.
            content = max(self.scroll.minimumSizeHint().height(),
                          self.stack.sizeHint().height())
            # A couple of pixels of rounding can otherwise leave the rail's
            # scrollbar visible even when every row fits.
            content += 2
        else:
            content = self.stack.sizeHint().height()
        height += content
        return height
