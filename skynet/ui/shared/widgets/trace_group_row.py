"""Collapsible work/aggregate trace row widget."""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QPushButton,
    QVBoxLayout,
)

from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import (
    set_expand_icon,
)
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.trace_row_base import (
    GROUP_BODY_INDENT,
    PinnedRowMixin,
    _duration_words,
    _failure_suffix,
    _finite_number,
    _format_duration,
)


class GroupStep(PinnedRowMixin, QFrame):
    """A collapsible work or aggregate row backed by a nested trace."""

    expanded_changed = Signal(str, bool)
    event_expanded_changed = Signal(str, bool)
    view_subagent_requested = Signal(str)
    open_file_requested = Signal(str, str)
    open_chat_requested = Signal(str)
    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    answer_requested = Signal(str)

    def __init__(self, key, row=None, parent=None, expanded_keys=None,
                 interactive=False, expanded=False, motion=None,
                 motion_key=None):
        super().__init__(parent)
        self.key = key
        self.kind = row.get('kind', 'work') if isinstance(row, dict) else 'work'
        self.motion = motion
        self.motion_key = motion_key or key
        self._row = dict(row) if isinstance(row, dict) else {}
        self._expanded_keys = set(expanded_keys or ())
        self._interactive = bool(interactive)
        self._live = False
        self._user_toggled = False
        self._setting_checked = False
        self._body_trace = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setIcon(icon(
            'layers' if self.kind == 'work' else 'tool',
            color('text_muted'), 14))
        self.toggle.setIconSize(QSize(14, 14))
        set_expand_icon(self.toggle, False)
        # Reserve the duration area on work rows so the live timer does not
        # jitter. A QPushButton centers its label by default, which would make
        # the reserved width look like a left indent, so keep the label flush.
        self.toggle.setStyleSheet('text-align: left;')
        if self.kind == 'work':
            metrics = self.toggle.fontMetrics()
            self.toggle.setMinimumWidth(
                metrics.horizontalAdvance(
                    'Worked for 00h 00m 00s · 99 failed') + 48)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.toggle.toggled.connect(self._expansion_changed)
        self.update_row(self._row, live=False, expanded=expanded,
                        force=expanded)

    def _elapsed_seconds(self, now):
        started = _finite_number(self._row.get('started'))
        if started is None:
            return None
        finished = _finite_number(self._row.get('finished'))
        if finished is None and not self._live:
            return None
        if not self._live and self._row.get('duration_available') is False:
            return None
        end = finished if finished is not None else now
        wait = _finite_number(self._row.get('approval_wait_seconds')) or 0.0
        pending = _finite_number(self._row.get('pending_since'))
        if pending is not None:
            wait += max(0.0, min(end, now) - pending) if self._live else 0.0
        return max(0.0, end - started - wait)

    def _label(self, now):
        failed = _failure_suffix(self._row)
        seconds = self._elapsed_seconds(now)
        duration = _format_duration(seconds)
        if self.kind == 'work':
            working = (self._live
                       and _finite_number(self._row.get('finished')) is None)
            if working:
                text = 'Working'
                if duration:
                    text += f' · {duration}'
                if _finite_number(self._row.get('pending_since')) is not None:
                    text += ' · waiting for approval'
            else:
                text = f'Worked for {duration}' if duration else 'Worked'
            return text + failed, seconds, working
        text = (self._row.get('running_label')
                if self._live and self._row.get('active')
                else self._row.get('label')) or 'Activity'
        return text + failed, None, False

    def _refresh_label(self):
        now = time.time()
        text, seconds, working = self._label(now)
        self.toggle.setText(text)
        detail = self._row.get('detail')
        tooltip = text
        if detail and detail not in text:
            tooltip = f'{text} · {detail}'
        self.toggle.setToolTip(tooltip)
        if self.kind == 'work':
            duration = _duration_words(seconds)
            if working:
                accessible = 'Working'
                if duration:
                    accessible += f', {duration}'
                if _finite_number(self._row.get('pending_since')) is not None:
                    accessible += ', waiting for approval'
            else:
                accessible = (f'Worked for {duration}' if duration
                              else 'Worked')
        else:
            active = self._live and self._row.get('active')
            accessible = (
                self._row.get('running_label') if active
                else self._row.get('label')) or 'Activity'
        failed = int(self._row.get('failed') or 0)
        cancelled = int(self._row.get('cancelled') or 0)
        if failed:
            accessible += f', {failed} failed'
        if cancelled:
            accessible += f', {cancelled} cancelled'
        self.toggle.setAccessibleName(accessible)
        self.setAccessibleName(accessible)

    def _tick(self):
        self._refresh_label()

    def _pinned_body(self):
        return self._body_trace

    def _ensure_body(self):
        if self._body_trace is None:
            from skynet.ui.shared.widgets.trace_view import ExecutionTrace

            trace = ExecutionTrace(
                parent=self, expanded_keys=self._expanded_keys,
                interactive=self._interactive, motion=self.motion,
                scope=f'{self.motion_key}:body')
            trace.setObjectName('groupBodyTrace')
            trace.setStyleSheet(
                f'#groupBodyTrace {{ border-left: 1px solid {color("border")}; '
                f'margin-left: 6px; }}')
            trace.layout.setContentsMargins(GROUP_BODY_INDENT, 0, 0, 0)
            trace.expanded_changed.connect(self.expanded_changed.emit)
            trace.event_expanded_changed.connect(self.event_expanded_changed.emit)
            trace.view_subagent_requested.connect(self.view_subagent_requested.emit)
            trace.open_file_requested.connect(self.open_file_requested.emit)
            trace.open_chat_requested.connect(self.open_chat_requested.emit)
            trace.approval_reply.connect(self.approval_reply.emit)
            trace.approval_always.connect(self.approval_always.emit)
            trace.answer_requested.connect(self.answer_requested.emit)
            trace.set_steps(self._row.get('children') or [], live=self._live)
            trace.hide()
            self.layout().addWidget(trace)
            self._body_trace = trace
        return self._body_trace

    def _show_body(self, expanded):
        body = self._body_trace
        visible = body is not None and not body.isHidden()
        if expanded == visible:
            return
        with scroll_repaint_batch(self):
            if expanded:
                body = self._ensure_body()
                body.show()
            elif body is not None:
                body.hide()

    def _expansion_changed(self, expanded):
        if not self._setting_checked:
            self._user_toggled = True
            self.expanded_changed.emit(self.key, expanded)
        self._show_body(expanded)
        set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded, force=False):
        if self._user_toggled and not force:
            self._show_body(self.toggle.isChecked())
            return
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
            self._show_body(bool(expanded))
            set_expand_icon(self.toggle, bool(expanded))
        finally:
            self._setting_checked = False

    def update_row(self, row, live=False, expanded=False, force=False):
        self._row = dict(row) if isinstance(row, dict) else {}
        self.kind = self._row.get('kind', self.kind)
        self._live = bool(live)
        if (self.kind == 'work'
                and self._live
                and _finite_number(self._row.get('finished')) is None):
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self._refresh_label()
        if self._body_trace is not None:
            self._body_trace.set_steps(
                self._row.get('children') or [], live=self._live)
        self.set_expanded(expanded, force=force)

    def show_approval(self, call_id):
        with scroll_repaint_batch(self):
            body = self._ensure_body()
            shown = body.show_approval(call_id)
            if shown:
                self._user_toggled = False
                # Approval auto-expansion is programmatic: ``set_expanded``
                # goes through the guarded setter, so no user-intent signal
                # pauses follow (unlike a reader-opened row).
                self.set_expanded(True, force=True)
        return shown
