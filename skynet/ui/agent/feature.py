"""Extracted page and feature behavior for Skynet: AgentMixin."""

import uuid
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.injection import pick
from skynet.platform.constants import AGENT_STATE_FILES, DEFAULT_SYSTEM_PROMPTS
from skynet.providers import APIWorker
from skynet.settings import normalize_tool_policy
from skynet.ui.agent.model_system_card import AgentModelSystemCardMixin
from skynet.ui.agent.state import AgentState
from skynet.ui.agent.tools import AgentToolsMixin
from skynet.ui.ports.host_adapters import (
    HostPageActions,
    HostPersistence,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import label, scrollable, section_layout
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown


class AgentFeature(AgentModelSystemCardMixin, AgentToolsMixin):
    """Explicit agent, prompt, tool, and state-file feature."""

    def __init__(
        self,
        host: AgentState | None = None,
        *,
        settings=None,
        settings_service=None,
        persistence=None,
        toast=None,
        status=None,
        parent=None,
        actions=None,
    ):
        self.host, self.actions = host, actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service")
        self.persistence = persistence or HostPersistence(host)
        self.toast = toast or HostToastSink(host)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host

    def _initialize_system_prompt_settings(self):
        prompts = self.settings.get("system_prompts")
        if prompts is None or not isinstance(prompts, list):
            prompts = [{"id": str(uuid.uuid4()), **prompt} for prompt in DEFAULT_SYSTEM_PROMPTS]
        else:
            prompts = [dict(prompt) for prompt in prompts if isinstance(prompt, dict)]
            for prompt in prompts:
                prompt.setdefault("id", str(uuid.uuid4()))
                prompt.setdefault("name", "Untitled prompt")
                prompt.setdefault("content", "")
        default_id = self.settings.get("default_system_prompt_id", "")
        if "default_system_prompt_id" not in self.settings or (default_id and default_id not in {prompt["id"] for prompt in prompts}):
            default_id = ""
        self.settings_service.set("system_prompts", prompts, save="none")
        self.settings_service.set("default_system_prompt_id", default_id, save="none")

    def _initialize_tool_policy(self):
        self.settings_service.set(
            "agent_tool_policy",
            normalize_tool_policy(self.settings.get("agent_tool_policy", {})),
            save="none",
        )

    def _initialize_agent_state_files(self):
        configured = self.settings.get("agent_state_files")
        if not isinstance(configured, dict):
            configured = {}
        for filename, _description, default_content in AGENT_STATE_FILES:
            configured.setdefault(filename, default_content)
            configured[filename] = str(configured[filename])
        self.settings_service.set("agent_state_files", configured, save="none")

    def _make_agent_page(self):
        host = self.host
        page, page_layout = self.actions.page_container()
        self.agent_tabs = QTabWidget()
        self.agent_tabs.setDocumentMode(True)
        self.agent_permissions_page = scrollable(self._make_permissions_page())
        self.agent_tools_page = scrollable(self._make_tools_page())
        self.agent_state_page = scrollable(self._make_agent_state_page())
        prompts_page = QWidget()
        prompts_layout = QVBoxLayout(prompts_page)
        prompts_layout.setContentsMargins(12, 14, 12, 12)
        prompts_layout.addWidget(self._make_model_system_card())
        prompts_layout.addWidget(self._make_system_prompt_card(), 1)
        self.agent_prompts_page = scrollable(prompts_page)
        self.agent_builder_page = scrollable(self._make_tool_builder_page())
        self.agent_tabs.addTab(
            self.agent_permissions_page, icon("shield", theme_color("text_muted"), 17),
            "Permissions")
        self.agent_tabs.addTab(
            self.agent_tools_page, icon("tool", theme_color("text_muted"), 17), "Tools")
        self.agent_tabs.addTab(
            self.agent_state_page, icon("file", theme_color("text_muted"), 17), "State files")
        self.agent_tabs.addTab(
            self.agent_prompts_page, icon("edit", theme_color("text_muted"), 17),
            "System prompts")
        self.agent_tabs.addTab(
            self.agent_builder_page, icon("edit", theme_color("text_muted"), 17), "Builder")
        self.agent_nav = self.agent_tabs
        page_layout.addWidget(self.agent_nav, 1)
        self._sync_agent_to_model(host.selected_connection_id, host.shell_feature.model_combo.currentText())
        return page

    def _make_permissions_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        layout.addWidget(label(
            "Choose when tools run and what needs review.", muted=True))
        policy = self.settings.get("agent_tool_policy", {})
        policy_card = QFrame()
        policy_layout = section_layout(policy_card)
        policy_layout.addLayout(self.actions.card_heading("shield", "Approval policy"))
        self.permission_controls = {}
        for key, title, detail in (
                ("require_approval", "Ask before file changes and shell commands",
                 "Approval cards appear inline in the conversation."),
                ("file_changes", "Allow file creation and editing",
                 "Writes and edits show a diff when approval is on."),
                ("scoped_edits", "Restrict edits to the project folder",
                 "Keep writes and edits inside the selected project folder."),
                ("commands", "Allow shell commands",
                 "Run with your user permissions outside the project sandbox.")):
            block = QWidget()
            block_layout = QVBoxLayout(block)
            block_layout.setContentsMargins(0, 2, 0, 2)
            block_layout.setSpacing(2)
            control = QCheckBox(title)
            control.setChecked(bool(policy.get(key, True)))
            control.toggled.connect(
                lambda enabled, name=key: self._permission_changed(name, enabled))
            self.permission_controls[key] = control
            block_layout.addWidget(control)
            note = label(detail, muted=True)
            note.setContentsMargins(24, 0, 0, 0)
            block_layout.addWidget(note)
            policy_layout.addWidget(block)
        layout.addWidget(policy_card)

        rules_card = QFrame()
        rules_card.setProperty("last", True)
        rules_layout = section_layout(rules_card)
        rules_layout.addLayout(self.actions.card_heading("star", "Always-allowed tools"))
        rules_layout.addWidget(label(
            "Saved rules skip approval for one tool in one project.", muted=True))
        self.allowlist_list = QListWidget()
        self.allowlist_list.setObjectName("settingsList")
        self.allowlist_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.allowlist_list.setMinimumHeight(120)
        self.allowlist_list.setMaximumHeight(180)
        self.allowlist_list.itemSelectionChanged.connect(self._update_allowlist_remove)
        self.remove_allow_rule_button = QPushButton("Remove selected rule")
        self.remove_allow_rule_button.setObjectName("quiet")
        self.remove_allow_rule_button.setIcon(icon("trash", theme_color("danger"), 14))
        self.remove_allow_rule_button.setEnabled(False)
        self.remove_allow_rule_button.clicked.connect(self._remove_allowlist_rule)
        rules_layout.addWidget(self.allowlist_list)
        list_actions = QHBoxLayout()
        list_actions.addStretch(1)
        list_actions.addWidget(self.remove_allow_rule_button)
        rules_layout.addLayout(list_actions)
        layout.addWidget(rules_card)
        layout.addStretch(1)
        self._render_allowlist()
        return page

    def _permission_changed(self, name, enabled):
        self.settings_service.update(
            "agent_tool_policy",
            lambda policy: policy.__setitem__(name, bool(enabled)),
            save="immediate",
        )

    def _render_allowlist(self):
        if not hasattr(self, "allowlist_list"):
            return
        self.allowlist_list.clear()
        allowlist = self.settings.get("approval_allowlist")
        if not isinstance(allowlist, dict):
            allowlist = {}
        entries = []
        for project, tools in allowlist.items():
            if not isinstance(project, str) or not isinstance(tools, list):
                continue
            for tool in tools:
                if isinstance(tool, str):
                    entries.append((project, tool))
        if not entries:
            item = QListWidgetItem("No always-allow rules saved")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.allowlist_list.addItem(item)
        for project, tool in entries:
            name = Path(project).name or project
            item = QListWidgetItem(f"{name} · {tool}")
            item.setData(Qt.ItemDataRole.UserRole, (project, tool))
            item.setToolTip(project)
            self.allowlist_list.addItem(item)
        self._update_allowlist_remove()

    def _update_allowlist_remove(self):
        if not hasattr(self, "remove_allow_rule_button"):
            return
        item = self.allowlist_list.currentItem()
        self.remove_allow_rule_button.setEnabled(
            item is not None and item.data(Qt.ItemDataRole.UserRole) is not None)

    def _remove_allowlist_rule(self):
        item = self.allowlist_list.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(data, tuple) or len(data) != 2:
            return
        project, tool = data

        def remove(allowlist):
            tools = allowlist.get(project)
            if isinstance(tools, list) and tool in tools:
                tools.remove(tool)
                if not tools:
                    allowlist.pop(project, None)

        self.settings_service.update(
            "approval_allowlist", remove, save="immediate")
        self._render_allowlist()

    def _add_approval_rule(self, project, tool):
        project = str(project or "")
        tool = str(tool or "")
        if not project or not tool:
            return False

        def add(allowlist):
            tools = allowlist.get(project)
            if not isinstance(tools, list):
                tools = []
                allowlist[project] = tools
            if tool not in tools:
                tools.append(tool)

        self.settings_service.update(
            "approval_allowlist", add, save="immediate")
        if hasattr(self, "allowlist_list"):
            self._render_allowlist()
        return True

    def _make_agent_state_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 12, 8, 8)
        layout.setSpacing(10)
        layout.addWidget(label("Agent state", "sectionTitle"))
        layout.addWidget(label("Checked files are sent to local models only.", muted=True))
        columns = QHBoxLayout()
        self.agent_state_list = QListWidget()
        self.agent_state_list.setObjectName("settingsList")
        self.agent_state_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.agent_state_list.setMinimumWidth(140)
        self.agent_state_list.setMaximumWidth(160)
        for filename, description, _default in AGENT_STATE_FILES:
            item = QListWidgetItem(filename)
            item.setToolTip(description)
            item.setData(Qt.ItemDataRole.UserRole, filename)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            enabled = self.settings.get("agent_state_enabled", {}).get(filename) is True
            item.setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
            self.agent_state_list.addItem(item)
        columns.addWidget(self.agent_state_list)
        editor_column = QVBoxLayout()
        self.agent_state_description = label("", muted=True)
        editor_column.addWidget(self.agent_state_description)
        self.agent_state_editor = QPlainTextEdit()
        self.agent_state_editor.setObjectName("agentStateEditor")
        self.agent_state_editor.setPlaceholderText("Write agent state in Markdown…")
        editor_column.addWidget(self.agent_state_editor, 1)
        columns.addLayout(editor_column, 1)
        layout.addLayout(columns, 1)
        self.agent_state_list.itemChanged.connect(self._agent_state_enabled_changed)
        self.agent_state_list.currentItemChanged.connect(self._agent_state_selected)
        self.agent_state_editor.textChanged.connect(self._agent_state_changed)
        self.actions.install_context_menu(self.agent_state_list.viewport(), self.actions.state_file_context_menu)
        self.agent_state_list.setCurrentRow(0)
        return page

    def _agent_state_selected(self, current, _previous=None):
        filename = current.data(Qt.ItemDataRole.UserRole) if current else ""
        self._selected_agent_state_file = filename
        description = next((desc for name, desc, _ in AGENT_STATE_FILES if name == filename), "")
        self.agent_state_description.setText(description)
        self.agent_state_editor.blockSignals(True)
        self.agent_state_editor.setPlainText(self.settings.get("agent_state_files", {}).get(filename, ""))
        self.agent_state_editor.blockSignals(False)

    def _agent_state_enabled_changed(self, item):
        filename = item.data(Qt.ItemDataRole.UserRole)
        enabled = item.checkState() == Qt.CheckState.Checked
        self.settings_service.update(
            "agent_state_enabled",
            lambda values: values.__setitem__(filename, enabled),
            save="immediate",
        )

    def _agent_state_changed(self):
        filename = getattr(self, "_selected_agent_state_file", "")
        if filename:
            text = self.agent_state_editor.toPlainText()
            self.settings_service.update(
                "agent_state_files",
                lambda files: files.__setitem__(filename, text),
                save="debounced",
                delay_ms=500,
            )

    def _project_tools_changed(self, enabled):
        self.settings_service.set("project_tools_enabled", bool(enabled), save="immediate")
        self.actions.update_chat_status()

    def _make_system_prompt_card(self):
        prompt_card = QFrame()
        prompt_card.setProperty("last", True)
        prompt_layout = section_layout(prompt_card)
        prompt_header = QHBoxLayout()
        prompt_header.addWidget(label("System prompts", "sectionTitle"))
        prompt_layout.addLayout(prompt_header)
        prompt_selection = QHBoxLayout()
        prompt_selection.addWidget(label("Local chat prompt"))
        self.default_prompt_combo = compact_dropdown(Dropdown())
        self.default_prompt_combo.currentIndexChanged.connect(self._default_system_prompt_changed)
        prompt_selection.addWidget(self.default_prompt_combo)
        prompt_selection.addStretch(1)
        prompt_layout.addLayout(prompt_selection)
        prompt_layout.addWidget(label("Local-model chats only. Remote models never receive prompts.", muted=True))
        prompt_editor_row = QHBoxLayout()
        prompt_list_column = QVBoxLayout()
        self.system_prompt_list = QListWidget()
        self.system_prompt_list.setObjectName("settingsList")
        self.system_prompt_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.system_prompt_list.setMinimumWidth(140)
        self.system_prompt_list.setMaximumWidth(160)
        self.system_prompt_list.currentItemChanged.connect(self._system_prompt_selected)
        self.actions.install_context_menu(self.system_prompt_list.viewport(), self.actions.system_prompt_context_menu)
        prompt_list_column.addWidget(self.system_prompt_list, 1)
        prompt_actions = QHBoxLayout()
        add_prompt = QPushButton("Add")
        add_prompt.setIcon(icon("plus", theme_color("text_muted"), 14))
        add_prompt.clicked.connect(self._add_system_prompt)
        prompt_actions.addWidget(add_prompt)
        self.remove_prompt_button = QPushButton("Remove")
        self.remove_prompt_button.setIcon(icon("trash", theme_color("danger"), 14))
        self.remove_prompt_button.clicked.connect(self._remove_system_prompt)
        prompt_actions.addWidget(self.remove_prompt_button)
        prompt_list_column.addLayout(prompt_actions)
        prompt_editor_row.addLayout(prompt_list_column)
        prompt_fields = QVBoxLayout()
        prompt_fields.addWidget(label("Name"))
        self.system_prompt_name = QLineEdit()
        self.system_prompt_name.setPlaceholderText("Prompt name")
        self.system_prompt_name.textChanged.connect(self._system_prompt_editor_changed)
        prompt_fields.addWidget(self.system_prompt_name)
        prompt_fields.addWidget(label("Instructions"))
        self.system_prompt_content = QPlainTextEdit()
        self.system_prompt_content.setObjectName("promptEditor")
        self.system_prompt_content.setPlaceholderText("Write reusable Agent instructions…")
        self.system_prompt_content.setMinimumHeight(150)
        self.system_prompt_content.textChanged.connect(self._system_prompt_editor_changed)
        prompt_fields.addWidget(self.system_prompt_content, 1)
        prompt_editor_row.addLayout(prompt_fields, 1)
        prompt_layout.addLayout(prompt_editor_row)
        self._render_system_prompt_manager()
        return prompt_card

    def _sync_agent_to_model(self, connection_id, model):
        host = self.host
        configured = next((p for p in host.connections
                           if p["id"] == self.settings.get("models_connection_id")), None)
        if configured:
            if connection_id != configured["id"] or not model:
                model = configured.get("selected_model") or configured.get("default_model") or next(iter(configured.get("models", [])), "")
            connection_id = configured["id"]
        key = self.actions.model_system_key(connection_id, model) if connection_id and model else None
        if key and key == getattr(self, "_agent_model_key", None):
            return
        if hasattr(self, "model_system_preview") and key:
            self._refresh_agent_model_system_choices(key)

    def _refresh_agent_model_system_choices(self, selected_key=None):
        host = self.host
        if not hasattr(self, "model_system_preview"):
            return
        key = selected_key or getattr(self, "_agent_model_key", None)
        profile_id = str(key or "").partition("::")[0]
        if not key or not any(p["id"] == profile_id for p in host.connections):
            key = self.actions.model_system_key(*self.actions.default_chat_model())
        self._agent_model_key = key
        self._agent_model_system_selected()

    def _agent_model_system_selected(self, _index=None):
        host = self.host
        key = getattr(self, "_agent_model_key", None)
        profile_id, _, model = str(key or "").partition("::")
        profile = next((item for item in host.connections if item.get("id") == profile_id), None)
        text = (profile or {}).get("model_system_messages", {}).get(model, "")
        if not text:
            text = ((profile or {}).get("model_metadata", {}).get(model, {}) or {}).get("system", "")
        disabled = self.actions.model_default_disabled(profile_id, model)
        if disabled:
            text = ""
        self.model_system_preview.setPlainText(text)
        is_ollama = bool(profile and profile.get("provider") == "Ollama")
        if disabled:
            status = "Disabled in Providers → Models; excluded from requests."
        elif text:
            status = "Reported by the endpoint; not copied into chats."
        elif is_ollama:
            status = "No default detected. Check Providers → Models."
        else:
            status = "This endpoint exposes no default system message."
        source = f"{profile['name']} · {model}\n" if profile and model else ""
        self.agent_model_system_status.setText(source + status)

    def _detect_model_system(self, profile, model):
        host = self.host
        worker_id = f"system:{profile['id']}::{model}"
        if host._closing or worker_id in host.workers:
            return
        worker = APIWorker(
            profile, "model_info", worker_id, model,
            proxy_url=str(self.settings.get("proxy_url", "")))
        worker.signals.model_info_ready.connect(lambda pid, name, info: self._model_info_loaded(pid, name, info) if host.workers.get(worker_id) is worker else None)
        worker.signals.failed.connect(lambda wid, error: self._model_system_failed(wid, error) if host.workers.get(worker_id) is worker else None)
        worker.signals.finished.connect(lambda _id: host.workers.pop(worker_id, None) if host.workers.get(worker_id) is worker else None)
        worker.signals.stopped.connect(lambda _id: host.workers.pop(worker_id, None) if host.workers.get(worker_id) is worker else None)
        host.workers[worker_id] = worker
        self.status.show(f"Reading model details for {model}…")
        host.pool.start(worker)

    def _model_info_loaded(self, profile_id, model, info):
        host = self.host
        if host._closing:
            return
        profile = next((item for item in host.connections if item.get("id") == profile_id), None)
        if not profile:
            return
        if not isinstance(info, dict):
            self.status.show(
                f"Could not read model details for {model}.", 8000)
            return
        profile.setdefault("model_metadata", {})[model] = info
        profile.setdefault("model_system_messages", {})[model] = str(info.get("system") or "")
        views = host._model_detail_views.get(self.actions.model_system_key(profile_id, model), {})
        for title, value in self.actions.model_detail_sections(info):
            if title in views:
                views[title].setPlainText(self.actions.model_detail_text(value))
        self.persistence.save()
        self._refresh_agent_model_system_choices()
        self.actions.render_models()
        self.actions.update_chat_status()

    def _model_system_failed(self, request_id, error):
        host = self.host
        host.workers.pop(request_id, None)
        if host._closing:
            return
        self.status.show(f"Could not detect the model system message: {error}", 8000)

    def _render_system_prompt_manager(self, selected_id=None):
        prompts = self.settings.get("system_prompts", [])
        selected_id = selected_id or getattr(self, "_selected_system_prompt_id", "")
        self.system_prompt_list.blockSignals(True)
        self.system_prompt_list.clear()
        selected_item = None
        for prompt in prompts:
            item = QListWidgetItem(prompt.get("name") or "Untitled prompt")
            item.setData(Qt.ItemDataRole.UserRole, prompt["id"])
            self.system_prompt_list.addItem(item)
            if prompt["id"] == selected_id:
                selected_item = item
        if selected_item is None and prompts:
            selected_item = self.system_prompt_list.item(0)
        self.system_prompt_list.setCurrentItem(selected_item)
        self.system_prompt_list.blockSignals(False)
        self._selected_system_prompt_id = selected_item.data(Qt.ItemDataRole.UserRole) if selected_item else ""

        default_id = self.settings.get("default_system_prompt_id", "")
        self.default_prompt_combo.blockSignals(True)
        self.default_prompt_combo.clear()
        self.default_prompt_combo.addItem("No default prompt", "")
        for prompt in prompts:
            self.default_prompt_combo.addItem(prompt.get("name") or "Untitled prompt", prompt["id"])
        default_index = self.default_prompt_combo.findData(default_id)
        self.default_prompt_combo.setCurrentIndex(max(default_index, 0))
        self.default_prompt_combo.blockSignals(False)
        self.system_prompt_name.blockSignals(True)
        self.system_prompt_content.blockSignals(True)
        selected_prompt = next((prompt for prompt in prompts if prompt["id"] == self._selected_system_prompt_id), None)
        self.system_prompt_name.setText(selected_prompt.get("name", "") if selected_prompt else "")
        self.system_prompt_content.setPlainText(selected_prompt.get("content", "") if selected_prompt else "")
        enabled = selected_prompt is not None
        self.system_prompt_name.setEnabled(enabled)
        self.system_prompt_content.setEnabled(enabled)
        self.remove_prompt_button.setEnabled(enabled)
        self.system_prompt_name.blockSignals(False)
        self.system_prompt_content.blockSignals(False)

    def _system_prompt_selected(self, current, _previous):
        if not current:
            return
        self._render_system_prompt_manager(current.data(Qt.ItemDataRole.UserRole))

    def _system_prompt_editor_changed(self):
        prompt_id = getattr(self, "_selected_system_prompt_id", "")
        prompts = self.settings_service.get("system_prompts", [])
        if not prompt_id or not any(item.get("id") == prompt_id for item in prompts):
            return
        name = self.system_prompt_name.text().strip() or "Untitled prompt"
        content = self.system_prompt_content.toPlainText()

        def replace(items):
            for item in items:
                if item.get("id") == prompt_id:
                    item["name"] = name
                    item["content"] = content
                    break

        self.settings_service.update(
            "system_prompts", replace, save="debounced", delay_ms=500)
        current = self.system_prompt_list.currentItem()
        if current:
            current.setText(name)
        default_index = self.default_prompt_combo.findData(prompt_id)
        if default_index >= 0:
            self.default_prompt_combo.setItemText(default_index, name)

    def _default_system_prompt_changed(self, _index):
        self.settings_service.set(
            "default_system_prompt_id",
            self.default_prompt_combo.currentData() or "",
            save="immediate",
        )

    def _add_system_prompt(self):
        prompt = {"id": str(uuid.uuid4()), "name": "New prompt", "content": ""}
        self.settings_service.update(
            "system_prompts", lambda prompts: prompts.append(prompt), save="immediate")
        self._render_system_prompt_manager(prompt["id"])
        self.system_prompt_name.setFocus()
        self.system_prompt_name.selectAll()

    def _duplicate_system_prompt(self, prompt_id):
        prompts = self.settings_service.get("system_prompts", [])
        prompt = next((item for item in prompts if item.get("id") == prompt_id), None)
        if prompt is None:
            return
        copy = dict(
            prompt,
            id=str(uuid.uuid4()),
            name=prompt.get("name", "Prompt") + " (copy)",
        )
        self.settings_service.update(
            "system_prompts", lambda items: items.append(copy), save="immediate")
        self._render_system_prompt_manager(copy["id"])

    def _remove_system_prompt(self):
        prompt_id = getattr(self, "_selected_system_prompt_id", "")
        if not prompt_id:
            return

        def without_prompt(items):
            return [item for item in items if item.get("id") != prompt_id]

        self.settings_service.update(
            "system_prompts", without_prompt, save="none")
        if self.settings.get("default_system_prompt_id") == prompt_id:
            self.settings_service.set(
                "default_system_prompt_id", "", save="none")
        self.persistence.save()
        self._render_system_prompt_manager()

    def initialize_system_prompt_settings(self, *args, **kwargs):
        """Public feature API for initialize system prompt settings."""
        return self._initialize_system_prompt_settings(*args, **kwargs)

    def initialize_agent_state_files(self, *args, **kwargs):
        """Public feature API for initialize agent state files."""
        return self._initialize_agent_state_files(*args, **kwargs)

    def initialize_tool_policy(self, *args, **kwargs):
        """Public feature API for initialize tool policy."""
        return self._initialize_tool_policy(*args, **kwargs)

    def sync_agent_to_model(self, *args, **kwargs):
        """Public feature API for sync agent to model."""
        return self._sync_agent_to_model(*args, **kwargs)

    def add_approval_rule(self, *args, **kwargs):
        """Public feature API for add approval rule."""
        return self._add_approval_rule(*args, **kwargs)

    def agent_model_system_selected(self, *args, **kwargs):
        """Public feature API for agent model system selected."""
        return self._agent_model_system_selected(*args, **kwargs)

    def detect_model_system(self, *args, **kwargs):
        """Public feature API for detect model system."""
        return self._detect_model_system(*args, **kwargs)

    def duplicate_system_prompt(self, *args, **kwargs):
        """Public feature API for duplicate system prompt."""
        return self._duplicate_system_prompt(*args, **kwargs)

    def make_agent_page(self, *args, **kwargs):
        """Public feature API for make agent page."""
        return self._make_agent_page(*args, **kwargs)

    def refresh_agent_model_system_choices(self, *args, **kwargs):
        """Public feature API for refresh agent model system choices."""
        return self._refresh_agent_model_system_choices(*args, **kwargs)

    def render_system_prompt_manager(self, *args, **kwargs):
        """Public feature API for render system prompt manager."""
        return self._render_system_prompt_manager(*args, **kwargs)



