"""Local usage heatmaps for the application statistics dialog."""

from datetime import date, timedelta

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from skynet.providers import format_compact_count, format_cost_usd
from skynet.ui.shared.theme import color

_METRICS = {
    "messages": "Messages",
    "tokens": "Tokens",
    "cost": "Cost",
}
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EMPTY_LEVEL = 0
_LEVEL_ALPHAS = (0.0, 0.24, 0.46, 0.72, 1.0)


def _metric_value(bucket, metric):
    if not isinstance(bucket, dict):
        return 0
    if metric == "tokens":
        value = bucket.get("tokens")
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
    if metric == "cost":
        value = bucket.get("cost_usd")
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
    value = bucket.get("messages")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _level(value, maximum):
    if value <= 0 or maximum <= 0:
        return _EMPTY_LEVEL
    ratio = min(1.0, float(value) / float(maximum))
    return max(1, min(4, int(ratio * 4 + 0.999)))


def _heat_color(level):
    base = QColor(color("surface_raised"))
    hot = QColor(color("success"))
    alpha = _LEVEL_ALPHAS[max(0, min(len(_LEVEL_ALPHAS) - 1, level))]
    return QColor(
        round(base.red() + (hot.red() - base.red()) * alpha),
        round(base.green() + (hot.green() - base.green()) * alpha),
        round(base.blue() + (hot.blue() - base.blue()) * alpha),
    )


def _short_font(widget, delta=-2):
    font = widget.font()
    font.setPointSize(max(7, font.pointSize() + delta))
    return font


def _count_text(value, singular, plural=None):
    value = value if isinstance(value, int) and not isinstance(value, bool) else 0
    return f"{value:,} {singular if value == 1 else (plural or singular + 's')}"


def _bucket_tooltip(bucket, *, context=""):
    messages = bucket.get("messages", 0)
    prompts = bucket.get("prompts", 0)
    turns = bucket.get("turns", 0)
    tokens = bucket.get("tokens", 0)
    cost_reported = bool(bucket.get("cost_reported"))
    cost = bucket.get("cost_usd", 0)
    lines = [context] if context else []
    lines.append(_count_text(messages, "message"))
    if prompts or turns:
        lines.append(f"{_count_text(prompts, 'prompt')} · {_count_text(turns, 'reply', 'replies')}")
    if tokens:
        lines.append(f"{format_compact_count(tokens)} tokens")
    if cost_reported:
        lines.append(format_cost_usd(cost))
    if not messages and not tokens and not cost_reported:
        lines.append("No usage")
    return "\n".join(line for line in lines if line)


