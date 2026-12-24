"""Model endpoint connection form and dialog."""

import uuid
from copy import deepcopy
from typing import ClassVar
from urllib.parse import urlsplit

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon, provider_icon
from skynet.ui.shared.widgets.components import label, theme_icon_label
from skynet.ui.shared.widgets.confirm_dialog import confirm_action
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown
from skynet.ui.shared.window_chrome import install_window_chrome


class ConnectionForm(QWidget):
    """Endpoint and authentication fields shared by the dialog and settings page."""

    CONNECTION_DEFAULTS: ClassVar[dict[tuple[str, str], tuple[str, str]]] = {
        ("local", "Ollama"): ("http://localhost:11434", "Local Ollama"),
        ("local", "OpenAI-compatible"): ("http://localhost:1234/v1", "Local API"),
        ("remote", "Ollama"): ("https://ollama.com", "Ollama Cloud"),
        ("remote", "OpenAI-compatible"): ("", "Remote API"),
        ("remote", "DeepSeek"): ("https://api.deepseek.com", "DeepSeek"),
        ("remote", "Google Gemini"): (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "Google Gemini",
        ),
        ("remote", "OpenCode API"): ("https://opencode.ai/inference/openai/v1", "OpenCode API"),
        ("local", "OpenCode Local"): ("", "OpenCode Local"),
    }

    def __init__(self, existing=None, parent=None, *, flat=False):
        super().__init__(parent)
        self.existing = None
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(8)
        form_frame = QFrame()
        form_frame.setObjectName("providerForm" if flat else "settingsCard")
        form_shell = QVBoxLayout(form_frame)
        form_shell.setContentsMargins(
            0 if flat else 16, 0 if flat else 14, 0 if flat else 16,
            0 if flat else 14)
        form = QFormLayout()
        form.setVerticalSpacing(14)
        form.setHorizontalSpacing(16)
        self.name = QLineEdit()
        self.location = compact_dropdown(Dropdown())
        self.location.addItem(icon("home", theme_color("text_muted"), 15), "Local", "local")
        self.location.addItem(icon("globe", theme_color("text_muted"), 15), "Remote", "remote")
        self.provider = compact_dropdown(Dropdown())
        for provider in (
            "Ollama",
            "OpenAI-compatible",
            "DeepSeek",
            "Google Gemini",
            "OpenCode API",
            "OpenCode Local",
        ):
            self.provider.addItem(provider_icon(provider, theme_color("text_muted"), 15), provider)
        self.url = QLineEdit()
        self.url.setPlaceholderText("http://localhost:11434")
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText("Optional API key")
        self.allow_insecure_http = QCheckBox("Allow sending this API key over plain HTTP")
        self.allow_insecure_http.setToolTip(
            "Required only for a remote http:// endpoint with an API key. "
            "The connection and key can be read on the network."
        )
        self.allow_insecure_http.setVisible(False)
        self.show_api_key = QCheckBox("Show")
        self.show_api_key.setToolTip("Reveal the stored API key")
        self.show_api_key.toggled.connect(
            lambda visible: self.api_key.setEchoMode(
                QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
            )
        )
        key_row = QWidget()
        key_layout = QHBoxLayout(key_row)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(7)
        key_layout.addWidget(self.api_key, 1)
        key_layout.addWidget(self.show_api_key)
        form.addRow("Location", self.location)
        form.addRow("Connection name", self.name)
        form.addRow("Provider", self.provider)
        form.addRow("Base URL", self.url)
        self.auth_label = QLabel("API key")
        form.addRow(self.auth_label, key_row)
        form.addRow(self.allow_insecure_http)
        form_shell.addLayout(form)
        self.provider_hint = label("", "eventMeta")
        self.provider_hint.setWordWrap(True)
        form_shell.addWidget(self.provider_hint)
        shell.addWidget(form_frame)
        self._preset = (self.location.currentData(), self.provider.currentText())

        self.location.currentIndexChanged.connect(self._location_changed)
        self.provider.currentTextChanged.connect(self._provider_changed)
        self.url.textChanged.connect(self._url_changed)
        self.url.textChanged.connect(self._update_transport_override)
        self.api_key.textChanged.connect(self._update_transport_override)
        self.load(existing)

    def load(self, existing):
        """Populate the fields from an existing profile, or clear them for a new one."""
        self.existing = existing
        fields = (
            self.name,
            self.location,
            self.provider,
            self.url,
            self.api_key,
            self.allow_insecure_http,
            self.show_api_key,
        )
        for field in fields:
            field.blockSignals(True)
        try:
            if existing:
                self.name.setText(existing.get("name", ""))
                self.location.setCurrentIndex(
                    max(0, self.location.findData(existing.get("location", "remote")))
                )
                self.provider.setCurrentText(existing.get("provider", "Ollama"))
                self.url.setText(existing.get("url", ""))
                self.api_key.setText(existing.get("api_key", ""))
                self.allow_insecure_http.setChecked(
                    bool(existing.get("allow_insecure_http", False))
                )
            else:
                self.name.clear()
                self.location.setCurrentIndex(self.location.findData("local"))
                self.provider.setCurrentText("Ollama")
                self.url.clear()
                self.api_key.clear()
                self.allow_insecure_http.setChecked(False)
            self.show_api_key.setChecked(False)
        finally:
            for field in fields:
                field.blockSignals(False)
        self._preset = (self.location.currentData(), self.provider.currentText())
        self._connection_form_changed(update_defaults=existing is None)
        self._update_transport_override()

    def confirm_submit(self, parent):
        """Ask about endpoint/key changes before the values are saved."""
        if self.existing and self.api_key.text().strip() and self._endpoint_changed():
            keep_key = confirm_action(
                parent,
                "Keep the existing API key?",
                "The provider or address changed. Keep the stored API key for this connection?",
                confirm_text="Keep key",
                cancel_text="Clear key",
                icon_name="shield",
            )
            if not keep_key:
                self.api_key.clear()
        if self._uses_insecure_key_transport() and not self.allow_insecure_http.isChecked():
            send_anyway = confirm_action(
                parent,
                "Send API key over plain HTTP?",
                "This connection uses HTTP. The API key and conversation content "
                "would be sent unencrypted and could be read on the network.\n\n"
                "Continue anyway?",
                confirm_text="Send anyway",
                cancel_text="Cancel",
                tone="danger",
                icon_name="alert",
            )
            if not send_anyway:
                return False
            self.allow_insecure_http.setChecked(True)
        return True

    def _location_changed(self, *_args):
        # Moving away from the local default should start a general remote connection.
        provider = self.provider.currentText()
        location = self.location.currentData()
        if (
            location == "remote"
            and provider == "OpenCode Local"
            or location == "remote"
            and self._preset[0] == "local"
            and provider == "Ollama"
        ):
            self.provider.blockSignals(True)
            self.provider.setCurrentText("OpenAI-compatible")
            self.provider.blockSignals(False)
        elif location == "local" and provider in {"DeepSeek", "Google Gemini", "OpenCode API"}:
            self.provider.blockSignals(True)
            self.provider.setCurrentText("Ollama")
            self.provider.blockSignals(False)
        self._connection_form_changed()

    def _provider_changed(self, *_args):
        provider = self.provider.currentText()
        if provider == "OpenCode Local":
            self.location.blockSignals(True)
            self.location.setCurrentIndex(self.location.findData("local"))
            self.location.blockSignals(False)
        elif provider in {"DeepSeek", "Google Gemini", "OpenCode API"}:
            self.location.blockSignals(True)
            self.location.setCurrentIndex(self.location.findData("remote"))
            self.location.blockSignals(False)
        self._connection_form_changed()

    def _url_changed(self, *_args):
        if (
            self.location.currentData() == "local"
            and self.provider.currentText() == "OpenCode Local"
        ):
            enabled = bool(self.url.text().strip())
            self.api_key.setEnabled(enabled)
            self.show_api_key.setEnabled(enabled)
            if not enabled:
                self.show_api_key.setChecked(False)

    def _connection_form_changed(self, update_defaults=True):
        location = self.location.currentData()
        provider = self.provider.currentText()
        old_url, old_name = self.CONNECTION_DEFAULTS.get(self._preset, ("", ""))
        url, suggested_name = self.CONNECTION_DEFAULTS.get((location, provider), ("", "Model API"))
        if update_defaults:
            if not self.url.text().strip() or self.url.text() == old_url:
                self.url.setText(url)
            if not self.name.text().strip() or self.name.text() == old_name:
                self.name.setText(suggested_name)
        self._preset = (location, provider)
        local_ollama = location == "local" and provider == "Ollama"
        local_agent = location == "local" and provider == "OpenCode Local"
        self.url.setEnabled(True)
        self.auth_label.setText("Server password" if local_agent else "API key")
        self.api_key.setAccessibleName("Server password" if local_agent else "API key")
        self.show_api_key.setToolTip(
            "Reveal the server password" if local_agent else "Reveal the stored API key"
        )
        self.url.setPlaceholderText(
            "http://127.0.0.1:4096 (leave blank to discover)"
            if local_agent
            else (url or "https://your-api-host/v1")
        )
        agent_url_set = local_agent and bool(self.url.text().strip())
        self.api_key.setEnabled(not local_ollama and (not local_agent or agent_url_set))
        self.show_api_key.setEnabled(not local_ollama and (not local_agent or agent_url_set))
        if local_ollama or (local_agent and not agent_url_set):
            self.show_api_key.setChecked(False)
            if local_ollama:
                self.api_key.clear()
        placeholders = {
            "Google Gemini": "Gemini API key from Google AI Studio",
            "DeepSeek": "DeepSeek API key",
            "OpenCode API": "OpenCode pay-as-you-go API key",
            "Ollama": "Ollama API key",
        }
        self.api_key.setPlaceholderText(
            "Not used for local Ollama"
            if local_ollama
            else "Optional · automatic for the matching local OpenCode service"
            if local_agent
            else placeholders.get(provider, "API key (if required)")
        )
        hints = {
            "Ollama": "Ollama serves models from its own runtime. Local addresses usually need no API key.",
            "OpenAI-compatible": "Use a base URL that accepts Chat Completions requests, such as http://localhost:1234/v1.",
            "DeepSeek": "DeepSeek uses its hosted Chat Completions API.",
            "Google Gemini": "Google's OpenAI-compatible endpoint supports streaming and function tools.",
            "OpenCode API": "Pay-as-you-go inference. For Go configured in the terminal, use OpenCode Local and select an opencode-go/ model.",
            "OpenCode Local": "Enter the running server’s address. Leave the password blank for passwordless servers or automatic local authentication.",
        }
        self.provider_hint.setText(
            hints.get(provider, "Models are discovered from this endpoint after saving.")
        )
        self._update_transport_override()

    def _uses_insecure_key_transport(self):
        if not self.api_key.text().strip():
            return False
        try:
            parsed = urlsplit(self.url.text().strip())
        except ValueError:
            return False
        if parsed.scheme != "http":
            return False
        host = (parsed.hostname or "").casefold()
        return host not in ("localhost", "127.0.0.1", "::1")

    def _update_transport_override(self):
        insecure = self._uses_insecure_key_transport()
        self.allow_insecure_http.setVisible(insecure)
        if not insecure:
            self.allow_insecure_http.setChecked(False)

    def _endpoint_changed(self):
        return bool(self.existing) and (
            self.existing.get("provider") != self.provider.currentText()
            or self.existing.get("url") != self.url.text().strip()
        )

    def values(self):
        same_endpoint = bool(
            self.existing
            and self.existing.get("provider") == self.provider.currentText()
            and self.existing.get("url") == self.url.text().strip()
        )
        local_agent = (
            self.location.currentData() == "local"
            and self.provider.currentText() == "OpenCode Local"
        )
        agent_url = self.url.text().strip() if local_agent else ""
        preserve_local_agent_key = bool(
            self.existing
            and local_agent
            and not agent_url
            and self.existing.get("provider") == "OpenCode Local"
            and self.existing.get("location") == "local"
            and not self.existing.get("url")
        )
        return {
            "id": self.existing.get("id") if self.existing else str(uuid.uuid4()),
            "location": self.location.currentData(),
            "name": self.name.text().strip(),
            "provider": self.provider.currentText(),
            "url": agent_url if local_agent else self.url.text().strip(),
            "default_model": self.existing.get("default_model", "") if same_endpoint else "",
            "context_length": self.existing.get("context_length", 32768)
            if same_endpoint
            else 32768,
            "model_settings": deepcopy(self.existing.get("model_settings", {}))
            if same_endpoint
            else {},
            "ollama_options": deepcopy(self.existing.get("ollama_options", {}))
            if same_endpoint
            else {},
            "ollama_keep_alive": self.existing.get("ollama_keep_alive") if same_endpoint else None,
            "ollama_server_environment": deepcopy(
                self.existing.get("ollama_server_environment", {})
            )
            if same_endpoint
            else {},
            "selected_model": self.existing.get("selected_model", "") if same_endpoint else "",
            "chat_default_model": self.existing.get("chat_default_model", "")
            if same_endpoint
            else "",
            "models": list(self.existing.get("models", [])) if same_endpoint else [],
            "model_metadata": deepcopy(self.existing.get("model_metadata", {}))
            if same_endpoint
            else {},
            "model_system_messages": deepcopy(self.existing.get("model_system_messages", {}))
            if same_endpoint
            else {},
            "disabled_default_system_messages": deepcopy(
                self.existing.get("disabled_default_system_messages", {})
            )
            if same_endpoint
            else {},
            "api_key": (
                self.existing.get("api_key", "")
                if preserve_local_agent_key
                else ""
                if (
                    (
                        self.location.currentData() == "local"
                        and self.provider.currentText() == "Ollama"
                    )
                    or (local_agent and not agent_url)
                )
                else self.api_key.text()
            ),
            "allow_insecure_http": bool(self.allow_insecure_http.isChecked()),
            "state": "Not checked",
        }


