"""Execution trace view that composes thinking, tool, and group rows."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from skynet.domain.status import TOOL_ACTIVE_STATES
from skynet.ui.shared.widgets.components import release_focus_before_removal
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.trace_group_row import GroupStep
from skynet.ui.shared.widgets.trace_row_base import TextStep
from skynet.ui.shared.widgets.trace_thinking_row import ThinkingStep
from skynet.ui.shared.widgets.trace_tool_row import ToolStep


class ExecutionTrace(QWidget):
    """Render an ordered response trace of thoughts and tool batches."""

    expanded_changed = Signal(str, bool)
    event_expanded_changed = Signal(str, bool)
    content_changed = Signal()
    view_subagent_requested = Signal(str)
    open_file_requested = Signal(str, str)
    open_chat_requested = Signal(str)
    approval_reply = Signal(str, bool)
    approval_always = Signal(str)
    answer_requested = Signal(str)

    def __init__(self, parent=None, expanded_keys=None, interactive=False, motion=None,
                 scope=None):
        super().__init__(parent)
        self.expanded_keys = set(expanded_keys or ())
        self.interactive = bool(interactive)
        self.motion = motion
        self.scope = scope
        self.setAccessibleName('Execution trace')
        self.live = False
        self.rows = []
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)

    @staticmethod
    def tool_label(events):
        counts = {}
        labels = {
            'read': ('file read', 'files read'),
            'search': ('search', 'searches'),
            'list': ('listing', 'listings'),
            'file_edit': ('file changed', 'files changed'),
            'shell': ('command', 'commands'),
            'tool': ('tool call', 'tool calls'),
            'background': ('background task', 'background tasks'),
            'subagent': ('subagent', 'subagents'),
            'agent': ('chat action', 'chat actions'),
            'question': ('question', 'questions'),
        }
        running = 0
        cancelled = 0
        failed = 0
        for event in events:
            if not isinstance(event, dict):
                continue
            kind = 'background' if event.get('state') == 'background' else event.get('kind', 'tool')
            kind = kind if kind in labels else 'tool'
            if event.get('state') in ('running', 'streaming'):
                running += 1
            elif event.get('state') == 'cancelled':
                cancelled += 1
            elif event.get('state') in ('failed', 'denied', 'disconnected'):
                failed += 1
            counts[kind] = counts.get(kind, 0) + 1
        summary = ' · '.join(
            f'{count} {labels[kind][count != 1]}' for kind, count in counts.items())
        if running:
            summary += f' · {running} running'
        if cancelled:
            summary += f' · {cancelled} cancelled'
        if failed:
            summary += f' · {failed} failed'
        return summary

    def _remember(self, key, expanded):
        if expanded:
            self.expanded_keys.add(key)
        else:
            self.expanded_keys.discard(key)
        self.expanded_changed.emit(key, expanded)

    def _remember_event(self, key, expanded):
        if expanded:
            self.expanded_keys.add(key)
        else:
            self.expanded_keys.discard(key)
        self.event_expanded_changed.emit(key, expanded)

    def _remove_tail(self, start):
        while len(self.rows) > start:
            _, widget = self.rows.pop()
            release_focus_before_removal(widget)
            self.layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()

    def _new_row(self, index, kind, key=None, row=None):
        key = key or f'step:{index}'
        expanded = key in self.expanded_keys
        motion_key = f"{self.scope or id(self)}:{key}"
        if kind == 'thinking':
            widget = ThinkingStep(key, parent=self, expanded=expanded,
                                  motion=self.motion, motion_key=motion_key)
            widget.expanded_changed.connect(self._remember)
        elif kind == 'text':
            widget = TextStep(parent=self, motion=self.motion,
                              motion_key=motion_key)
        elif kind in ('work', 'aggregate'):
            widget = GroupStep(
                key, row or {'kind': kind}, parent=self,
                expanded_keys=self.expanded_keys,
                interactive=self.interactive, expanded=expanded,
                motion=self.motion, motion_key=motion_key)
            widget.expanded_changed.connect(self._remember)
            widget.event_expanded_changed.connect(self._remember_event)
            widget.view_subagent_requested.connect(self.view_subagent_requested)
            widget.open_file_requested.connect(self.open_file_requested)
            widget.open_chat_requested.connect(self.open_chat_requested)
            widget.approval_reply.connect(self.approval_reply)
            widget.approval_always.connect(self.approval_always)
            widget.answer_requested.connect(
                lambda _scope='', scope=self.scope:
                    self.answer_requested.emit(scope or ''))
        else:
            widget = ToolStep(key, parent=self, expanded_keys=self.expanded_keys,
                              interactive=self.interactive, expanded=expanded,
                              motion=self.motion, motion_key=motion_key)
            widget.expanded_changed.connect(self._remember)
            widget.event_expanded_changed.connect(self._remember_event)
            widget.view_subagent_requested.connect(self.view_subagent_requested)
            widget.open_file_requested.connect(self.open_file_requested)
            widget.open_chat_requested.connect(self.open_chat_requested)
            widget.approval_reply.connect(self.approval_reply)
            widget.approval_always.connect(self.approval_always)
            widget.answer_requested.connect(
                lambda scope=self.scope: self.answer_requested.emit(scope or ''))
        self.rows.append((kind, widget))
        self.layout.addWidget(widget)
        return widget

    def refresh_live(self, steps):
        """Update only the active reasoning row while text is streaming."""
        if not self.live:
            return
        steps = steps if isinstance(steps, list) else []
        if not steps:
            if self.rows:
                self.set_steps([], live=True)
            return
        last = steps[-1]
        last_kind = last.get('kind') if isinstance(last, dict) else None
        if last_kind not in ('thinking', 'text', 'work', 'aggregate'):
            return
        if len(steps) != len(self.rows):
            self.set_steps(steps, live=True)
            return
        if not self.rows or self.rows[-1][0] != last_kind:
            self.set_steps(steps, live=True)
            return
        key = last.get('key') or f'step:{len(steps) - 1}'
        expanded = key in self.expanded_keys
        if last_kind in ('work', 'aggregate'):
            self.rows[-1][1].update_row(
                last, live=True, expanded=expanded)
            self.content_changed.emit()
            return
        # Transcript rows carry an explicit hidden flag. Visible reasoning
        # opens by default, including while it streams, so unchecking
        # "Hide thinking" is reflected immediately.
        expanded = expanded or last.get('hidden') is False
        self.rows[-1][1].update_step(
            last, live=True, expanded=expanded)
        self.content_changed.emit()

    def finalize(self, steps):
        """Freeze a live trace without rebuilding its rendered rows."""
        self.live = False
        self.interactive = False
        self.set_steps(steps, live=False)

    def set_steps(self, steps, live=False):
        self.live = bool(live)
        steps = steps if isinstance(steps, list) else []
        valid = [(index, step) for index, step in enumerate(steps)
                 if isinstance(step, dict)
                 and step.get('kind') in (
                     'thinking', 'text', 'tools', 'work', 'aggregate')]
        for row_index, (index, step) in enumerate(valid):
            kind = step['kind']
            key = step.get('key') or f'step:{index}'
            if row_index < len(self.rows) and self.rows[row_index][0] != kind:
                self._remove_tail(row_index)
            widget = (self.rows[row_index][1] if row_index < len(self.rows)
                      else self._new_row(row_index, kind, key, row=step))
            expanded = key in self.expanded_keys
            policy_hidden = step.get('hidden')
            if kind in ('work', 'aggregate'):
                widget.update_row(step, live=live, expanded=expanded)
            elif kind == 'thinking':
                # Transcript rows carry an explicit hidden flag. Reasoning the
                # display policy keeps visible starts open, while hidden rows
                # stay collapsed until the reader expands them.
                expanded = expanded or policy_hidden is False
                # Only the newest row can still be reasoning. Passing ``live``
                # to every thinking step made all unfinished CoT rows advance
                # together, including rows the agent had already moved past.
                widget.update_step(step, live=live and row_index == len(valid) - 1,
                                   expanded=expanded)
            elif kind == 'text':
                widget.update_step(step, live=live)
            else:
                events = step.get('events')
                events = [event for event in events if isinstance(event, dict)] \
                    if isinstance(events, list) else []
                hidden = policy_hidden is True
                active = any(event.get('state') in TOOL_ACTIVE_STATES
                             for event in events)
                has_shell = any(event.get('kind') == 'shell'
                                and not event.get('hidden') for event in events)
                if hidden and events and all(
                        event.get('kind') == 'shell' for event in events):
                    count = len(events)
                    label = f"{count} shell command{'s' if count != 1 else ''}"
                else:
                    label = self.tool_label(events)
                # Stepped transcripts expose their display policy through the
                # step's hidden flag. Traces without one (for example the
                # subagent preview) keep the compact active/shell expansion.
                reveal = policy_hidden is False or (
                    policy_hidden is None and (active or has_shell))
                widget.update_step(
                    events, label,
                    expanded=expanded or reveal,
                    live=live, hidden=hidden)
        self._remove_tail(len(valid))
        self.content_changed.emit()

    def show_approval(self, call_id):
        with scroll_repaint_batch(self):
            for kind, widget in self.rows:
                if kind not in ('tools', 'work', 'aggregate'):
                    continue
                show = getattr(widget, 'show_approval', None)
                if callable(show) and show(call_id):
                    return True
        return False