class _HeatmapBase(QWidget):
    """Shared metric, color, and hover behavior for usage heatmaps."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.metric_key = "messages"
        self._hover = None
        self._layout_width = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_metric(self, metric):
        metric = metric if metric in _METRICS else "messages"
        if metric != self.metric_key:
            self.metric_key = metric
            self.update()

    def _paint_hover(self, painter, rect):
        if self._hover is None:
            return
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(color("text")), 1.4))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)

    def _show_tooltip(self, event, text):
        QToolTip.showText(event.globalPosition().toPoint(), text, self)

    def leaveEvent(self, event):
        self._hover = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)


class UsageCalendarHeatmap(_HeatmapBase):
    """A GitHub-style calendar of saved usage over the last year."""

    def __init__(self, activity=None, metric="messages", parent=None):
        super().__init__(parent)
        self.metric_key = metric if metric in _METRICS else "messages"
        self._days = []
        self._cells = []
        self._months = []
        self._range_start = date.today() - timedelta(days=370)
        self._range_end = date.today()
        self.setAccessibleName("Daily usage heatmap")
        self.setMinimumHeight(122)
        self.set_activity(activity, metric=self.metric_key)

    def set_activity(self, activity, metric=None):
        if metric is not None:
            self.metric_key = metric if metric in _METRICS else "messages"
        days = activity.get("days") if isinstance(activity, dict) else None
        self._days = [item for item in days if isinstance(item, dict)] if isinstance(days, list) else []
        self._layout_width = -1
        self.update()

    def sizeHint(self):
        return QSize(700, 150)

    def minimumSizeHint(self):
        return QSize(420, 122)

    def _rebuild_layout(self):
        self._cells = []
        self._months = []
        self._layout_width = self.width()
        parsed = []
        for bucket in self._days:
            try:
                day = date.fromisoformat(str(bucket.get("date", "")))
            except (TypeError, ValueError):
                continue
            parsed.append((day, bucket))
        if parsed:
            parsed.sort(key=lambda item: item[0])
            self._range_start = parsed[0][0]
            self._range_end = parsed[-1][0]
        else:
            self._range_end = date.today()
            self._range_start = self._range_end - timedelta(days=370)
        start = self._range_start - timedelta(days=self._range_start.weekday())
        end = self._range_end
        columns = max(1, ((end - start).days // 7) + 1)
        left, top, right = 30.0, 18.0, 2.0
        gap = 3.0
        available = max(1.0, self.width() - left - right)
        cell = max(4.0, min(12.0, (available - gap * (columns - 1)) / columns))
        if cell < 7.0:
            gap = 2.0
        origin_x = left
        origin_y = top
        last_month = None
        last_month_x = -100.0
        for day, bucket in parsed:
            if day < self._range_start:
                continue
            offset = (day - start).days
            column, row = divmod(offset, 7)
            rect = QRectF(origin_x + column * (cell + gap),
                          origin_y + row * (cell + gap), cell, cell)
            self._cells.append((rect, bucket))
            if day.month != last_month:
                x = rect.x()
                if x - last_month_x >= 30:
                    self._months.append((x, day.strftime("%b")))
                    last_month_x = x
                last_month = day.month
        self._cell_size = cell
        self._gap = gap
        self._columns = columns

    def paintEvent(self, _event):
        if self._layout_width != self.width():
            self._rebuild_layout()
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(_short_font(self, -2))
            maximum = max((_metric_value(bucket, self.metric_key) for _, bucket in self._cells),
                          default=0)
            painter.setPen(QColor(color("text_faint")))
            for column, name in enumerate(("Mon", "Wed", "Fri")):
                rect = QRectF(0, 18 + (column * 2) * (self._cell_size + self._gap),
                              26, self._cell_size)
                painter.drawText(rect, Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter, name)
            for x, name in self._months:
                painter.drawText(QRectF(x, 0, 30, 15),
                                 Qt.AlignmentFlag.AlignLeft
                                 | Qt.AlignmentFlag.AlignVCenter, name)
            hover_rect = None
            painter.setPen(Qt.PenStyle.NoPen)
            for rect, bucket in self._cells:
                level = _level(_metric_value(bucket, self.metric_key), maximum)
                painter.setBrush(_heat_color(level))
                painter.drawRoundedRect(rect, 2, 2)
                if bucket is self._hover:
                    hover_rect = rect
            if hover_rect is not None:
                self._paint_hover(painter, hover_rect)
            self._paint_legend(painter)
        finally:
            painter.end()

    def _paint_legend(self, painter):
        painter.setFont(_short_font(self, -2))
        size = max(7.0, min(10.0, self._cell_size))
        x = max(30.0, self.width() - 2 - (5 * (size + 3)) - 68)
        y = self.height() - 18
        painter.setPen(QColor(color("text_faint")))
        painter.drawText(QRectF(x - 30, y - 1, 28, size + 2),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "Less")
        painter.setPen(Qt.PenStyle.NoPen)
        for level in range(5):
            painter.setBrush(_heat_color(level))
            painter.drawRoundedRect(QRectF(x + level * (size + 3), y, size, size), 2, 2)
        painter.setPen(QColor(color("text_faint")))
        painter.drawText(QRectF(x + 5 * (size + 3) + 5, y - 1, 34, size + 2),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "More")

    def _cell_at(self, point):
        if self._layout_width != self.width():
            self._rebuild_layout()
        for rect, bucket in self._cells:
            if rect.contains(point):
                return bucket
        return None

    def mouseMoveEvent(self, event):
        bucket = self._cell_at(event.position())
        if bucket is not self._hover:
            self._hover = bucket
            self.update()
            if bucket is not None:
                try:
                    context = date.fromisoformat(
                        str(bucket.get("date", ""))).strftime("%a, %b %d, %Y")
                except (TypeError, ValueError):
                    context = ""
                self._show_tooltip(event, _bucket_tooltip(bucket, context=context))
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)


class UsageWeekdayHeatmap(_HeatmapBase):
    """A weekday-by-hour view of saved application activity."""

    def __init__(self, activity=None, metric="messages", parent=None):
        super().__init__(parent)
        self.metric_key = metric if metric in _METRICS else "messages"
        self._hours = []
        self._cells = []
        self.setAccessibleName("Weekly usage heatmap")
        self.setMinimumHeight(150)
        self.setMaximumHeight(190)
        self.set_activity(activity, metric=self.metric_key)

    def set_activity(self, activity, metric=None):
        if metric is not None:
            self.metric_key = metric if metric in _METRICS else "messages"
        hours = activity.get("hours") if isinstance(activity, dict) else None
        rows = []
        for row in hours if isinstance(hours, list) else ():
            if not isinstance(row, list):
                continue
            rows.append([item if isinstance(item, dict) else {} for item in row[:24]])
        self._hours = rows[:7]
        self._layout_width = -1
        self.update()

    def sizeHint(self):
        return QSize(700, 164)

    def minimumSizeHint(self):
        return QSize(420, 150)

    def _rebuild_layout(self):
        self._cells = []
        self._layout_width = self.width()
        left, top, right = 34.0, 17.0, 2.0
        gap = 2.0
        available = max(1.0, self.width() - left - right)
        cell = max(4.0, min(26.0, (available - gap * 23) / 24))
        height = max(9.0, min(17.0, self.height() - top - 4 - gap * 6))
        self._cell_size = cell
        self._cell_height = height
        self._gap = gap
        for weekday, row in enumerate(self._hours):
            for hour, bucket in enumerate(row[:24]):
                rect = QRectF(left + hour * (cell + gap),
                              top + weekday * (height + gap), cell, height)
                self._cells.append((rect, bucket, weekday, hour))

    def paintEvent(self, _event):
        if self._layout_width != self.width():
            self._rebuild_layout()
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(_short_font(self, -2))
            maximum = max((_metric_value(bucket, self.metric_key)
                           for _, bucket, _weekday, _hour in self._cells), default=0)
            painter.setPen(QColor(color("text_faint")))
            for hour in (0, 6, 12, 18):
                x = 34.0 + hour * (self._cell_size + self._gap)
                painter.drawText(QRectF(x - 4, 0, 30, 14),
                                 Qt.AlignmentFlag.AlignLeft
                                 | Qt.AlignmentFlag.AlignVCenter, f"{hour:02d}")
            for weekday, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
                y = 17.0 + weekday * (self._cell_height + self._gap)
                painter.drawText(QRectF(0, y, 30, self._cell_height),
                                 Qt.AlignmentFlag.AlignRight
                                 | Qt.AlignmentFlag.AlignVCenter, name)
            hover_rect = None
            painter.setPen(Qt.PenStyle.NoPen)
            for rect, bucket, _weekday, _hour in self._cells:
                level = _level(_metric_value(bucket, self.metric_key), maximum)
                painter.setBrush(_heat_color(level))
                painter.drawRoundedRect(rect, 2, 2)
                if bucket is self._hover:
                    hover_rect = rect
            if hover_rect is not None:
                self._paint_hover(painter, hover_rect)
        finally:
            painter.end()

    def _cell_at(self, point):
        if self._layout_width != self.width():
            self._rebuild_layout()
        for rect, bucket, weekday, hour in self._cells:
            if rect.contains(point):
                return bucket, weekday, hour
        return None

    def mouseMoveEvent(self, event):
        hit = self._cell_at(event.position())
        bucket = hit[0] if hit is not None else None
        if bucket is not self._hover:
            self._hover = bucket
            self.update()
            if bucket is not None:
                _rect, weekday, hour = hit
                context = f"{_WEEKDAYS[weekday]} · {hour:02d}:00"
                self._show_tooltip(event, _bucket_tooltip(bucket, context=context))
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)


# Short aliases for integrations that just want "the usage heatmap".
UsageHeatmap = UsageCalendarHeatmap
