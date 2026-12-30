"""Thinking trace row widget."""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QPushButton,
    QVBoxLayout,
)

from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import (
    save_duration,
    set_expand_icon,
)
from skynet.ui.shared.widgets.scroll_repaint import scroll_repaint_batch
from skynet.ui.shared.widgets.stream_buffer import (
    STREAM_FLUSH_MS,
    StreamTextBuffer,
)
from skynet.ui.shared.widgets.trace_row_base import (
    PinnedRowMixin,
    _ReasoningEditor,
)

# Recomputing every glyph rectangle on every streamed delta is quadratic in
# the reasoning length. Keep the reveal's geometry window bounded to the recent
# tail; when text outgrows the window, start a fresh overlay on the new delta.
_REVEAL_WINDOW_CHARS = 600


class ThinkingStep(PinnedRowMixin, QFrame):
    """One collapsible reasoning segment with its elapsed time."""

    expanded_changed = Signal(str, bool)

    def __init__(self, key, step=None, parent=None, expanded=False, motion=None,
                 motion_key=None):
        super().__init__(parent)
        self.key = key
        self.motion = motion
        self.motion_key = motion_key or key
        self._user_toggled = False
        self._setting_checked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.toggle = QPushButton()
        self.toggle.setObjectName('quiet')
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName('Thought')
        self.toggle.setToolTip('Show or hide reasoning')
        self.toggle.setIcon(icon('thinking', color('text_faint'), 14))
        self.toggle.setIconSize(QSize(14, 14))
        set_expand_icon(self.toggle, False)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self._body = None
        self._jump_top_button = None
        self._jump_bottom_button = None
        self._text = ''
        self._rendered_text = None
        self._live = False
        self._reveal_window_start = 0
        self._stream_buffer = StreamTextBuffer()
        self._chunk_timer = QTimer(self)
        self._chunk_timer.setInterval(STREAM_FLUSH_MS)
        self._chunk_timer.timeout.connect(self._flush_pending_text)
        self._height_sync_timer = QTimer(self)
        self._height_sync_timer.setSingleShot(True)
        self._height_sync_timer.setInterval(0)
        self._height_sync_timer.timeout.connect(self._sync_body_height)
        self.toggle.toggled.connect(self._expansion_changed)
        self.update_step(step or {}, expanded=expanded, force=expanded)

    def _pinned_body(self):
        return self._body

    @property
    def body(self):
        """Materialize the reasoning editor only when it is needed."""
        if self._body is None:
            self._body = _ReasoningEditor()
            self._body.setObjectName('thinkingEditor')
            self._body.setReadOnly(True)
            self._body.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard)
            self._body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self._body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._body.hide()
            self._body.document().documentLayout().documentSizeChanged.connect(
                self._sync_body_height)
            self._body.width_changed.connect(self._schedule_body_height_sync)
            self._body.width_changed.connect(self._position_jump_bottom_button)
            self._body.viewport_changed.connect(self._release_motion)
            self._body.verticalScrollBar().valueChanged.connect(
                self._update_jump_bottom_button)
            self._body.verticalScrollBar().rangeChanged.connect(
                self._update_jump_bottom_button)
            self._jump_top_button = QPushButton('Jump to top', self._body)
            self._jump_top_button.setObjectName('jumpPill')
            self._jump_top_button.setIcon(icon('chevron-up', color('text'), 14))
            self._jump_top_button.setIconSize(QSize(14, 14))
            self._jump_top_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._jump_top_button.clicked.connect(self._scroll_to_top)
            self._jump_top_button.hide()
            self._jump_bottom_button = QPushButton('Jump to bottom', self._body)
            self._jump_bottom_button.setObjectName('jumpPill')
            self._jump_bottom_button.setIcon(icon('chevron-down', color('text'), 14))
            self._jump_bottom_button.setIconSize(QSize(14, 14))
            self._jump_bottom_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._jump_bottom_button.clicked.connect(self._scroll_to_bottom)
            self._jump_bottom_button.hide()
            self.layout().addWidget(self._body)
        self._apply_text(self._text)
        self._sync_body_height()
        return self._body

    def _apply_text(self, text):
        if self._body is None or self._rendered_text == text:
            return
        previous = self._rendered_text
        if previous is None or not text.startswith(previous):
            self._release_motion()
        region_start = 0 if previous is None else None
        bar = self._body.verticalScrollBar()
        position = bar.value()
        follow = (position == bar.maximum()
                  and not self._body.textCursor().hasSelection())
        previous = self._rendered_text
        if previous is not None and text.startswith(previous):
            delta = text[len(previous):]
            if delta:
                cursor = self._body.textCursor()
                cursor.movePosition(QTextCursor.MoveOperation.End)
                region_start = cursor.position()
                cursor.insertText(delta)

        else:
            selection = self._body.textCursor()
            anchor, position_in_text = selection.anchor(), selection.position()
            had_selection = selection.hasSelection()
            self._body.setPlainText(text)
            if had_selection:
                cursor = self._body.textCursor()
                cursor.setPosition(min(anchor, self._body.document().characterCount() - 1))
                cursor.setPosition(min(position_in_text, self._body.document().characterCount() - 1),
                                   QTextCursor.MoveMode.KeepAnchor)
                self._body.setTextCursor(cursor)
        self._rendered_text = text
        self._sync_body_height()
        bar.setValue(bar.maximum() if follow else min(position, bar.maximum()))
        # Capture only after reflow and auto-scroll have settled. Scrollbar
        # values are in lines here, rather than the pixel offsets of QTextEdit.
        text_motion_enabled = bool(
            self.motion is not None
            and getattr(getattr(self.motion, "resolved", None), "text_enabled", True)
        )
        if (region_start is not None and self._live and text_motion_enabled
                and self._body.isVisible()):
            end = self._body.document().characterCount() - 1
            region = self._body.append_region(region_start, end)
            if region is not None:
                token = f"thinking:{self.motion_key}"
                all_cells = self._window_cells(region_start, end, token)
                self.motion.append(
                    self._body.viewport(), token,
                    region=region,
                    cells=self._body.append_cells(region_start, end),
                    all_cells=all_cells)

    def _window_cells(self, region_start, end, token):
        """Return cell geometry for the bounded trailing reveal window."""
        window_start = getattr(self, "_reveal_window_start", 0)
        if (window_start < 0 or window_start > end
                or end - window_start > _REVEAL_WINDOW_CHARS):
            candidate = max(0, min(end, region_start))
            if end - candidate > _REVEAL_WINDOW_CHARS:
                self._reveal_window_start = end
                return None
            if window_start and self.motion is not None:
                cancel = getattr(self.motion, "cancel", None)
                if callable(cancel):
                    try:
                        cancel(token)
                    except RuntimeError:
                        pass
            window_start = candidate
        self._reveal_window_start = window_start
        if end - window_start > _REVEAL_WINDOW_CHARS:
            return None
        return self._body.append_cells(window_start, end)

    def _release_motion(self):
        self._reveal_window_start = 0
        if self.motion is not None:
            self.motion.release(f"thinking:{self.motion_key}")

    def _scroll_to_top(self):
        if self._body is None:
            return
        bar = self._body.verticalScrollBar()
        bar.setValue(0)
        self._update_jump_bottom_button()

    def _scroll_to_bottom(self):
        if self._body is None:
            return
        bar = self._body.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._update_jump_bottom_button()

    def _position_jump_bottom_button(self):
        if self._body is None:
            return
        vp = self._body.viewport()
        if self._jump_top_button is not None:
            top_btn = self._jump_top_button
            top_btn.adjustSize()
            top_btn.move(max(8, (vp.width() - top_btn.width()) // 2), 10)
            top_btn.raise_()
        if self._jump_bottom_button is not None:
            btn = self._jump_bottom_button
            btn.adjustSize()
            x = max(8, (vp.width() - btn.width()) // 2)
            y = max(8, self._body.height() - btn.height() - 10)
            btn.move(x, y)
            btn.raise_()

    def _update_jump_bottom_button(self, *_args):
        if self._body is None:
            return
        bar = self._body.verticalScrollBar()
        visible = self._body.isVisible() and bar.maximum() > 0
        if self._jump_top_button is not None:
            if visible and bar.value() > 1:
                self._position_jump_bottom_button()
                self._jump_top_button.show()
            else:
                self._jump_top_button.hide()
        if self._jump_bottom_button is None:
            return
        away_from_bottom = visible and bar.maximum() - bar.value() > 1
        if away_from_bottom:
            self._position_jump_bottom_button()
            self._jump_bottom_button.show()
        else:
            self._jump_bottom_button.hide()

    def _flush_pending_text(self):
        text = self._stream_buffer.take()
        self._chunk_timer.stop()
        if text is None:
            return
        self._text = text
        _ = self.body  # materialize and apply the released chunk

    def _sync_body_height(self, *_args):
        """Grow with the reasoning text, matching shell output's height cap."""
        body = self._body
        if body is None or getattr(self, '_syncing_height', False):
            return
        self._syncing_height = True
        try:
            layout = body.document().documentLayout()
            lines = layout.documentSize().height() if layout is not None else 1
            line_height = body.fontMetrics().lineSpacing()
            margins = body.contentsMargins()
            # ``documentSize`` reports the number of laid-out lines rather than
            # pixels, so convert to a height and leave a few pixels of slack.
            # Without the slack a two-line entry exactly fills the viewport and
            # Qt shows a scrollbar even though the text already fits.
            target = int(lines * line_height + margins.top()
                         + margins.bottom() + 12)
            target = max(52, min(360, target))
            if body.height() != target:
                body.setFixedHeight(target)
            self._position_jump_bottom_button()
            self._update_jump_bottom_button()
        finally:
            self._syncing_height = False

    def _schedule_body_height_sync(self):
        """Coalesce the reflow pass after a width change."""
        if self._body is None or not self._body.isVisible():
            return
        self._sync_body_height()
        self._height_sync_timer.start(0)

    def _show_body(self, expanded):
        body = self._body
        visible = body is not None and not body.isHidden()
        if expanded == visible:
            return
        if expanded:
            self._height_sync_timer.stop()
            # Materialize and measure before the first paint so the row does
            # not open at a stale height and visibly resize a frame later.
            body = self.body
            first_show = not getattr(self, '_body_has_been_shown', False)
            with scroll_repaint_batch(self):
                body.show()
                self._body_has_been_shown = True
                if first_show and self._live and self._text:
                    self._rendered_text = None
                    self._apply_text(self._text)
                # The first layout pass assigns the final reading-column width
                # and reflows the document; the batch exit re-activates the
                # layout chain so the height is measured after that pass.
                if self.layout() is not None:
                    self.layout().activate()
            self._height_sync_timer.start(0)
        else:
            self._height_sync_timer.stop()
            with scroll_repaint_batch(self):
                body.hide()
            self._release_motion()
            self._flush_pending_text()
        self._update_jump_bottom_button()

    def _expansion_changed(self, expanded):
        # Tell the transcript before the body changes height. The chat pauses
        # auto-follow from this signal; doing it afterwards lets the range
        # change schedule a scroll adjustment against a stale follow state.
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

    def update_step(self, step, live=False, expanded=False, force=False):
        text = step.get('text') if isinstance(step, dict) else ''
        text = text if isinstance(text, str) else ''
        self._live = bool(live)
        if not self._live:
            self._release_motion()
        buffered = (live and self.motion is not None
                    and self.motion.resolved.text_enabled
                    and self._body is not None and self._body.isVisible())
        if buffered:
            self._stream_buffer.queue(text)
            if not self._chunk_timer.isActive():
                self._chunk_timer.start()
        else:
            self._chunk_timer.stop()
            self._stream_buffer.clear()
            self._text = text
            # An already-open body does not pass through ``_show_body``'s
            # materialization path below, so push the new text directly.
            if self._body is not None and not self._body.isHidden():
                self._apply_text(text)
        started = step.get('started') if isinstance(step, dict) else None
        finished = step.get('finished') if isinstance(step, dict) else None
        if live and not finished and isinstance(started, (int, float)) and not isinstance(started, bool):
            finished = time.time()
        duration = save_duration({'started': started, 'finished': finished})
        self.toggle.setText('Thought' + (f' · {duration}' if duration else ''))
        self.toggle.setAccessibleName(self.toggle.text())
        self.setVisible(bool(text))
        self.set_expanded(expanded, force=force)
