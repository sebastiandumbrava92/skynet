"""Context-window and token-usage view for the Inspect window."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import model_context_limit
from skynet.ui.inspector.columns import enable_column_resize
from skynet.ui.ports.host_adapters import HostPageActions
from skynet.ui.shared.theme import color, icon
from skynet.ui.shared.widgets.components import copy_with_feedback, label


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _integer(value):
    number = _number(value)
    return int(number) if number is not None and number >= 0 else None


def _prompt_excerpt(messages, assistant_index):
    for index in range(assistant_index - 1, -1, -1):
        message = messages[index]
        if message.get("role") != "user":
            continue
        text = message.get("content")
        text = text if isinstance(text, str) else ""
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        return first[:70] + ("…" if len(first) > 70 else "")
    return ""


class ContextCard(QFrame):
    """One compact number in the context summary strip."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("inspectorContextCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(1)
        self.value = QLabel("—")
        self.value.setObjectName("inspectorSummaryValue")
        self.title = QLabel(title)
        self.title.setObjectName("inspectorSummaryLabel")
        self.hint = QLabel("")
        self.hint.setObjectName("inspectorSummaryHint")
        layout.addWidget(self.value)
        layout.addWidget(self.title)
        layout.addWidget(self.hint)

    def update_value(self, value, hint=""):
        self.value.setText(str(value))
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))


