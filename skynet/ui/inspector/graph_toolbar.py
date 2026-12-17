"""Graph toolbar, search box, and turn-row construction."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


def button(view, text, callback):
        button = QPushButton(text, view)
        button.setObjectName("quiet")
        button.clicked.connect(callback)
        return button



def build_toolbar(view, layout):
        view._toolbar_widget = QWidget(view)
        toolbar_layout = QVBoxLayout(view._toolbar_widget)
        toolbar_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_layout.setSpacing(6)
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(6)
        view.depth_button = view._button(
            "Depth: Overview", view._cycle_depth)
        view.fit_button = view._button("Fit all", view._fit)
        view.fit_turn_button = view._button(
            "Fit turn", lambda: view._fit_turn())
        view.tidy_button = view._button("Tidy", view._tidy)
        view.expand_button = view._button("Expand all", view._expand_all)
        view.expand_button.setToolTip(
            "Expand every file revision stack and action group")
        view.collapse_button = view._button("Collapse all", view._collapse_all)
        view.collapse_button.setToolTip(
            "Collapse every file revision stack and action group")
        view.follow_button = QPushButton("Follow live", view)
        view.follow_button.setObjectName("quiet")
        view.follow_button.setCheckable(True)
        view.follow_button.setToolTip(
            "Keep the newest turn fitted while the conversation streams")
        view.follow_button.setAccessibleName("Follow the live turn")
        view.follow_button.toggled.connect(view._set_follow_live)
        # Search lives beside the other view controls and drops its field open
        # on demand. It must not reserve a permanent header row of its own.
        view.search_button = QPushButton("Search", view)
        view.search_button.setObjectName("quiet")
        view.search_button.setCheckable(True)
        view.search_button.setToolTip("Search graph nodes (Ctrl+F)")
        view.search_button.setAccessibleName("Search graph nodes")
        view.search_button.toggled.connect(view._set_search_visible)
        view.details_button = QPushButton("Details", view)
        view.details_button.setObjectName("quiet")
        view.details_button.setCheckable(True)
        view.details_button.setToolTip("Toggle the in-place node detail drawer")
        view.details_button.setAccessibleName("Toggle node detail drawer")
        view.details_button.toggled.connect(view._set_drawer_visible)
        for widget in (
            view.depth_button,
            view.fit_button,
            view.fit_turn_button,
            view.tidy_button,
            view.expand_button,
            view.collapse_button,
            view.follow_button,
            view.search_button,
            view.details_button,
        ):
            controls.addWidget(widget)
        controls.addStretch(1)
        view.altitude_label = QLabel("", view._toolbar_widget)
        view.altitude_label.setObjectName("inspectorAltitude")
        view.altitude_label.setTextFormat(Qt.TextFormat.RichText)
        view.altitude_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        view.altitude_label.linkActivated.connect(view._altitude_link_clicked)
        view.altitude_label.setAccessibleName("Graph altitude breadcrumb")
        view.altitude_label.setAccessibleDescription(
            "Click a step to navigate the conversation graph.")
        view.altitude_label.setToolTip(
            "Breadcrumb: click a step to navigate the conversation graph.")
        controls.addWidget(view.altitude_label)
        view.impact_button = QPushButton("", view._toolbar_widget)
        view.impact_button.setObjectName("filterChip")
        view.impact_button.setToolTip("Click to clear file impact highlighting")
        view.impact_button.setAccessibleName("Clear file impact filter")
        view.impact_button.clicked.connect(view.clear_file_impact)
        view.impact_button.hide()
        controls.addWidget(view.impact_button)
        toolbar_layout.addLayout(controls)

        view._build_search_box(toolbar_layout)
        layout.addWidget(view._toolbar_widget)
        view._update_depth_button()
        view.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), view)
        view.search_shortcut.activated.connect(view._open_search)
        view.search_escape = QShortcut(
            QKeySequence(Qt.Key.Key_Escape), view.search_edit)
        view.search_escape.activated.connect(view._close_search)


def build_search_box(view, toolbar_layout):
        # The history scope is only meaningful while searching: it decides
        # whether older turns are available to the query. Keeping it inside the
        # search reveal avoids a permanent second header row.
        view.search_box = QWidget(view._toolbar_widget)
        search_row = QHBoxLayout(view.search_box)
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(6)
        view.scope_combo = QComboBox(view.search_box)
        view.scope_combo.setObjectName("inspectorGraphScope")
        view.scope_combo.addItem("Recent 300 messages", 300)
        view.scope_combo.addItem("All history", 0)
        view.scope_combo.setToolTip(
            "Limit the graph build to recent history so paged conversations "
            "never materialize their full transcript on the UI thread.")
        view.scope_combo.setAccessibleName("Graph history scope")
        view.scope_combo.currentIndexChanged.connect(view._scope_changed)
        search_row.addWidget(view.scope_combo)
        view.search_edit = QLineEdit(view.search_box)
        view.search_edit.setObjectName("inspectorGraphSearch")
        view.search_edit.setPlaceholderText("Search graph…")
        view.search_edit.setClearButtonEnabled(True)
        view.search_edit.setAccessibleName("Search graph nodes")
        view.search_edit.setToolTip(
            "Dim nodes that do not match. Press Enter to center the first "
            "visible match. Press Escape to close.")
        view.search_edit.setMinimumWidth(240)
        view.search_edit.setMaximumWidth(420)
        view.search_edit.textChanged.connect(view._search_changed)
        view.search_edit.returnPressed.connect(view._focus_search_match)
        search_row.addWidget(view.search_edit)
        view.search_status = QLabel("", view.search_box)
        view.search_status.setObjectName("inspectorMeta")
        view.search_status.setAccessibleName("Graph search results")
        search_row.addWidget(view.search_status)
        search_row.addStretch(1)
        view.search_box.hide()
        toolbar_layout.addWidget(view.search_box)


def build_turn_row(view, layout):
        view.turn_row = QWidget(view)
        turn_row = QHBoxLayout(view.turn_row)
        turn_row.setContentsMargins(0, 0, 0, 0)
        turn_row.setSpacing(8)
        view.stats_label = QLabel("", view.turn_row)
        view.stats_label.setObjectName("inspectorMeta")
        view.stats_label.setAccessibleName("Graph summary")
        turn_row.addStretch(1)
        turn_row.addWidget(
            view.stats_label, 0, Qt.AlignmentFlag.AlignVCenter)

        view.turn_strip = QScrollArea(view.turn_row)
        view.turn_strip.setObjectName("inspectorGraphTurns")
        view.turn_strip.setWidgetResizable(True)
        view.turn_strip.setFrameShape(QFrame.Shape.NoFrame)
        view.turn_strip.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.turn_strip.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.turn_strip.setFixedHeight(44)
        view.turn_strip.setAccessibleName("Conversation turns")
        view.turn_strip_body = QWidget(view.turn_strip)
        view.turn_strip_layout = QHBoxLayout(view.turn_strip_body)
        view.turn_strip_layout.setContentsMargins(0, 0, 0, 0)
        view.turn_strip_layout.setSpacing(6)
        view.turn_group = QButtonGroup(view)
        view.turn_group.setExclusive(True)
        view.turn_all_button = QPushButton("All turns", view.turn_strip_body)
        view.turn_all_button.setObjectName("graphTurnChip")
        view.turn_all_button.setCheckable(True)
        view.turn_all_button.setChecked(True)
        view.turn_all_button.setToolTip("Show every turn")
        view.turn_all_button.setAccessibleName("Show all turns")
        view.turn_strip_layout.addWidget(view.turn_all_button)
        view.turn_group.addButton(view.turn_all_button, 0)
        view.turn_group.idClicked.connect(view._turn_chip_clicked)
        view.turn_strip_layout.addStretch(1)
        view.turn_strip.setWidget(view.turn_strip_body)
        turn_row.insertWidget(0, view.turn_strip, 1)
        layout.addWidget(view.turn_row)

