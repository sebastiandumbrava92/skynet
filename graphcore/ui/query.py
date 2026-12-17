"""Cypher query workspace: editor, drawers, and reusable result frames.

The panel is frontend-only: it talks to a
:class:`~graphcore.sources.base.GraphSource`. The source owns projection,
querying, and result conversion; the panel owns the editor, drawers, history,
saved queries, and rendering results on the shared canvas. Optional source
capabilities (``ProjectionSource``, ``SchemaSource``) keep JSON and in-memory
sources usable without a query engine.
"""

from __future__ import annotations

import csv
import json
import re
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from string import Template
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model.store import Workspace
from ..sources.base import GraphSource, ProjectionSource, QueryResult, SchemaSource
from ..sources.relate import graph_signature
from .canvas import CanvasConfig, GraphCanvas
from .presenter import DefaultPresenter

DEFAULT_RESULT_LIMIT = 500
DEFAULT_FRAME_LIMIT = 20
DEFAULT_HISTORY_LIMIT = 100

_PARAM_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_WRITE_RE = re.compile(
    r"\b(CREATE|MERGE|SET|REMOVE|DELETE|DETACH|DROP|INSERT)\b", re.IGNORECASE)


def _is_write_query(expression: str) -> bool:
    """Return whether a Cypher expression contains a write clause.

    Strip comments and quoted literals first so keywords inside string values
    or comments do not count, and match write clauses anywhere in the query
    (not only at the start).
    """
    cleaned: list[str] = []
    index = 0
    length = len(expression)
    while index < length:
        char = expression[index]
        if char in "'\"`":
            quote = char
            index += 1
            while index < length:
                if expression[index] == "\\":
                    index += 2
                    continue
                if expression[index] == quote:
                    index += 1
                    break
                index += 1
            cleaned.append(" ")
            continue
        if expression.startswith("//", index):
            end = expression.find("\n", index)
            index = length if end < 0 else end + 1
            cleaned.append(" ")
            continue
        if expression.startswith("/*", index):
            end = expression.find("*/", index + 2)
            index = length if end < 0 else end + 2
            cleaned.append(" ")
            continue
        cleaned.append(char)
        index += 1
    return bool(_WRITE_RE.search("".join(cleaned)))

_REFERENCE = (
    ("MATCH (n:Node) RETURN n LIMIT 25", "MATCH — match nodes"),
    ("MATCH (a)-[r]->(b) RETURN a, r, b LIMIT 25", "Relationships"),
    ("MATCH (a)-[:LINK*1..3]-(b) RETURN a, b", "Variable-length paths"),
    ("MATCH p = SHORTEST 1 (a)--+(b) RETURN p", "SHORTEST path"),
    ("WHERE EXISTS { MATCH (a)-->(b) }", "EXISTS subquery"),
    ("RETURN n.kind AS kind, count(*) AS n", "Aggregation"),
    ("SEARCH n IN (FULLTEXT INDEX node_search FOR 'text' LIMIT 10)", "Full-text search"),
    ("EXPLAIN MATCH (n) RETURN n", "EXPLAIN — query plan"),
)

_GUIDES = (
    (
        "First query",
        (
            "MATCH (n:Node) RETURN n LIMIT 25",
            ("MATCH (n:Node) RETURN n.kind AS kind, count(*) AS count "
             "ORDER BY count DESC"),
        ),
    ),
    (
        "Explore connections",
        (
            "MATCH (a)-[r]->(b) RETURN a, r, b LIMIT 25",
            "MATCH p=(a)-[*1..3]-(b) RETURN p LIMIT 25",
        ),
    ),
    (
        "Find a node",
        (
            "MATCH (n) WHERE n.label CONTAINS 'a' RETURN n LIMIT 25",
            "MATCH (n) WHERE n.address STARTS WITH '10.' RETURN n LIMIT 25",
        ),
    ),
)


def _parse_param(text: str) -> Any:
    """Parse a parameter value, falling back to a plain string."""
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except (TypeError, ValueError):
        pass
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in "\"'":
        return stripped[1:-1]
    return stripped


def _plan_text(plan: Any) -> str:
    """Render a relate.plan/v1 document as a readable tree."""
    if not plan:
        return "Run EXPLAIN or PROFILE to see the query plan."
    lines: list[str] = []

    def walk(node: Any, depth: int) -> None:
        if not isinstance(node, Mapping):
            lines.append("  " * depth + str(node))
            return
        name = node.get("operator") or node.get("name") or "plan"
        detail = node.get("details")
        lines.append("  " * depth + str(name) + (f" — {detail}" if detail else ""))
        for key in ("children", "inputs", "operators"):
            for child in node.get(key) or ():
                if isinstance(child, Mapping):
                    walk(child, depth + 1)

    walk(plan, 0)
    return "\n".join(lines) or json.dumps(plan, indent=2, default=str)


