"""Tool activity trace row widget."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QPushButton,
    QVBoxLayout,
)

from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import (
    set_expand_icon,
)
from skynet.ui.shared.widgets.event_helpers import event_card_signature
from skynet.ui.shared.widgets.event_widgets import ToolActivity
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.trace_row_base import PinnedRowMixin


class ToolStep(PinnedRowMixin, QFrame):
    """A compact exploration/action row backed by the existing tool cards."""

    expanded_changed = Signal(str, bool)
    event_expanded_changed = Signal(str, bool)
    view_subagent_requested = Signal(str)
    open_file_requested = Signal(str, str)
    open_chat_requested = Signal(str)
    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    answer_requested = Signal()

    def __init__(self, key, events=None, parent=None, expanded_keys=None,
                 interactive=False, expanded=False, label_text='', motion=None,
                 motion_key=None, hidden=False):
        super().__init__(parent)
        self.key = key
        self.motion = motion
        self.motion_key = motion_key or key
        self._live = False
        self._hidden = bool(hidden)
        self._user_toggled = False
        self._setting_checked = False
        self._events_signature = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName('Tool activity')
        self.toggle.setToolTip('Show or hide tool activity')
        self.toggle.setIcon(icon('tool', color('text_muted'), 14))
        self.toggle.setIconSize(QSize(14, 14))
        set_expand_icon(self.toggle, False)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self._activity = None
        self._expanded_keys = set(expanded_keys or ())
        self._interactive = bool(interactive)
        self._events = []
        self.toggle.toggled.connect(self._expansion_changed)
        self.update_step(events or [], label_text, expanded=expanded,
                         force=expanded, hidden=hidden)

    def _pinned_body(self):
        return self._activity

    @property
    def activity(self):
        """Build tool cards on expansion, retaining their latest event data."""
        self._ensure_activity()
        self._sync_activity_events()
        return self._activity

    def _ensure_activity(self):
        if self._activity is not None:
            return
        self._activity = ToolActivity(
            parent=self, expanded_keys=self._expanded_keys,
            interactive=self._interactive, motion=self.motion, scope=self.motion_key)
        self._activity.expanded_changed.connect(self.event_expanded_changed)
        self._activity.view_subagent_requested.connect(self.view_subagent_requested)
        self._activity.open_file_requested.connect(self.open_file_requested)
        self._activity.open_chat_requested.connect(self.open_chat_requested)
        self._activity.approval_reply.connect(self.approval_reply)
        self._activity.approval_always.connect(self.approval_always)
        self._activity.answer_requested.connect(self.answer_requested.emit)
        self._activity.hide()
        self.layout().addWidget(self._activity)

    def _sync_activity_events(self):
        """Push the newest event data into an already materialized card row.

        Expansion is not the only moment cards change: a running command
        streams output and later finishes. Skipping this refresh left a live
        card frozen on its first state until the reader collapsed and reopened
        it.
        """
        activity = self._activity
        if activity is None:
            return
        signature = (
            self._live,
            tuple(event_card_signature(event)
                  for event in self._events if isinstance(event, dict)),
        )
        if signature != self._events_signature:
            self._events_signature = signature
            activity.set_events(self._events, live=self._live)

    def _show_activity(self, expanded):
        activity = self._activity
        visible = activity is not None and not activity.isHidden()
        if expanded == visible:
            return
        with scroll_repaint_batch(self):
            if expanded:
                self.activity.show()
            elif activity is not None:
                activity.hide()

    def _expansion_changed(self, expanded):
        if not self._setting_checked:
            self._user_toggled = True
            self.expanded_changed.emit(self.key, expanded)
        self._show_activity(expanded)
        set_expand_icon(self.toggle, expanded)

    def set_expanded(self, expanded, force=False):
        if self._user_toggled and not force:
            self._show_activity(self.toggle.isChecked())
            return
        self._setting_checked = True
        try:
            self.toggle.setChecked(bool(expanded))
            self._show_activity(bool(expanded))
            set_expand_icon(self.toggle, bool(expanded))
        finally:
            self._setting_checked = False

    def update_step(self, events, label_text, expanded=False, force=False,
                    live=False, hidden=False):
        self._live = bool(live)
        self._hidden = bool(hidden)
        if self._activity is not None:
            self._activity.motion.live = self._live
            if not self._live:
                self._activity.motion.release()
        self.toggle.setText(label_text or 'Tool activity')
        self.toggle.setToolTip(
            'Show or hide shell commands'
            if label_text.endswith(('shell command', 'shell commands'))
            else 'Show or hide tool activity')
        self.toggle.setAccessibleName(self.toggle.text())
        shell_only = bool(events) and all(
            isinstance(event, dict) and event.get('kind') == 'shell'
            for event in events)
        self._events = events
        self._sync_activity_events()
        if shell_only and not self._hidden:
            # Command cards already expose their own command/output controls.
            self.toggle.setVisible(False)
            self.set_expanded(True, force=True)
        else:
            self.toggle.setVisible(bool(events))
            self.set_expanded(expanded, force=force)

    def show_approval(self, call_id):
        with scroll_repaint_batch(self):
            shown = self.activity.show_approval(call_id)
            if shown:
                self._user_toggled = False
                self.set_expanded(True, force=True)
        return shown
