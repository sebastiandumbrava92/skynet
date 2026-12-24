"""Skynet model and optimization views."""

import json
import shlex
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.injection import pick
from skynet.settings import OLLAMA_OPTION_SPECS
from skynet.storage import atomic_write_text
from skynet.ui.models.options import ModelOptionsEditor
from skynet.ui.models.state import ModelsState
from skynet.ui.ports.host_adapters import HostPageActions, HostPersistence, HostStatusSink
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon, provider_icon_name
from skynet.ui.shared.widgets.components import (
    ElidedLabel,
    badge,
    card_layout,
    clear_dialog_button_icons,
    label,
    scrollable,
    section_heading,
    set_theme_icon,
    theme_icon_label,
)
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown

MODEL_CARD_BATCH = 20



class ModelsFeature:
    """Explicit model and optimization feature; the window is the host."""

    def __init__(
        self,
        host: ModelsState | None = None,
        *,
        settings=None,
        connections=None,
        selected_connection_id=None,
        persistence=None,
        status=None,
        parent=None,
        actions=None,
    ):
        self._host = host
        self.actions = actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.connections = pick(connections, host, "connections", [])
        self.selected_connection_id = selected_connection_id or (
            lambda: getattr(host, "selected_connection_id", ""))
        self.persistence = persistence or HostPersistence(host)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host
        # Live detail widgets keyed by model_system_key, shared with the agent
        # feature through AgentState/ModelsState.
        self._model_detail_views: dict[str, Any] = {}

    def _make_models_page(self, embedded=False):
        self._embedded_models_page = embedded
        page, layout = self.actions.page_container()
        layout.setSpacing(16)
        if not embedded:
            layout.addWidget(section_heading("Models", "Configure models and choose a chat default."))
        self.models_connection_notice = label("", muted=True)
        layout.addWidget(self.models_connection_notice)
        self.models_connection_notice.setVisible(not embedded)

        toolbar_card = QFrame()
        toolbar_card.setObjectName("providerToolbar")
        toolbar_layout = QVBoxLayout(toolbar_card)
        toolbar_layout.setContentsMargins(0, 0, 0, 12)
        toolbar_layout.setSpacing(10)
        self.model_filter = QLineEdit()
        self.model_filter.setPlaceholderText("Filter models by name or provider…")
        self.model_filter.setClearButtonEnabled(True)
        self.model_filter.addAction(icon("search", theme_color("text_faint"), 15),
                                    QLineEdit.ActionPosition.LeadingPosition)
        self.model_filter.textChanged.connect(self._model_filter_changed)
        self.model_filter.setAccessibleName("Filter models")
        toolbar_layout.addWidget(self.model_filter)
        self.new_chat_model_combo = compact_dropdown(Dropdown())
        self.new_chat_model_combo.setAccessibleName("Default model for new chats")
        self.new_chat_model_combo.currentIndexChanged.connect(self.actions.default_chat_model_changed)
        if not embedded:
            defaults = QHBoxLayout()
            defaults.addWidget(label("Default model for new chats"))
            defaults.addWidget(self.new_chat_model_combo)
            defaults.addStretch(1)
            toolbar_layout.addLayout(defaults)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        refresh_note = ElidedLabel("Discover models.")
        refresh_note.setObjectName("muted")
        refresh_note.setParent(toolbar_card)
        refresh_note.setVisible(not embedded)
        toolbar.addWidget(refresh_note, 1)
        refresh_models = QPushButton("Refresh models")
        refresh_models.setObjectName("quiet")
        refresh_models.setIcon(icon("refresh", theme_color("text_muted"), 14))
        refresh_models.clicked.connect(lambda: self.actions.test_connection(self.settings.get("models_connection_id") or self.selected_connection_id()))
        toolbar.addWidget(refresh_models)
        add_model = QPushButton("Add model")
        add_model.setIcon(icon("plus", theme_color("text_muted"), 14))
        add_model.clicked.connect(self._add_model)
        toolbar.addWidget(add_model)
        toolbar_layout.addLayout(toolbar)
        layout.addWidget(toolbar_card)

        self.model_list = QWidget()
        self.model_list_layout = QVBoxLayout(self.model_list)
        self.model_list_layout.setContentsMargins(0, 0, 0, 0)
        self.model_list_layout.setSpacing(14)
        layout.addWidget(scrollable(self.model_list), 1)
        self.models_page = page
        # Render the model list when the tab is first shown, not while the
        # window is still constructing hidden settings pages.
        self._models_dirty = True
        return page

    def _make_optimization_page(self, embedded=False):
        page, outer = self.actions.page_container()
        if not embedded:
            outer.addWidget(section_heading("Ollama optimization", "Model residency and server performance."))
        self.optimization_connection = compact_dropdown(Dropdown())
        self.optimization_connection.currentIndexChanged.connect(self._optimization_connection_changed)
        outer.addWidget(self.optimization_connection, 0, Qt.AlignmentFlag.AlignLeft)
        self.optimization_connection.setVisible(not embedded)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget()
        tabs.setObjectName("providerPerformanceTabs")
        runtime = QWidget()
        runtime_layout = QVBoxLayout(runtime)
        runtime_layout.setContentsMargins(10, 12, 10, 12)
        runtime_layout.addWidget(label("Model residency", "sectionTitle"))
        runtime_layout.addWidget(label("keep_alive applies to new requests. Server settings apply on the Ollama host.", muted=True))
        sampling = QWidget()
        sampling_layout = QVBoxLayout(sampling)
        sampling_layout.setContentsMargins(10, 12, 10, 12)
        sampling_layout.addWidget(label("Optional overrides; context and model settings live under Models → Configure.", muted=True))
        self.optimization_controls = {}
        for key, title, minimum, maximum, step, default, description, local_only in OLLAMA_OPTION_SPECS:
            frame = QFrame()
            row_layout = card_layout(frame, (12, 9, 12, 9))
            row = QHBoxLayout()
            enabled = QCheckBox(title + (" · local only" if local_only else ""))
            row.addWidget(enabled, 1)
            editor = QSpinBox() if isinstance(minimum, int) else QDoubleSpinBox()
            editor.setRange(minimum, maximum)
            editor.setSingleStep(step)
            editor.setValue(default)
            editor.setMinimumWidth(140)
            editor.setEnabled(False)
            row.addWidget(editor)
            row_layout.addLayout(row)
            row_layout.addWidget(label(description, muted=True))
            enabled.toggled.connect(lambda checked, field=editor: field.setEnabled(checked))
            enabled.toggled.connect(self._optimization_changed)
            editor.valueChanged.connect(self._optimization_changed)
            self.optimization_controls[key] = (enabled, editor, local_only, default)
            sampling_layout.addWidget(frame)
        keep_row = QHBoxLayout()
        keep_row.addWidget(label("keep_alive · keep model loaded"), 1)
        self.optimization_keep_alive = compact_dropdown(Dropdown())
        for title, value in (("Server default", None), ("Unload after response", 0), ("5 minutes", "5m"),
                             ("15 minutes", "15m"), ("30 minutes", "30m"), ("1 hour", "1h"), ("Until server stops", -1)):
            self.optimization_keep_alive.addItem(title, value)
        self.optimization_keep_alive.currentIndexChanged.connect(self._optimization_changed)
        keep_row.addWidget(self.optimization_keep_alive)
        runtime_layout.addLayout(keep_row)
        self._make_ollama_server_controls(runtime_layout)
        sampling_layout.addStretch(1)
        tabs.addTab(runtime, "Runtime && server")
        tabs.addTab(sampling, "Sampling && request options")
        layout.addWidget(tabs)
        reset = QPushButton("Reset overrides for this connection")
        reset.clicked.connect(self._reset_optimization)
        layout.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        outer.addWidget(scrollable(content), 1)
        self._refresh_optimization_connections()
        return page

    def _refresh_optimization_connections(self):
        combo = getattr(self, "optimization_connection", None)
        if combo is None:
            return
        selected = combo.currentData() or self.selected_connection_id()
        combo.blockSignals(True)
        combo.clear()
        for profile in self.connections:
            if profile.get("provider") == "Ollama":
                combo.addItem(f"{profile['name']} · {profile.get('location', 'remote').title()}", profile["id"])
        index = combo.findData(selected)
        combo.setCurrentIndex(index if index >= 0 else (0 if combo.count() else -1))
        combo.setPlaceholderText("Add an Ollama provider in Settings → Providers to configure optimization")
        combo.blockSignals(False)
        self._optimization_connection_changed()

    def _make_ollama_server_controls(self, layout):
        layout.addWidget(label("Ollama server environment", "sectionTitle"))
        layout.addWidget(label("Copy or export these overrides to your Ollama host, then restart it.", muted=True))
        specs = [
            ("OLLAMA_FLASH_ATTENTION", "Flash Attention", [("Enabled", "1"), ("Disabled", "0")], "Unchecked lets Ollama decide."),
            ("OLLAMA_KV_CACHE_TYPE", "KV-cache type", [("f16 · full precision", "f16"), ("q8_0 · 8-bit", "q8_0"), ("q4_0 · 4-bit", "q4_0")], "Lower memory, lower quality. Requires Flash Attention."),
            ("OLLAMA_NUM_PARALLEL", "Parallel requests per model", (1, 64, 1), "More requests use more context memory."),
            ("OLLAMA_MAX_LOADED_MODELS", "Maximum loaded models", (1, 64, 1), "Cap models loaded at once."),
            ("OLLAMA_MAX_QUEUE", "Maximum queued requests", (1, 65536, 512), "Excess requests are rejected."),
            ("OLLAMA_CONTEXT_LENGTH", "Server default context length", (512, 1048576, 32768), "Default when the client sets no limit; per-model wins."),
        ]
        self.optimization_server_controls = {}
        for key, title, choices, description in specs:
            frame = QFrame()
            card = card_layout(frame, (12, 9, 12, 9))
            row = QHBoxLayout()
            enabled = QCheckBox(title)
            enabled.setToolTip(key)
            row.addWidget(enabled, 1)
            if isinstance(choices, list):
                editor = compact_dropdown(Dropdown())
                for name, value in choices:
                    editor.addItem(name, value)
                signal = editor.currentIndexChanged
            else:
                editor = QSpinBox()
                minimum, maximum, initial = choices
                editor.setRange(minimum, maximum)
                editor.setValue(initial)
                editor.setMinimumWidth(160)
                signal = editor.valueChanged
            editor.setEnabled(False)
            enabled.toggled.connect(lambda value, target=editor: target.setEnabled(value))
            enabled.toggled.connect(self._optimization_changed)
            signal.connect(self._optimization_changed)
            self.optimization_server_controls[key] = (enabled, editor)
            row.addWidget(editor)
            card.addLayout(row)
            card.addWidget(label(f"{key} · {description}", muted=True))
            layout.addWidget(frame)
        self.optimization_export_format = compact_dropdown(Dropdown())
        self.optimization_export_format.addItem("Launch command · shell", "shell")
        self.optimization_export_format.addItem("systemd service override", "systemd")
        self.optimization_export_format.addItem("Environment file · Docker / dotenv", "env")
        self.optimization_export_format.currentIndexChanged.connect(self._update_optimization_preview)
        layout.addWidget(self.optimization_export_format, 0, Qt.AlignmentFlag.AlignLeft)
        self.optimization_server_preview = QPlainTextEdit()
        self.optimization_server_preview.setObjectName("monoEditor")
        self.optimization_server_preview.setReadOnly(True)
        self.optimization_server_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.optimization_server_preview.setMinimumHeight(120)
        layout.addWidget(self.optimization_server_preview)
        actions = QHBoxLayout()
        copy = QPushButton("Copy configuration")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self._optimization_server_text()))
        actions.addWidget(copy)
        export = QPushButton("Export configuration…")
        export.clicked.connect(self._export_optimization_server)
        actions.addWidget(export)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addWidget(label("Install with systemctl edit ollama.service, then daemon-reload and restart. For shell launches, stop the server first.", muted=True))

    def _optimization_server_text(self):
        profile = self._optimization_profile()
        if not profile or profile.get("location") != "local":
            return "# Select a local Ollama connection to configure its server.\n"
        environment = {}
        parsed = urlsplit(profile.get("url", "http://localhost:11434"))
        hostname = parsed.hostname or "localhost"
        if ":" in hostname:
            hostname = f"[{hostname}]"
        environment["OLLAMA_HOST"] = f"{hostname}:{parsed.port or 11434}"
        for key, (enabled, editor) in self.optimization_server_controls.items():
            if enabled.isChecked():
                environment[key] = str(editor.currentData() if isinstance(editor, QComboBox) else editor.value())
        output_format = self.optimization_export_format.currentData()
        if output_format == "systemd":
            return "[Service]\n" + "".join("Environment=" + json.dumps(f"{key}={value}".replace("%", "%%")) + "\n" for key, value in environment.items())
        if output_format == "env":
            return "".join(f"{key}={value}\n" for key, value in environment.items())
        return shlex.join(["env", *(f"{key}={value}" for key, value in environment.items()), "ollama", "serve"]) + "\n"

    def _update_optimization_preview(self, *_args):
        self.optimization_server_preview.setPlainText(self._optimization_server_text())

    def _export_optimization_server(self):
        output_format = self.optimization_export_format.currentData()
        name = {"shell": "start-ollama.sh", "systemd": "skynet-ollama.conf", "env": "ollama.env"}[output_format]
        path, _ = QFileDialog.getSaveFileName(self.parent, "Export Ollama server configuration", str(Path.home() / name))
        if path:
            try:
                atomic_write_text(Path(path), self._optimization_server_text())
            except OSError as exc:
                QMessageBox.warning(self.parent, "Export failed", str(exc))

    def _optimization_profile(self):
        connection_id = self.optimization_connection.currentData()
        return next((p for p in self.connections if p["id"] == connection_id), None)

    def _optimization_connection_changed(self, *_args):
        profile = self._optimization_profile()
        local = bool(profile and profile.get("location") == "local")
        options = (profile or {}).get("ollama_options", {})
        for key, (enabled, editor, local_only, default) in self.optimization_controls.items():
            available = bool(profile and (local or not local_only))
            enabled.blockSignals(True)
            editor.blockSignals(True)
            enabled.setEnabled(available)
            enabled.setChecked(key in options)
            editor.setValue(options.get(key, default))
            editor.setEnabled(available and key in options)
            editor.blockSignals(False)
            enabled.blockSignals(False)
        self.optimization_keep_alive.blockSignals(True)
        index = self.optimization_keep_alive.findData((profile or {}).get("ollama_keep_alive"))
        self.optimization_keep_alive.setCurrentIndex(max(0, index))
        self.optimization_keep_alive.setEnabled(local)
        self.optimization_keep_alive.blockSignals(False)
        environment = (profile or {}).get("ollama_server_environment", {})
        for key, (enabled, editor) in self.optimization_server_controls.items():
            enabled.blockSignals(True)
            editor.blockSignals(True)
            enabled.setEnabled(local)
            enabled.setChecked(key in environment)
            if isinstance(editor, QComboBox):
                index = editor.findData(str(environment.get(key, "")))
                editor.setCurrentIndex(max(0, index))
            elif key in environment:
                try:
                    editor.setValue(int(environment[key]))
                except (TypeError, ValueError, OverflowError):
                    enabled.setChecked(False)
            editor.setEnabled(local and key in environment)
            editor.blockSignals(False)
            enabled.blockSignals(False)
        self._update_optimization_preview()

    def _optimization_changed(self, *_args):
        profile = self._optimization_profile()
        if not profile:
            return
        profile["ollama_options"] = {key: editor.value() for key, (enabled, editor, _local, _default)
                                      in self.optimization_controls.items() if enabled.isChecked()}
        profile["ollama_keep_alive"] = self.optimization_keep_alive.currentData()
        if profile.get("location") == "local":
            profile["ollama_server_environment"] = {
                key: str(editor.currentData() if isinstance(editor, QComboBox) else editor.value())
                for key, (enabled, editor) in self.optimization_server_controls.items() if enabled.isChecked()
            }
        self.actions.schedule_save(500)
        self._update_optimization_preview()

    def _reset_optimization(self):
        profile = self._optimization_profile()
        if profile:
            profile["ollama_options"] = {}
            profile.pop("ollama_keep_alive", None)
            profile.pop("ollama_server_environment", None)
            self.persistence.save()
            self._optimization_connection_changed()

    def _model_filter_changed(self, *_args):
        self._render_models()

    def _models_page_visible(self):
        host = self._host
        page = getattr(self, "provider_hub", None) or getattr(self, "models_page", None)
        tabs = getattr(host, "settings_tabs", None)
        if page is None or tabs is None:
            return True
        return bool(host.shell_feature.current_page == "Settings"
                    and tabs.currentWidget() is page)

    def _clear_model_list(self):
        layout = self.model_list_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _render_models(self, force=False):
        if not hasattr(self, "model_list_layout"):
            return
        if not force and not self._models_page_visible():
            self._models_dirty = True
            return
        self._models_dirty = False
        self.actions.refresh_default_chat_models()
        self._model_render_token = getattr(self, "_model_render_token", 0) + 1
        token = self._model_render_token
        self._clear_model_list()
        selected = self.settings.get("models_connection_id", "")
        selected_profile = next((p for p in self.connections if p["id"] == selected), None)
        notice_base = (f"Selected connection: {selected_profile['name']}"
                       if selected_profile else
                       "Add a connection to discover models.")
        query = (self.model_filter.text() if hasattr(self, "model_filter") else "").casefold().strip()
        entries = []
        for profile in self.connections:
            if selected_profile and profile["id"] != selected:
                continue
            profile_match = (query in str(profile.get("name", "")).casefold()
                             or query in str(profile.get("provider", "")).casefold())
            models = list(profile.get("models", []))
            if profile.get("default_model") and profile["default_model"] not in models:
                models.insert(0, profile["default_model"])
            for model in models:
                if query and not profile_match and query not in str(model).casefold():
                    continue
                entries.append((profile, model))
        model_count = len(entries)
        count_text = f"{model_count} model{'s' if model_count != 1 else ''}"
        self.models_connection_notice.setText(
            f"{notice_base} · {count_text} {'shown' if query else 'available'}")
        self._model_render_queue = entries
        self._model_render_query = query
        self._model_render_counts = {}
        for entry_profile, _entry_model in entries:
            profile_id = entry_profile["id"]
            self._model_render_counts[profile_id] = (
                self._model_render_counts.get(profile_id, 0) + 1)
        self._model_render_group_id = None
        self._model_render_group_layout = None
        self._model_render_group_rows_done = 0
        if not entries:
            self._add_empty_model_state(query)
            self.model_list_layout.addStretch(1)
            return
        # Build the first screenful immediately, then keep the GUI responsive
        # while the rest arrives in small batches.
        self._render_model_batch(token, 0)

    def _build_model_group(self, profile, count):
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if not getattr(self, "_embedded_models_page", False):
            head = QHBoxLayout()
            head.setSpacing(8)
            mark = QLabel()
            mark.setFixedSize(16, 16)
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            set_theme_icon(
                mark, provider_icon_name(profile.get("provider", "")),
                14, "text_muted", 1.0)
            head.addWidget(mark)
            head.addWidget(label(profile["name"], "groupTitle"))
            model_word = "model" if count == 1 else "models"
            head.addWidget(label(f"{count} {model_word}", muted=True))
            head.addStretch(1)
            layout.addLayout(head)
        return wrapper, layout

    def _build_model_row(self, profile, model):
        frame = QFrame()
        frame.setObjectName("modelRow")
        row = QVBoxLayout(frame)
        row.setContentsMargins(14, 10, 12, 10)
        row.setSpacing(12)

        main = QVBoxLayout()
        main.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = ElidedLabel(model)
        title.setObjectName("rowTitle")
        title_row.addWidget(title, 1)
        is_default = self.actions.default_chat_model() == (profile["id"], model)
        if is_default:
            title_row.addWidget(badge("New chat default", "accent"))
        main.addLayout(title_row)
        summary = self._model_summary(profile, model)
        if summary:
            summary_label = ElidedLabel(summary)
            summary_label.setObjectName("muted")
            main.addWidget(summary_label)
        row.addLayout(main)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addStretch(1)
        # Visibility is set before the action layout is attached. Own the
        # button now so setVisible(True) cannot create a taskbar window.
        make_default = QPushButton("Make default", frame)
        make_default.setObjectName("quiet")
        make_default.setToolTip("Make this the default model for new chats")
        make_default.setIcon(icon("star", theme_color("text_muted"), 14))
        make_default.setEnabled(not is_default)
        make_default.setVisible(not is_default)
        make_default.clicked.connect(
            lambda checked=False, pid=profile["id"], name=model:
                self.actions.set_default_chat_model(pid, name))
        actions.addWidget(make_default)
        configure = QPushButton("Configure", frame)
        configure.setObjectName("quiet")
        configure.setIcon(icon("sliders", theme_color("text_muted"), 14))
        configure.clicked.connect(
            lambda checked=False, value=profile, model_name=model:
                self._configure_model(value, model_name))
        actions.addWidget(configure)
        choose = QPushButton("Use in this chat", frame)
        choose.setIcon(icon("arrow-right", theme_color("text_muted"), 14))
        choose.clicked.connect(
            lambda checked=False, pid=profile["id"], model_name=model:
                self._select_model(pid, model_name))
        actions.addWidget(choose)
        row.addLayout(actions, 0)

        self.actions.install_context_menu(
            frame, lambda pos, pid=profile["id"], name=model:
                self.actions.model_context_menu(pid, name))
        return frame

    def _render_model_batch(self, token, start):
        if token != getattr(self, "_model_render_token", 0):
            return
        queue = getattr(self, "_model_render_queue", [])
        if not queue:
            return
        if not self._models_page_visible():
            self._models_dirty = True
            self._model_render_queue = []
            return
        batch = queue[start:start + MODEL_CARD_BATCH]
        self.model_list.setUpdatesEnabled(False)
        try:
            for profile, model in batch:
                if profile["id"] != self._model_render_group_id:
                    wrapper, rows = self._build_model_group(
                        profile, self._model_render_counts.get(profile["id"], 1))
                    self.model_list_layout.addWidget(wrapper)
                    self._model_render_group_id = profile["id"]
                    self._model_render_group_layout = rows
                    self._model_render_group_rows_done = 0
                row = self._build_model_row(profile, model)
                last = (self._model_render_group_rows_done + 1
                        >= self._model_render_counts.get(profile["id"], 1))
                row.setProperty("last", bool(last))
                self._model_render_group_layout.addWidget(row)
                self._model_render_group_rows_done += 1
        finally:
            self.model_list.setUpdatesEnabled(True)
        next_index = start + len(batch)
        if next_index < len(queue):
            QTimer.singleShot(0, self.parent, lambda: self._render_model_batch(token, next_index))
        else:
            self._model_render_queue = []
            self.model_list_layout.addStretch(1)

    def _add_empty_model_state(self, query):
        empty = QFrame()
        empty.setObjectName("card")
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(8)
        mark = theme_icon_label("search" if query else "cpu", 22, "accent", 1.5)
        mark.setObjectName("statIcon")
        mark.setFixedSize(48, 48)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        title = label("No matching models" if query else "No models discovered", "sectionTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(title)
        note = label("Try a different name, or clear the filter to see every model."
                     if query else
                     "Add a provider and use Refresh models to load its model list.",
                     muted=True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(note)
        manage = QPushButton("Clear filter" if query else "Manage providers")
        manage.setObjectName("primary")
        manage.setIcon(icon("x" if query else "wifi", theme_color("accent_text"), 14))
        manage.setIconSize(QSize(14, 14))
        if query:
            manage.clicked.connect(self.model_filter.clear)
        else:
            manage.clicked.connect(lambda: self.actions.open_settings_tab("Provider"))
        empty_layout.addWidget(manage, 0, Qt.AlignmentFlag.AlignHCenter)
        self.model_list_layout.addWidget(empty)

    def _add_model(self):
        if not self.connections:
            self.actions.open_settings_tab("Provider")
            return
        dialog = QDialog(self.parent)
        dialog.setWindowTitle("Add model")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        connection = compact_dropdown(Dropdown())
        for profile in self.connections:
            connection.addItem(profile["name"], profile["id"])
        index = connection.findData(self.settings.get("models_connection_id", ""))
        if index >= 0:
            connection.setCurrentIndex(index)
        model = QLineEdit()
        form.addRow("Provider", connection)
        form.addRow("Model name", model)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        clear_dialog_button_icons(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)
        model.textChanged.connect(lambda text: buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(bool(text.strip())))
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            profile = next(p for p in self.connections if p["id"] == connection.currentData())
            name = model.text().strip()
            if name and name not in profile.setdefault("models", []):
                profile["models"].append(name)
                self.persistence.save()
                self.actions.update_models()
                self.actions.refresh_agent_model_system_choices()

    def _model_summary(self, profile, model):
        info = profile.get("model_metadata", {}).get(model, {})
        details = info.get("details", {}) if isinstance(info, dict) else {}
        model_info = info.get("model_info", {}) if isinstance(info, dict) else {}
        details = details if isinstance(details, dict) else {}
        model_info = model_info if isinstance(model_info, dict) else {}
        summary = []
        for field in ("family", "parameter_size", "quantization_level"):
            value = details.get(field)
            if value:
                summary.append(str(value))
        context_length = next((value for key, value in model_info.items() if key.endswith(".context_length")), None)
        if context_length:
            summary.append(f"Context {int(context_length):,}")
        capabilities = info.get("capabilities", []) if isinstance(info, dict) else []
        if capabilities:
            summary.append(" · ".join(str(value) for value in capabilities))
        if summary:
            return " · ".join(summary)
        if profile.get("provider") == "Ollama":
            return "Metadata not loaded · use Configure to inspect or refresh"
        return ""

    def _configure_model(self, profile, model):
        host = self._host
        info = profile.get("model_metadata", {}).get(model)
        if not info:
            if profile.get("provider") == "Ollama":
                self.actions.detect_model_system(profile, model)
            info = {"details": {"provider": profile.get("provider"), "connection": profile.get("name"), "endpoint": profile.get("url")}}
        dialog = QDialog(self.parent)
        dialog.setWindowTitle(f"Configure model · {model}")
        dialog.resize(900, 700)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"{model} · {profile.get('name', '')}", "sectionTitle"))
        tabs = QTabWidget()
        options = ModelOptionsEditor(profile, model, self.settings)
        tabs.addTab(scrollable(options), "Settings")
        views = {}
        for title, value in self._model_detail_sections(info):
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            view.setPlainText(self._model_detail_text(value))
            tabs.addTab(view, title)
            views[title] = view
        key = self.actions.model_system_key(profile["id"], model)
        host._model_detail_views[key] = views
        layout.addWidget(tabs, 1)
        if profile.get("provider") == "Ollama":
            refresh = QPushButton("Refresh details")
            refresh.clicked.connect(lambda: self.actions.detect_model_system(profile, model))
            layout.addWidget(refresh, 0, Qt.AlignmentFlag.AlignLeft)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        clear_dialog_button_icons(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        result = dialog.exec()
        host._model_detail_views.pop(key, None)
        if result == QDialog.DialogCode.Accepted:
            profile.setdefault("model_settings", {})[model] = options.values()
            if options.builtin is not None:
                profile.setdefault("disabled_default_system_messages", {})[model] = options.builtin.isChecked()
            self.persistence.save()
            self._render_models()
            self.actions.sync_agent_to_model(profile["id"], model)
        dialog.deleteLater()

    @staticmethod

    def _model_detail_sections(info):
        sections = [
            ("Overview", {key: info.get(key) for key in ("details", "capabilities", "system", "license", "modified_at", "remote_model", "remote_host") if info.get(key) not in (None, "", [], {})}),
            ("Modelfile", info.get("modelfile", "")),
            ("Template", info.get("template", "")),
            ("Parameters", info.get("parameters", "")),
            ("Model metadata", info.get("model_info", {})),
        ]
        if info.get("opencode"):
            sections.append(("OpenCode API", info["opencode"]))
        return sections

    @staticmethod

    def _model_detail_text(value):
        if isinstance(value, (dict, list)):
            return json.dumps(value, indent=2, ensure_ascii=False)
        return str(value) if value else "No data provided by this endpoint."

    def _select_model(self, profile_id, model):
        host = self._host
        if self.actions.request_for_chat(host.active_chat_id)[0]:
            self.actions.new_chat()
        self.actions.refresh_connection_choices(select=profile_id)
        host.shell_feature.model_combo.blockSignals(True)
        self.actions.set_model_picker_selection(profile_id, model)
        host.shell_feature.model_combo.blockSignals(False)
        self.actions.model_selected(model)
        self.actions.navigate("Chat")

    @property
    def models_dirty(self):
        return self._models_dirty

    @models_dirty.setter
    def models_dirty(self, value):
        self._models_dirty = value

    @property
    def model_detail_views(self):
        return self._model_detail_views

    @model_detail_views.setter
    def model_detail_views(self, value):
        self._model_detail_views = value

    def configure_model(self, *args, **kwargs):
        """Public feature API for configure model."""
        return self._configure_model(*args, **kwargs)

    def model_detail_sections(self, *args, **kwargs):
        """Public feature API for model detail sections."""
        return self._model_detail_sections(*args, **kwargs)

    def model_detail_text(self, *args, **kwargs):
        """Public feature API for model detail text."""
        return self._model_detail_text(*args, **kwargs)

    def models_page_visible(self, *args, **kwargs):
        """Public feature API for models page visible."""
        return self._models_page_visible(*args, **kwargs)

    def refresh_optimization_connections(self, *args, **kwargs):
        """Public feature API for refresh optimization connections."""
        return self._refresh_optimization_connections(*args, **kwargs)

    def render_models(self, *args, **kwargs):
        """Public feature API for render models."""
        return self._render_models(*args, **kwargs)

    def select_model(self, *args, **kwargs):
        """Public feature API for select model."""
        return self._select_model(*args, **kwargs)


