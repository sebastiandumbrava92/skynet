"""Agent model default system-message card."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QPlainTextEdit

from skynet.ui.shared.widgets.components import label, section_layout


class AgentModelSystemCardMixin:
    def _make_model_system_card(self):
        card = QFrame()
        layout = section_layout(card)
        layout.addWidget(label("Default system message", "sectionTitle"))
        self.agent_model_system_status = label("", muted=True)
        layout.addWidget(self.agent_model_system_status)
        self.model_system_preview = QPlainTextEdit()
        self.model_system_preview.setObjectName("monoEditor")
        self.model_system_preview.setReadOnly(True)
        self.model_system_preview.setMaximumHeight(105)
        self.model_system_preview.setPlaceholderText(
            "No default system message for this model.")
        layout.addWidget(self.model_system_preview)
        self._refresh_agent_model_system_choices()
        return card
