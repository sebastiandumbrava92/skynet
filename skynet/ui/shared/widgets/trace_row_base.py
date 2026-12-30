"""Shared base classes and formatting helpers for trace rows."""

from __future__ import annotations

import math
from collections.abc import Mapping

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import (
    QFrame,
    QPlainTextEdit,
    QVBoxLayout,
)

from skynet.ui.shared.widgets.text_regions import layout_append_cells


class PinnedRowMixin:
    """Contract for rows whose header stays reachable while the body scrolls.

    The chat page clones a row's header into an overlay once the real header
    leaves the viewport. Rows only need to expose the body they currently
    reveal and collapse through their own toggle, so the stored expansion key
    is cleared exactly as if the reader clicked the original header.
    """

    def _pinned_body(self):
        return None

    def pinned_extent(self, target):
        """Return ``(header_bottom, body_bottom)`` in ``target`` coordinates."""
        toggle = getattr(self, 'toggle', None)
        body = self._pinned_body()
        if (toggle is None or body is None or not toggle.isVisible()
                or not toggle.isChecked() or not body.isVisible()):
            return None
        if toggle.height() <= 0 or body.height() <= 0:
            return None
        return (
            toggle.mapTo(target, QPoint(0, toggle.height())).y(),
            body.mapTo(target, QPoint(0, body.height())).y(),
        )

    @staticmethod
    def pinned_children(container):
        """Yield child widgets from a group list or an activity mapping.

        Group bodies expose ``(kind, widget)`` pairs, while tool activity
        bodies keep a ``call_id -> card`` mapping. Both shapes must be walked
        without assuming the tuple layout.
        """
        rows = getattr(container, 'rows', ()) or ()
        if isinstance(rows, Mapping):
            yield from rows.values()
        else:
            for _kind, child in rows:
                yield child

    def pinned_rows(self):
        """Yield this row and its currently materialized descendants."""
        body = self._pinned_body()
        if body is None:
            return
        yield self
        for child in self.pinned_children(body):
            if isinstance(child, PinnedRowMixin):
                yield from child.pinned_rows()

    def collapse_from_pin(self):
        """Collapse through the header so expansion memory stays in sync."""
        self.toggle.setChecked(False)


class TextStep(QFrame):
    """Commentary emitted before another tool round."""

    def __init__(self, step=None, parent=None, *, motion=None, motion_key=None):
        super().__init__(parent)
        from skynet.ui.shared.widgets.markdown import MarkdownView
        self.motion = motion
        self.motion_key = f"commentary:{motion_key or id(self)}"
        self._text = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.body = MarkdownView(self)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setAccessibleName('Agent commentary')
        layout.addWidget(self.body)
        self.update_step(step or {})

    def update_step(self, step, live=False, **_kwargs):
        text = step.get('text') if isinstance(step, dict) else ''
        text = text if isinstance(text, str) else ''
        previous = self._text
        if self.motion is not None and not text.startswith(previous):
            self.motion.release(self.motion_key)
        self.body.setVisible(bool(text))
        self.setVisible(bool(text))
        self.body.set_markdown(text)
        self._text = text
        if live and text != previous and self.motion is not None:
            if getattr(self.body, "_append_rewritten", False):
                self.motion.release(self.motion_key)
            self.motion.append(
                self.body.viewport(), self.motion_key,
                region=self.body.append_region(), cells=self.body.append_cells(),
                all_cells=self.body.cells())



class _ReasoningEditor(QPlainTextEdit):
    """Read-only reasoning view that reports width changes.

    ``ThinkingStep`` picks its height from the number of wrapped lines, so it
    has to know when the available width changes. Relying on
    ``documentSizeChanged`` alone missed the reflow that happens when the
    editor first appears or the reading column resizes, which left the box at
    its old height until the reader collapsed and reopened it.
    """

    width_changed = Signal()
    viewport_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_width = -1

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        if width != self._last_width:
            self._last_width = width
            self.width_changed.emit()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewport_changed.emit()

    def append_region(self, start, end):
        """Map UTF-16 document positions into the scrolled plain-text viewport."""
        region = QRegion()
        block = self.document().findBlock(start)
        clip = self.viewport().rect()
        offset = self.contentOffset()
        while block.isValid() and block.position() < end:
            # QPlainTextEdit uses block-local layouts and a scroll offset;
            # QTextEdit's document coordinates do not apply here.
            bounds = self.blockBoundingGeometry(block).translated(offset)
            if bounds.top() > clip.bottom():
                break
            if bounds.bottom() < clip.top():
                block = block.next()
                continue
            layout = block.layout()
            first = max(0, start - block.position())
            last = min(block.length() - 1, end - block.position())
            origin = bounds.topLeft()
            for index in range(layout.lineCount()):
                line = layout.lineAt(index)
                begin = max(first, line.textStart())
                finish = min(last, line.textStart() + line.textLength())
                if finish <= begin:
                    continue
                for run in line.glyphRuns(begin, finish - begin):
                    rect = run.boundingRect().translated(origin).toAlignedRect()
                    region |= QRegion(rect.adjusted(-1, -1, 1, 2))
            block = block.next()
        region &= QRegion(clip)
        return region if not region.isEmpty() else None

    def append_cells(self, start, end):
        """Map appended UTF-16 positions to per-character viewport cells."""
        cells = []
        block = self.document().findBlock(start)
        clip = self.viewport().rect()
        offset = self.contentOffset()
        while block.isValid() and block.position() < end:
            bounds = self.blockBoundingGeometry(block).translated(offset)
            if bounds.top() > clip.bottom():
                break
            if bounds.bottom() < clip.top():
                block = block.next()
                continue
            first = max(0, start - block.position())
            last = min(block.length() - 1, end - block.position())
            cells.extend(layout_append_cells(block, first, last, bounds.topLeft(), clip))
            block = block.next()
        return cells


def _finite_number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = float(value)
        if math.isfinite(value):
            return value
    return None


def _format_duration(seconds):
    if seconds is None:
        return ''
    total = int(max(0.0, seconds))
    if total < 1:
        return ''
    if total < 60:
        return f'{total}s'
    minutes, seconds = divmod(total, 60)
    if minutes < 60:
        return f'{minutes}m {seconds:02d}s'
    hours, minutes = divmod(minutes, 60)
    return f'{hours}h {minutes}m'


def _duration_words(seconds):
    if seconds is None:
        return ''
    total = int(max(0.0, seconds))
    if total < 1:
        return ''
    if total < 60:
        return f'{total} second' if total == 1 else f'{total} seconds'
    minutes, seconds = divmod(total, 60)
    if minutes < 60:
        text = f'{minutes} minute' if minutes == 1 else f'{minutes} minutes'
        if not seconds:
            return text
        sec_word = 'second' if seconds == 1 else 'seconds'
        return f'{text} {seconds} {sec_word}'
    hours, minutes = divmod(minutes, 60)
    text = f'{hours} hour' if hours == 1 else f'{hours} hours'
    if not minutes:
        return text
    min_word = 'minute' if minutes == 1 else 'minutes'
    return f'{text} {minutes} {min_word}'


def _failure_suffix(row):
    parts = []
    failed = int(row.get('failed') or 0)
    cancelled = int(row.get('cancelled') or 0)
    if failed:
        parts.append(f'{failed} failed')
    if cancelled:
        parts.append(f'{cancelled} cancelled')
    return ''.join(f' · {part}' for part in parts)


GROUP_BODY_INDENT = 16