class ConnectionDialog(QDialog):
    def __init__(self, parent=None, existing=None):
        super().__init__(parent)
        self.setObjectName("connectionDialog")
        self.setWindowTitle("Connection settings")
        self.setMinimumWidth(500)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 24)
        root.setSpacing(14)
        heading = QHBoxLayout()
        heading.setSpacing(11)
        mark = theme_icon_label("wifi", 21, "accent", 1.5)
        mark.setObjectName("statIcon")
        mark.setFixedSize(42, 42)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(mark)
        heading_copy = QVBoxLayout()
        heading_copy.setSpacing(1)
        heading_copy.addWidget(
            label(
                "Add a model connection" if existing is None else "Edit connection", "dialogTitle"
            )
        )
        heading_copy.addWidget(label("Local server or hosted API", "eventMeta"))
        heading.addLayout(heading_copy, 1)
        root.addLayout(heading)
        root.addWidget(
            label("Choose the API type, then confirm the address Skynet should call.", muted=True)
        )
        self.form = ConnectionForm(existing, self)
        root.addWidget(self.form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        for button in buttons.buttons():
            button.setIcon(QIcon())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        install_window_chrome(self, auto_size=True)

    def accept(self):
        if self.form.confirm_submit(self):
            super().accept()

    def values(self):
        return self.form.values()