class ResultFrame(QWidget):
    """One retained query and its result, with table, graph, and plan views."""

    rerun_requested = Signal(str)
    send_to_editor = Signal(str)
    save_requested = Signal(str)
    node_activated = Signal(str)

    def __init__(
        self,
        query: str,
        result: QueryResult,
        *,
        theme: Any,
        presenter: Any,
        result_limit: int = DEFAULT_RESULT_LIMIT,
        node_limit: int = DEFAULT_RESULT_LIMIT,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("queryFrame")
        self.query = query
        self.result = result
        self._theme = theme
        self._presenter = presenter
        self._result_limit = result_limit
        self._node_limit = node_limit
        self._canvas: GraphCanvas | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(5)

        header = QHBoxLayout()
        self.query_edit = QPlainTextEdit(query)
        self.query_edit.setObjectName("queryEditor")
        self.query_edit.setMinimumHeight(48)
        self.query_edit.setMaximumHeight(96)
        header.addWidget(self.query_edit, 1)
        actions = QVBoxLayout()
        rerun = QPushButton("Run")
        rerun.clicked.connect(self._rerun)
        send = QPushButton("Send to editor")
        send.clicked.connect(lambda: self.send_to_editor.emit(
            self.query_edit.toPlainText().strip()))
        save = QPushButton("Save")
        save.clicked.connect(lambda: self.save_requested.emit(
            self.query_edit.toPlainText().strip()))
        collapse = QPushButton("Collapse")
        collapse.setCheckable(True)
        collapse.toggled.connect(self._set_collapsed)
        for button in (rerun, send, save, collapse):
            actions.addWidget(button)
        header.addLayout(actions)
        root.addLayout(header)

        self.body = QWidget()
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.table = QTableWidget(0, 0)
        self.table.setObjectName("queryTable")
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive)
        self.tabs.addTab(self.table, "Table")

        self.graph_tab = QWidget()
        self.graph_layout = QVBoxLayout(self.graph_tab)
        self.graph_layout.setContentsMargins(0, 0, 0, 0)
        self.graph_layout.setSpacing(0)
        self.graph_placeholder = QLabel(
            "Run a query that returns nodes, relationships, or paths.")
        self.graph_placeholder.setObjectName("muted")
        self.graph_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.graph_layout.addWidget(self.graph_placeholder, 1)
        self.tabs.addTab(self.graph_tab, "Graph")

        self.plan_view = QPlainTextEdit()
        self.plan_view.setReadOnly(True)
        self.plan_view.setObjectName("queryPlan")
        self.tabs.addTab(self.plan_view, "Plan")
        self.tabs.setTabEnabled(2, bool(result.plan))
        body_layout.addWidget(self.tabs, 1)

        footer = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        for label, handler in (
            ("CSV", self.export_csv),
            ("JSON", self.export_json),
            ("Image", self.export_graph),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            footer.addWidget(button)
        body_layout.addLayout(footer)
        root.addWidget(self.body, 1)

        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.set_result(result)

    # -- result rendering ------------------------------------------------
    def set_result(self, result: QueryResult) -> None:
        self.result = result
        columns = list(result.columns)
        if not columns and result.rows:
            columns = list(result.rows[0])
        rows = result.rows[:self._result_limit]
        self.table.clear()
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        self.table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column_index, column in enumerate(columns):
                text = _cell_text(row.get(column))
                item = QTableWidgetItem(text)
                if len(text) > 80:
                    item.setToolTip(text)
                self.table.setItem(row_index, column_index, item)
        for column_index in range(len(columns)):
            self.table.resizeColumnToContents(column_index)
            if self.table.columnWidth(column_index) > 320:
                self.table.setColumnWidth(column_index, 320)
        self.tabs.setTabText(0, f"Table ({len(result.rows)})")
        self.plan_view.setPlainText(_plan_text(result.plan))
        self.tabs.setTabEnabled(2, bool(result.plan))
        if result.graph is not None and result.graph.nodes:
            self._show_graph(result.graph)
        else:
            self._clear_graph("This result has no graph to draw.")
        summary = result.message or f"{len(result.rows)} rows"
        if len(result.rows) > self._result_limit:
            summary += f" · showing the first {self._result_limit}"
        self.status.setText(f"{summary} · {result.elapsed_ms:.0f} ms")

    def _show_graph(self, graph: Any) -> None:
        self._clear_graph()
        self.graph_placeholder.hide()
        canvas = GraphCanvas(
            graph, self._presenter, self._theme, parent=self.graph_tab,
            config=CanvasConfig())
        canvas.setMinimumHeight(260)
        canvas.node_selected.connect(self._on_node_selected)
        canvas.node_activated.connect(self.node_activated.emit)
        self.graph_layout.addWidget(canvas, 1)
        self._canvas = canvas
        self.tabs.setTabEnabled(1, True)
        nodes = list(getattr(graph, "nodes", {}).values())
        if len(nodes) > self._node_limit:
            canvas.set_visible_ids({node.id for node in nodes[:self._node_limit]})

    def _clear_graph(self, message: str | None = None) -> None:
        if self._canvas is not None:
            self._canvas.setParent(None)
            self._canvas.deleteLater()
            self._canvas = None
        self.graph_placeholder.setText(
            message or "Run a query that returns nodes, relationships, or paths.")
        self.graph_placeholder.show()
        self.tabs.setTabEnabled(1, bool(message is None))

    def _set_collapsed(self, collapsed: bool) -> None:
        self.body.setVisible(not collapsed)

    def _rerun(self) -> None:
        self.rerun_requested.emit(self.query_edit.toPlainText().strip())

    # -- cross-highlighting ----------------------------------------------
    def _on_table_selection(self) -> None:
        if self._canvas is None:
            return
        items = self.table.selectedItems()
        if not items:
            self._canvas.set_search("")
            return
        self._canvas.set_search(self.table.item(items[0].row(), 0).text())

    def _on_node_selected(self, node_id: str) -> None:
        if not node_id or self.result.graph is None:
            return
        node = self.result.graph.nodes.get(node_id)
        if node is None:
            return
        text = str(getattr(node, "label", "") or "")
        self.table.blockSignals(True)
        try:
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item is not None and item.text() == text:
                    self.table.selectRow(row)
                    break
        finally:
            self.table.blockSignals(False)

    # -- export ----------------------------------------------------------
    def _columns(self) -> list[str]:
        return [self.table.horizontalHeaderItem(i).text()
                for i in range(self.table.columnCount())]

    def _rows(self) -> list[dict[str, str]]:
        columns = self._columns()
        return [
            {column: (self.table.item(row, index).text()
                      if self.table.item(row, index) else "")
             for index, column in enumerate(columns)}
            for row in range(self.table.rowCount())
        ]

    def _save_path(self, suffix: str, caption: str) -> Path | None:
        path, _ = QFileDialog.getSaveFileName(self, caption, "", suffix)
        return Path(path) if path else None

    def export_csv(self) -> None:
        path = self._save_path("CSV (*.csv)", "Export table as CSV")
        if path is None:
            return
        columns = self._columns()
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(self._rows())

    def export_json(self) -> None:
        path = self._save_path("JSON (*.json)", "Export table as JSON")
        if path is None:
            return
        path.write_text(
            json.dumps(self._rows(), indent=2, ensure_ascii=False),
            encoding="utf-8")

    def export_graph(self) -> None:
        if self._canvas is None:
            return
        path = self._save_path(
            "Images (*.png *.svg *.pdf)", "Export graph as image")
        if path is None:
            return
        self._canvas.export_image(path)


class QueryPanel(QWidget):
    """A Cypher editor, drawers, and a stream of reusable result frames."""

    status = Signal(str)
    graph_ready = Signal(object)
    node_activated = Signal(str)

    def __init__(
        self,
        theme: Any,
        *,
        examples: Iterable[str] = (),
        presenter: Any = None,
        workspace: Workspace | None = None,
        guides: Iterable[tuple[str, Iterable[str]]] | None = None,
        reference: Iterable[tuple[str, str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("pageBody")
        self.theme = theme
        self._workspace = workspace
        self._presenter = presenter or DefaultPresenter()
        self._source: GraphSource | None = None
        self._document: Any = None
        self._result: QueryResult | None = None
        self._frames: list[ResultFrame] = []
        self._params: dict[str, Any] = {}
        self._examples = list(examples)
        self._guides = tuple(
            (str(name), tuple(str(step) for step in steps))
            for name, steps in (guides if guides is not None else _GUIDES)
        )
        self._reference = tuple(
            (str(snippet), str(label))
            for snippet, label in (reference if reference is not None else _REFERENCE)
        )
        self._error_text = ""
        self._result_limit = int(self._setting("query_result_limit", DEFAULT_RESULT_LIMIT))
        self._node_limit = int(self._setting("query_node_limit", DEFAULT_RESULT_LIMIT))
        self._read_only = bool(self._setting("query_read_only", True))
        self._history: list[str] = list(self._aux("query_history", []))
        self._favorites: list[dict[str, str]] = list(self._aux("query_favorites", []))

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        title = QLabel("Cypher")
        title.setObjectName("pageTitle")
        toolbar.addWidget(title)
        self.examples = QComboBox()
        self.examples.setFixedWidth(230)
        self.examples.setToolTip("Insert an example query")
        self.examples.currentIndexChanged.connect(self._insert_example)
        toolbar.addWidget(self.examples)
        self.panels_button = QPushButton("Panels")
        self.panels_button.setCheckable(True)
        self.panels_button.toggled.connect(self._toggle_panels)
        toolbar.addWidget(self.panels_button)
        save_button = QPushButton("Save query")
        save_button.clicked.connect(lambda: self._save_query(
            self.editor.toPlainText().strip()))
        toolbar.addWidget(save_button)
        clear_button = QPushButton("Clear results")
        clear_button.clicked.connect(self._clear_frames)
        toolbar.addWidget(clear_button)
        toolbar.addStretch(1)
        self.run_button = QPushButton("Run")
        self.run_button.setObjectName("primary")
        self.run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_button.clicked.connect(self.run)
        toolbar.addWidget(self.run_button)
        root.addLayout(toolbar)

        self.hint = QLabel(
            "Queries run against a disposable projection of the current map. "
            "Ctrl+Enter runs.")
        self.hint.setObjectName("muted")
        root.addWidget(self.hint)

        main = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        editor_split = QSplitter(Qt.Orientation.Vertical)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("queryEditor")
        self.editor.setPlaceholderText(
            "MATCH (n:Node) RETURN n.label AS label LIMIT 25")
        self.editor.setMinimumHeight(120)
        editor_split.addWidget(self.editor)

        self.stream_widget = QWidget()
        self.stream_layout = QVBoxLayout(self.stream_widget)
        self.stream_layout.setContentsMargins(0, 0, 0, 0)
        self.stream_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.stream = QScrollArea()
        self.stream.setWidgetResizable(True)
        self.stream.setWidget(self.stream_widget)
        editor_split.addWidget(self.stream)
        editor_split.setSizes([180, 420])
        left_layout.addWidget(editor_split)
        main.addWidget(left)

        self.drawers = QToolBox()
        self._build_drawers()
        main.addWidget(self.drawers)
        self.drawers.setVisible(False)
        root.addWidget(main, 1)

        self.message = QLabel("")
        self.message.setObjectName("muted")
        self.message.setWordWrap(True)
        root.addWidget(self.message)

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut.activated.connect(self.run)

        self._populate_examples()
        self._populate_history()
        self._populate_favorites()
        self._populate_reference()
        self._populate_guides()
        # Backwards-compatible aliases used by earlier consumers/tests.
        self.table = QTableWidget(0, 0)
        self.tabs = QTabWidget()
        self._canvas: GraphCanvas | None = None
        self._apply_styles()

    # -- visual styling --------------------------------------------------
    def _token(self, key: str, fallback: str) -> str:
        getter = getattr(self.theme, "color", None)
        if callable(getter):
            try:
                value = getter(key)
            except Exception:  # noqa: BLE001 - theme modules vary by app
                value = ""
            if value and value != "#808080":  # generic fallback from a partial theme
                return str(value)
        return fallback

    def _apply_styles(self) -> None:
        """Style the workspace from the active theme's tokens."""
        values = {
            "surface": self._token("surface", "#242424"),
            "surface_alt": self._token("surface_alt", "#1f1f1f"),
            "surface_hover": self._token("surface_hover", "#333333"),
            "border": self._token("border", "#383838"),
            "border_strong": self._token("border_strong", "#484848"),
            "text": self._token("text", "#e8e8e8"),
            "text_muted": self._token("text_muted", "#adadad"),
            "selection": self._token("selection", "#484848"),
            "accent": self._token("accent", "#d7d7d7"),
            "accent_hover": self._token("accent_hover", "#e8e8e8"),
            "accent_text": self._token("accent_text", "#121212"),
            "danger": self._token("danger", "#e0a0a0"),
            "mono": str(getattr(self.theme, "MONO_FONT", "") or "monospace"),
        }
        css = Template("""
        QPlainTextEdit#queryEditor, QPlainTextEdit#queryPlan {
            background: $surface; color: $text;
            border: 1px solid $border; border-radius: 8px;
            padding: 9px 11px;
            font-family: $mono; font-size: 13px;
            selection-background-color: $selection; selection-color: $text;
        }
        QTableWidget#queryTable {
            background: $surface; color: $text;
            alternate-background-color: $surface_alt;
            border: 1px solid $border; border-radius: 8px;
            gridline-color: $border;
            selection-background-color: $selection;
        }
        QHeaderView::section {
            background: $surface_alt; color: $text_muted;
            border: none; border-bottom: 1px solid $border;
            padding: 6px 8px;
        }
        QTableWidget#queryTable::item:hover { background: $surface_hover; }
        QTreeWidget, QListWidget, QSpinBox {
            background: $surface; color: $text;
            border: 1px solid $border; border-radius: 8px; padding: 4px;
        }
        QTreeWidget::item:selected, QListWidget::item:selected {
            background: $selection;
        }
        QToolBox { background: transparent; border: none; }
        QToolBox::tab {
            background: $surface_alt; color: $text_muted;
            border: 1px solid $border; border-radius: 6px;
            padding: 7px 10px; margin: 1px;
        }
        QToolBox::tab:selected { background: $surface; color: $text; }
        QScrollArea { background: transparent; border: none; }
        QWidget#queryFrame {
            background: $surface;
            border: 1px solid $border; border-radius: 10px;
        }
        QPushButton {
            background: $surface_alt; color: $text;
            border: 1px solid $border; border-radius: 7px;
            padding: 6px 11px;
        }
        QPushButton:hover { background: $surface_hover; border-color: $border_strong; }
        QPushButton:pressed { background: $surface; }
        QPushButton#primary {
            background: $accent; color: $accent_text; border: none;
            border-radius: 8px; padding: 8px 15px; font-weight: 600;
        }
        QPushButton#primary:hover { background: $accent_hover; }
        QPushButton:checked { background: $selection; color: $text; }
        QLabel#pageTitle { color: $text; font-size: 15px; font-weight: 600; }
        QLabel#muted { color: $text_muted; }
        QLabel#inlineError { color: $danger; }
        """).safe_substitute(values)
        self.setStyleSheet(css)

    def refresh_theme(self) -> None:
        """Re-apply tokens and canvas themes after an app theme switch."""
        self._apply_styles()
        for frame in self._frames:
            if frame._canvas is not None:
                frame._canvas.refresh_theme()

    # -- settings / persistence ------------------------------------------
    def _setting(self, key: str, default: Any) -> Any:
        if self._workspace is None:
            return default
        return self._workspace.settings.get(key, default)

    def _aux(self, name: str, default: Any) -> Any:
        if self._workspace is None:
            return default
        return self._workspace.load_aux(name, default)

    def _persist_settings(self) -> None:
        if self._workspace is None:
            return
        self._workspace.set_setting("query_result_limit", self._result_limit)
        self._workspace.set_setting("query_node_limit", self._node_limit)
        self._workspace.set_setting("query_read_only", self._read_only)
        self._workspace.save_settings()

    # -- drawer construction ---------------------------------------------
    def _build_drawers(self) -> None:
        schema = QWidget()
        schema_layout = QVBoxLayout(schema)
        self.schema_tree = QTreeWidget()
        self.schema_tree.setHeaderLabels(("Schema",))
        schema_layout.addWidget(self.schema_tree, 1)
        schema_actions = QHBoxLayout()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._refresh_schema)
        show_graph = QPushButton("Show schema graph")
        show_graph.clicked.connect(self._show_schema_graph)
        schema_actions.addWidget(refresh)
        schema_actions.addWidget(show_graph)
        schema_layout.addLayout(schema_actions)
        self.drawers.addItem(schema, "Schema")

        params = QWidget()
        params_layout = QVBoxLayout(params)
        self.param_editor = QPlainTextEdit("{}")
        self.param_editor.setPlaceholderText("JSON object, e.g. {\"kind\": \"host\"}")
        params_layout.addWidget(self.param_editor)
        param_actions = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.clicked.connect(self._apply_params)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self.param_editor.setPlainText("{}"))
        param_actions.addWidget(apply)
        param_actions.addWidget(clear)
        params_layout.addLayout(param_actions)
        self.drawers.addItem(params, "Parameters")

        self.history_list = QListWidget()
        self.history_list.itemDoubleClicked.connect(
            lambda item: self._load_query(self._list_query(item)))
        self.drawers.addItem(self.history_list, "History")

        saved = QWidget()
        saved_layout = QVBoxLayout(saved)
        self.saved_list = QListWidget()
        self.saved_list.itemDoubleClicked.connect(
            lambda item: self._load_query(self._list_query(item)))
        saved_layout.addWidget(self.saved_list, 1)
        save_current = QPushButton("Save current query")
        save_current.clicked.connect(
            lambda: self._save_query(self.editor.toPlainText().strip()))
        saved_layout.addWidget(save_current)
        self.drawers.addItem(saved, "Saved")

        self.reference_list = QListWidget()
        self.reference_list.itemDoubleClicked.connect(self._insert_reference)
        self.drawers.addItem(self.reference_list, "Reference")

        self.guide_list = QListWidget()
        self.guide_list.itemDoubleClicked.connect(self._start_guide)
        self.drawers.addItem(self.guide_list, "Guides")

        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        self.read_only_check = QCheckBox("Read-only (recommended)")
        self.read_only_check.setChecked(self._read_only)
        self.read_only_check.toggled.connect(self._on_settings_changed)
        settings_layout.addWidget(self.read_only_check)
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(10, 10000)
        self.limit_spin.setValue(self._result_limit)
        self.limit_spin.valueChanged.connect(self._on_settings_changed)
        settings_layout.addWidget(QLabel("Result limit"))
        settings_layout.addWidget(self.limit_spin)
        self.node_spin = QSpinBox()
        self.node_spin.setRange(10, 10000)
        self.node_spin.setValue(self._node_limit)
        self.node_spin.valueChanged.connect(self._on_settings_changed)
        settings_layout.addWidget(QLabel("Visualization node limit"))
        settings_layout.addWidget(self.node_spin)
        settings_layout.addStretch(1)
        self.drawers.addItem(settings, "Settings")

    def _toggle_panels(self, visible: bool) -> None:
        self.drawers.setVisible(visible)

    def _populate_examples(self) -> None:
        self.examples.blockSignals(True)
        self.examples.clear()
        self.examples.addItem("Examples…")
        for index, query in enumerate(self._examples, start=1):
            first = query.strip().splitlines()[0]
            self.examples.addItem(f"{index}. {first[:56]}")
        self.examples.blockSignals(False)

    def _insert_example(self, index: int) -> None:
        if index <= 0 or index > len(self._examples):
            return
        self._load_query(self._examples[index - 1].strip())

    def _populate_history(self) -> None:
        self.history_list.clear()
        for query in self._history[-DEFAULT_HISTORY_LIMIT:]:
            item = QListWidgetItem(query.splitlines()[0][:80])
            item.setData(Qt.ItemDataRole.UserRole, query)
            self.history_list.addItem(item)

    def _populate_favorites(self) -> None:
        self.saved_list.clear()
        for entry in self._favorites:
            item = QListWidgetItem(entry.get("name", "query"))
            item.setData(Qt.ItemDataRole.UserRole, entry.get("query", ""))
            self.saved_list.addItem(item)

    def _list_query(self, item: Any) -> str:
        value = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(value, str) and value:
            return value
        return item.text()

    def _populate_reference(self) -> None:
        self.reference_list.clear()
        for snippet, label in self._reference:
            self.reference_list.addItem(label)
        self._reference_items = [snippet for snippet, _ in self._reference]

    def _insert_reference(self, item: Any) -> None:
        index = self.reference_list.row(item)
        snippets = getattr(self, "_reference_items", [])
        if 0 <= index < len(snippets):
            editor_text = self.editor.toPlainText().rstrip()
            self.editor.setPlainText(
                (editor_text + "\n" if editor_text else "") + snippets[index])
            self.editor.setFocus()

    def _populate_guides(self) -> None:
        self.guide_list.clear()
        for name, _steps in self._guides:
            self.guide_list.addItem(name)

    def _start_guide(self, item: Any) -> None:
        index = self.guide_list.row(item)
        if 0 <= index < len(self._guides):
            name, steps = self._guides[index]
            if steps:
                self._load_query(steps[0])
                self._set_message(
                    f"Guide '{name}' loaded. "
                    f"{len(steps)} steps available in the drawer.")
                self._guide_steps = list(steps)

    def _apply_params(self) -> None:
        try:
            value = json.loads(self.param_editor.toPlainText() or "{}")
        except (TypeError, ValueError) as exc:
            self._set_message(f"Parameters must be a JSON object: {exc}", error=True)
            return
        if not isinstance(value, dict):
            self._set_message("Parameters must be a JSON object.", error=True)
            return
        self._params = {str(key): _parse_param(json.dumps(item))
                        for key, item in value.items()}
        self._set_message(f"Set {len(self._params)} parameter(s).")

    def _load_query(self, query: str) -> None:
        self.editor.setPlainText(query)
        self.editor.setFocus()

    def load_query(self, query: str) -> None:
        """Public entry point for command palettes and deep links."""
        self._load_query(query)

    def _save_query(self, query: str) -> None:
        if not query:
            self._set_message("Enter a query before saving.", error=True)
            return
        name = query.strip().splitlines()[0][:60]
        if any(entry.get("name") == name and entry.get("query") == query
               for entry in self._favorites):
            self._set_message("That query is already saved.")
            return
        self._favorites.append({"name": name, "query": query})
        self._write_aux("query_favorites", self._favorites)
        self._populate_favorites()
        self._set_message(f"Saved '{name}'.")

    def _write_aux(self, name: str, value: Any) -> None:
        if self._workspace is not None:
            try:
                self._workspace.save_aux(name, value)
            except Exception as exc:  # noqa: BLE001 - storage errors vary
                self._set_message(f"Could not save: {exc}", error=True)

    def _on_settings_changed(self, _value: Any = None) -> None:
        self._read_only = self.read_only_check.isChecked()
        self._result_limit = int(self.limit_spin.value())
        self._node_limit = int(self.node_spin.value())
        self._persist_settings()

    # -- wiring ----------------------------------------------------------
    def set_source(self, source: GraphSource | None) -> None:
        self._source = source
        if source is not None and getattr(source, "examples", ()):
            self._examples = list(source.examples)
            self._populate_examples()
        if source is None:
            self._set_message("No query source is configured.", error=True)
            self.run_button.setEnabled(False)
        else:
            self.run_button.setEnabled(True)
            hint = (
                " The projection is built when this page opens."
                if isinstance(source, ProjectionSource) else ""
            )
            self._set_message(f"Ready.{hint}")
        self._refresh_schema()

    def set_graph(self, document: Any, *, signature: str | None = None) -> None:
        """Point the panel at a document and prepare the projection."""
        self._document = document
        if self._source is None:
            self._set_message("No query source is configured.", error=True)
            return
        if signature is None and hasattr(document, "to_dict"):
            signature = graph_signature(document)
        if not isinstance(self._source, ProjectionSource):
            self._set_message(f"Ready. {self._row_hint()}".strip())
            self._refresh_schema()
            return
        started = time.perf_counter()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            built = self._source.ensure_projection(document, signature=signature)
        except Exception as exc:  # noqa: BLE001 - engine-specific errors vary by source
            self._set_message(str(exc) or type(exc).__name__, error=True)
            return
        finally:
            QApplication.restoreOverrideCursor()
        elapsed = (time.perf_counter() - started) * 1000
        if built:
            self._set_message(
                f"Query index built in {elapsed:.0f} ms. {self._row_hint()}")
        else:
            self._set_message(f"Query index is up to date. {self._row_hint()}")
        self._refresh_schema()

    def _row_hint(self) -> str:
        if self._document is None:
            return ""
        stats = getattr(self._document, "stats", None)
        if callable(stats):
            values = stats()
            count = values.get(
                "people", values.get("assets", values.get("nodes", 0)))
            return f"{count} nodes in the projection."
        return ""

    # -- schema drawer ---------------------------------------------------
    def _refresh_schema(self) -> None:
        tree = self.schema_tree
        tree.clear()
        source = self._source
        if not isinstance(source, SchemaSource):
            QTreeWidgetItem(tree, ("No schema information for this source",))
            return
        try:
            labels = source.labels()
            types = source.relationship_types()
            keys = source.property_keys()
            indexes = source.indexes()
        except Exception as exc:  # noqa: BLE001 - engine-specific errors vary
            QTreeWidgetItem(tree, (f"Schema unavailable: {exc}",))
            return
        root = QTreeWidgetItem(tree, ("Schema",))
        for label in labels:
            item = QTreeWidgetItem(root, (label,))
            for key in keys[:12]:
                QTreeWidgetItem(item, (key,))
        rels = QTreeWidgetItem(root, (f"Relationships ({len(types)})",))
        for rel in types:
            QTreeWidgetItem(rels, (rel,))
        idx = QTreeWidgetItem(root, (f"Indexes ({len(indexes)})",))
        for index in indexes:
            name = str(index.get("name") or "index")
            kind = str(index.get("type") or "")
            QTreeWidgetItem(idx, (f"{name} ({kind})",))
        tree.expandItem(root)

    def _show_schema_graph(self) -> None:
        source = self._source
        if not isinstance(source, SchemaSource):
            self._set_message("This source has no schema graph.", error=True)
            return
        try:
            graph = source.visualization()
        except Exception as exc:  # noqa: BLE001 - engine-specific errors vary
            self._set_message(str(exc), error=True)
            return
        if graph is None or not graph.nodes:
            self._set_message("The schema graph is empty.", error=True)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Schema")
        dialog.resize(720, 520)
        layout = QVBoxLayout(dialog)
        canvas = GraphCanvas(
            graph, self._presenter, self.theme, parent=dialog,
            config=CanvasConfig())
        layout.addWidget(canvas, 1)
        dialog.exec()

    # -- running ---------------------------------------------------------
    def run(self) -> None:
        expression = self.editor.toPlainText().strip()
        self._execute(expression)

    def _execute(self, expression: str, *, frame: ResultFrame | None = None) -> None:
        if self._source is None:
            self._set_message("No query source is configured.", error=True)
            return
        if not expression:
            self._set_message("Enter a Cypher query first.", error=True)
            return
        missing = [name for name in _PARAM_RE.findall(expression)
                   if name not in self._params]
        if missing:
            self.param_editor.setPlainText(json.dumps(
                {**self._params, **{name: "" for name in missing}}, indent=2))
            self._set_message(
                "Missing parameter(s): " + ", ".join(missing)
                + ". Values have been added to the Parameters drawer.", error=True)
            return
        if self._read_only and _is_write_query(expression):
            self._set_message(
                "Read-only mode: writes to the disposable projection are disabled. "
                "Allow writes in the Settings drawer to run this query.", error=True)
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self._source.query(expression, params=dict(self._params))
        except Exception as exc:  # noqa: BLE001 - engine-specific errors vary by source
            self._set_message(str(exc) or type(exc).__name__, error=True)
            return
        finally:
            QApplication.restoreOverrideCursor()

        if frame is None:
            frame = ResultFrame(
                expression, result, theme=self.theme, presenter=self._presenter,
                result_limit=self._result_limit, node_limit=self._node_limit,
                parent=self.stream_widget)
            frame.rerun_requested.connect(self._rerun_frame)
            frame.send_to_editor.connect(self._load_query)
            frame.save_requested.connect(self._save_query)
            frame.node_activated.connect(self.node_activated.emit)
            self._frames.insert(0, frame)
            self.stream_layout.insertWidget(0, frame)
            while len(self._frames) > DEFAULT_FRAME_LIMIT:
                old = self._frames.pop()
                old.setParent(None)
                old.deleteLater()
        else:
            frame.query = expression
            frame.set_result(result)

        self._result = result
        # Compatibility aliases point at the most recently used frame.
        self.table = frame.table
        self._canvas = frame._canvas
        self.tabs = frame.tabs
        self._remember(expression)
        summary = result.message or f"{len(result.rows)} rows"
        if len(result.rows) > self._result_limit:
            summary += f" · showing the first {self._result_limit}"
        self._set_message(f"{summary} · {result.elapsed_ms:.0f} ms")
        if result.graph is not None and result.graph.nodes:
            self.graph_ready.emit(result.graph)
        self.status.emit(self.message.text())

    def _rerun_frame(self, query: str) -> None:
        sender = self.sender()
        frame = sender if isinstance(sender, ResultFrame) else None
        self._execute(query, frame=frame)

    def _remember(self, query: str) -> None:
        self._history.append(query)
        self._history = self._history[-DEFAULT_HISTORY_LIMIT:]
        self._write_aux("query_history", self._history)
        self._populate_history()

    def _clear_frames(self) -> None:
        for frame in self._frames:
            frame.setParent(None)
            frame.deleteLater()
        self._frames.clear()
        self._result = None
        self._canvas = None

    def _set_message(self, text: str, *, error: bool = False) -> None:
        self._error_text = text if error else ""
        self.message.setText(text)
        self.message.setObjectName("inlineError" if error else "muted")
        style = self.message.style()
        style.unpolish(self.message)
        style.polish(self.message)


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        if "nodes" in value and "relationships" in value:
            return _path_text(value)
        if "labels" in value and "properties" in value:
            return _node_text(value)
        if "type" in value and "start_node" in value:
            return str(value.get("type") or "relationship")
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, (list, tuple)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _node_text(node: Mapping[str, Any]) -> str:
    properties = node.get("properties") or {}
    if isinstance(properties, Mapping):
        for key in ("name", "label", "address", "title", "id"):
            text = properties.get(key)
            if text:
                return str(text)
    return str(node.get("element_id") or "node")


def _path_text(path: Mapping[str, Any]) -> str:
    nodes = {
        node.get("id"): node
        for node in path.get("nodes") or ()
        if isinstance(node, Mapping)
    }
    hops: list[str] = []
    for relationship in path.get("relationships") or ():
        if not isinstance(relationship, Mapping):
            continue
        source = nodes.get(relationship.get("start_node"))
        target = nodes.get(relationship.get("end_node"))
        hops.append(
            f"{_node_text(source) if source else '?'} "
            f"-[{relationship.get('type') or 'LINK'}]-> "
            f"{_node_text(target) if target else '?'}"
        )
    if hops:
        return " → ".join(hops)
    return f"Path ({len(nodes)} nodes)"
