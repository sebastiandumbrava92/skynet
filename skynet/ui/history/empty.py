"""Empty state for the History page."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon, icon_pixmap
from skynet.ui.shared.widgets.components import label


def build_history_empty(owner, layout):
    """Build the empty state and attach it to *owner*."""
    owner.history_empty = QFrame()
    owner.history_empty.setObjectName("historyEmpty")
    empty_layout = QVBoxLayout(owner.history_empty)
    empty_layout.setContentsMargins(24, 36, 24, 36)
    empty_layout.setSpacing(8)
    empty_layout.addStretch(1)
    empty_icon = QLabel()
    empty_icon.setObjectName("statIcon")
    empty_icon.setFixedSize(54, 54)
    empty_icon.setPixmap(icon_pixmap("history", 25, theme_color("accent"), 1.5))
    empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
    empty_layout.addWidget(empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
    owner.history_empty_title = label("No conversations yet", "sectionTitle")
    owner.history_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    empty_layout.addWidget(owner.history_empty_title)
    owner.history_empty_note = label("Start a chat and it will be saved here.", muted=True)
    owner.history_empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
    empty_layout.addWidget(owner.history_empty_note)
    empty_action = QPushButton("Start a new chat")
    empty_action.setObjectName("primary")
    empty_action.setIcon(icon("plus", theme_color("accent_text"), 14))
    empty_action.setIconSize(QSize(14, 14))
    empty_action.clicked.connect(owner._history_empty_action_clicked)
    owner.history_empty_action = empty_action
    empty_layout.addWidget(empty_action, 0, Qt.AlignmentFlag.AlignHCenter)
    empty_layout.addStretch(1)
    owner.history_empty.hide()
    layout.addWidget(owner.history_empty, 1)
