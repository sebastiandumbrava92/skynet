"""History search, filtering, sorting, and empty-state behavior."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt

from skynet.domain.chat_data import (
    chat_search_fields,
    chat_search_text,
    conversation_group,
    search_fields_match,
    search_scopes,
    search_terms,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.conversation_list import HISTORY_SEARCH_PREVIEW_ROLE

_HISTORY_SEARCH_SCOPES = (
    ("user", "User input", "message"),
    ("assistant", "Agent output", "agent"),
    ("thinking", "Reasoning", "thinking"),
    ("tools", "Tool output", "terminal"),
    ("files", "Files", "file"),
    ("meta", "Titles & projects", "layers"),
)
_HISTORY_MATCH_MODES = (
    ("Contains phrase", "phrase"),
    ("All words", "all"),
    ("Any word", "any"),
)


def _preview_from_fields(fields, query, scopes, mode):
    """Build one match snippet from already-resolved search field text."""
    if not fields:
        return ""
    terms = search_terms(query, mode)
    labels = {key: title for key, title, _icon in _HISTORY_SEARCH_SCOPES}
    for key in search_scopes(scopes):
        text = re.sub(r"\s+", " ", str(fields.get(key) or ""))
        positions = [text.find(re.sub(r"\s+", " ", term)) for term in terms]
        positions = [position for position in positions if position >= 0]
        if positions:
            start = max(0, min(positions) - 45)
            snippet = text[start:start + 180]
            return (f"{labels[key]}: " + ("…" if start else "") + snippet
                    + ("…" if start + len(snippet) < len(text) else ""))
    return ""


def _search_history_snapshot(query, advanced, fields, mode, loaded_fields,
                             search_chat_ids, search_fields_for_chat,
                             search_fields_for_chats=None):
    """Resolve a history query without touching Qt widgets.

    ``loaded_fields`` is a snapshot of materialized transcripts captured on
    the GUI thread; the database projections are resolved on the worker
    thread through the per-thread SQLite connection.
    """
    matching = set()
    if callable(search_chat_ids):
        matching.update(
            search_chat_ids(query, fields=fields, mode=mode)
            if advanced else search_chat_ids(query))
    match_fields = {}
    for chat_id, projections in loaded_fields:
        # The loaded transcript is newer than the saved index. It must be
        # authoritative for removals as well as newly added matches.
        matching.discard(chat_id)
        matches = (search_fields_match(projections, query, fields, mode)
                   if advanced else query in projections.get("all", ""))
        if matches:
            matching.add(chat_id)
            match_fields[chat_id] = projections
    scopes = search_scopes(fields)
    needed = [
        chat_id for chat_id in matching
        if chat_id not in match_fields
    ]
    fetched = {}
    if needed:
        if callable(search_fields_for_chats):
            fetched = search_fields_for_chats(needed) or {}
        elif callable(search_fields_for_chat):
            for chat_id in needed:
                fetched[chat_id] = search_fields_for_chat(chat_id)
    previews = {}
    for chat_id in matching:
        fields_for_chat = match_fields.get(chat_id)
        if fields_for_chat is None:
            fields_for_chat = fetched.get(chat_id)
        previews[chat_id] = (
            _preview_from_fields(fields_for_chat, query, scopes, mode)
            if fields_for_chat else "")
    return matching, previews, match_fields


class HistorySearchMixin:
    """Search and filter behavior shared with :class:`HistoryFeature`."""

    def _schedule_history_search(self, *_args):
        timer = getattr(self, "_search_timer", None)
        if timer is not None:
            timer.start()

    def _apply_history_search(self):
        timer = getattr(self, "_search_timer", None)
        if timer is not None:
            timer.stop()
        self._filter_chats(self.history_search.text())

    def _history_filter_changed(self, key):
        host = self._host
        self.history_filter = key
        self._filter_chats(self.history_search.text() if hasattr(host, "history_search") else "")

    def _history_sort_changed(self, _index=None):
        host = self._host
        value = self.history_sort.currentData() if hasattr(host, "history_sort") else "newest"
        self.settings_service.set(
            "history_sort", str(value or "newest"), save="immediate")
        self._render_chat_list()

    def _sorted_history_chats(self, chats):
        mode = str(self.settings.get("history_sort", "newest"))

        def updated(chat):
            try:
                return float(chat.get("updated", 0) or 0)
            except (TypeError, ValueError, OverflowError):
                return 0.0

        if mode == "oldest":
            return sorted(chats, key=lambda chat: (not bool(chat.get("favorite")), updated(chat),
                                                   str(chat.get("title", "")).casefold()))
        if mode == "title":
            return sorted(chats, key=lambda chat: (not bool(chat.get("favorite")),
                                                   str(chat.get("title", "")).casefold(),
                                                   -updated(chat)))
        return sorted(chats, key=lambda chat: (bool(chat.get("favorite")), updated(chat)),
                      reverse=True)

    def _loaded_search_text(self, chat):
        """Return a haystack only when the transcript is already in memory."""
        messages = chat.get("messages")
        if (getattr(messages, "_lazy_messages", False)
                and not getattr(messages, "loaded", False)):
            return None
        return chat_search_text(chat)

    def _loaded_search_fields(self, chat):
        """Return field projections only when the transcript is in memory."""
        messages = chat.get("messages")
        if (getattr(messages, "_lazy_messages", False)
                and not getattr(messages, "loaded", False)):
            return None
        chat_id = chat.get("id")
        if isinstance(chat_id, str) and chat_id and isinstance(messages, list):
            last = messages[-1] if messages else None
            last_sig = (
                len(str(last.get("content") or "")),
                len(str(last.get("thinking") or "")),
                len(last.get("tool_events") or ()),
                len(last.get("execution_steps") or ()),
            ) if isinstance(last, dict) else None
            key = (
                chat.get("updated"),
                chat.get("title"),
                chat.get("project_root"),
                chat.get("model"),
                len(messages),
                last_sig,
            )
            cache = getattr(self, "_loaded_search_cache", None)
            if cache is None:
                cache = {}
                self._loaded_search_cache = cache
            cached = cache.get(chat_id)
            if cached is not None and cached[0] == key:
                return cached[1]
            fields = chat_search_fields(chat)
            if len(cache) >= 64:
                cache.clear()
            cache[chat_id] = (key, fields)
            return fields
        return chat_search_fields(chat)

    def _history_search_haystack(self, chat):
        """Return searchable text without forcing an unloaded transcript open.

        Used by the command palette. The History page itself uses the persisted
        index through :meth:`_matching_chat_ids`.
        """
        if not isinstance(chat, dict):
            return ""
        loaded = self._loaded_search_text(chat)
        if loaded is not None:
            return loaded
        chat_id = chat.get("id")
        if callable(self.search_text_for_chat) and isinstance(chat_id, str) and chat_id:
            return str(self.search_text_for_chat(chat_id) or "").casefold()
        return " ".join(
            str(chat.get(key) or "")
            for key in ("title", "project_root", "model")
            if chat.get(key)
        ).casefold()

    def _matching_chat_ids(self, query):
        """Resolve a History query from the index plus already-loaded chats."""
        query = query.casefold().strip() if isinstance(query, str) else ""
        if not query:
            return set()
        advanced = self._advanced_search_active()
        fields = self._advanced_search_fields() if advanced else None
        mode = self._advanced_search_mode() if advanced else "phrase"
        matching = set()
        self._history_match_fields = {}
        if callable(self.search_chat_ids):
            matching.update(self.search_chat_ids(query, fields=fields, mode=mode)
                            if advanced else self.search_chat_ids(query))
        for chat in self.chats:
            if not isinstance(chat, dict):
                continue
            projections = self._loaded_search_fields(chat)
            if projections is None:
                continue
            chat_id = chat.get("id")
            # The loaded transcript is newer than the saved index. It must be
            # authoritative for removals as well as newly added matches.
            matching.discard(chat_id)
            matches = (search_fields_match(projections, query, fields, mode) if advanced
                       else query in projections.get("all", ""))
            if matches:
                matching.add(chat_id)
                self._history_match_fields[chat_id] = projections
        return matching

    def _history_match_preview(self, chat_id, query, previews=None):
        if previews is not None and chat_id in previews:
            return previews[chat_id]
        fields = self._history_match_fields.get(chat_id)
        if fields is None and callable(self.search_fields_for_chat):
            fields = self.search_fields_for_chat(chat_id)
            self._history_match_fields[chat_id] = fields
        if not fields:
            return ""
        scopes = self._advanced_search_fields() if self._advanced_search_active() else None
        mode = self._advanced_search_mode() if self._advanced_search_active() else "phrase"
        return _preview_from_fields(fields, query, scopes, mode)

    @staticmethod
    def _status_is_running(status):
        text = str(status or "")
        if not text:
            return False
        return not text.startswith((
            "Waiting", "Auto-deliver off", "Stopped", "Delivery paused",
            "Muted", "Left",
        ))

    def _filter_chats(self, query):
        host = self._host
        if hasattr(host, 'history_filters_button'):
            active_filters = [combo.currentText() for combo in
                              (self.history_project, self.history_model, self.history_source)
                              if combo.currentData()]
            self.history_filters_button.setText(
                f'Filters · {len(active_filters)}' if active_filters else 'Filters')
            self.history_filters_button.setToolTip(
                ' · '.join(active_filters) if active_filters else 'Filter by project, model, or source')
        query = query.casefold().strip()
        self.chat_query = query
        widget = getattr(host, "history_list", None)
        if widget is None:
            return
        generation = getattr(self, "_history_search_generation", 0) + 1
        self._history_search_generation = generation
        pending = getattr(self, "_history_search_job", None)
        if pending is not None:
            cancel = getattr(pending, "cancel", None)
            if callable(cancel):
                cancel()
            self._history_search_job = None
        if not query:
            self._apply_history_filter(query, set())
            return
        run_read = getattr(self, "run_read", None)
        if not callable(run_read):
            matching_ids = self._matching_chat_ids(query)
            self._apply_history_filter(query, matching_ids)
            return
        advanced = self._advanced_search_active()
        fields = self._advanced_search_fields() if advanced else None
        mode = self._advanced_search_mode() if advanced else "phrase"
        loaded_fields = []
        for chat in self.chats:
            if not isinstance(chat, dict):
                continue
            projections = self._loaded_search_fields(chat)
            if projections is not None:
                loaded_fields.append((chat.get("id"), projections))
        search_chat_ids = self.search_chat_ids
        search_fields_for_chat = self.search_fields_for_chat
        search_fields_for_chats = getattr(
            self, "search_fields_for_chats", None)

        def operation():
            return _search_history_snapshot(
                query, advanced, fields, mode, loaded_fields,
                search_chat_ids, search_fields_for_chat,
                search_fields_for_chats)

        def ready(result):
            if generation != getattr(self, "_history_search_generation", None):
                return
            self._history_search_job = None
            matching_ids, previews, match_fields = result
            self._history_match_fields = dict(match_fields)
            self._apply_history_filter(query, matching_ids, previews)

        def failed(_message):
            if generation != getattr(self, "_history_search_generation", None):
                return
            self._history_search_job = None
            matching_ids = self._matching_chat_ids(query)
            self._apply_history_filter(query, matching_ids)

        self._history_search_job = run_read(operation, ready, failed)

    def _apply_history_filter(self, query, matching_ids, previews=None):
        host = self._host
        widget = getattr(host, "history_list", None)
        if widget is None:
            return
        chat_map = {chat["id"]: chat for chat in self.chats}
        filter_key = getattr(host, "history_filter", "all")
        for index in range(widget.count()):
            item = widget.item(index)
            chat_id = item.data(Qt.ItemDataRole.UserRole)
            chat = chat_map.get(chat_id)
            status = self.actions.chat_job_status(chat_id) if chat else ""
            filter_ok = (
                not chat or filter_key == "all"
                or (filter_key == "recent" and self.recents.contains(chat_id))
                or (filter_key == "favorites" and chat.get("favorite"))
                or (filter_key == "running" and self._status_is_running(status))
            )
            matches = (not query or chat_id in matching_ids)
            matches = bool(chat) and matches and filter_ok and self.actions.history_scope_matches(chat)
            item.setHidden(not matches)
            item.setData(HISTORY_SEARCH_PREVIEW_ROLE,
                         self._history_match_preview(chat_id, query, previews)
                         if query and matches else None)
        grouped = not query and str(self.settings.get("history_sort", "newest")) == "newest"
        widget.setProperty("grouped", grouped)
        last_group = None
        for index in range(widget.count()):
            item = widget.item(index)
            chat = chat_map.get(item.data(Qt.ItemDataRole.UserRole))
            group = ""
            if grouped and chat is not None and not item.isHidden():
                group = conversation_group(chat.get("updated", 0), bool(chat.get("favorite")))
                if group == last_group:
                    group = ""
                else:
                    last_group = group
            item.setData(Qt.ItemDataRole.UserRole + 3, group)
        delegate = widget.itemDelegate()
        if hasattr(delegate, "set_search_query"):
            delegate.set_search_query(query)
        widget.doItemsLayout()
        widget.viewport().update()
        if hasattr(host, "history_results"):
            count = sum(not widget.item(i).isHidden() and
                        bool(widget.item(i).data(Qt.ItemDataRole.UserRole))
                        for i in range(widget.count()))
            filter_key = getattr(host, "history_filter", "all")
            if not count and (query or filter_key != "all"):
                self.history_results.setText("No matching conversations")
            else:
                self.history_results.setText(
                    f"{count} conversation{'s' if count != 1 else ''}"
                    + (" found" if query else ""))
            if hasattr(host, "history_empty"):
                widget.setVisible(bool(count))
                self.history_empty.setVisible(not count)
                filtered = bool(query or filter_key != "all" or self.actions.history_facets_active())
                self.history_empty_title.setText(
                    "No matching conversations" if filtered else "No conversations yet")
                if query:
                    note = "Try a different search term."
                elif filter_key != "all":
                    note = "Try another filter or start a new chat."
                else:
                    note = "Start a chat and it will be saved here."
                self.history_empty_note.setText(note)
                if hasattr(host, "history_empty_action"):
                    self.history_empty_action.setVisible(filtered)
                    self.history_empty_action.setText("Clear search & filters")
                    self.history_empty_action.setIcon(
                        icon("x", theme_color("accent_text"), 14))
        self._update_history_filter_counts(query, matching_ids)

    def _history_empty_action_clicked(self):
        host = self._host
        facets = [getattr(self, name, None) for name in (
            "history_project", "history_model", "history_source")]
        if (self.history_search.text().strip()
                or getattr(host, "history_filter", "all") != "all"
                or any(combo is not None and combo.currentIndex() > 0 for combo in facets)):
            for combo in facets:
                if combo is not None:
                    combo.setCurrentIndex(0)
            self.history_search.clear()
            if getattr(host, "history_filter", "all") != "all":
                self.history_filter = "all"
                for key, button in getattr(host, "history_filter_buttons", {}).items():
                    button.setChecked(key == "all")
            self._filter_chats("")
            return
        self.actions.new_chat()
