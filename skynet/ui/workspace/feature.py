"""Extracted page and feature behavior for Skynet: WorkspaceMixin."""

from math import ceil
from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from skynet.domain.chat_data import (
    message_character_count,
    user_message_content,
)
from skynet.domain.injection import pick
from skynet.platform.perf import perf_span
from skynet.settings import is_opencode_agent_provider
from skynet.ui.ports.host_adapters import HostPageActions, HostStatusSink
from skynet.ui.shared.chat_controls import (
    connection_choices_signature,
    populate_connection_combo,
    sync_project_combo,
)
from skynet.ui.shared.project_roots import remember_project_root
from skynet.ui.workspace.state import WorkspaceState


class WorkspaceFeature:
    """Explicit workspace, model-selection, and save feature."""

    def __init__(
        self,
        host: WorkspaceState | None = None,
        *,
        settings=None,
        settings_service=None,
        connections=None,
        chats=None,
        conversations=None,
        requests=None,
        store=None,
        data=None,
        recents=None,
        active_chat_id=None,
        selected_connection_id=None,
        set_selected_connection_id=None,
        context_drafts=None,
        messages_for_request=None,
        status=None,
        parent=None,
        actions=None,
        save_coordinator_factory=None,
        prepare_save=None,
    ):
        self._host = host
        self.actions = actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service")
        self.connections = pick(connections, host, "connections", [])
        self.chats = pick(chats, host, "chats", [])
        self.conversations = pick(conversations, host, "conversations")
        self.requests = pick(requests, host, "requests", {})
        self.store = pick(store, host, "store")
        self.data = pick(data, host, "data", {})
        self.recents = pick(recents, host, "recents")
        self.active_chat_id = active_chat_id or (
            lambda: getattr(host, "active_chat_id", None))
        self.selected_connection_id = selected_connection_id or (
            lambda: getattr(host, "selected_connection_id", ""))
        self.set_selected_connection_id = set_selected_connection_id or (
            lambda value: setattr(host, "selected_connection_id", value))
        self.context_drafts = pick(context_drafts, host, "context_drafts", {})
        self.messages_for_request = (
            messages_for_request or host.chat_runtime_feature.messages_for_request)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host
        self.save_coordinator_factory = save_coordinator_factory
        self.save_coordinator = None
        self.prepare_save = prepare_save
        self.maintenance_active = False

    def _publish_chat_event(self, chat_id, kind, **payload):
        if not chat_id:
            return None
        host = self._host
        registry = getattr(host, "session_registry", None)
        if registry is None:
            window = getattr(host, "window", None)
            registry = getattr(window, "session_registry", None)
        if registry is None:
            runtime = getattr(getattr(host, "chat_runtime_feature", None), "sessions", None)
            registry = runtime
        if registry is not None:
            return registry.publish(chat_id, kind, payload)
        return None

    def _set_selected_connection(self, connection_id):
        """Keep the live selection and the persisted projection in sync."""
        self.set_selected_connection_id(connection_id or "")
        if isinstance(self.data, dict):
            self.data["selected_connection_id"] = self.selected_connection_id()
        return self.selected_connection_id()

    def _refresh_connection_choices(self, select=None, save=True):
        host = self._host
        current = select or self.selected_connection_id()
        signature = connection_choices_signature(self.connections, current)
        changed = signature != host.connection_choices_signature
        if changed:
            combo = host.shell_feature.connection_combo
            combo.blockSignals(True)
            try:
                populate_connection_combo(combo, self.connections, current)
                self._set_selected_connection(combo.currentData())
            finally:
                combo.blockSignals(False)
            host._connection_choices_signature = signature
        self.actions.update_models()
        if changed:
            self.actions.refresh_optimization_connections()
            self.actions.sync_agent_to_model(
                self.selected_connection_id(),
                host.shell_feature.model_combo.currentText())
        self.actions.update_chat_status()
        if save:
            self._save_data()

    def _current_project_root(self):
        host = self._host
        chat = self._active_chat()
        return chat.get("project_root", "") if chat else host.pending_project_root

    def _allowed_tools_for_project(self, root):
        root = self._normalize_project_root(root)
        allowlist = self.settings.get("approval_allowlist")
        if not root or not isinstance(allowlist, dict):
            return []
        tools = allowlist.get(root)
        return [tool for tool in tools if isinstance(tool, str)] if isinstance(tools, list) else []

    def _refresh_project_choices(self, selected=""):
        host = self._host
        if not hasattr(host.shell_feature, "project_combo"):
            return
        combo = host.shell_feature.project_combo
        host._project_choices_signature = sync_project_combo(
            combo,
            settings=self.settings,
            chats=self.chats,
            selected=selected,
            current_signature=host.project_choices_signature,
            block_sync_signals=False,
        )


    def _project_selected(self, index):
        host = self._host
        if index < 0:
            return
        root = host.shell_feature.project_combo.itemData(index)
        if root == "__choose_project__":
            start = self._current_project_root() or str(Path.home())
            root = QFileDialog.getExistingDirectory(self.parent, "Choose project root", start)
            if not root:
                self._refresh_project_choices(self._current_project_root())
                return
        self._set_chat_project(root or "")

    @staticmethod
    def _normalize_project_root(root):
        return str(Path(root).expanduser().resolve()) if root else ""

    def _remember_project_root(self, root):
        remember_project_root(self.settings, root)

    def _set_chat_project(self, root):
        host = self._host
        root = self._normalize_project_root(root)
        if root != self._current_project_root():
            self.context_drafts.pop(self.active_chat_id(), None)
        host.pending_project_root = root
        chat = self._active_chat()
        if chat:
            self.conversations.set_project(chat["id"], root)
            self._publish_chat_event(
                chat["id"], "chat_metadata_changed", project_root=root)
        self._remember_project_root(root)
        self._save_data()
        self._refresh_project_choices(root)
        self.actions.update_chat_status()
        self.actions.sync_written_files_feed()
        self.actions.render_chat_list()
        self.actions.render_dashboard_chats()
        self.status.show(f"Project root set to {root}" if root else "Project root cleared", 4000)

    def _choose_default_project(self):
        host = self._host
        current = self.settings.get("default_project_root", "")
        root = QFileDialog.getExistingDirectory(self.parent, "Choose default project root", current or str(Path.home()))
        if not root:
            return
        root = self._normalize_project_root(root)
        self.settings_service.set("default_project_root", root, save="none")
        self._remember_project_root(root)
        host.settings_feature.default_project_display.setText(root)
        if self.active_chat_id() is None:
            if root != host.pending_project_root:
                self.context_drafts.pop(None, None)
            host.pending_project_root = root
            self._refresh_project_choices(root)
            self.actions.update_chat_status()
        self._save_data()

    def _clear_default_project(self):
        host = self._host
        self.settings_service.set("default_project_root", "", save="none")
        host.settings_feature.default_project_display.setText("No default project")
        if self.active_chat_id() is None:
            self.context_drafts.pop(None, None)
            host.pending_project_root = ""
            self._refresh_project_choices("")
            self.actions.update_chat_status()
        self._save_data()

    def _forget_default_project(self, root):
        if self.settings.get("default_project_root") == root:
            self.settings_service.set("default_project_root", "", save="none")

    def _restore_default_project(self, root):
        if not self.settings.get("default_project_root"):
            self.settings_service.set("default_project_root", root, save="none")

    def _blank_default_chat_model(self):
        self.settings_service.set("default_chat_model", "", save="none")

    def _connection_selected(self, _index):
        host = self._host
        self._set_selected_connection(host.shell_feature.connection_combo.currentData())
        self.actions.update_models()
        chat = self._active_chat()
        profile = self._selected_profile()
        if chat and profile:
            model = host.shell_feature.model_combo.currentText().strip()
            self.conversations.set_model(
                chat["id"], profile["id"], model,
                profile["name"], clear_subagents=False)
            self._publish_chat_event(
                chat["id"], "chat_metadata_changed",
                connection_id=profile["id"],
                connection_name=profile["name"], model=model)
        self._save_data()
        if hasattr(host.connections_feature, "connection_cards_layout"):
            self.actions.render_connection_cards()
        self.actions.sync_agent_to_model(self.selected_connection_id(), host.shell_feature.model_combo.currentText())
        self.actions.update_chat_status()

    def _selected_profile(self):
        host = self._host
        profile_id = host.shell_feature.connection_combo.currentData() if hasattr(host.shell_feature, "connection_combo") else ""
        return next((profile for profile in self.connections if profile["id"] == profile_id), None)

    def _model_selected(self, model):
        profile = self._selected_profile()
        if profile and model.strip():
            profile["selected_model"] = model.strip()
            chat = self._active_chat()
            if chat:
                self.conversations.set_model(
                    chat["id"], profile["id"], model.strip(), profile["name"],
                    clear_subagents=False)
                self._publish_chat_event(
                    chat["id"], "chat_metadata_changed",
                    connection_id=profile["id"],
                    connection_name=profile["name"], model=model.strip())
            self._save_data()
            self.actions.sync_agent_to_model(profile["id"], model.strip())
        self.actions.update_chat_status()

    def _chat_context(self, chat):
        if chat.get("connection_id") or chat.get("model"):
            return chat.get("connection_id", ""), chat.get("model", "")
        messages = chat.get("messages", [])
        window = getattr(messages, "window", None)
        if callable(window):
            total = len(messages)
            messages = window(max(0, total - 64), total)
        for message in reversed(messages):
            if message.get("connection_id") or message.get("model"):
                return message.get("connection_id", ""), message.get("model", "")
        return "", ""

    def _build_save_snapshot(self):
        """Copy the persistable state so the writer never reads live UI data."""
        if self.recents is not None:
            self.settings.update(self.recents.to_settings())
        with perf_span("save.snapshot", chats=len(self.chats)):
            selected = self.selected_connection_id() or self.data.get(
                "selected_connection_id", "")
            return self.conversations.build_save_snapshot(
                self.connections, self.settings, selected,
                self._host.recovery_snapshot)

    def _init_save_coordinator(self):
        if self.save_coordinator_factory is None:
            raise RuntimeError("Workspace requires a save coordinator factory")
        self.save_coordinator = self.save_coordinator_factory(self.store, self.parent)
        self.save_coordinator.failed.connect(self._report_save_failure)
        warning = getattr(self.save_coordinator, "warning", None)
        if warning is not None:
            warning.connect(self._report_save_warning)

    def _report_save_failure(self, message):
        self.status.show(message, 8000)

    def _report_save_warning(self, message):
        self.status.show(message, 10000)

    def _shutdown_saves(self):
        coordinator = self.save_coordinator
        if coordinator is not None and not coordinator.shutdown():
            self._report_save_failure(
                "Could not finish saving. The window will stay open; try closing again.")
            return False
        close = getattr(self.store, "close", None)
        if callable(close):
            close()
        return True

    def _save_data(self):
        """Prepare live state, copy it, and submit the one profile snapshot."""
        if self.maintenance_active:
            return
        host = self._host
        prepare = self.prepare_save
        if callable(prepare):
            prepare()
        snapshot = self._build_save_snapshot()
        coordinator = self.save_coordinator
        with perf_span("save.submit", chats=len(self.chats)):
            if coordinator is not None:
                coordinator.submit(snapshot)
            else:
                try:
                    self.store.save(snapshot)
                except OSError as exc:
                    self._report_save_failure(f"Could not save settings: {exc}")
        if hasattr(host.agent_feature, "model_system_preview"):
            self.actions.agent_model_system_selected()

    def _request_for_chat(self, chat_id):
        return next(((request_id, request) for request_id, request in self.requests.items()
                     if request.get("chat_id") == chat_id), (None, None))

    def _active_chat(self):
        return next((chat for chat in self.chats if chat["id"] == self.active_chat_id()), None)

    def _model_default_disabled(self, connection_id, model):
        profile = next((p for p in self.connections if p["id"] == connection_id), {})
        return bool(profile.get("location") == "local" and profile.get("provider") == "Ollama"
                    and profile.get("disabled_default_system_messages", {}).get(model, False))

    @staticmethod
    def _model_system_key(connection_id, model):
        return f"{connection_id}::{model}"

    @staticmethod
    def _message_char_count(message):
        return message_character_count(message)

    @staticmethod
    def _json_encoded_length(value):
        """Estimate JSON-encoded character length without allocating serialized strings."""
        stack = [value]
        total = 0
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                total += len(item) + 2
            elif isinstance(item, dict):
                count = len(item)
                total += 2 + (3 * count - 1 if count else 0)
                for key, val in item.items():
                    total += len(key) + 2 if isinstance(key, str) else len(str(key)) + 2
                    stack.append(val)
            elif isinstance(item, (list, tuple)):
                count = len(item)
                total += 2 + (count - 1 if count else 0)
                stack.extend(item)
            elif item is None:
                total += 4
            elif isinstance(item, bool):
                total += 4 if item else 5
            elif isinstance(item, (int, float)):
                total += len(str(item))
            else:
                total += len(str(item)) + 2
        return total

    def _estimate_chat_context(self, chat, fast=False):
        """Approximate prompt tokens without requiring a model-specific tokenizer."""
        if fast:
            messages = chat.get("messages", [])
            character_count = sum(self._message_char_count(message) for message in messages)
            return ceil(character_count / 4) + 4 * len(messages)
        profile = next((item for item in self.connections if item.get("id") == chat.get("connection_id")), None)
        if is_opencode_agent_provider(profile):
            # This is only a local transcript estimate, never the server context.
            messages = [{"role": item.get("role"), "content": user_message_content(item)}
                        for item in chat.get("messages", [])]
        else:
            stored = chat.get("messages", ())
            lazy = bool(
                getattr(stored, "_lazy_messages", False)
                and not getattr(stored, "loaded", False))
            chars = chat.get("content_chars")
            if (lazy and isinstance(chars, int)
                    and not isinstance(chars, bool) and chars >= 0):
                # Estimate a paged transcript from its persisted character
                # count instead of forcing every page back into memory.
                overhead_chat = dict(chat)
                overhead_chat["messages"] = []
                base_messages = self.messages_for_request(overhead_chat)
                base_chars = sum(
                    self._json_encoded_length(message)
                    for message in base_messages)
                count = len(stored)
                character_count = base_chars + chars + 36 * count
                message_count = len(base_messages) + count
                with perf_span("context.estimate", messages=message_count,
                               fast=fast):
                    return ceil(character_count / 4) + 4 * message_count
            messages = self.messages_for_request(chat)
        with perf_span("context.estimate", messages=len(messages), fast=fast):
            character_count = sum(self._json_encoded_length(message) for message in messages)
        return ceil(character_count / 4) + 4 * len(messages)

    @staticmethod
    def _profile_model(profile, model):
        """Return a model name that still belongs to the profile."""
        models = [value for value in (profile.get("models") or [])
                  if isinstance(value, str) and value]
        if isinstance(model, str) and model and (model in models or not models):
            return model
        for candidate in (profile.get("chat_default_model"),
                          profile.get("selected_model"),
                          profile.get("default_model")):
            if (isinstance(candidate, str) and candidate
                    and (candidate in models or not models)):
                return candidate
        return models[0] if models else ""

    def _reconcile_default_chat_model(self):
        """Repair a persisted default that no longer exists on its profile."""
        connection_id = self.settings.get("default_chat_connection_id", "")
        if not connection_id:
            return
        profile = next((item for item in self.connections
                        if item.get("id") == connection_id), None)
        if profile is None:
            self.settings_service.set("default_chat_connection_id", "", save="none")
            self.settings_service.set("default_chat_model", "", save="none")
            return
        model = self._profile_model(profile,
                                    self.settings.get("default_chat_model", ""))
        if model:
            profile["chat_default_model"] = model
        self.settings_service.set("default_chat_model", model, save="none")

    def _default_chat_model(self):
        connection_id = self.settings.get("default_chat_connection_id", "")
        model = self.settings.get("default_chat_model", "")
        profile = next((p for p in self.connections if p["id"] == connection_id), None)
        if profile:
            return connection_id, self._profile_model(profile, model)
        profile = next((p for p in self.connections if p["id"] == self.selected_connection_id()), None)
        profile = profile or next(iter(self.connections), None)
        if not profile:
            return "", ""
        return profile["id"], self._profile_model(profile, "")

    def _preset_chat_model(self, connection_id, model, save=True):
        """Select a model for an empty chat without changing its draft or project preferences."""
        host = self._host
        self._refresh_connection_choices(select=connection_id, save=save)
        host.shell_feature.model_combo.blockSignals(True)
        self.actions.set_model_picker_selection(connection_id, model)
        host.shell_feature.model_combo.blockSignals(False)
        host._model_combo_profile_id = connection_id
        self.actions.sync_agent_to_model(connection_id, model)
        self.actions.update_chat_status()

    def _refresh_default_chat_models(self):
        host = self._host
        combo = host.models_feature.new_chat_model_combo
        chosen = self._default_chat_model()
        combo.blockSignals(True)
        combo.clear()
        for profile in self.connections:
            models = list(profile.get("models", []))
            for extra in (profile.get("chat_default_model", ""),
                          profile.get("default_model", ""),
                          chosen[1] if chosen[0] == profile["id"] else ""):
                if extra and extra not in models:
                    models.append(extra)
            for model in models:
                combo.addItem(f"{model} · {profile['name']}", (profile["id"], model))
        index = next((i for i in range(combo.count()) if tuple(combo.itemData(i)) == chosen), -1)
        combo.setCurrentIndex(index)
        combo.setPlaceholderText("Refresh a connection to discover models")
        combo.blockSignals(False)

    def _default_chat_model_changed(self, _index):
        host = self._host
        value = host.models_feature.new_chat_model_combo.currentData()
        if value:
            self._set_default_chat_model(*value)

    def _set_default_chat_model(self, connection_id, model, remember=True):
        profile = next((item for item in self.connections
                        if item.get("id") == connection_id), None)
        if remember and profile is not None and model:
            # Keep the explicit new-chat default on the connection so switching
            # away and back restores this model instead of a discovered default.
            profile["chat_default_model"] = model
        self.settings_service.set(
            "default_chat_connection_id", connection_id, save="none")
        self.settings_service.set("default_chat_model", model, save="none")
        if self.active_chat_id() is None:
            self._preset_chat_model(connection_id, model)
        self._save_data()
        self.actions.render_models()
        self.actions.sync_agent_to_model(connection_id, model)

    def save(self, *args, **kwargs):
        """Prepare and submit the canonical profile snapshot."""
        return self._save_data(*args, **kwargs)

    def reconcile_default_chat_model(self, *args, **kwargs):
        """Public feature API for reconcile default chat model."""
        return self._reconcile_default_chat_model(*args, **kwargs)

    def request_for_chat(self, *args, **kwargs):
        """Public feature API for request for chat."""
        return self._request_for_chat(*args, **kwargs)

    def selected_profile(self, *args, **kwargs):
        """Public feature API for selected profile."""
        return self._selected_profile(*args, **kwargs)

    def chat_context(self, *args, **kwargs):
        """Public feature API for chat context."""
        return self._chat_context(*args, **kwargs)

    def active_chat(self, *args, **kwargs):
        """Public feature API for active chat."""
        return self._active_chat(*args, **kwargs)

    def current_project_root(self, *args, **kwargs):
        """Public feature API for current project root."""
        return self._current_project_root(*args, **kwargs)

    def estimate_chat_context(self, *args, **kwargs):
        """Public feature API for estimate chat context."""
        return self._estimate_chat_context(*args, **kwargs)

    def default_chat_model(self, *args, **kwargs):
        """Public feature API for default chat model."""
        return self._default_chat_model(*args, **kwargs)

    def remember_project_root(self, *args, **kwargs):
        """Public feature API for remember project root."""
        return self._remember_project_root(*args, **kwargs)

    def init_save_coordinator(self, *args, **kwargs):
        """Public feature API for init save coordinator."""
        return self._init_save_coordinator(*args, **kwargs)

    def shutdown_saves(self, *args, **kwargs):
        """Public feature API for shutdown saves."""
        return self._shutdown_saves(*args, **kwargs)

    def refresh_connection_choices(self, *args, **kwargs):
        """Public feature API for refresh connection choices."""
        return self._refresh_connection_choices(*args, **kwargs)

    def model_selected(self, *args, **kwargs):
        """Public feature API for model selected."""
        return self._model_selected(*args, **kwargs)

    def preset_chat_model(self, *args, **kwargs):
        """Public feature API for preset chat model."""
        return self._preset_chat_model(*args, **kwargs)

    def set_selected_connection(self, *args, **kwargs):
        """Public feature API for set selected connection."""
        return self._set_selected_connection(*args, **kwargs)

    def allowed_tools_for_project(self, *args, **kwargs):
        """Public feature API for allowed tools for project."""
        return self._allowed_tools_for_project(*args, **kwargs)

    def blank_default_chat_model(self, *args, **kwargs):
        """Public feature API for blank default chat model."""
        return self._blank_default_chat_model(*args, **kwargs)

    def choose_default_project(self, *args, **kwargs):
        """Public feature API for choose default project."""
        return self._choose_default_project(*args, **kwargs)

    def clear_default_project(self, *args, **kwargs):
        """Public feature API for clear default project."""
        return self._clear_default_project(*args, **kwargs)

    def connection_selected(self, *args, **kwargs):
        """Public feature API for connection selected."""
        return self._connection_selected(*args, **kwargs)

    def default_chat_model_changed(self, *args, **kwargs):
        """Public feature API for default chat model changed."""
        return self._default_chat_model_changed(*args, **kwargs)

    def forget_default_project(self, *args, **kwargs):
        """Public feature API for forget default project."""
        return self._forget_default_project(*args, **kwargs)

    def model_default_disabled(self, *args, **kwargs):
        """Public feature API for model default disabled."""
        return self._model_default_disabled(*args, **kwargs)

    def model_system_key(self, *args, **kwargs):
        """Public feature API for model system key."""
        return self._model_system_key(*args, **kwargs)

    def normalize_project_root(self, *args, **kwargs):
        """Public feature API for normalize project root."""
        return self._normalize_project_root(*args, **kwargs)

    def project_selected(self, *args, **kwargs):
        """Public feature API for project selected."""
        return self._project_selected(*args, **kwargs)

    def refresh_default_chat_models(self, *args, **kwargs):
        """Public feature API for refresh default chat models."""
        return self._refresh_default_chat_models(*args, **kwargs)

    def refresh_project_choices(self, *args, **kwargs):
        """Public feature API for refresh project choices."""
        return self._refresh_project_choices(*args, **kwargs)

    def restore_default_project(self, *args, **kwargs):
        """Public feature API for restore default project."""
        return self._restore_default_project(*args, **kwargs)

    def set_default_chat_model(self, *args, **kwargs):
        """Public feature API for set default chat model."""
        return self._set_default_chat_model(*args, **kwargs)