class ContextView(QWidget):
    """Provider-reported and estimated context usage across turns."""

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.actions = HostPageActions(host)
        self.chat = {}
        self.request = None
        self.request_id = None
        self.profile = {}
        self._rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        summary = QHBoxLayout()
        summary.setSpacing(0)
        self.cards = {}
        entries = (
            ("context", "Current context"),
            ("limit", "Model limit"),
            ("peak", "Peak context"),
            ("cost", "Total cost"),
        )
        for index, (key, title) in enumerate(entries):
            card = ContextCard(title)
            if index == len(entries) - 1:
                card.setProperty("last", True)
            summary.addWidget(card, 1)
            self.cards[key] = card
        layout.addLayout(summary)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(8)
        self.meter = QProgressBar()
        self.meter.setObjectName("inspectorContextMeter")
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.meter.setAccessibleName("Context window usage")
        meter_row.addWidget(self.meter, 1)
        self.copy_button = QPushButton("Copy report")
        self.copy_button.setObjectName("quiet")
        self.copy_button.setIcon(icon("copy", color("text_muted"), 14))
        self.copy_button.setAccessibleName("Copy context usage report")
        self.copy_button.clicked.connect(self._copy)
        meter_row.addWidget(self.copy_button)
        layout.addLayout(meter_row)

        self.note = label("", muted=True)
        self.note.setObjectName("inspectContextUsageNote")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        self.table = QTreeWidget()
        self.table.setObjectName("inspectorContextTree")
        self.table.setAccessibleName("Context usage by turn")
        self.table.setColumnCount(7)
        self.table.setHeaderLabels(
            ("Turn", "Context", "Input", "Output", "Cache", "Cost", "Speed"))
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        enable_column_resize(
            self.table, (180, 120, 110, 110, 110, 100, 100), stretch_index=0)
        for column in range(1, 7):
            self.table.headerItem().setTextAlignment(
                column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.table, 1)

    def set_chat(self, chat, request=None, request_id=None, profile=None):
        previous_id = self.chat.get("id")
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        self.profile = profile if isinstance(profile, dict) else {}
        if previous_id != self.chat.get("id"):
            self._rows = []
        self.refresh()

    def update_chat(self, chat, request=None, request_id=None, profile=None):
        self.chat = chat if isinstance(chat, dict) else {}
        self.request = request if isinstance(request, Mapping) else None
        self.request_id = request_id
        if isinstance(profile, dict):
            self.profile = profile
        self.refresh()

    def apply_theme(self):
        self.copy_button.setIcon(icon("copy", color("text_muted"), 14))
        self.refresh()

    def refresh(self):
        self._rows = self._build_rows()
        self._render()

    def search_documents(self):
        documents = []
        for row in self._rows:
            documents.append({
                "tab": "Context",
                "key": row["key"],
                "title": row["label"],
                "detail": (
                    f"Context · {row['context']:,}"
                    if row.get("context") is not None else "Context"),
                "text": " ".join(str(value) for value in (
                    row["label"], row.get("context"), row.get("input"),
                    row.get("output"), row.get("cache"), row.get("cost"),
                    row.get("speed"), row.get("reported"))),
            })
        return documents

    def focus_key(self, key):
        for index in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(index)
            if item.data(0, Qt.ItemDataRole.UserRole) == key:
                self.table.setCurrentItem(item)
                self.table.scrollToItem(item)
                return True
        return False

    def _profile_for_chat(self):
        if self.profile:
            return self.profile
        connection_id = str(self.chat.get("connection_id") or "")
        connections = getattr(self.host, "connections", [])
        return next(
            (item for item in connections if item.get("id") == connection_id),
            {},
        ) if isinstance(connections, list) else {}

    def _model(self):
        model = str(self.chat.get("model") or "")
        if not model and isinstance(self.request, Mapping):
            model = str(self.request.get("model") or "")
        return model

    def _build_rows(self):
        messages = [message for message in self.chat.get("messages") or []
                    if isinstance(message, dict)]
        rows = []
        ordinal = 0
        for index, message in enumerate(messages):
            if message.get("role") != "assistant":
                continue
            # Keep turn numbers aligned with Activity, which numbers every
            # assistant message even when it has no recorded metrics.
            ordinal += 1
            metrics = message.get("metrics")
            metrics = metrics if isinstance(metrics, dict) else {}
            context = _integer(metrics.get("context_tokens"))
            if context is None:
                context = _integer(message.get("context_estimate_tokens"))
            if context is None and not metrics:
                continue
            model = str(message.get("model") or "")
            title = _prompt_excerpt(messages, index) or "Agent turn"
            label_text = f"Turn {ordinal} · {title}"
            if model:
                label_text += f" · {model}"
            rows.append(self._row(
                label_text, metrics, context=context,
                reported=_integer(metrics.get("context_tokens")) is not None,
                live=False))
            rows[-1]["key"] = f"message:{index}"
        if isinstance(self.request, Mapping):
            metrics = self.request.get("metrics")
            metrics = metrics if isinstance(metrics, dict) else {}
            context = _integer(metrics.get("context_tokens"))
            reported = context is not None
            if context is None:
                seed = _integer(self.request.get("context_seed_tokens"))
                observed = _integer(self.request.get("observed_stream_chars"))
                if seed is not None:
                    context = seed + ((observed or 0) + 3) // 4
            if context is not None or metrics:
                ordinal += 1
                model = str(self.request.get("model") or "")
                label_text = "Current turn"
                if model:
                    label_text += f" · {model}"
                rows.append(self._row(
                    label_text, metrics, context=context,
                    reported=reported, live=True))
                rows[-1]["key"] = f"request:{self.request_id}"
        return rows

    @staticmethod
    def _row(label_text, metrics, *, context, reported, live):
        input_tokens = _integer(metrics.get("input_tokens"))
        output_tokens = _integer(metrics.get("output_tokens"))
        cache = sum(
            value for value in (
                _integer(metrics.get("cache_read_tokens")),
                _integer(metrics.get("cache_write_tokens")))
            if value is not None)
        cost = _number(metrics.get("cost_usd"))
        generation = _number(metrics.get("generation_seconds"))
        speed = (
            output_tokens / generation
            if output_tokens and generation and generation > 0 else None)
        return {
            "label": label_text,
            "context": context,
            "reported": bool(reported),
            "live": bool(live),
            "input": input_tokens,
            "output": output_tokens,
            "cache": cache or None,
            "cost": cost,
            "speed": speed,
        }

    def _render(self):
        rows = self._rows
        limit = model_context_limit(self._profile_for_chat(), self._model())
        latest = next((row for row in reversed(rows)
                       if row.get("context") is not None), None)
        context = latest.get("context") if latest else None
        peak = max((row["context"] for row in rows
                    if row.get("context") is not None), default=None)
        cost = sum(row["cost"] for row in rows
                   if row.get("cost") is not None)
        cost_known = any(row.get("cost") is not None for row in rows)
        percent = (
            max(0, min(100, round(context / limit * 100)))
            if context is not None and limit else None)

        self.cards["context"].update_value(
            f"{context:,}" if context is not None else "—",
            ("provider-reported" if latest and latest.get("reported")
             else "estimated") if context is not None else "")
        self.cards["limit"].update_value(
            f"{limit:,}" if limit else "Unknown",
            "configured or discovered" if limit else "no published limit")
        self.cards["peak"].update_value(
            f"{peak:,}" if peak is not None else "—",
            f"{len(rows)} recorded turn{'s' if len(rows) != 1 else ''}"
            if rows else "")
        self.cards["cost"].update_value(
            f"${cost:.4f}" if cost_known else "—",
            "reported by the provider" if cost_known else "")

        if percent is None:
            self.meter.setValue(0)
            self.meter.setProperty("level", "")
        else:
            self.meter.setValue(percent)
            self.meter.setProperty(
                "level", "danger" if percent >= 95 else "warn" if percent >= 80 else "")
        self.meter.style().unpolish(self.meter)
        self.meter.style().polish(self.meter)
        self.meter.setToolTip(
            f"{percent}% of the {limit:,}-token context window used."
            if percent is not None else
            "Context usage is unavailable or the model has no known limit.")
        # The note says no meter is shown when the limit is unknown; keep the
        # empty track out of the layout instead of contradicting it.
        self.meter.setVisible(percent is not None)

        if not rows:
            self.note.setText(
                "No token metrics have been recorded for this chat yet. "
                "Usage appears after the first completed response.")
        elif limit:
            self.note.setText(
                "Context is provider-reported where available and estimated "
                "otherwise. The live row updates as the current turn streams.")
        else:
            self.note.setText(
                "Context is provider-reported where available and estimated "
                "otherwise. This model has no known context limit, so no meter "
                "is shown.")

        scroll = self.table.verticalScrollBar().value()
        current = self.table.currentItem()
        selected_key = (
            current.data(0, Qt.ItemDataRole.UserRole)
            if current is not None else None)
        selected_item = None
        self.table.clear()
        for row in reversed(rows):
            item = QTreeWidgetItem([
                row["label"],
                self._token_text(row.get("context"), suffix=(
                    " live" if row.get("live") else "")),
                self._token_text(row.get("input")),
                self._token_text(row.get("output")),
                self._token_text(row.get("cache")),
                (f"${row['cost']:.4f}"
                 if row.get("cost") is not None else ""),
                (f"{row['speed']:.1f} t/s"
                 if row.get("speed") is not None else ""),
            ])
            item.setToolTip(
                0,
                f"{row['label']}\n"
                f"Context: {'provider-reported' if row.get('reported') else 'estimated'}")
            for column in range(1, 7):
                item.setTextAlignment(
                    column, Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignVCenter)
            item.setData(0, Qt.ItemDataRole.UserRole, row["key"])
            self.table.addTopLevelItem(item)
            if selected_key is not None and row["key"] == selected_key:
                selected_item = item
        if selected_item is not None:
            self.table.setCurrentItem(selected_item)
        self.table.verticalScrollBar().setValue(
            min(scroll, self.table.verticalScrollBar().maximum()))
        self.copy_button.setEnabled(bool(rows))

    @staticmethod
    def _token_text(value, suffix=""):
        return f"{value:,}{suffix}" if value is not None else ""

    def _copy(self):
        if not self._rows:
            return
        limit = model_context_limit(self._profile_for_chat(), self._model())
        lines = ["# Context usage", ""]
        if limit:
            lines.append(f"Model limit: {limit:,} tokens")
            lines.append("")
        lines.append(
            "| Turn | Context | Input | Output | Cache | Cost | Speed |")
        lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for row in self._rows:
            cost = (f"${row['cost']:.4f}"
                    if row.get("cost") is not None else "")
            speed = (f"{row['speed']:.1f} t/s"
                     if row.get("speed") is not None else "")
            lines.append(
                f"| {row['label']} | {self._token_text(row.get('context'))} "
                f"| {self._token_text(row.get('input'))} "
                f"| {self._token_text(row.get('output'))} "
                f"| {self._token_text(row.get('cache'))} "
                f"| {cost} | {speed} |")
        copy_with_feedback("\n".join(lines), self.copy_button)
