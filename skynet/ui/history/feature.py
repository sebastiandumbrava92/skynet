"""Extracted page and feature behavior for Skynet: HistoryMixin."""

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from skynet.domain.chat_data import (
    SEARCH_FIELD_KEYS,
    chat_message_count,
    message_character_count,
    model_context_limit,
)
from skynet.domain.injection import pick
from skynet.ui.history.deletion import HistoryDeletionMixin
from skynet.ui.history.empty import build_history_empty
from skynet.ui.history.export import HistoryExportMixin
from skynet.ui.history.export_dialog import HistoryBatchExportMixin
from skynet.ui.history.search import (
    _HISTORY_MATCH_MODES,
    _HISTORY_SEARCH_SCOPES,
    HistorySearchMixin,
)
from skynet.ui.history.state import HistoryState
from skynet.ui.ports.host_adapters import (
    HostPageActions,
    HostPersistence,
    HostStatusSink,
    HostToastSink,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.widgets.conversation_list import (
    HISTORY_STATUS_ROLE,
    ConversationList,
    ConversationPage,
)
from skynet.ui.shared.widgets.history_delegate import HistoryItemDelegate
from skynet.ui.shared.widgets.selectors import Dropdown


class HistoryFeature(
        HistoryExportMixin, HistoryBatchExportMixin,
        HistorySearchMixin, HistoryDeletionMixin):
    """Explicit history feature; the window is the host."""

    def __init__(
        self,
        host: HistoryState | None = None,
        *,
        settings=None,
        settings_service=None,
        chats=None,
        recents=None,
        conversations=None,
        active_chat_id=None,
        context_drafts=None,
        drafts=None,
        event_expansion=None,
        persistence=None,
        toast=None,
        status=None,
        parent=None,
        actions=None,
        search_chat_ids=None,
        search_text_for_chat=None,
        search_fields_for_chat=None,
        search_fields_for_chats=None,
        run_read=None,
    ):
        self._host, self.actions = host, actions or HostPageActions(host)
        self.settings = pick(settings, host, "settings", {})
        self.settings_service = pick(settings_service, host, "settings_service")
        self.chats = pick(chats, host, "chats", [])
        self.recents = pick(recents, host, "recents")
        self.conversations = pick(conversations, host, "conversations")
        self.active_chat_id = active_chat_id or (lambda: getattr(host, "active_chat_id", ""))
        self.context_drafts = pick(context_drafts, host, "_context_drafts", {})
        self.drafts = pick(drafts, host, "_drafts", {})
        self.event_expansion = pick(event_expansion, host, "_event_expansion", {})
        self.persistence = persistence or HostPersistence(host)
        self.toast = toast or HostToastSink(host)
        self.status = status or HostStatusSink(host)
        self.parent = parent or host
        # Storage-backed projections keep History from parsing every transcript.
        self.search_chat_ids = search_chat_ids
        self.search_text_for_chat = search_text_for_chat
        self.search_fields_for_chat = search_fields_for_chat
        self.search_fields_for_chats = search_fields_for_chats
        self.run_read = run_read if callable(run_read) else None
        self._history_match_fields: dict[str, Any] = {}
        self._history_search_cache: dict[str, Any] = {}
        self._history_search_generation = 0
        self._history_search_job = None
        changed = getattr(self.settings_service, "changed", None)
        if changed is not None:
            changed.connect(self._history_setting_changed)

    def _make_chats_page(self):
        host = self._host
        page = ConversationPage(max_content_width=1240)
        _, layout = self.actions.page_container(page.content)
        page.setObjectName("historyPage")
        layout.setSpacing(16)
        self._make_history_toolbar(layout, host)
        self._make_history_actions(layout)
        self._make_history_list(layout, page)
        build_history_empty(self, layout)
        # The History page is not the startup page; fill it after the window
        # has had a chance to paint instead of blocking construction on a full
        # metadata pass over the saved history.
        QTimer.singleShot(0, self.parent, self._render_chat_list)
        return page

    def _make_history_toolbar(self, layout, host):
        history_toolbar = QFrame()
        history_toolbar.setObjectName("historyToolbar")
        toolbar_layout = QVBoxLayout(history_toolbar)
        toolbar_layout.setContentsMargins(0, 0, 0, 12)
        toolbar_layout.setSpacing(8)
        search_row = QHBoxLayout()
        search_row.setSpacing(10)
        self.history_search = QLineEdit()
        self.history_search.setObjectName("historySearch")
        self.history_search.setPlaceholderText("Search chats and messages…")
        self.history_search.setClearButtonEnabled(True)
        self.history_search.setMinimumHeight(38)
        self.history_search.addAction(icon("search", theme_color("text_faint"), 16),
                                      QLineEdit.ActionPosition.LeadingPosition)
        self._search_timer = QTimer(self.parent)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(140)
        self._search_timer.timeout.connect(self._apply_history_search)
        self.history_search.textChanged.connect(self._schedule_history_search)
        self.history_search.installEventFilter(self.parent)
        self.history_search.setAccessibleName("Search conversations")
        self.history_search.setToolTip("Press Enter to search; Esc clears the search")
        self.history_search.returnPressed.connect(self._apply_history_search)
        clear_search = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.history_search)
        clear_search.setContext(Qt.ShortcutContext.WidgetShortcut)
        clear_search.activated.connect(self.history_search.clear)
        search_row.addWidget(self.history_search, 1)
        self.history_search_button = QPushButton("Search")
        self.history_search_button.setObjectName("quiet")
        self.history_search_button.setAccessibleName("Search history")
        self.history_search_button.clicked.connect(self._apply_history_search)
        search_row.addWidget(self.history_search_button)
        self.history_filter = "all"
        self.history_filter_buttons = {}
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_group = QButtonGroup(self.parent)
        filter_group.setExclusive(True)
        for key, title in (("all", "All"), ("recent", "Recent"),
                           ("favorites", "Favorites"), ("running", "Running")):
            button = QPushButton(title)
            button.setObjectName("historyFilter")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(key == "all")
            button.setAccessibleName(f"Show {title.lower()} conversations")
            filter_group.addButton(button)
            self.history_filter_buttons[key] = button
            filter_row.addWidget(button)
            button.clicked.connect(lambda checked=False, value=key: self._history_filter_changed(value))
        filter_row.addStretch(1)
        self.history_sort = Dropdown()
        self.history_sort.setAccessibleName("Sort conversations")
        self.history_sort.setToolTip("Choose how conversations are ordered")
        for title, value in (("Newest first", "newest"), ("Oldest first", "oldest"),
                             ("Title A–Z", "title")):
            self.history_sort.addItem(title, value)
        saved_sort = str(self.settings.get("history_sort", "newest"))
        saved_index = self.history_sort.findData(saved_sort)
        self.history_sort.setCurrentIndex(max(saved_index, 0))
        self.history_sort.currentIndexChanged.connect(self._history_sort_changed)
        search_row.addWidget(self.history_sort)
        toolbar_layout.addLayout(search_row)
        self.history_filters_button = QPushButton('Filters')
        self.history_filters_button.setObjectName('filterChip')
        self.history_filters_button.setIcon(icon('sliders', theme_color('text_muted'), 14))
        self.history_filters_button.setCheckable(True)
        self.history_filters_button.setAccessibleName('Show additional history filters')
        filter_row.addWidget(self.history_filters_button)
        self.history_advanced_button = QPushButton('Advanced')
        self.history_advanced_button.setObjectName('filterChip')
        self.history_advanced_button.setIcon(
            icon('chevron-down', theme_color('text_muted'), 13))
        self.history_advanced_button.setIconSize(QSize(13, 13))
        self.history_advanced_button.setCheckable(True)
        self.history_advanced_button.setAccessibleName('Show advanced history search')
        self.history_advanced_button.setToolTip(
            'Choose which conversation content to search')
        filter_row.addWidget(self.history_advanced_button)
        toolbar_layout.addLayout(filter_row)
        self.history_facets = QWidget()
        facets = QHBoxLayout(self.history_facets)
        facets.setContentsMargins(0, 4, 0, 0)
        facets.setSpacing(8)
        self.history_project = Dropdown()
        self.history_project.setAccessibleName("Filter by project")
        self.history_model = Dropdown()
        self.history_model.setAccessibleName("Filter by model")
        self.history_source = Dropdown()
        self.history_source.setAccessibleName("Filter by source")
        for title, key in (("All sources", ""), ("Local", "local"),
                           ("OpenCode", "opencode")):
            self.history_source.addItem(title, key)
        for combo in (self.history_project, self.history_model, self.history_source):
            combo.currentIndexChanged.connect(lambda *_: self._filter_chats(self.history_search.text()))
            facets.addWidget(combo, 1)
        toolbar_layout.addWidget(self.history_facets)
        self.history_facets.hide()
        self.history_filters_button.toggled.connect(self.history_facets.setVisible)
        self._make_advanced_search(toolbar_layout)
        self.history_advanced_button.toggled.connect(self._toggle_advanced_search)
        layout.addWidget(history_toolbar)

    def _make_advanced_search(self, toolbar_layout):
        self.history_advanced = QWidget()
        advanced = QVBoxLayout(self.history_advanced)
        advanced.setContentsMargins(0, 6, 0, 0)
        advanced.setSpacing(7)

        self.history_scope_buttons = {}
        for row_index, entries in enumerate((
                _HISTORY_SEARCH_SCOPES[:3], _HISTORY_SEARCH_SCOPES[3:])):
            scope_row = QHBoxLayout()
            scope_row.setSpacing(6)
            if row_index == 0:
                scope_row.addWidget(label("Search in", "groupTitle"))
            else:
                scope_row.addSpacing(60)
            for key, title, _icon_name in entries:
                button = QPushButton(title.replace("&", "&&"))
                button.setObjectName("historyFilter")
                button.setCheckable(True)
                button.setChecked(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setAccessibleName(f"Include {title.casefold()} in search")
                button.setToolTip(f"Include {title.casefold()} in the search")
                button.toggled.connect(
                    lambda checked=False, value=key:
                    self._history_scope_changed(value, checked))
                self.history_scope_buttons[key] = button
                scope_row.addWidget(button)
            scope_row.addStretch(1)
            advanced.addLayout(scope_row)

        options = QHBoxLayout()
        options.setSpacing(8)
        options.addWidget(label("Match", "groupTitle"))
        self.history_match = Dropdown()
        self.history_match.setAccessibleName("Advanced search match mode")
        self.history_match.setToolTip("How multiple search words are combined")
        for title, value in _HISTORY_MATCH_MODES:
            self.history_match.addItem(title, value)
        self.history_match.currentIndexChanged.connect(self._history_match_changed)
        options.addWidget(self.history_match)
        options.addStretch(1)
        self.history_search_reset = QPushButton("Reset")
        self.history_search_reset.setObjectName("quiet")
        self.history_search_reset.setIcon(
            icon("refresh", theme_color("text_muted"), 13))
        self.history_search_reset.setIconSize(QSize(13, 13))
        self.history_search_reset.setToolTip(
            "Search every content type using phrase matching")
        self.history_search_reset.clicked.connect(self._reset_advanced_search)
        options.addWidget(self.history_search_reset)
        advanced.addLayout(options)

        self._apply_search_scope_availability()
        self.history_advanced.hide()
        toolbar_layout.addWidget(self.history_advanced)

    def _history_setting_changed(self, _domain, key):
        if key not in ("history_search_scope", "history_search_index_scope"):
            return
        self._apply_search_scope_availability()
        if hasattr(self, "history_search"):
            self._apply_history_search()

    def _apply_search_scope_availability(self):
        """Disable search scopes that the persisted index does not contain."""
        buttons = getattr(self, "history_scope_buttons", None)
        if not buttons:
            return
        scope = self.settings.get("history_search_scope", "all")
        allowed = {
            "all": set(SEARCH_FIELD_KEYS),
            "text": {"user", "assistant", "thinking", "files", "meta"},
            "messages": {"user", "assistant", "meta"},
        }.get(scope, set(SEARCH_FIELD_KEYS))
        for key, button in buttons.items():
            enabled = key in allowed
            if not enabled:
                button.setChecked(False)
            button.setEnabled(enabled)
            button.setToolTip(
                f"Include {key.casefold()} in the search" if enabled
                else "Not included by the current history search scope. "
                     "Change Search index in Settings → Privacy.")

    def _advanced_search_active(self):
        button = getattr(self, "history_advanced_button", None)
        return bool(button is not None and (button.isChecked()
                    or self._advanced_search_fields() != list(SEARCH_FIELD_KEYS)
                    or self._advanced_search_mode() != "phrase"))

    def _update_advanced_summary(self):
        button = self.history_advanced_button
        fields = self._advanced_search_fields()
        custom = fields != list(SEARCH_FIELD_KEYS) or self._advanced_search_mode() != "phrase"
        button.setText("Advanced · active" if custom else "Advanced")
        labels = {key: title for key, title, _icon in _HISTORY_SEARCH_SCOPES}
        summary = ', '.join(labels[key] for key in fields)
        button.setToolTip(f"Search in: {summary}. Match: {self.history_match.currentText()}. "
                          "These options also apply when the panel is closed.")
        self.history_search.setPlaceholderText(
            "Search selected content…" if custom else "Search chats and messages…")

    def _history_match_changed(self, *_args):
        self._update_advanced_summary()
        self._apply_history_search()

    def _advanced_search_fields(self):
        buttons = getattr(self, "history_scope_buttons", {})
        selected = [
            key for key, button in buttons.items()
            if button.isChecked()
        ]
        return selected or list(SEARCH_FIELD_KEYS)

    def _advanced_search_mode(self):
        match = getattr(self, "history_match", None)
        return str(match.currentData() or "phrase") if match is not None else "phrase"

    def _history_scope_changed(self, key, checked):
        button = self.history_scope_buttons.get(key)
        if (not checked and button is not None
                and not any(item.isChecked()
                            for item in self.history_scope_buttons.values())):
            # Keep one scope active; an empty selection is indistinguishable
            # from an accidental no-op.
            button.setChecked(True)
            return
        self._update_advanced_summary()
        self._apply_history_search()

    def _reset_advanced_search(self):
        for button in self.history_scope_buttons.values():
            button.blockSignals(True)
            button.setChecked(button.isEnabled())
            button.blockSignals(False)
        self.history_match.blockSignals(True)
        self.history_match.setCurrentIndex(0)
        self.history_match.blockSignals(False)
        self._update_advanced_summary()
        self._apply_history_search()

    def _toggle_advanced_search(self, visible):
        self.history_advanced.setVisible(visible)
        self.history_advanced_button.setIcon(icon(
            'chevron-up' if visible else 'chevron-down',
            theme_color('text_muted'), 13))
        self._update_advanced_summary()
        self._apply_history_search()

    def _make_history_actions(self, layout):
        history_actions = QHBoxLayout()
        self.history_results = label("", muted=True)
        self.history_results.setWordWrap(False)
        history_actions.addWidget(self.history_results)
        history_actions.addStretch(1)
        self.delete_chat_button = QPushButton("Delete selected")
        self.delete_chat_button.setObjectName("quiet")
        self.delete_chat_button.setIcon(icon("trash", theme_color("danger"), 14))
        self.delete_chat_button.setIconSize(QSize(14, 14))
        self.delete_chat_button.setEnabled(False)
        self.delete_chat_button.clicked.connect(self._delete_selected_chat)
        history_actions.addWidget(self.delete_chat_button)
        self.history_manage_button = QPushButton('Manage history')
        self.history_manage_button.setObjectName('quiet')
        self.history_manage_button.setIcon(icon('more', theme_color('text_muted'), 16))
        self.history_manage_menu = QMenu(self.history_manage_button)
        self.export_history_action = self.history_manage_menu.addAction(
            'Export…')
        self.export_history_action.triggered.connect(
            self._export_selected_history)
        self.history_manage_menu.aboutToShow.connect(
            self._remember_export_selection)
        self.history_manage_menu.addSeparator()
        self.delete_project_history_menu = self.history_manage_menu.addMenu('Delete project history…')
        self.delete_project_history_action = self.delete_project_history_menu.menuAction()
        self.delete_project_history_menu.aboutToShow.connect(self._populate_project_history_menu)
        self.history_manage_menu.addSeparator()
        self.delete_all_history_action = self.history_manage_menu.addAction('Delete all history…')
        self.delete_all_history_action.triggered.connect(self._delete_all_history)
        self.history_manage_button.setMenu(self.history_manage_menu)
        history_actions.addWidget(self.history_manage_button)
        layout.addLayout(history_actions)

    def _make_history_list(self, layout, page):
        self.history_list = ConversationList()
        self.history_list.setObjectName("historyList")
        self.history_list.setAccessibleName("Conversation history")
        self.history_list.setToolTip(
            "Double-click to open · Ctrl-click to select several")
        page.bind_list(self.history_list, self.history_search,
                       selection_actions=(self.delete_chat_button,
                                          self.history_manage_button))
        self.history_list.setItemDelegate(HistoryItemDelegate(self.history_list, flat=True))
        self.history_list.itemDoubleClicked.connect(self._history_chat_clicked)
        self.history_list.itemSelectionChanged.connect(self._update_delete_chat_button)
        self.actions.install_context_menu(self.history_list.viewport(), self._chat_context_menu)
        layout.addWidget(self.history_list, 1)

    def _history_chat_version(self, chat):
        count = chat.get("message_count")
        chars = chat.get("content_chars")
        if not isinstance(count, int) or isinstance(count, bool):
            count = None
        if not isinstance(chars, int) or isinstance(chars, bool):
            chars = None
        if count is None or chars is None:
            messages = chat.get("messages") or []
            count = len(messages)
            chars = sum(message_character_count(message) for message in messages)
        return (
            id(chat), chat.get("updated"), count, chars,
            chat.get("title"), chat.get("model"), chat.get("project_root"),
            bool(chat.get("favorite")), chat.get("connection_name"),
            bool(chat.get("opencode_session_id")), chat.get("compact_iteration"),
            bool(chat.get("archived")), str(chat.get("chat_visibility") or ""),
        )

    def _render_chat_list(self, force=False):
        host = self._host
        if not hasattr(host, "history_list"):
            return
        # Keep the sidebar current even when the History page is hidden. The
        # full row reconciliation is deferred until the page is shown.
        self.actions.render_sidebar_recent()
        if not force and host.shell_feature.current_page != "History":
            self._history_dirty = True
            return
        self._history_dirty = False
        seen = set()
        candidates = []
        for chat in self.chats:
            chat_id = chat.get("id")
            if not chat_id or chat_id in seen or chat.get("archived"):
                continue
            seen.add(chat_id)
            candidates.append(chat)
        visible = self._sorted_history_chats(candidates)
        self.history_list.sync_rows(((chat['id'], chat) for chat in visible), self._update_history_row)
        self._filter_chats(getattr(host, "chat_query", ""))
        self._update_delete_chat_button()

    def _update_history_row(self, item, chat):
        title = chat.get("title", "New chat")
        metadata, full_metadata = self._history_metadata(chat)
        status = self.actions.chat_job_status(chat.get("id", ""))
        if status:
            metadata = f"{status}  ·  {metadata}" if metadata else status
            full_metadata = f"Status: {status}\n{full_metadata}"
        preview = chat.get("preview")
        if not isinstance(preview, str):
            preview = ""
            messages = chat.get("messages", [])
            if not (getattr(messages, "_lazy_messages", False)
                    and not getattr(messages, "loaded", False)):
                for message in reversed(messages):
                    if message.get("role") == "user" and message.get("content"):
                        preview = re.sub(
                            r"\s+", " ", str(message["content"])).strip()
                        break
        updated = chat.get("updated", 0)
        favorite = bool(chat.get("favorite"))
        signature = (
            title, metadata, full_metadata, status, preview, updated, favorite)
        signature_role = Qt.ItemDataRole.UserRole + 9
        if item.data(signature_role) == signature:
            return
        item.setText(title)
        item.setData(HISTORY_STATUS_ROLE, status)
        item.setData(Qt.ItemDataRole.UserRole + 1, metadata)
        item.setData(Qt.ItemDataRole.UserRole + 2, preview)
        item.setData(Qt.ItemDataRole.UserRole + 4, updated)
        item.setData(Qt.ItemDataRole.UserRole + 5, favorite)
        item.setToolTip(full_metadata)
        item.setData(signature_role, signature)

    def _update_history_filter_counts(self, query="", matching_ids=None):
        host = self._host
        buttons = getattr(host, "history_filter_buttons", {})
        if not buttons:
            return
        query = str(query or "").casefold().strip()
        chats = [
            chat for chat in self.chats
            if not chat.get("archived") and self.actions.history_scope_matches(chat)
        ]
        if query:
            if matching_ids is None:
                matching_ids = self._matching_chat_ids(query)
            chats = [chat for chat in chats if chat.get("id") in matching_ids]
        counts = {
            "all": len(chats),
            "recent": sum(1 for chat in chats if self.recents.contains(chat["id"])),
            "favorites": sum(1 for chat in chats if chat.get("favorite")),
            "running": sum(
                1 for chat in chats
                if host.history_feature.status_is_running(
                    self.actions.chat_job_status(chat["id"]))),
        }
        titles = {"all": "All", "recent": "Recent", "favorites": "Favorites",
                  "running": "Running"}
        for key, button in buttons.items():
            title = titles.get(key, key.title())
            count = counts.get(key, 0)
            button.setText(f"{title} · {count:,}" if count else title)

    def _history_metadata(self, chat):
        host = self._host
        cache = getattr(host, "history_metadata_cache", None)
        if cache is None:
            cache = {}
            self._history_metadata_cache = cache
        chat_id = chat.get("id")
        version = self._history_chat_version(chat)
        cached = cache.get(chat_id)
        if cached is not None and cached[0] == version:
            return cached[1]
        parts = []
        if chat.get("compact_iteration"):
            parts.append(f"Compacted ({chat['compact_iteration']})")
        connection_name = chat.get("connection_name", "")
        model = chat.get("model", "")
        if connection_name:
            parts.append(connection_name)
        if model:
            parts.append(model)
        count = chat_message_count(chat)
        chars = chat.get("content_chars")
        if isinstance(chars, int) and not isinstance(chars, bool) and chars >= 0:
            context_estimate = (chars + 3) // 4 + 4 * count
        else:
            context_estimate = self.actions.estimate_chat_context(chat, fast=True)
        context_text = f"Context ~{context_estimate:,} tokens"
        connection_id, context_model = self.actions.chat_context(chat)
        profile = next((entry for entry in host.connections if entry.get("id") == connection_id), None)
        context_limit = model_context_limit(profile, context_model)
        if context_limit:
            percent = round(context_estimate / context_limit * 100)
            context_text = f"Context ~{context_estimate:,} / {context_limit:,} ({percent}%)"
        parts.append(context_text)
        project_root = chat.get("project_root", "")
        if project_root:
            parts.append(f"Project: {Path(project_root).name or project_root}")
        parts.append(f"{count} message{'s' if count != 1 else ''}")
        updated = chat.get("updated")
        if updated:
            try:
                parts.append(datetime.fromtimestamp(updated).strftime("%b %d, %H:%M"))
            except (OverflowError, OSError, ValueError):
                pass
        metadata = "  ·  ".join(parts)
        metadata += "\nEstimated context from message text and the current system prompt; actual tokenization varies by model."
        if project_root:
            metadata += f"\nProject root: {project_root}"
        result = ("  ·  ".join(parts), metadata)
        cache[chat_id] = (version, result)
        return result

    def _chat_context_menu(self, position):
        return self.actions.conversation_list_menu(self.history_list, position)

    def _history_chat_clicked(self, item):
        if item is None:
            return
        chat_id = item.data(Qt.ItemDataRole.UserRole)
        if chat_id:
            self.actions.load_chat(chat_id)

    def rename_chat(self, chat_id, title):
        """Apply a programmatic rename and refresh every shared view."""
        host = self._host
        chat = self.conversations.find(chat_id)
        if not chat:
            return False
        title = str(title or "").strip()[:200]
        if not title:
            return False
        self.conversations.rename(chat_id, title)
        self.persistence.save()
        self._render_chat_list()
        self.actions.render_dashboard_chats()
        if host.shell_feature.current_page == 'Chat' and self.active_chat_id() == chat_id:
            host.shell_feature.page_title.setText(chat['title'])
            host.shell_feature.page_title.setToolTip(chat['title'])
        self.actions.update_window_title()
        return True

    def export_history(self, *args, **kwargs):
        """Public feature API for export history."""
        return self._export_history(*args, **kwargs)

    def render_chat_list(self, *args, **kwargs):
        """Public feature API for render chat list."""
        return self._render_chat_list(*args, **kwargs)

    def history_metadata(self, *args, **kwargs):
        """Public feature API for history metadata."""
        return self._history_metadata(*args, **kwargs)

    def history_empty_action_clicked(self, *args, **kwargs):
        """Public feature API for history empty action clicked."""
        return self._history_empty_action_clicked(*args, **kwargs)

    def status_is_running(self, *args, **kwargs):
        """Public feature API for status is running."""
        return self._status_is_running(*args, **kwargs)

    @property
    def history_metadata_cache(self):
        return self._history_metadata_cache

    @history_metadata_cache.setter
    def history_metadata_cache(self, value):
        self._history_metadata_cache = value

    @property
    def history_search_cache(self):
        return self._history_search_cache

    @history_search_cache.setter
    def history_search_cache(self, value):
        self._history_search_cache = value

    def copy_chat_markdown(self, *args, **kwargs):
        """Public feature API for copy chat markdown."""
        return self._copy_chat_markdown(*args, **kwargs)

    def delete_chats(self, *args, **kwargs):
        """Public feature API for delete chats."""
        return self._delete_chats(*args, **kwargs)

    def purge_deleted_chats(self, *args, **kwargs):
        """Public feature API to clear runtime state for deleted conversations."""
        return self._purge_deleted_chats(*args, **kwargs)

    def export_chat(self, *args, **kwargs):
        """Public feature API for export chat."""
        return self._export_chat(*args, **kwargs)

    def filter_chats(self, *args, **kwargs):
        """Public feature API for filter chats."""
        return self._filter_chats(*args, **kwargs)

    def history_search_haystack(self, *args, **kwargs):
        """Public feature API for history search haystack."""
        return self._history_search_haystack(*args, **kwargs)

    def make_chats_page(self, *args, **kwargs):
        """Public feature API for make chats page."""
        return self._make_chats_page(*args, **kwargs)

    def remove_project(self, *args, **kwargs):
        """Public feature API for remove project."""
        return self._remove_project(*args, **kwargs)





