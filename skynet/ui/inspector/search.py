"""Cross-tab search dialog for the Inspect window."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from skynet.ui.inspector.columns import enable_column_resize
from skynet.ui.shared.theme import color
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.window_chrome import install_window_chrome


class _MatchHighlightDelegate(QStyledItemDelegate):
    """Draw the Match column with the active query highlighted."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._query = ""

    def set_query(self, query):
        self._query = str(query or "")

    def paint(self, painter, option, index):
        query = self._query.strip()
        if index.column() != 2 or not query:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = str(opt.text or "")
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        if not text or not rect.isValid():
            return
        font_metrics = opt.fontMetrics
        text = font_metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width())
        position = text.casefold().find(query.casefold())
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        base = opt.palette.color(
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        )
        if position < 0:
            painter.save()
            painter.setPen(base)
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            painter.restore()
            return
        end = min(len(text), position + len(query))
        matched = text[position:end]
        highlight = opt.palette.color(QPalette.ColorRole.Highlight)
        if not selected:
            highlight = QColor(color("accent"))
            highlight.setAlpha(90)
        match_text = (
            opt.palette.color(QPalette.ColorRole.HighlightedText)
            if selected
            else opt.palette.color(QPalette.ColorRole.Text)
        )
        x = rect.x()
        y = rect.y() + (rect.height() - font_metrics.height()) // 2
        baseline = y + font_metrics.ascent()
        painter.save()
        painter.setFont(opt.font)
        prefix = text[:position]
        if prefix:
            painter.setPen(base)
            painter.drawText(x, baseline, prefix)
            x += font_metrics.horizontalAdvance(prefix)
        width = font_metrics.horizontalAdvance(matched)
        painter.fillRect(x, y, width, font_metrics.height(), highlight)
        painter.setPen(match_text)
        painter.drawText(x, baseline, matched)
        x += width
        suffix = text[end:]
        if suffix:
            painter.setPen(base)
            painter.drawText(x, baseline, suffix)
        painter.restore()


class InspectorSearchDialog(QDialog):
    """Search every Inspect tab and activate one result."""

    activated = Signal(dict)

    def __init__(self, parent, documents):
        super().__init__(parent)
        self.setObjectName("inspectorSearchDialog")
        self.setWindowTitle("Search Inspect — Skynet")
        self.setMinimumSize(560, 360)
        self.resize(860, 560)
        saved_size = self._settings().get("inspector_search_size")
        if isinstance(saved_size, (list, tuple)) and len(saved_size) == 2:
            try:
                width, height = (int(value) for value in saved_size)
            except (TypeError, ValueError):
                pass
            else:
                if width >= self.minimumWidth() and height >= self.minimumHeight():
                    self.resize(width, height)
        self._documents = [document for document in documents or [] if isinstance(document, dict)]
        self._results = []
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(120)
        self._filter_timer.timeout.connect(self._filter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        install_window_chrome(self)
        title = QLabel("Search Inspect")
        title.setObjectName("inspectorTitle")
        layout.addWidget(title)
        hint = label(
            "Search activity, subagents, execution traces, request inputs, "
            "file changes, and context metrics. Double-click a result to open it.",
            muted=True,
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.search = QLineEdit()
        self.search.setObjectName("inspectorSearchInput")
        self.search.setPlaceholderText("Find a command, path, state, output…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._filter_timer.start())
        self.search.returnPressed.connect(self._activate_current)
        layout.addWidget(self.search)
        self.status = label("", muted=True)
        layout.addWidget(self.status)
        self.results = QTreeWidget()
        self.results.setObjectName("inspectorSearchResults")
        self.results.setAccessibleName("Inspect search results")
        self.results.setColumnCount(3)
        self.results.setHeaderLabels(("Result", "Where", "Match"))
        self.results.setRootIsDecorated(False)
        self.results.setUniformRowHeights(True)
        self.results.setAlternatingRowColors(False)
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        enable_column_resize(self.results, (380, 100, 320), stretch_index=2)
        self._match_delegate = _MatchHighlightDelegate(self.results)
        self.results.setItemDelegateForColumn(2, self._match_delegate)
        self.results.itemDoubleClicked.connect(self._activate)
        self.results.itemActivated.connect(self._activate)
        layout.addWidget(self.results, 1)
        self._filter()
        self.search.setFocus()

    def _settings(self):
        host = getattr(self.parent(), "host", None)
        settings = getattr(host, "settings", {})
        return settings if isinstance(settings, dict) else {}

    def _schedule_save(self):
        host = getattr(self.parent(), "host", None)
        product = getattr(host, "product_feature", None)
        schedule = getattr(product, "schedule_save", None)
        if callable(schedule):
            schedule(500)
            return
        save = getattr(product, "save", None)
        if callable(save):
            save()

    def done(self, result):
        settings = self._settings()
        if settings is not None:
            settings["inspector_search_size"] = [self.width(), self.height()]
            # Session settings bypass the settings service, so persist the
            # dialog size explicitly instead of waiting for an unrelated save.
            self._schedule_save()
        super().done(result)

    def _filter(self):
        query = self.search.text().strip().casefold()
        total = len(self._documents)
        matches = []
        for document in self._documents:
            text = str(document.get("text") or "")
            title = str(document.get("title") or "")
            detail = str(document.get("detail") or "")
            haystack = f"{title}\n{detail}\n{text}".casefold()
            if query and query not in haystack:
                continue
            matches.append((document, text))
            if len(matches) >= 400:
                break
        capped = len(matches) >= 400 and len(matches) < total
        self._results = matches
        self._match_delegate.set_query(query)
        self.results.clear()
        for index, (document, text) in enumerate(matches):
            item = QTreeWidgetItem(
                [
                    str(document.get("title") or "Inspect result"),
                    str(document.get("tab") or ""),
                    self._snippet(text, query),
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setToolTip(0, str(document.get("detail") or ""))
            item.setToolTip(2, text[:4000])
            self.results.addTopLevelItem(item)
        if query:
            text = f"{len(matches)} of {total} items match “{self.search.text().strip()}”."
        else:
            text = f"{total} searchable items."
        if capped:
            text += " Showing the first 400."
        if not query:
            text += " Type to filter; double-click to open."
        self.status.setText(text)
        if matches:
            self.results.setCurrentItem(self.results.topLevelItem(0))
            return
        empty = QTreeWidgetItem(
            [
                f"No matches for “{self.search.text().strip()}”."
                if query
                else "No searchable items yet.",
            ]
        )
        empty.setFlags(Qt.ItemFlag.ItemIsEnabled)
        empty.setFirstColumnSpanned(True)
        self.results.addTopLevelItem(empty)

    @staticmethod
    def _snippet(text, query):
        text = " ".join(str(text or "").split())
        if not query:
            return text[:180] + ("…" if len(text) > 180 else "")
        position = text.casefold().find(query)
        if position < 0:
            return text[:180] + ("…" if len(text) > 180 else "")
        start = max(0, position - 70)
        end = min(len(text), position + len(query) + 90)
        prefix = "…" if start else ""
        suffix = "…" if end < len(text) else ""
        return prefix + text[start:end] + suffix

    def _activate(self, item):
        if item is None:
            return
        index = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or not 0 <= index < len(self._results):
            return
        self.activated.emit(self._results[index][0])
        self.accept()

    def _activate_current(self):
        self._filter_timer.stop()
        self._filter()
        self._activate(self.results.currentItem())
