"""Request timing waterfall for the Inspect window."""

from __future__ import annotations

import time
from collections.abc import Mapping

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import activity_from_event
from skynet.domain.chat_data import (
    thinking_for_message,
    tool_events_for_message,
)
from skynet.ui.inspector.activity_format import _entry_subject_summary
from skynet.ui.inspector.columns import enable_column_resize
from skynet.ui.inspector.formatting import duration_text as _duration_text
from skynet.ui.shared.theme import color
from skynet.ui.shared.widgets.components import label

START_ROLE = Qt.ItemDataRole.UserRole
DURATION_ROLE = Qt.ItemDataRole.UserRole + 1


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class _TimingBarDelegate(QStyledItemDelegate):
    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawPrimitive(
            QStyle.PrimitiveElement.PE_PanelItemViewItem,
            opt, painter, opt.widget)
        total = max(0.001, float(self.view.total or 0))
        start = _number(index.data(START_ROLE)) or 0.0
        duration = _number(index.data(DURATION_ROLE)) or 0.0
        rect = option.rect.adjusted(4, 5, -4, -5)
        if rect.width() <= 0 or rect.height() <= 0:
            return
        x = rect.left() + int(max(0.0, start) / total * rect.width())
        width = max(2, int(max(0.0, duration) / total * rect.width()))
        x = min(x, rect.right())
        width = max(0, min(width, rect.right() - x + 1))
        if width <= 0:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color("accent_alt")))
        painter.drawRoundedRect(QRect(x, rect.top(), width, rect.height()), 3, 3)
        painter.restore()


