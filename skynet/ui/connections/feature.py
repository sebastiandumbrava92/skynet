"""Skynet connection management views."""

from urllib.parse import urlsplit

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.injection import pick
from skynet.providers import APIWorker
from skynet.settings import normalize_http_url
from skynet.ui.connections.state import ConnectionsState
from skynet.ui.ports.host_adapters import HostPageActions, HostPersistence, HostStatusSink
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon, provider_icon_name
from skynet.ui.shared.widgets.components import (
    ElidedLabel,
    badge,
    card_layout,
    label,
    section_heading,
    section_layout,
    set_theme_icon,
    theme_icon_label,
)
from skynet.ui.shared.widgets.dialogs import ConnectionDialog, confirm_action


class ConnectionsFeature:
    """Explicit connection-management feature; the window is the host."""

    def __init__(
        self,
        host: ConnectionsState | None = None,
        *,
        settings=None,
        settings_service=None,
        connections=None,
        selected_connection_id=None,
        set_selected_connection_id=None,
        store=None,
        persistence=None,
        status=None,
        parent=None,
        actions=None,
        reconcile_default_chat_model=None,
    ):
        self._host = host
        self.actions = actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service")
        self.connections = pick(connections, host, "connections", [])
        self.selected_connection_id = selected_connection_id or (
            lambda: getattr(host, "selected_connection_id", ""))
        self.set_selected_connection_id = set_selected_connection_id or (
            lambda value: setattr(host, "selected_connection_id", value))
        self.store = pick(store, host, "store")
        self.persistence = persistence or HostPersistence(host)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host
        self.reconcile_default_chat_model = reconcile_default_chat_model or (lambda: None)

    def _make_networking_page(self):
        page, layout = self.actions.page_container()
        layout.addWidget(section_heading(
            "Networking",
            "Timeouts, discovery retries, and proxy routing."))
        network = QFrame()
        network.setProperty("last", True)
        network_layout = section_layout(network)
        self.request_timeout_spin = QSpinBox()
        self.request_timeout_spin.setRange(0, 900)
        self.request_timeout_spin.setSpecialValueText("No timeout")
        self.request_timeout_spin.setSuffix(" seconds")
        self.request_timeout_spin.setValue(int(self.settings.get("request_timeout", 180)))
        self.request_timeout_spin.setAccessibleName("Chat request timeout")
        self.request_timeout_spin.setFixedWidth(170)
        self.request_timeout_spin.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.request_timeout_spin.valueChanged.connect(self._network_settings_changed)
        network_layout.addWidget(self._network_field_row(
            "Chat request timeout", self.request_timeout_spin))
        self.request_retries_spin = QSpinBox()
        self.request_retries_spin.setRange(0, 3)
        self.request_retries_spin.setValue(int(self.settings.get("request_retries", 0)))
        self.request_retries_spin.setAccessibleName("Model discovery retries")
        self.request_retries_spin.setFixedWidth(170)
        self.request_retries_spin.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.request_retries_spin.valueChanged.connect(self._network_settings_changed)
        network_layout.addWidget(self._network_field_row(
            "Model discovery retries", self.request_retries_spin))
        self.proxy_url_edit = QLineEdit(str(self.settings.get("proxy_url", "")))
        self.proxy_url_edit.setPlaceholderText("http://host:port (blank for direct)")
        self.proxy_url_edit.setClearButtonEnabled(True)
        self.proxy_url_edit.setAccessibleName("HTTP proxy")
        self.proxy_url_edit.setMaximumWidth(420)
        self.proxy_url_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.proxy_url_edit.editingFinished.connect(self._network_settings_changed)
        network_layout.addWidget(self._network_field_row(
            "HTTP proxy", self.proxy_url_edit))
        network_layout.addWidget(label(
            "Retries apply to model discovery only. Zero disables the timeout. "
            "Proxies must not include credentials.", muted=True))
        layout.addWidget(network)
        layout.addStretch(1)
        return page

    @staticmethod
    def _network_field_row(text, control):
        row = QWidget()
        row.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)
        field_label = QLabel(text)
        field_label.setObjectName("settingsFieldLabel")
        field_label.setFixedWidth(160)
        field_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        field_label.setBuddy(control)
        row_layout.addWidget(field_label)
        if control.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed:
            row_layout.addWidget(control)
            row_layout.addStretch(1)
        else:
            row_layout.addWidget(control, 1)
        return row

    def _network_settings_changed(self, *_args):
        self.settings_service.set(
            "request_timeout", int(self.request_timeout_spin.value()), save="none")
        self.settings_service.set(
            "request_retries", int(self.request_retries_spin.value()), save="none")
        proxy = self.proxy_url_edit.text().strip()
        normalized = normalize_http_url(proxy)
        valid_proxy = not (proxy and not normalized)
        if valid_proxy:
            self.settings_service.set("proxy_url", normalized, save="none")
        else:
            self.proxy_url_edit.setText(str(self.settings.get("proxy_url", "")))
        self.persistence.save()
        if valid_proxy:
            self.status.show("Network settings updated.", 3000)
        else:
            self.status.show(
                "Proxy must be an HTTP or HTTPS URL without credentials.", 6000)

    def _connections_page_visible(self):
        host = self._host
        page = getattr(host, "connections_page", None)
        tabs = getattr(host, "settings_tabs", None)
        if page is None or tabs is None:
            # Feature hosts used by tests and integrations may not own the
            # settings stack; preserve direct rendering there.
            return True
        return bool(host.shell_feature.current_page == "Settings"
                    and tabs.currentWidget() is page)

    def _render_connection_cards(self, force=False):
        hub = getattr(self, "provider_hub", None)
        if hub is not None:
            hub.refresh()
            return
        if not hasattr(self, "connection_cards_layout"):
            return
        if not force and not self._connections_page_visible():
            self._connections_dirty = True
            return
        self._connections_dirty = False
        updates_enabled = self.connection_cards.updatesEnabled()
        self.connection_cards.setUpdatesEnabled(False)
        try:
            self._rebuild_connection_cards()
        finally:
            self.connection_cards.setUpdatesEnabled(updates_enabled)

    def _clear_connection_cards(self):
        refs = {}
        while self.connection_cards_layout.count():
            item = self.connection_cards_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        return refs

    def _make_connection_empty(self, refs):
        empty = QFrame()
        empty.setObjectName("card")
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(8)
        mark = theme_icon_label("wifi", 22, "accent", 1.5)
        mark.setObjectName("statIcon")
        mark.setFixedSize(48, 48)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        title = label("No connections yet", "sectionTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(title)
        note = label("Add an Ollama server or OpenAI-compatible endpoint.", muted=True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(note)
        add = QPushButton("Add connection")
        add.setObjectName("primary")
        add.setIcon(icon("plus", theme_color("accent_text"), 14))
        add.setIconSize(QSize(14, 14))
        add.clicked.connect(self._add_connection)
        empty_layout.addWidget(add, 0, Qt.AlignmentFlag.AlignHCenter)
        self.connection_cards_layout.addWidget(empty)
        self.connection_cards_layout.addStretch(1)

    def _make_connection_card(self, profile, active):
        frame = QFrame()
        card = card_layout(frame, (16, 14, 16, 14))
        card.setSpacing(8)
        state = profile.get("state", "Not checked")
        tone = ("ok" if state == "Connected" else "danger" if state == "Unavailable"
                else "warn" if state == "Checking…" else "")
        is_active = profile["id"] == active
        frame.setProperty("active", is_active)
        frame.setProperty("state", "error" if state == "Unavailable" else "")

        head = QHBoxLayout()
        head.setSpacing(10)
        mark = QLabel()
        mark.setObjectName("statIcon")
        mark.setFixedSize(32, 32)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_theme_icon(
            mark, provider_icon_name(profile.get("provider", "")),
            18, "accent", 1.0)
        head.addWidget(mark)
        title = ElidedLabel(profile["name"])
        title.setObjectName("rowTitle")
        head.addWidget(title, 1)

        selected = badge("Selected", "accent")
        selected.setParent(frame)
        selected.setVisible(is_active)
        selected.setToolTip("Used for Models settings and new chats.")
        head.addWidget(selected)
        health = badge(state, tone)
        health.setToolTip(profile.get("last_error", "") if state == "Unavailable" else "Refresh models to check availability")
        head.addWidget(health)
        if profile.get("allow_insecure_http"):
            plain_http = badge("Plain HTTP", "warn")
            plain_http.setToolTip(
                "This connection explicitly allows an API key to be sent "
                "over unencrypted HTTP.")
            head.addWidget(plain_http)
        card.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)
        meta = QVBoxLayout()
        meta.setSpacing(2)
        endpoint_text = profile.get("url") or "Auto-discovered local OpenCode service"
        meta_line = ElidedLabel(
            f"{profile['provider']}  ·  {profile.get('location', 'remote').title()}"
            f"  ·  {endpoint_text}")
        meta_line.setObjectName("muted")
        meta.addWidget(meta_line)
        model_names = profile.get("models", [])
        if profile.get("default_model") and profile["default_model"] not in model_names:
            model_names = [profile["default_model"]] + model_names
        model_word = "model" if len(model_names) == 1 else "models"
        details_label = label(f"{len(model_names)} {model_word} discovered", muted=True)
        meta.addWidget(details_label)
        body.addLayout(meta, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        test = QPushButton("Refresh models")
        test.setObjectName("quiet")
        test.setIcon(icon("refresh", theme_color("text_muted"), 14))
        test.clicked.connect(lambda checked=False, pid=profile["id"]: self._test_connection(pid))
        edit = QPushButton("Edit")
        edit.setObjectName("quiet")
        edit.setIcon(icon("edit", theme_color("text_muted"), 14))
        edit.clicked.connect(lambda checked=False, value=profile: self.actions.edit_connection(value))
        remove = QPushButton("")
        remove.setObjectName("iconButton")
        remove.setFixedSize(32, 32)
        remove.setToolTip("Remove connection")
        remove.setAccessibleName("Remove connection")
        remove.setIcon(icon("trash", theme_color("danger"), 14))
        remove.clicked.connect(lambda checked=False, pid=profile["id"]: self._remove_connection(pid))
        use = QPushButton("Selected" if is_active else "Select connection", frame)
        use.setIcon(icon("check" if is_active else "arrow-right", theme_color("text_muted"), 14))
        use.setEnabled(not is_active)
        use.setVisible(not is_active)
        use.clicked.connect(lambda checked=False, pid=profile["id"]: self._select_settings_connection(pid))
        actions.addWidget(use)
        actions.addWidget(test)
        actions.addWidget(edit)
        actions.addWidget(remove)
        body.addLayout(actions, 0)
        card.addLayout(body)

        error_text = profile.get("last_error", "") if state == "Unavailable" else ""
        error = label(error_text, "inlineError")
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.addWidget(error)
        error.setVisible(bool(error_text))

        self.actions.install_context_menu(frame, lambda pos, pid=profile["id"]: self.actions.connection_context_menu(pid))
        self.connection_cards_layout.addWidget(frame)
        return {
            "profile": profile,
            "frame": frame,
            "health": health,
            "error": error,
            "details": details_label,
            "selected": selected,
            "use": use,
        }

    def _rebuild_connection_cards(self):
        refs = self._clear_connection_cards()
        active = self.settings.get("models_connection_id", "")
        if not self.connections:
            self._connection_card_refs = refs
            self._make_connection_empty(refs)
            return
        for profile in self.connections:
            refs[profile["id"]] = self._make_connection_card(profile, active)
        self._connection_card_refs = refs
        self.connection_cards_layout.addStretch(1)

    def _refresh_connection_card(self, profile_id):
        """Update one card in place so refreshing does not rebuild the page."""
        hub = getattr(self, "provider_hub", None)
        if hub is not None:
            hub.refresh()
            return True
        refs = getattr(self, "_connection_card_refs", {})
        entry = refs.get(profile_id)
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if entry is None or profile is None or entry.get("profile") is not profile:
            return False
        state = profile.get("state", "Not checked")
        tone = ("ok" if state == "Connected" else "danger" if state == "Unavailable"
                else "warn" if state == "Checking…" else "")
        health = entry["health"]
        health.setText(state)
        health.setProperty("status", tone)
        health.style().unpolish(health)
        health.style().polish(health)
        health.setToolTip(profile.get("last_error", "") if state == "Unavailable"
                          else "Refresh models to check availability")
        error_text = profile.get("last_error", "") if state == "Unavailable" else ""
        error = entry["error"]
        error.setText(error_text)
        error.setVisible(bool(error_text))
        model_names = profile.get("models", [])
        if profile.get("default_model") and profile["default_model"] not in model_names:
            model_names = [profile["default_model"]] + model_names
        model_word = "model" if len(model_names) == 1 else "models"
        entry["details"].setText(f"{len(model_names)} {model_word} discovered")
        active = self.settings.get("models_connection_id", "")
        is_active = profile["id"] == active
        frame = entry["frame"]
        frame.setProperty("active", is_active)
        frame.setProperty("state", "error" if state == "Unavailable" else "")
        frame.style().unpolish(frame)
        frame.style().polish(frame)
        entry["selected"].setVisible(is_active)
        use = entry["use"]
        use.setText("Selected" if is_active else "Select connection")
        use.setIcon(icon("check" if is_active else "arrow-right", theme_color("text_muted"), 14))
        use.setEnabled(not is_active)
        use.setVisible(not is_active)
        return True

    def _select_settings_connection(self, profile_id):
        profile = next((p for p in self.connections if p["id"] == profile_id), None)
        if profile is None:
            return
        self.settings_service.set(
            "models_connection_id", profile_id, save="none")
        self.persistence.save()
        self._render_connection_cards()
        self.actions.refresh_settings_visibility()
        self.status.show("Connection selected for configuration.", 3000)

    def _add_connection(self):
        dialog = ConnectionDialog(self.parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        if not values["name"] or not (
                (values["provider"] == "OpenCode Local" and not values["url"]) or self._valid_url(values["url"])):
            QMessageBox.warning(self.parent, "Missing details", "Enter a connection name and a valid HTTP or HTTPS base URL.")
            return
        if any(item["name"] == values["name"] for item in self.connections):
            QMessageBox.warning(self.parent, "Name already used", "Choose a unique connection name.")
            return
        self.connections.append(values)
        self.settings_service.set("models_connection_id", values["id"], save="none")
        self.actions.refresh_connection_choices()
        self._render_connection_cards()
        if values["location"] == "local":
            self._test_connection(values["id"])

    def _edit_connection(self, profile):
        dialog = ConnectionDialog(self.parent, profile)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._apply_connection_values(profile, dialog.values())

    def _apply_connection_values(self, profile, values):
        """Validate and save edits for an existing profile.

        Returns the stored profile values, or ``None`` when validation failed.
        """
        host = self._host
        if not values["name"] or not (
                (values["provider"] == "OpenCode Local" and not values["url"])
                or self._valid_url(values["url"])):
            QMessageBox.warning(
                self.parent, "Missing details",
                "Enter a connection name and a valid HTTP or HTTPS base URL.")
            return None
        if any(item["name"] == values["name"] and item["id"] != profile["id"]
               for item in self.connections):
            QMessageBox.warning(
                self.parent, "Name already used", "Choose a unique connection name.")
            return None
        index = self.connections.index(profile)
        endpoint_changed = (profile.get("url") != values.get("url")
                            or profile.get("provider") != values.get("provider"))
        if endpoint_changed:
            for chat in host.chats:
                if chat.get("connection_id") == profile["id"]:
                    host.conversations.clear_session(chat["id"])
            if self.settings.get("default_chat_connection_id") == profile["id"]:
                self.actions.blank_default_chat_model()
        self._cancel_connection_checks(profile["id"])
        self.connections[index] = values
        self._repair_default_chat_model()
        self.actions.refresh_connection_choices()
        self._render_connection_cards()
        self.actions.refresh_agent_model_system_choices()
        if values["location"] == "local":
            self._test_connection(values["id"])
        return values

    @staticmethod

    def _valid_url(value):
        try:
            parsed = urlsplit(value)
            return (parsed.scheme in ("http", "https") and bool(parsed.hostname)
                    and not parsed.username and not parsed.password
                    and not parsed.query and not parsed.fragment)
        except ValueError:
            return False

    @staticmethod
    def _retryable_error(error):
        text = str(error or "").lower()
        return not ("http 4" in text and "http 429" not in text)

    def _test_connection(self, profile_id, quiet=False, retry=False):
        host = self._host
        if host._closing or "models:" + profile_id in host.workers:
            return
        counts = getattr(self, "_connection_retry_counts", None)
        if counts is not None and not retry:
            counts.pop(profile_id, None)
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if not profile:
            return
        worker = APIWorker(
            profile, "models",
            proxy_url=str(self.settings.get("proxy_url", "")))
        key = "models:" + profile_id
        worker.signals.models_ready.connect(lambda pid, models: self._models_loaded(pid, models) if host.workers.get(key) is worker else None)
        worker.signals.model_catalog.connect(lambda pid, catalog: self._model_catalog_loaded(pid, catalog) if host.workers.get(key) is worker else None)
        worker.signals.failed.connect(lambda pid, error: self._models_failed(pid, error) if host.workers.get(key) is worker else None)
        worker.signals.finished.connect(lambda _pid: host.workers.pop(key, None) if host.workers.get(key) is worker else None)
        worker.signals.stopped.connect(lambda _pid: host.workers.pop(key, None) if host.workers.get(key) is worker else None)
        host.workers[key] = worker
        if quiet:
            host.quiet_model_errors.add(profile_id)
        profile["state"] = "Checking…"
        profile.pop("last_error", None)
        self.actions.update_chat_status()
        if not self._refresh_connection_card(profile_id):
            self._render_connection_cards()
        self.actions.update_models()
        self.persistence.save()
        self.status.show(f"Checking {profile['name']}…")
        host.pool.start(worker)

    def _model_catalog_loaded(self, profile_id, catalog):
        host = self._host
        if host._closing or not isinstance(catalog, dict):
            return
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if not profile:
            return
        metadata = profile.get("model_metadata")
        if not isinstance(metadata, dict):
            metadata = {}
            profile["model_metadata"] = metadata
        for model, info in catalog.items():
            if isinstance(model, str) and isinstance(info, dict):
                metadata[model] = info
        for model in list(metadata):
            if isinstance(metadata[model], dict) and "opencode" in metadata[model] and model not in catalog:
                metadata.pop(model)

    def _repair_default_chat_model(self):
        """Repair the default through the explicitly supplied workspace hook."""
        self.reconcile_default_chat_model()

    def _models_loaded(self, profile_id, models):
        host = self._host
        if host._closing:
            return
        counts = getattr(self, "_connection_retry_counts", None)
        if counts is not None:
            counts.pop(profile_id, None)
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if not profile:
            return
        host.quiet_model_errors.discard(profile_id)
        profile["models"] = models
        if models and profile.get("default_model") not in models:
            profile["default_model"] = models[0]
        if models and profile.get("selected_model") not in models:
            profile["selected_model"] = profile["default_model"]
        profile["state"] = "Connected"
        profile.pop("last_error", None)
        self._repair_default_chat_model()
        self.actions.update_chat_status()
        self.persistence.save()
        selected_before = self.selected_connection_id()
        self.actions.refresh_connection_choices(select=self.selected_connection_id())
        if (self.selected_connection_id() != selected_before
                or not self._refresh_connection_card(profile_id)):
            self._render_connection_cards()
        self.actions.refresh_agent_model_system_choices()
        self.status.show(f"Connected · {len(models)} model(s) found", 5000)
        if profile.get("provider") == "Ollama":
            known = profile.setdefault("model_metadata", {})
            system_messages = profile.setdefault("model_system_messages", {})
            for model in models:
                if model in known:
                    system_messages.setdefault(model, str((known[model] or {}).get("system") or ""))
                else:
                    self.actions.detect_model_system(profile, model)

    def _mark_connection_available(self, profile_id):
        """Clear stale availability errors after a successful provider request."""
        if self._host.closing:
            return
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if not profile:
            return
        if profile.get("state") == "Connected" and not profile.get("last_error"):
            return
        profile["state"] = "Connected"
        profile.pop("last_error", None)
        self.actions.update_chat_status()
        self.persistence.save()
        if not self._refresh_connection_card(profile_id):
            self._render_connection_cards()

    def _models_failed(self, profile_id, error):
        host = self._host
        if host._closing:
            return
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        retries = max(0, int(self.settings.get("request_retries", 0)))
        counts = getattr(self, "_connection_retry_counts", None)
        if counts is None:
            counts = self._connection_retry_counts = {}
        attempts = counts.get(profile_id, 0)
        if retries and attempts < retries and self._retryable_error(error):
            counts[profile_id] = attempts + 1
            host.workers.pop("models:" + profile_id, None)
            self.status.show(
                f"Retrying {profile['name'] if profile else 'connection'}…", 3000)
            QTimer.singleShot(
                1000 * (attempts + 1),
                lambda pid=profile_id: self._test_connection(pid, quiet=True, retry=True))
            return
        counts.pop(profile_id, None)
        if profile:
            profile["state"] = "Unavailable"
            profile["last_error"] = error
            self.actions.update_chat_status()
            self.persistence.save()
            if not self._refresh_connection_card(profile_id):
                self._render_connection_cards()
            self.actions.update_models()
        host.workers.pop("models:" + profile_id, None)
        if profile_id in host.quiet_model_errors:
            host.quiet_model_errors.discard(profile_id)
            self.status.show(f"{profile['name'] if profile else 'Local connection'} unavailable: {error}", 8000)
        else:
            QMessageBox.warning(self.parent, "Connection failed", error)

    def _remove_connection(self, profile_id):
        profile = next((item for item in self.connections if item["id"] == profile_id), None)
        if not profile:
            return
        confirmed = confirm_action(
            self.parent,
            "Remove connection",
            f"Remove {profile['name']}? Its saved credentials will be deleted.",
            confirm_text="Remove",
            cancel_text="Cancel",
            tone="danger",
            icon_name="trash",
        )
        if not confirmed:
            return
        self.store.delete_secret(profile_id)
        self._cancel_connection_checks(profile_id)
        self.connections.remove(profile)
        self._repair_default_chat_model()
        self.actions.refresh_connection_choices()
        self._render_connection_cards()
        self.actions.refresh_agent_model_system_choices()

    def _cancel_connection_checks(self, profile_id):
        host = self._host
        counts = getattr(self, "_connection_retry_counts", None)
        if counts is not None:
            counts.pop(profile_id, None)
        for key, worker in list(host.workers.items()):
            if key == "models:" + profile_id or key.startswith("system:" + profile_id + "::"):
                worker.cancel()
                host.workers.pop(key, None)

    def test_connection(self, *args, **kwargs):
        """Public feature API for test connection."""
        return self._test_connection(*args, **kwargs)

    def select_settings_connection(self, *args, **kwargs):
        """Public feature API for select settings connection."""
        return self._select_settings_connection(*args, **kwargs)

    def apply_connection_values(self, *args, **kwargs):
        """Public feature API for apply connection values."""
        return self._apply_connection_values(*args, **kwargs)

    def remove_connection(self, *args, **kwargs):
        """Public feature API for remove connection."""
        return self._remove_connection(*args, **kwargs)

    @property
    def connections_dirty(self):
        return self._connections_dirty

    @connections_dirty.setter
    def connections_dirty(self, value):
        self._connections_dirty = value

    def connections_page_visible(self, *args, **kwargs):
        """Public feature API for connections page visible."""
        return self._connections_page_visible(*args, **kwargs)

    def edit_connection(self, *args, **kwargs):
        """Public feature API for edit connection."""
        return self._edit_connection(*args, **kwargs)

    def make_networking_page(self, *args, **kwargs):
        """Public feature API for make networking page."""
        return self._make_networking_page(*args, **kwargs)

    def mark_connection_available(self, *args, **kwargs):
        """Public feature API for mark connection available."""
        return self._mark_connection_available(*args, **kwargs)

    def render_connection_cards(self, *args, **kwargs):
        """Public feature API for render connection cards."""
        return self._render_connection_cards(*args, **kwargs)



