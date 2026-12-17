"""Privacy, export/import, reset, and clear-data settings page."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import (
    PREFERENCE,
    SETTING_SPECS,
    SettingsValidationError,
    TransferError,
    export_payload,
    import_payload,
)
from skynet.storage import HistoryLimits, atomic_write_json
from skynet.ui.settings.maintenance import HistoryMaintenanceJob
from skynet.ui.shared.widgets.components import label, scrollable, section_layout
from skynet.ui.shared.widgets.dialogs import confirm_action, confirm_secure_delete
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown


class _HistoryMaintenanceReceiver(QObject):
    """GUI-thread receiver for worker maintenance signals."""

    def __init__(self, owner, action):
        super().__init__()
        self.owner = owner
        self.action = action

    @Slot(int)
    def finished(self, count):
        self.owner._history_maintenance_finished(self.action, count)

    @Slot(str)
    def failed(self, message):
        self.owner._history_maintenance_failed(message)

    @Slot()
    def cancelled(self):
        self.owner._history_maintenance_cancelled(self.action)


class SettingsDataPageMixin:
    """Data/privacy page and its destructive actions."""

    def _make_data_page(self):
        host = self.host
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)
        self._make_privacy_card(layout, host)
        self._make_history_storage_card(layout, host)
        self._make_transfer_card(layout)
        self._make_reset_card(layout)
        self._make_clear_card(layout)
        self._make_location_card(layout, host)
        self._make_logging_card(layout, host)
        layout.addStretch(1)
        return page

    def _make_privacy_card(self, layout, host):
        privacy = QFrame()
        priv = section_layout(privacy)
        priv.addLayout(self.actions.card_heading("shield", "Privacy and storage"))
        self.save_history_check = QCheckBox("Save chat history on this device")
        self.save_history_check.setChecked(bool(host.settings.get("save_history", True)))
        self.save_history_check.toggled.connect(self._history_setting_changed)
        priv.addWidget(self.save_history_check)
        priv.addWidget(label(
            "Profiles stay local; API keys use the system keychain when "
            "available. Turning off history removes saved conversations.",
            muted=True))
        layout.addWidget(privacy)

    def _make_history_storage_card(self, layout, host):
        storage = QFrame()
        card = section_layout(storage)
        card.addLayout(self.actions.card_heading("database", "History storage"))
        card.addWidget(label(
            "Applies to new saves; existing chats keep detail until compacted.",
            muted=True))

        search_row = QHBoxLayout()
        search_label = QLabel("Search index")
        self.history_search_scope_combo = compact_dropdown(Dropdown())
        self.history_search_scope_combo.setAccessibleName("History search index scope")
        for title, value in (
                ("Everything", "all"),
                ("Messages and reasoning", "text"),
                ("Messages only", "messages")):
            self.history_search_scope_combo.addItem(title, value)
        current = host.settings.get("history_search_scope", "all")
        self.history_search_scope_combo.setCurrentIndex(
            max(0, self.history_search_scope_combo.findData(current)))
        search_label.setBuddy(self.history_search_scope_combo)
        self.history_search_scope_combo.currentIndexChanged.connect(
            self._history_search_scope_changed)
        search_row.addWidget(search_label)
        search_row.addWidget(self.history_search_scope_combo)
        search_row.addStretch(1)
        card.addLayout(search_row)
        self.history_search_stale = label("", muted=True)
        self.history_search_stale.setWordWrap(True)
        self.history_search_stale.hide()
        card.addWidget(self.history_search_stale)

        trace_row = QHBoxLayout()
        trace_label = QLabel("Execution trace detail")
        self.history_trace_detail_combo = compact_dropdown(Dropdown())
        self.history_trace_detail_combo.setAccessibleName("Execution trace detail")
        for title, value in (
                ("Compact", "compact"),
                ("Budgeted", "budgeted")):
            self.history_trace_detail_combo.addItem(title, value)
        current = host.settings.get("history_trace_detail", "compact")
        self.history_trace_detail_combo.setCurrentIndex(
            max(0, self.history_trace_detail_combo.findData(current)))
        trace_label.setBuddy(self.history_trace_detail_combo)
        self.history_trace_detail_combo.currentIndexChanged.connect(
            self._history_trace_detail_changed)
        trace_row.addWidget(trace_label)
        trace_row.addWidget(self.history_trace_detail_combo)
        trace_row.addStretch(1)
        card.addLayout(trace_row)

        budget_row = QHBoxLayout()
        budget_label = QLabel("Per-response budget")
        self.history_trace_budget_combo = compact_dropdown(Dropdown())
        self.history_trace_budget_combo.setAccessibleName("Execution trace budget")
        for title, value in (
                ("Unlimited", 0),
                ("256 KB", 256),
                ("512 KB", 512),
                ("1 MB", 1024),
                ("4 MB", 4096)):
            self.history_trace_budget_combo.addItem(title, value)
        current = host.settings.get("history_trace_budget_kb", 0)
        self.history_trace_budget_combo.setCurrentIndex(
            max(0, self.history_trace_budget_combo.findData(current)))
        budget_label.setBuddy(self.history_trace_budget_combo)
        self.history_trace_budget_combo.currentIndexChanged.connect(
            self._history_trace_budget_changed)
        budget_row.addWidget(budget_label)
        budget_row.addWidget(self.history_trace_budget_combo)
        budget_row.addStretch(1)
        card.addLayout(budget_row)
        self.history_trace_budget_combo.setEnabled(
            host.settings.get("history_trace_detail", "compact") == "budgeted")

        tool_row = QHBoxLayout()
        tool_label = QLabel("Maximum output per tool call")
        self.history_tool_output_combo = compact_dropdown(Dropdown())
        self.history_tool_output_combo.setAccessibleName("Maximum tool output")
        for title, value in (
                ("Unlimited", 0),
                ("16 KB", 16),
                ("64 KB", 64),
                ("256 KB", 256),
                ("1 MB", 1024)):
            self.history_tool_output_combo.addItem(title, value)
        current = host.settings.get("history_tool_output_max_kb", 0)
        self.history_tool_output_combo.setCurrentIndex(
            max(0, self.history_tool_output_combo.findData(current)))
        tool_label.setBuddy(self.history_tool_output_combo)
        self.history_tool_output_combo.currentIndexChanged.connect(
            self._history_tool_output_changed)
        tool_row.addWidget(tool_label)
        tool_row.addWidget(self.history_tool_output_combo)
        tool_row.addStretch(1)
        card.addLayout(tool_row)

        self.history_keep_reasoning_check = QCheckBox("Save reasoning text")
        self.history_keep_reasoning_check.setChecked(
            bool(host.settings.get("history_keep_reasoning", True)))
        self.history_keep_reasoning_check.toggled.connect(
            self._history_keep_reasoning_changed)
        card.addWidget(self.history_keep_reasoning_check)
        self.history_keep_attachment_check = QCheckBox(
            "Save attached file contents")
        self.history_keep_attachment_check.setChecked(
            bool(host.settings.get("history_keep_attachment_text", True)))
        self.history_keep_attachment_check.toggled.connect(
            self._history_keep_attachment_changed)
        card.addWidget(self.history_keep_attachment_check)
        card.addWidget(label(
            "Applies to future saves; the inspector marks truncated output.",
            muted=True))

        self.history_storage_status = label("", muted=True)
        self.history_storage_status.setObjectName("historyStorageStatus")
        self.history_storage_status.setWordWrap(True)
        card.addWidget(self.history_storage_status)
        actions_row = QHBoxLayout()
        self.history_compact_button = QPushButton("Compact and vacuum…")
        self.history_compact_button.setObjectName("quiet")
        self.history_compact_button.clicked.connect(
            lambda: self._run_history_maintenance("compact"))
        actions_row.addWidget(self.history_compact_button)
        self.history_rebuild_button = QPushButton("Rebuild search index…")
        self.history_rebuild_button.setObjectName("quiet")
        self.history_rebuild_button.clicked.connect(
            lambda: self._run_history_maintenance("search"))
        actions_row.addWidget(self.history_rebuild_button)
        actions_row.addStretch(1)
        card.addLayout(actions_row)
        self._history_job = None
        self._history_receiver = None
        self._history_job_scope = None
        self._refresh_history_storage_status()
        layout.addWidget(storage)

    def _history_search_scope_changed(self):
        value = self.history_search_scope_combo.currentData()
        self.settings_service.set(
            "history_search_scope", str(value or "all"), save="immediate")
        self._refresh_history_storage_status()

    def _history_trace_detail_changed(self):
        value = str(self.history_trace_detail_combo.currentData() or "compact")
        self.settings_service.set(
            "history_trace_detail", value, save="immediate")
        self.history_trace_budget_combo.setEnabled(value == "budgeted")

    def _history_trace_budget_changed(self):
        value = self.history_trace_budget_combo.currentData()
        self.settings_service.set(
            "history_trace_budget_kb", int(value or 0), save="immediate")

    def _history_tool_output_changed(self):
        value = self.history_tool_output_combo.currentData()
        self.settings_service.set(
            "history_tool_output_max_kb", int(value or 0), save="immediate")

    def _history_keep_reasoning_changed(self, enabled):
        self.settings_service.set(
            "history_keep_reasoning", bool(enabled), save="immediate")

    def _history_keep_attachment_changed(self, enabled):
        self.settings_service.set(
            "history_keep_attachment_text", bool(enabled), save="immediate")

    @staticmethod
    def _history_size(bytes_value):
        try:
            return f"{int(bytes_value) / 1_000_000:.0f} MB"
        except (TypeError, ValueError):
            return "Unavailable"

    def _refresh_history_storage_status(self):
        status = getattr(self, "history_storage_status", None)
        if status is None:
            return
        host = self.host
        stats = {}
        get_stats = getattr(host.store, "history_maintenance_stats", None)
        if callable(get_stats):
            try:
                stats = get_stats()
            except Exception:  # noqa: BLE001 - diagnostics must not break settings
                stats = {}
        wanted = host.settings.get("history_search_scope", "all")
        actual = host.settings.get("history_search_index_scope", "all")
        stale = wanted != actual
        if stale:
            self.history_search_stale.setText(
                "Scope changed. Rebuild the index to apply it.")
        else:
            self.history_search_stale.setText("")
        self.history_search_stale.setVisible(stale)
        page = getattr(host, "chat_page_feature", None)
        busy = bool(getattr(page, "requests", None))
        enabled = bool(host.settings.get("save_history", True)) and not busy
        self.history_compact_button.setEnabled(enabled)
        self.history_rebuild_button.setEnabled(enabled and stale)
        hints = []
        if busy:
            hints.append("pause active responses to maintain")
        legacy = int(stats.get("legacy_conversations", 0) or 0)
        if legacy:
            hints.append(f"{legacy} legacy rows; compact to migrate")
        hint = " · " + " · ".join(hints) if hints else ""
        self.history_storage_status.setText(
            f"History database {self._history_size(stats.get('bytes'))}"
            f" · {stats.get('conversations', 0)} conversations{hint}")

    def history_maintenance_active(self):
        """Return whether a compact or search-rebuild job is still running."""
        return getattr(self, "_history_job", None) is not None

    def cancel_history_maintenance(self):
        """Ask the active maintenance job to stop before the store closes."""
        job = getattr(self, "_history_job", None)
        if job is None:
            return False
        job.cancel()
        status = getattr(self, "history_storage_status", None)
        if status is not None:
            status.setText("Stopping history maintenance…")
        return True

    def _run_history_maintenance(self, action):
        if self._history_job is not None:
            return
        host = self.host
        page = getattr(host, "chat_page_feature", None)
        if getattr(page, "requests", None):
            QMessageBox.warning(
                self.parent, "History maintenance",
                "Wait for active responses to finish before maintaining history.")
            return
        if action == "compact":
            question = (
                "Compact saved conversations and vacuum the database?\n\n"
                "This removes duplicate trace data and reclaims free pages. "
                "Back up the profile first. The app should be idle; this can "
                "take a while for a large history.")
        else:
            question = (
                "Rebuild the search index for the selected scope?\n\n"
                "Existing conversations are re-indexed in the background.")
        confirmed = confirm_action(
            self.parent,
            "Maintain history",
            question,
            confirm_text="Compact now" if action == "compact" else "Rebuild now",
            cancel_text="Cancel",
            icon_name="database",
        )
        if not confirmed:
            return
        limit_settings = dict(host.settings)
        if action == "compact":
            # Preserve the scope the existing search index actually uses;
            # rebuilding is a separate explicit action.
            limit_settings["history_search_scope"] = host.settings.get(
                "history_search_index_scope", "all")
        limits = HistoryLimits.from_settings(limit_settings)
        job_scope = host.settings.get("history_search_scope", "all")
        self._history_job_scope = job_scope
        job = HistoryMaintenanceJob(
            host.store, action, limits=limits,
            scope=job_scope)
        receiver = _HistoryMaintenanceReceiver(self, action)
        job.signals.finished.connect(receiver.finished)
        job.signals.failed.connect(receiver.failed)
        job.signals.cancelled.connect(receiver.cancelled)
        self._history_job = job
        self._history_receiver = receiver
        self.history_compact_button.setEnabled(False)
        self.history_rebuild_button.setEnabled(False)
        self.history_storage_status.setText("Maintaining history…")
        workspace = getattr(host, "workspace_feature", None)
        coordinator = getattr(workspace, "save_coordinator", None)
        if coordinator is not None:
            coordinator.flush()
        if workspace is not None:
            workspace.maintenance_active = True
        host.pool.start(job)

    def _history_maintenance_finished(self, action, count):
        self._history_job = None
        self._history_receiver = None
        workspace = getattr(self.host, "workspace_feature", None)
        if workspace is not None:
            workspace.maintenance_active = False
        closing = bool(getattr(self.host, "closing", False))
        if action == "search":
            scope = getattr(self, "_history_job_scope", None) or (
                self.host.settings.get("history_search_scope", "all"))
            self.settings_service.set(
                "history_search_index_scope", scope,
                save="none" if closing else "immediate")
        self._history_job_scope = None
        if not closing:
            self.actions.save_data()
            if action == "search":
                self.toast.show(
                    f"Rebuilt search index for {count} conversations.")
            else:
                self.toast.show(f"Compacted {count} saved conversations.")
        self._refresh_history_storage_status()

    def _history_maintenance_failed(self, message):
        self._history_job = None
        self._history_receiver = None
        self._history_job_scope = None
        workspace = getattr(self.host, "workspace_feature", None)
        if workspace is not None:
            workspace.maintenance_active = False
        closing = bool(getattr(self.host, "closing", False))
        if not closing:
            self.actions.save_data()
            QMessageBox.warning(
                self.parent, "History maintenance failed", message)
        self._refresh_history_storage_status()

    def _history_maintenance_cancelled(self, action):
        self._history_job = None
        self._history_receiver = None
        self._history_job_scope = None
        workspace = getattr(self.host, "workspace_feature", None)
        if workspace is not None:
            workspace.maintenance_active = False
        closing = bool(getattr(self.host, "closing", False))
        if not closing:
            self.actions.save_data()
            self.toast.show(
                f"Cancelled history {'search rebuild' if action == 'search' else 'compaction'}.")
        self._refresh_history_storage_status()

    def _make_transfer_card(self, layout):
        transfer = QFrame()
        transfer_layout = section_layout(transfer)
        transfer_layout.addLayout(self.actions.card_heading("refresh", "Export and import"))
        transfer_layout.addWidget(label(
            "Exports preferences, prompts, state files, and profiles. API keys "
            "are excluded.", muted=True))
        transfer_row = QHBoxLayout()
        export_button = QPushButton("Export settings…")
        export_button.clicked.connect(self._export_settings)
        transfer_row.addWidget(export_button)
        import_button = QPushButton("Import settings…")
        import_button.clicked.connect(self._import_settings)
        transfer_row.addWidget(import_button)
        transfer_row.addStretch(1)
        transfer_layout.addLayout(transfer_row)
        layout.addWidget(transfer)

    def _make_reset_card(self, layout):
        reset = QFrame()
        reset_layout = section_layout(reset)
        reset_layout.addLayout(self.actions.card_heading("refresh", "Reset preferences"))
        reset_layout.addWidget(label(
            "Resets preferences only. Conversations, prompts, drafts, and state "
            "files are kept.", muted=True))
        reset_row = QHBoxLayout()
        self.reset_domain_combo = compact_dropdown(Dropdown())
        self.reset_domain_combo.setAccessibleName("Reset domain")
        self.reset_domain_combo.addItem("All preferences", "")
        for domain in sorted({entry.domain for entry in SETTING_SPECS.values()
                              if entry.lifecycle == PREFERENCE}):
            self.reset_domain_combo.addItem(domain.replace("_", " ").title(), domain)
        reset_row.addWidget(self.reset_domain_combo)
        reset_button = QPushButton("Reset…")
        reset_button.clicked.connect(self._reset_settings)
        reset_row.addWidget(reset_button)
        reset_row.addStretch(1)
        reset_layout.addLayout(reset_row)
        layout.addWidget(reset)

    def _make_clear_card(self, layout):
        clear = QFrame()
        clear_layout = section_layout(clear)
        clear_layout.addLayout(self.actions.card_heading("trash", "Clear data"))
        clear_layout.addWidget(label(
            "These actions cannot be undone.", muted=True))
        clear_row = QHBoxLayout()
        delete_chats = QPushButton("Delete conversations…")
        delete_chats.setObjectName("quiet")
        delete_chats.clicked.connect(self._clear_conversations)
        clear_row.addWidget(delete_chats)
        clear_drafts = QPushButton("Clear drafts…")
        clear_drafts.setObjectName("quiet")
        clear_drafts.clicked.connect(self._clear_drafts)
        clear_row.addWidget(clear_drafts)
        remove_credentials = QPushButton("Remove credentials…")
        remove_credentials.setObjectName("quiet")
        remove_credentials.clicked.connect(self._remove_credentials)
        clear_row.addWidget(remove_credentials)
        clear_row.addStretch(1)
        clear_layout.addLayout(clear_row)
        layout.addWidget(clear)

    def _make_location_card(self, layout, host):
        data_card = QFrame()
        data_layout = section_layout(data_card)
        data_layout.addLayout(self.actions.card_heading("folder", "Data location"))
        storage = getattr(host, "storage", None)
        home = storage.home if storage is not None else Path.home() / ".skynet"
        source = storage.describe_source() if storage is not None else "default location"
        data_path = label(str(home), muted=True)
        data_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        data_path.setWordWrap(True)
        data_layout.addWidget(data_path)
        data_layout.addWidget(label(f"This profile is using the {source}.", muted=True))
        data_row = QHBoxLayout()
        open_data = QPushButton("Open data folder")
        open_data.setObjectName("quiet")
        open_data.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(home)))
        )
        data_row.addWidget(open_data)
        data_row.addStretch(1)
        data_layout.addLayout(data_row)
        data_layout.addWidget(label(
            "Conversations in SQLite; settings and profiles in config.json; "
            "logs in logs/.", muted=True))
        layout.addWidget(data_card)

    def _make_logging_card(self, layout, host):
        logging_card = QFrame()
        logging_card.setProperty("last", True)
        logging_layout = section_layout(logging_card)
        logging_layout.addLayout(self.actions.card_heading("file", "Logging"))
        logging_row = QHBoxLayout()
        logging_row.addWidget(label("Log level"))
        self.log_level_combo = compact_dropdown(Dropdown())
        self.log_level_combo.setAccessibleName("Log level")
        for title, value in (("Debug", "DEBUG"), ("Info", "INFO"),
                             ("Warning", "WARNING"), ("Error", "ERROR")):
            self.log_level_combo.addItem(title, value)
        self.log_level_combo.setCurrentIndex(max(
            0, self.log_level_combo.findData(host.settings.get("log_level", "INFO"))))
        self.log_level_combo.currentIndexChanged.connect(
            lambda: self._log_level_changed(self.log_level_combo.currentData()))
        logging_row.addWidget(self.log_level_combo)
        logging_row.addStretch(1)
        logging_layout.addLayout(logging_row)
        retention_row = QHBoxLayout()
        retention_row.addWidget(label("Maximum size"))
        self.log_max_mb_spin = QSpinBox()
        self.log_max_mb_spin.setRange(1, 50)
        self.log_max_mb_spin.setSuffix(" MB")
        self.log_max_mb_spin.setValue(int(host.settings.get("log_max_mb", 5)))
        self.log_max_mb_spin.valueChanged.connect(self._log_retention_changed)
        retention_row.addWidget(self.log_max_mb_spin)
        retention_row.addWidget(label("Backups"))
        self.log_backup_count_spin = QSpinBox()
        self.log_backup_count_spin.setRange(1, 10)
        self.log_backup_count_spin.setValue(
            int(host.settings.get("log_backup_count", 3)))
        self.log_backup_count_spin.valueChanged.connect(self._log_retention_changed)
        retention_row.addWidget(self.log_backup_count_spin)
        retention_row.addStretch(1)
        logging_layout.addLayout(retention_row)
        logging_layout.addWidget(label(
            "Applies at the next log rollover.", muted=True))
        layout.addWidget(logging_card)


    def _export_settings(self):
        host = self.host
        path, _selected = QFileDialog.getSaveFileName(
            self.parent, "Export Skynet settings", "skynet-settings.json",
            "JSON files (*.json)")
        if not path:
            return
        try:
            atomic_write_json(Path(path), export_payload(host.settings, host.connections))
        except OSError as exc:
            QMessageBox.warning(self.parent, "Export failed", str(exc))
            return
        self.actions.show_toast(f"Exported settings and connections to {Path(path).name}.")

    def _import_settings(self):
        host = self.host
        path, _selected = QFileDialog.getOpenFileName(
            self.parent, "Import Skynet settings", "", "JSON files (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            settings, connections = import_payload(payload)
        except (OSError, json.JSONDecodeError, TransferError, ValueError) as exc:
            QMessageBox.warning(self.parent, "Import failed", str(exc))
            return
        confirmed = confirm_action(
            self.parent,
            "Import settings?",
            "Importing updates the settings in the file and replaces connection "
            "profiles when the file includes them. API keys are not included; "
            "re-enter them after import.\n\nContinue?",
            confirm_text="Import",
            cancel_text="Cancel",
            icon_name="file",
        )
        if not confirmed:
            return
        try:
            host.settings_service.apply(settings, save="none")
        except SettingsValidationError as exc:
            QMessageBox.warning(self.parent, "Import failed", str(exc))
            return
        if "connections" in payload:
            host.connections[:] = connections
            host.selected_connection_id = connections[0]["id"] if connections else ""
            host.data["selected_connection_id"] = host.selected_connection_id
        self.actions.save_data()
        self.actions.refresh_connection_choices(select=host.selected_connection_id)
        self.actions.render_connection_cards(force=True)
        self.actions.render_models(force=True)
        self.actions.refresh_settings_visibility()
        self._refresh_after_settings_apply()
        self.actions.show_toast(f"Imported settings and connections from {Path(path).name}.")

    def _reset_settings(self):
        host = self.host
        domain = self.reset_domain_combo.currentData() or None
        changes = host.settings_service.reset_preview(domain)
        if not changes:
            QMessageBox.information(self.parent, "Reset preferences", "Nothing to reset.")
            return
        keys = [key for key, _current, _default in changes]

        def short(value):
            text = repr(value)
            return text if len(text) <= 60 else text[:57] + "…"

        summary = "\n".join(
            f"{key}: {short(current)} → {short(default)}"
            for key, current, default in changes[:20])
        if len(keys) > 20:
            summary += f"\n…and {len(keys) - 20} more"
        confirmed = confirm_action(
            self.parent,
            "Reset preferences?",
            f"Reset these preferences to their defaults?\n\n{summary}\n\n"
            "Conversations, prompts, state files, drafts, and recovery state are kept.",
            confirm_text="Reset",
            cancel_text="Cancel",
            tone="danger",
            icon_name="refresh",
        )
        if not confirmed:
            return
        host.settings_service.reset(domain, save="immediate")
        self._refresh_after_settings_apply()

    def _clear_conversations(self):
        host = self.host
        if host.requests:
            QMessageBox.information(
                self.parent, "Delete conversations",
                "Stop active responses before deleting saved conversations.")
            return
        if not host.chats:
            QMessageBox.information(self.parent, "Delete conversations", "No saved conversations.")
            return
        answer, secure = confirm_secure_delete(
            self.parent,
            "Delete all conversations?",
            "Delete every saved conversation from this device? This cannot be undone.",
        )
        if not answer:
            return
        chat_ids = [chat["id"] for chat in host.chats]
        purge = getattr(self.actions, "purge_deleted_chats", None)
        if callable(purge):
            purge(chat_ids)
        else:
            host.conversations.remove_many(chat_ids)
        host.recents.clear()
        host._drafts.clear()
        host._context_drafts.clear()
        host._event_expansion.clear()
        host.chat_page_feature.scroll_positions.clear()
        session_chat_ids = getattr(host, "session_chat_ids", None)
        if session_chat_ids is not None:
            session_chat_ids.clear()
        queue = getattr(host, "queue", None)
        if queue is not None:
            queue.clear()
        for cache_name in ("_opencode_inbox_event_cache", "_opencode_compactions"):
            cache = getattr(host, cache_name, None)
            if isinstance(cache, dict):
                cache.clear()
        for key in ("chat_drafts", "context_drafts", "project_drafts", "inflight_requests"):
            host.settings[key] = {}
        host.settings["last_chat_id"] = ""
        host.settings["last_project_root"] = ""
        host.active_chat_id = None
        host.chat_page_feature.composer.clear()
        host.chat_page_feature.reset_conversation_search()
        host.chat_page_feature.drop_all_chat_views()
        host.chat_page_feature.render_chat()
        if secure:
            request_secure = getattr(host.conversations, "request_secure_delete", None)
            if callable(request_secure):
                request_secure()
        self.actions.save_data()
        self.actions.render_chat_list(force=True)
        self.actions.render_dashboard_chats()
        self.actions.render_sidebar_recent()
        if host.shell_feature.current_page == "Chat":
            self.actions.navigate("Dashboard")
        self.actions.show_toast("Deleted all saved conversations.")

    def _clear_drafts(self):
        host = self.host
        host._drafts.clear()
        host._context_drafts.clear()
        host.chat_page_feature.composer.clear()
        for key in ("chat_drafts", "context_drafts", "project_drafts", "inflight_requests"):
            host.settings[key] = {}
        self.actions.save_data()
        self.actions.show_toast("Cleared drafts and recovery state.")

    def _remove_credentials(self):
        host = self.host
        confirmed = confirm_action(
            self.parent,
            "Remove saved credentials?",
            "Remove saved API keys for every connection? You will need to "
            "re-enter them to use those endpoints.",
            confirm_text="Remove keys",
            cancel_text="Cancel",
            tone="danger",
            icon_name="shield",
        )
        if not confirmed:
            return
        delete = getattr(host.store, "delete_secret", None)
        for profile in host.connections:
            if callable(delete):
                delete(profile.get("id", ""))
            profile["api_key"] = ""
        self.actions.save_data()
        self.actions.render_connection_cards(force=True)
        self.actions.show_toast("Removed saved connection credentials.")

    def _history_setting_changed(self, enabled):
        host = self.host
        if not enabled and host.settings.get("save_history", True) and host.chats:
            confirmed = confirm_action(
                self.parent,
                "Disable saved history?",
                "Turning off history saving removes the saved conversations from this "
                "device the next time settings are saved. In-memory chats remain until "
                "Skynet closes.\n\nContinue?",
                confirm_text="Disable history",
                cancel_text="Cancel",
                tone="danger",
                icon_name="database",
            )
            if not confirmed:
                self.save_history_check.blockSignals(True)
                self.save_history_check.setChecked(True)
                self.save_history_check.blockSignals(False)
                return
        if enabled:
            # The database was cleared while history saving was disabled, so
            # re-enable must rewrite every in-memory conversation.
            host.conversations.mark_all_dirty()
        host.settings_service.set("save_history", bool(enabled), save="immediate")
        self.actions.render_chat_list()
        self.actions.render_dashboard_chats()