class TimingWaterfall(QWidget):
    """A compact per-turn timeline of response steps and tool calls."""

    COLUMNS = ("Phase", "Start", "Duration", "Timeline")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.total = 0.0
        self.rows = []
        self._message = None
        self._live = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.note = label("", muted=True)
        self.note.setObjectName("inspectTimingNote")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.tree = QTreeWidget()
        self.tree.setObjectName("inspectorTimingTree")
        self.tree.setAccessibleName("Request timing waterfall")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(self.COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        enable_column_resize(
            self.tree, (260, 110, 120, 420), stretch_index=3)
        self.tree.setItemDelegateForColumn(3, _TimingBarDelegate(self, self.tree))
        layout.addWidget(self.tree, 1)
        self.clear()

    def clear(self, note="No timing data is available for this source."):
        self.total = 0.0
        self.rows = []
        self._message = None
        self._live = False
        self.tree.clear()
        self.note.setText(note)

    def set_data(self, chat, request=None, request_id=None, message_index=None):
        chat = chat if isinstance(chat, dict) else {}
        messages = [message for message in chat.get("messages") or []
                    if isinstance(message, dict)]
        target = None
        live = False
        if (isinstance(message_index, int)
                and not isinstance(message_index, bool)
                and 0 <= message_index < len(messages)):
            target = messages[message_index]
        elif isinstance(request, Mapping) and (
                request.get("execution_steps") or request.get("tool_events")):
            target = request
            live = True
        else:
            for message in reversed(messages):
                if message.get("role") != "assistant":
                    continue
                if (message.get("execution_steps")
                        or message.get("tool_events")
                        or message.get("metrics")):
                    target = message
                    break
        if not isinstance(target, Mapping):
            self.clear()
            return
        self._message = target
        self._live = live
        rows, metrics = self._build_rows(target, live=live)
        if not rows:
            self.clear(
                "No timed steps were recorded for this turn. Completed turns "
                "need execution-step timestamps or a duration metric.")
            return
        origin = min(row["start"] for row in rows)
        limit = max(row["start"] + row["duration"] for row in rows)
        self.total = max(0.001, limit - origin)
        self.rows = rows
        self._render(origin)
        active = sum(
            1 for row in rows
            if row.get("active") and not row["label"].startswith("Turn total"))
        queue_wait = _number(metrics.get("queue_wait_seconds"))
        first_token = _number(metrics.get("first_token_seconds"))
        generation = _number(metrics.get("generation_seconds"))
        tool_seconds = sum(
            row["duration"] for row in rows if row.get("tool"))
        critical = max(
            (row for row in rows if not row["label"].startswith("Turn total")),
            key=lambda row: row["duration"],
            default=None,
        )
        parts = []
        if queue_wait is not None:
            parts.append(f"queue {_duration_text(queue_wait)}")
        if first_token is not None:
            parts.append(f"first token {_duration_text(first_token)}")
        if generation is not None:
            parts.append(f"model {_duration_text(generation)}")
        if tool_seconds:
            parts.append(f"tools {_duration_text(tool_seconds)}")
        parts.append(f"total {_duration_text(self.total)}")
        if critical is not None and critical["duration"] > 0:
            parts.append(
                f"critical {critical['label']} "
                f"({_duration_text(critical['duration'])})")
        self.note.setText(
            " · ".join(parts)
            + (" · live" if live else "")
            + (f" · {active} running" if active else ""))

    def _build_rows(self, message, *, live=False):
        metrics = message.get("metrics")
        metrics = dict(metrics) if isinstance(metrics, dict) else {}
        for key in ("first_token_seconds", "queue_wait_seconds"):
            value = _number(message.get(key))
            if value is not None:
                metrics.setdefault(key, value)
        steps = self._steps(message)
        rows = []
        now = time.time()
        for step in steps:
            if not isinstance(step, dict):
                continue
            kind = step.get("kind")
            started = _number(step.get("started"))
            finished = _number(step.get("finished"))
            if kind in ("thinking", "text"):
                if started is None:
                    continue
                if finished is None:
                    finished = now if live else None
                if finished is None:
                    continue
                rows.append({
                    "label": "Thinking" if kind == "thinking" else "Commentary",
                    "detail": str(step.get("text") or "").strip().splitlines()[0][:120]
                    if str(step.get("text") or "").strip() else "",
                    "start": max(0.0, float(started)),
                    "duration": max(0.0, float(finished) - float(started)),
                    "active": live and step.get("finished") is None,
                })
                continue
            if kind != "tools":
                continue
            for event in step.get("events") or []:
                if not isinstance(event, dict):
                    continue
                entry = activity_from_event(event, turn_key="timing")
                if entry is None or entry.started is None:
                    continue
                end = entry.finished
                if end is None and live:
                    end = now
                if end is None:
                    continue
                rows.append({
                    "label": f"{entry.label} · {_entry_subject_summary(entry)}",
                    "detail": entry.result or entry.state_label,
                    "start": max(0.0, float(entry.started)),
                    "duration": max(0.0, float(end) - float(entry.started)),
                    "active": live and entry.finished is None,
                    "tool": True,
                })
        generation = _number(metrics.get("generation_seconds"))
        elapsed = _number(metrics.get("elapsed_seconds"))
        if rows:
            origin = min(row["start"] for row in rows)
            end = max(row["start"] + row["duration"] for row in rows)
            if elapsed is not None and elapsed > end - origin:
                end = origin + elapsed
            rows.insert(0, {
                "label": "Turn total",
                "detail": "",
                "start": origin,
                "duration": max(0.0, end - origin),
                "active": False,
            })
        elif elapsed is not None:
            rows.append({
                "label": "Turn total",
                "detail": "",
                "start": 0.0,
                "duration": max(0.0, elapsed),
                "active": False,
            })
        elif generation is not None:
            rows.append({
                "label": "Model generation",
                "detail": "",
                "start": 0.0,
                "duration": max(0.0, generation),
                "active": False,
            })
        return rows, metrics

    @staticmethod
    def _steps(message):
        steps = message.get("execution_steps")
        if isinstance(steps, list) and steps:
            return [step for step in steps if isinstance(step, dict)]
        legacy = []
        thinking = thinking_for_message(message)
        if thinking:
            legacy.append({"kind": "thinking", "text": thinking})
        events = [event for event in tool_events_for_message(message)
                  if isinstance(event, dict)]
        if events:
            legacy.append({"kind": "tools", "events": events})
        return legacy

    def _render(self, origin):
        self.tree.clear()
        ordered = sorted(
            enumerate(self.rows),
            key=lambda pair: (pair[1]["start"], pair[0]),
        )
        for _index, row in ordered:
            start = max(0.0, row["start"] - origin)
            item = QTreeWidgetItem([
                row["label"],
                f"+{_duration_text(start)}" if start else "0 ms",
                _duration_text(row["duration"]),
                "",
            ])
            item.setData(3, START_ROLE, start)
            item.setData(3, DURATION_ROLE, row["duration"])
            item.setToolTip(0, "\n".join(filter(None, (
                row["label"], row.get("detail"), "running" if row.get("active") else ""))))
            if row.get("active"):
                item.setIcon(0, self._icon("clock", "info"))
            elif row["label"].startswith("Turn total"):
                item.setIcon(0, self._icon("clock", "text_muted"))
            self.tree.addTopLevelItem(item)

    @staticmethod
    def _icon(name, tint):
        from skynet.ui.shared.theme import icon
        return icon(name, color(tint), 12)

    def copy_text(self):
        if not self.rows:
            return ""
        lines = [
            "| Phase | Start | Duration |",
            "| --- | ---: | ---: |",
        ]
        origin = min(row["start"] for row in self.rows)
        for row in sorted(self.rows, key=lambda value: value["start"]):
            start = max(0.0, row["start"] - origin)
            lines.append(
                f"| {row['label']} | {_duration_text(start) or '0 ms'} "
                f"| {_duration_text(row['duration'])} |")
        return "\n".join(lines)

    def search_documents(self):
        if not self.rows:
            return []
        origin = min(row["start"] for row in self.rows)
        documents = []
        for row in self.rows:
            start = max(0.0, row["start"] - origin)
            documents.append({
                "tab": "Request",
                "key": "timing",
                "title": row["label"],
                "detail": "Timing · " + (row.get("detail") or ""),
                "text": " ".join(str(value) for value in (
                    row["label"], row.get("detail") or "",
                    _duration_text(start), _duration_text(row["duration"]))),
            })
        return documents
