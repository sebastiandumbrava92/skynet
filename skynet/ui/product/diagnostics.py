"""Structured diagnostics: memory, environment, connections, and events."""

from __future__ import annotations

import json
import platform
import time
from copy import deepcopy

from PySide6.QtCore import Qt, qVersion
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skynet.providers import OpenCodeClient
from skynet.settings import is_opencode_agent_provider
from skynet.ui.shared.widgets.components import (
    badge,
    card_layout,
    copy_with_feedback,
    label,
    scrollable,
    section_layout,
)
from skynet.version import __version__

_CONNECTION_KEYS = (
    "name", "provider", "url", "state", "last_error", "allow_insecure_http",
)
_EVENT_KEY_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_ENVIRONMENT_ROWS = (
    ("app", "Application"),
    ("runtime", "Runtime"),
    ("profile", "Profile home"),
    ("source", "Profile source"),
    ("config", "Configuration"),
    ("database", "History database"),
    ("recovery", "Recovery"),
    ("schema", "Storage schema"),
    ("warning", "Storage warning"),
)


class ProductDiagnosticsMixin:
    """Diagnostics page and the bounded in-memory event log."""

    def _make_diagnostics_page(self):
        host = self.host
        page, page_layout = self.actions.page_container()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        page_layout.addWidget(scrollable(content), 1)

        memory_card = QFrame(content)
        memory_layout = section_layout(memory_card)
        memory_layout.addLayout(self.actions.card_heading("chart", "Memory"))
        host.memory_summary_label = label("", muted=True)
        host.memory_summary_label.setObjectName("memorySummary")
        host.memory_summary_label.setWordWrap(True)
        memory_layout.addWidget(host.memory_summary_label)
        memory_actions = QHBoxLayout()
        host.free_memory_button = QPushButton("Free memory now", memory_card)
        host.free_memory_button.setObjectName("quiet")
        host.free_memory_button.clicked.connect(self._free_memory_now)
        memory_actions.addWidget(host.free_memory_button)
        memory_actions.addStretch(1)
        memory_layout.addLayout(memory_actions)
        layout.addWidget(memory_card)

        layout.addWidget(self._make_diagnostics_events_card(content))
        layout.addWidget(self._make_diagnostics_environment_card(content))
        layout.addWidget(self._make_diagnostics_connections_card(content))

        actions = QHBoxLayout()
        refresh = QPushButton("Refresh", content)
        refresh.clicked.connect(self._refresh_diagnostics)
        actions.addWidget(refresh)
        server = QPushButton("Server settings", content)
        host.server_settings_button = server
        server.setVisible(is_opencode_agent_provider(self.selected_profile()))
        server.clicked.connect(self._show_server_settings)
        actions.addWidget(server)
        actions.addStretch(1)
        copy = QPushButton("Copy JSON", content)
        copy.setToolTip("Copy the complete redacted diagnostics report.")
        copy.clicked.connect(
            lambda: copy_with_feedback(self._diagnostics_json(), copy))
        actions.addWidget(copy)
        layout.addLayout(actions)
        layout.addStretch(1)
        return page

    def _make_diagnostics_environment_card(self, parent):
        card_frame = QFrame(parent)
        card = card_layout(card_frame)
        card.addLayout(self.actions.card_heading("cpu", "Environment"))
        card.addWidget(label(
            "Runtime, profile, and storage paths. Sensitive values are redacted.",
            muted=True))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.diagnostics_environment_rows = {}
        for row, (key, title) in enumerate(_ENVIRONMENT_ROWS):
            key_label = label(title, "groupTitle")
            key_label.setAlignment(
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            value = label("", "diagnosticsValue")
            value.setWordWrap(True)
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(key_label, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, row, 1)
            self.diagnostics_environment_rows[key] = (key_label, value)
        card.addLayout(grid)
        return card_frame

    def _make_diagnostics_connections_card(self, parent):
        card_frame = QFrame(parent)
        card = card_layout(card_frame)
        card.addLayout(self.actions.card_heading("wifi", "Connections"))
        card.addWidget(label(
            "Endpoint state for saved connections.", muted=True))
        self.diagnostics_connections_host = QWidget(card_frame)
        self.diagnostics_connections_layout = QVBoxLayout(
            self.diagnostics_connections_host)
        self.diagnostics_connections_layout.setContentsMargins(0, 0, 0, 0)
        self.diagnostics_connections_layout.setSpacing(0)
        card.addWidget(self.diagnostics_connections_host)
        return card_frame

    def _make_diagnostics_events_card(self, parent):
        card_frame = QFrame(parent)
        card = card_layout(card_frame)
        heading = self.actions.card_heading("clock", "Recent activity")
        card.addLayout(heading)
        card.addWidget(label(
            "Newest first. Select an event for detail.", muted=True))

        filter_row = QHBoxLayout()
        self.diagnostics_filter = QLineEdit()
        self.diagnostics_filter.setPlaceholderText("Filter events…")
        self.diagnostics_filter.setAccessibleName("Filter diagnostic events")
        self.diagnostics_filter.setClearButtonEnabled(True)
        self.diagnostics_filter.textChanged.connect(self._render_diagnostics_events)
        filter_row.addWidget(self.diagnostics_filter, 1)
        self.diagnostics_clear_button = QPushButton("Clear")
        self.diagnostics_clear_button.setObjectName("quiet")
        self.diagnostics_clear_button.setToolTip("Clear the in-memory event log.")
        self.diagnostics_clear_button.clicked.connect(self._clear_diagnostics)
        filter_row.addWidget(self.diagnostics_clear_button)
        card.addLayout(filter_row)

        self.diagnostics_event_count = label("", muted=True)
        card.addWidget(self.diagnostics_event_count)
        self.diagnostics_events = QTreeWidget()
        self.diagnostics_events.setObjectName("diagnosticsEvents")
        self.diagnostics_events.setAccessibleName("Recent diagnostic events")
        self.diagnostics_events.setColumnCount(3)
        self.diagnostics_events.setHeaderLabels(["Time", "Event", "Detail"])
        self.diagnostics_events.setRootIsDecorated(False)
        self.diagnostics_events.setWordWrap(True)
        self.diagnostics_events.setAlternatingRowColors(False)
        self.diagnostics_events.setMinimumHeight(220)
        self.diagnostics_events.setMaximumHeight(400)
        header = self.diagnostics_events.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(True)
        self.diagnostics_events.setColumnWidth(1, 190)
        self.diagnostics_events.itemSelectionChanged.connect(
            self._show_diagnostics_detail)
        card.addWidget(self.diagnostics_events)
        self.diagnostics_events_empty = label("", muted=True)
        card.addWidget(self.diagnostics_events_empty)
        self.diagnostics_detail = QPlainTextEdit()
        self.diagnostics_detail.setObjectName("diagnosticsDetail")
        self.diagnostics_detail.setReadOnly(True)
        self.diagnostics_detail.setAccessibleName(
            "Selected diagnostic event detail")
        self.diagnostics_detail.setPlaceholderText(
            "Select an event to view its full detail.")
        self.diagnostics_detail.setMinimumHeight(72)
        self.diagnostics_detail.setMaximumHeight(150)
        card.addWidget(self.diagnostics_detail)
        return card_frame

    def _show_diagnostics_detail(self):
        tree = getattr(self, "diagnostics_events", None)
        view = getattr(self, "diagnostics_detail", None)
        if tree is None or view is None:
            return
        selected = tree.selectedItems()
        if not selected:
            view.clear()
            return
        item = selected[0]
        detail = item.data(0, Qt.ItemDataRole.UserRole) or ""
        header = f"{item.text(0)} · {item.text(1)}"
        view.setPlainText(f"{header}\n\n{detail}" if detail else header)

    # -- event log --------------------------------------------------------
    def _record_diagnostic(self, event, detail=''):
        host = self.host
        host._diagnostics.append({
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'event': event,
            'detail': self._redact(detail),
        })
        tabs = getattr(host, 'settings_tabs', None)
        if (tabs is not None
                and host.shell_feature.current_page == 'Settings'
                and tabs.tabText(tabs.currentIndex()) == 'Diagnostics'):
            self._refresh_diagnostics()

    def _clear_diagnostics(self):
        self.host._diagnostics.clear()
        self._refresh_diagnostics()
        if callable(getattr(self, "show_toast", None)):
            self.show_toast("Cleared diagnostic events.", timeout=4000)

    @staticmethod
    def _detail_text(detail):
        if detail is None:
            return ""
        if isinstance(detail, str):
            return detail
        if isinstance(detail, (dict, list, tuple)) and not detail:
            return ""
        try:
            return json.dumps(detail, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            return str(detail)

    @staticmethod
    def _pretty_detail(detail):
        if isinstance(detail, (dict, list, tuple)):
            try:
                return json.dumps(
                    detail, ensure_ascii=False, sort_keys=True, indent=2)
            except (TypeError, ValueError):
                return str(detail)
        return str(detail)

    @classmethod
    def _summary_detail(cls, detail):
        if isinstance(detail, dict):
            parts = []
            for key, value in detail.items():
                if isinstance(value, (dict, list, tuple)):
                    rendered = json.dumps(
                        value, ensure_ascii=False, sort_keys=True)
                else:
                    rendered = "" if value is None else str(value)
                parts.append(f"{key}: {rendered}")
            return " · ".join(parts)
        return cls._detail_text(detail)

    @classmethod
    def _compact_detail(cls, detail, limit=160):
        text = " ".join(cls._summary_detail(detail).split())
        return text if len(text) <= limit else text[:limit - 1] + "…"

    def _render_diagnostics_events(self):
        tree = getattr(self, "diagnostics_events", None)
        if tree is None:
            return
        events = self._redact(list(self.host._diagnostics))
        query = ""
        filter_box = getattr(self, "diagnostics_filter", None)
        if filter_box is not None:
            query = filter_box.text().strip().casefold()
        matched = []
        for event in reversed(events):
            if not isinstance(event, dict):
                continue
            when = str(event.get("time") or "")
            name = str(event.get("event") or "")
            detail = event.get("detail")
            searchable = f"{when} {name} {self._detail_text(detail)}".casefold()
            if query and query not in searchable:
                continue
            matched.append((when, name, detail))

        selected = tree.selectedItems()
        selected_key = selected[0].data(0, _EVENT_KEY_ROLE) if selected else None
        detail_view = getattr(self, "diagnostics_detail", None)
        if detail_view is not None:
            detail_view.clear()
        restored = None
        tree.setUpdatesEnabled(False)
        try:
            tree.clear()
            for when, name, detail in matched:
                item = QTreeWidgetItem([
                    when, name, self._compact_detail(detail)])
                full = self._pretty_detail(detail)
                key = (when, name, full)
                item.setData(0, Qt.ItemDataRole.UserRole, full)
                item.setData(0, _EVENT_KEY_ROLE, key)
                item.setToolTip(0, when)
                item.setToolTip(1, name)
                if full:
                    item.setToolTip(2, full[:4000])
                tree.addTopLevelItem(item)
                if key == selected_key:
                    restored = item
        finally:
            tree.setUpdatesEnabled(True)
        if restored is not None:
            tree.setCurrentItem(restored)

        total = len(events)
        count = getattr(self, "diagnostics_event_count", None)
        if count is not None:
            if query:
                count.setText(f"{len(matched)} of {total} events match the filter.")
            else:
                count.setText(f"{total} events · newest first")
        clear = getattr(self, "diagnostics_clear_button", None)
        if clear is not None:
            clear.setEnabled(bool(total))
        empty = getattr(self, "diagnostics_events_empty", None)
        if empty is not None:
            if matched:
                empty.hide()
                tree.show()
            else:
                tree.hide()
                empty.setText(
                    "No events match this filter." if query
                    else "No diagnostic events yet.")
                empty.show()

    # -- environment and connections -------------------------------------
    def _refresh_diagnostics_environment(self, storage):
        rows = getattr(self, "diagnostics_environment_rows", None)
        if not rows:
            return
        storage = storage if isinstance(storage, dict) else {}
        history = storage.get("history")
        history = history if isinstance(history, dict) else {}

        schema = []
        if storage.get("config_version") is not None:
            schema.append(f"config v{storage['config_version']}")
        if storage.get("layout_version") is not None:
            schema.append(f"layout v{storage['layout_version']}")
        if history.get("schema_version") is not None:
            schema.append(f"history v{history['schema_version']}")
        if history.get("journal_mode"):
            schema.append(f"{history['journal_mode']} journal")

        values = {
            "app": f"Skynet {__version__}",
            "runtime": f"Python {platform.python_version()} · Qt {qVersion()}",
            "profile": str(storage.get("home") or "Unavailable"),
            "source": str(storage.get("source") or "Unavailable"),
            "config": str(storage.get("config") or "Unavailable"),
            "database": str(storage.get("database") or "Unavailable"),
            "recovery": str(storage.get("recovery") or "Unavailable"),
            "schema": " · ".join(schema) or "Unavailable",
        }
        warnings = []
        for warning in (storage.get("warning"), history.get("warning"),
                        storage.get("error"), history.get("error")):
            if warning and str(warning) not in warnings:
                warnings.append(str(warning))
        values["warning"] = " · ".join(warnings) or "None"

        for key, value in values.items():
            pair = rows.get(key)
            if pair is None:
                continue
            key_label, value_label = pair
            value_label.setText(value)
            if key == "warning":
                has_warning = value != "None"
                key_label.setVisible(has_warning)
                value_label.setVisible(has_warning)
                state = "warn" if has_warning else ""
                if value_label.property("state") != state:
                    value_label.setProperty("state", state)
                    value_label.style().unpolish(value_label)
                    value_label.style().polish(value_label)
            if key in {"config", "database", "recovery", "profile"}:
                value_label.setToolTip(value)
            if key == "runtime":
                value_label.setToolTip(platform.python_implementation())

    def _refresh_diagnostics_connections(self):
        host = getattr(self, "diagnostics_connections_host", None)
        layout = getattr(self, "diagnostics_connections_layout", None)
        if host is None or layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        profiles = list(self.connections)
        if not profiles:
            layout.addWidget(label(
                "No connections are configured yet.", muted=True))
            return

        for profile in profiles:
            layout.addWidget(self._diagnostics_connection_row(profile, host))

    def _diagnostics_connection_row(self, profile, parent):
        row = QFrame(parent)
        row.setObjectName("subtlePanel")
        body = QHBoxLayout(row)
        body.setContentsMargins(0, 9, 0, 9)
        body.setSpacing(12)

        text = QVBoxLayout()
        text.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setSpacing(7)
        name_row.addWidget(label(
            str(profile.get("name") or "Unnamed connection"), "rowTitle"))
        if profile.get("allow_insecure_http"):
            name_row.addWidget(badge("Insecure HTTP", "warn"))
        name_row.addStretch(1)
        text.addLayout(name_row)

        provider = str(profile.get("provider") or "Unknown provider")
        url = str(profile.get("url") or "Auto-discovered local service")
        meta = label(f"{provider} · {url}", muted=True)
        meta.setTextFormat(Qt.TextFormat.PlainText)
        meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        meta.setToolTip(url)
        text.addWidget(meta)

        error = str(profile.get("last_error") or "")
        if error:
            error_label = label(error, "inlineError")
            error_label.setWordWrap(True)
            error_label.setTextFormat(Qt.TextFormat.PlainText)
            text.addWidget(error_label)
        body.addLayout(text, 1)

        state = str(profile.get("state") or "Not checked")
        tone = ("ok" if state == "Connected" else "danger"
                if state == "Unavailable" else "warn"
                if state == "Checking…" else "")
        body.addWidget(
            badge(state, tone), 0, Qt.AlignmentFlag.AlignTop)
        return row

    # -- refresh and payload ----------------------------------------------
    def _refresh_diagnostics(self):
        host = self.host
        self._refresh_memory_summary()
        storage = {}
        diagnostics = getattr(host.store, "diagnostics", None)
        if callable(diagnostics):
            try:
                storage = diagnostics()
            except Exception as exc:  # noqa: BLE001 - diagnostics must not break settings
                storage = {"error": str(exc)}
        self._refresh_diagnostics_environment(storage)
        self._refresh_diagnostics_connections()
        self._render_diagnostics_events()

    def _diagnostics_payload(self):
        host = self.host
        payload = {
            "application": {
                "version": __version__,
                "python": platform.python_version(),
                "qt": qVersion(),
                "platform": platform.platform(),
            },
            "events": list(host._diagnostics),
            "memory": self._memory_payload(),
            "connections": [
                {key: profile.get(key) for key in _CONNECTION_KEYS}
                for profile in self.connections
            ],
        }
        diagnostics = getattr(host.store, "diagnostics", None)
        if callable(diagnostics):
            try:
                payload["storage"] = diagnostics()
            except Exception as exc:  # noqa: BLE001 - boundary: keep the report usable
                payload["storage"] = {"error": str(exc)}
        return self._redact(payload)

    def _diagnostics_json(self):
        return json.dumps(
            self._diagnostics_payload(), ensure_ascii=False, indent=2)

    @staticmethod
    def _format_bytes(value):
        if not isinstance(value, (int, float)):
            return "Unavailable"
        return f"{value / 1_000_000:.0f} MB"

    def _memory_payload(self):
        host = self.host
        page = getattr(host, "chat_page_feature", None)
        status = page.memory_status() if page is not None else {}
        db_size = None
        storage = getattr(host.store, "storage", None)
        db_path = getattr(storage, "db_path", None)
        if db_path is not None:
            try:
                db_size = db_path.stat().st_size
            except OSError:
                db_size = None
        payload = dict(status)
        payload["history_db_bytes"] = db_size
        payload["conversations"] = len(getattr(host, "chats", ()))
        return payload

    def _refresh_memory_summary(self):
        host = self.host
        summary = getattr(host, "memory_summary_label", None)
        if summary is None:
            return
        payload = self._memory_payload()
        lines = [
            (f"RSS {self._format_bytes(payload.get('rss'))}"
             f" · peak {self._format_bytes(payload.get('peak'))}"
             f" · swap {self._format_bytes(payload.get('swap'))}"),
            (f"Loaded transcripts {payload.get('loaded_transcripts', 0)}"
             f" · cached views {payload.get('cached_views', 0)}"),
            (f"History database {self._format_bytes(payload.get('history_db_bytes'))}"
             f" · {payload.get('conversations', 0)} conversations"),
        ]
        try:
            summary.setText("\n".join(lines))
        except RuntimeError:
            pass

    def _free_memory_now(self):
        host = self.host
        page = getattr(host, "chat_page_feature", None)
        release = getattr(page, "release_inactive_memory", None)
        if not callable(release):
            return
        button = getattr(host, "free_memory_button", None)
        if button is not None:
            button.setEnabled(False)
        try:
            result = release(include_views=True)
        finally:
            if button is not None:
                try:
                    button.setEnabled(True)
                except RuntimeError:
                    pass
        self._refresh_diagnostics()
        if callable(getattr(self, "show_toast", None)):
            self.show_toast(
                f"Released {result.released_transcripts} transcripts and "
                f"{result.released_views} cached views.", timeout=5000)

    def _show_server_settings(self):
        profile = deepcopy(self.selected_profile() or {})
        if not is_opencode_agent_provider(profile):
            self.show_toast('Select an OpenCode model first.')
            return
        dialog = QDialog(self.parent)
        dialog.setWindowTitle('Server settings')
        dialog.resize(780, 580)
        layout = QVBoxLayout(dialog)
        view = QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setObjectName('monoEditor')
        layout.addWidget(view)
        view.setPlainText('Loading…')
        state = {'closed': False}
        dialog.finished.connect(lambda *_: state.update(closed=True))

        def ready(payload):
            if not state['closed']:
                view.setPlainText(json.dumps(
                    self._redact(payload), ensure_ascii=False, indent=2))

        def failed(message):
            if not state['closed']:
                view.setPlainText(self._redact(message))

        proxy_url = str(self.settings.get('proxy_url', ''))
        self._run_read(
            lambda: OpenCodeClient(
                profile.get('url', ''),
                profile.get('api_key', ''),
                proxy_url=proxy_url,
            ).request('GET', '/api/config'),
            ready, failed)
        dialog.exec()
        dialog.deleteLater()
