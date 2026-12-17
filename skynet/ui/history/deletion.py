"""Deletion, purge, undo, and project-removal behavior for History."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt

from skynet.ui.shared.project_roots import hide_project_root, restore_project_root
from skynet.ui.shared.widgets.dialogs import confirm_secure_delete


class HistoryDeletionMixin:
    """Delete/undo behavior shared with :class:`HistoryFeature`."""

    def _update_delete_chat_button(self):
        host = self._host
        if hasattr(host, "delete_all_history_action"):
            self.delete_all_history_action.setEnabled(bool(self.chats))
            self.delete_project_history_action.setEnabled(any(chat.get("project_root") for chat in self.chats))
        export_action = getattr(self, "export_history_action", None)
        if export_action is not None:
            export_action.setEnabled(any(
                not chat.get("archived") for chat in self.chats
                if isinstance(chat, dict)))
        if hasattr(host, "delete_chat_button"):
            selected_count = sum(bool(item.data(Qt.ItemDataRole.UserRole)) for item in self.history_list.selectedItems())
            self.delete_chat_button.setText(
                f"Delete selected ({selected_count})" if selected_count else "Delete selected")
            self.delete_chat_button.setEnabled(selected_count > 0)
            self.delete_chat_button.setVisible(selected_count > 0)

    def _delete_selected_chat(self):
        chat_ids = [item.data(Qt.ItemDataRole.UserRole) for item in self.history_list.selectedItems()]
        self._delete_chats(chat_ids)

    def _populate_project_history_menu(self):
        menu = self.delete_project_history_menu
        menu.clear()
        roots = sorted({chat.get("project_root") for chat in self.chats if chat.get("project_root")})
        for root in roots:
            count = sum(chat.get("project_root") == root for chat in self.chats)
            action = menu.addAction(f"{root} ({count})")
            action.triggered.connect(lambda checked=False, value=root: self._delete_project_history(value))

    def _delete_project_history(self, root):
        if root:
            self._delete_chats([chat["id"] for chat in self.chats if chat.get("project_root") == root],
                               scope=f"Project: {root}\nProject files will be kept.",
                               confirm_single=True, preserve_project=root)

    def _remove_project(self, root):
        """Remove a project from the picker while keeping all saved chats."""
        if not root:
            return
        host = self._host
        removed = hide_project_root(self.settings, root)
        if removed is None:
            return
        snapshot = {
            "chats": [],
            "active_chat_id": self.active_chat_id(),
            "removed_project": {
                "root": root,
                "recent_index": removed["recent_index"],
                "was_hidden": removed["was_hidden"],
                "pending": host.pending_project_root == root,
                "default": self.settings.get("default_project_root") == root,
            },
        }
        if host.pending_project_root == root:
            host.pending_project_root = ""
        self.actions.forget_default_project(root)
        self.persistence.save()
        self._render_chat_list()
        self.actions.render_dashboard_chats()
        self.actions.refresh_project_choices(self.actions.current_project_root())
        notice = "Removed project from the list. History was kept."
        self.status.show(notice, 4000)
        self.toast.show(
            notice,
            action_text="Undo",
            callback=lambda: self._undo_delete_chats(snapshot),
            timeout=9000,
        )

    def _delete_all_history(self):
        self._delete_chats([chat["id"] for chat in self.chats], scope="All saved history, including archived conversations.")

    def _confirm_delete_chats(self, chats_to_delete, count, scope, confirm_single):
        if count == 1:
            prompt = f"Delete ‘{chats_to_delete[0].get('title', 'New chat')}’ from history? You can undo this right after."
        else:
            prompt = f"Delete these {count} conversations from history? You can undo this right after."
        if scope:
            prompt = scope + "\n\n" + prompt
        if count > 1 or confirm_single:
            return confirm_secure_delete(
                self.parent,
                "Delete conversation" if count == 1 else "Delete conversations",
                prompt,
            )
        return True, False

    def _delete_snapshot(self, chat_ids, chats_to_delete):
        host = self._host
        for chat in chats_to_delete:
            # Loading a lazy transcript drops cached metadata from the owning
            # dictionary. Resolve it before deepcopy starts iterating that
            # dictionary or the undo snapshot fails with "dictionary changed
            # size during iteration".
            messages = chat.get("messages")
            if getattr(messages, "_lazy_messages", False):
                load_all = getattr(messages, "all", None)
                if callable(load_all):
                    load_all()
                else:
                    len(messages)
        return {
            "chats": deepcopy(chats_to_delete),
            "drafts": {chat_id: self.drafts[chat_id] for chat_id in chat_ids if chat_id in self.drafts},
            "context_drafts": {chat_id: deepcopy(self.context_drafts[chat_id])
                               for chat_id in chat_ids if chat_id in self.context_drafts},
            "event_expansion": {chat_id: set(self.event_expansion[chat_id])
                                for chat_id in chat_ids if chat_id in self.event_expansion},
            "session_ids": set(chat_ids) & host.session_chat_ids,
            "recents": self.recents.to_settings(),
            "active_chat_id": self.active_chat_id(),
        }

    def _purge_deleted_chats(self, chat_ids):
        host = self._host
        controller = getattr(host, "mirror_controller", None)
        if controller is not None:
            controller.delete_chats(chat_ids)
        registry = getattr(host, "session_registry", None)
        if registry is None:
            window = getattr(host, "window", None)
            registry = getattr(window, "session_registry", None)
        if registry is None:
            runtime = getattr(host, "chat_runtime_feature", None)
            registry = getattr(runtime, "sessions", None)
        if registry is not None:
            for chat_id in chat_ids:
                registry.remove_chat(chat_id)
        self.conversations.remove_many(chat_ids)
        host.session_chat_ids.difference_update(chat_ids)
        self.recents.remove(chat_ids)
        queue = getattr(host, 'queue', None)
        cancel_follows = getattr(host, 'cancel_subagent_follows', None)
        for chat_id in chat_ids:
            self.drafts.pop(chat_id, None)
            self.context_drafts.pop(chat_id, None)
            self.event_expansion.pop(chat_id, None)
            host.chat_page_feature.scroll_positions.pop(chat_id, None)
            drop_view = getattr(host, 'drop_chat_view', None)
            if callable(drop_view):
                drop_view(chat_id)
            self.actions.forget_written_files_chat(chat_id)
            if queue is not None:
                queue.clear(chat_id)
            if callable(cancel_follows):
                cancel_follows(chat_id)
            for cache_name in ('_history_search_cache', '_history_metadata_cache',
                               '_minimap_turns_cache'):
                cache = getattr(host, cache_name, None)
                if isinstance(cache, dict):
                    cache.pop(chat_id, None)
            for attr in ('_dashboard_inline_drafts',):
                value = getattr(host, attr, None)
                if isinstance(value, dict):
                    value.pop(chat_id, None)
            for attr in ('_dashboard_inline_open', '_dashboard_dismissed_chats'):
                value = getattr(host, attr, None)
                if isinstance(value, set):
                    value.discard(chat_id)
            dismissed_at = host.dashboard_dismissed_at
            if isinstance(dismissed_at, dict):
                dismissed_at.pop(chat_id, None)

    def _finish_delete_chats(self, count, snapshot, deleting_active, *, secure=False):
        host = self._host
        if secure:
            request_secure = getattr(self.conversations, "request_secure_delete", None)
            if callable(request_secure):
                request_secure()
        if deleting_active:
            previous_page = host.shell_feature.current_page
            host.chat_page_feature.composer.clear()
            self.actions.new_chat()
            self.actions.navigate(previous_page)
        self.persistence.save()
        self._render_chat_list()
        self.actions.render_dashboard_chats()
        label = f"{count} conversation{'s' if count != 1 else ''}"
        notice = f"Deleted {label}."
        self.status.show(notice, 4000)
        self.toast.show(
            notice,
            action_text="Undo",
            callback=lambda: self._undo_delete_chats(snapshot),
            timeout=9000,
        )

    def _delete_chats(self, chat_ids, scope="", *, confirm_single=True, preserve_project=""):
        host = self._host
        chat_ids = set(chat_ids)
        chats_to_delete = [chat for chat in self.chats if chat["id"] in chat_ids]
        if not chats_to_delete:
            return
        if any(request.get("chat_id") in chat_ids for request in host.requests.values()):
            self.status.show("Wait for generation to finish before deleting a conversation.", 5000)
            return
        count = len(chats_to_delete)
        confirmed, secure = self._confirm_delete_chats(
            chats_to_delete, count, scope, confirm_single)
        if not confirmed:
            return
        if preserve_project:
            self.actions.remember_project_root(preserve_project)
        snapshot = self._delete_snapshot(chat_ids, chats_to_delete)
        deleting_active = self.active_chat_id() in chat_ids
        self._purge_deleted_chats(chat_ids)
        self._finish_delete_chats(count, snapshot, deleting_active, secure=secure)

    def _undo_delete_chats(self, snapshot):
        host = self._host
        existing = {chat["id"] for chat in self.chats}
        restored = [chat for chat in snapshot.get("chats", []) if chat.get("id") not in existing]
        project = snapshot.get('removed_project')
        if not restored and not project:
            return
        if project:
            root = project['root']
            restore_project_root(self.settings, root, {
                'recent_index': project.get('recent_index'),
                'was_hidden': project.get('was_hidden', False),
            })
            if project['pending'] and not self.active_chat_id() and not host.pending_project_root:
                host.pending_project_root = root
            if project['default'] and not self.settings.get('default_project_root'):
                self.actions.restore_default_project(root)
        self.conversations.restore(restored)
        self.drafts.update(snapshot.get("drafts", {}))
        self.context_drafts.update(deepcopy(snapshot.get("context_drafts", {})))
        self.event_expansion.update(
            {chat_id: set(values) for chat_id, values in snapshot.get("event_expansion", {}).items()})
        host.session_chat_ids.update(snapshot.get("session_ids", set()))
        self.recents.load(snapshot.get("recents", {}))
        self.persistence.save()
        self._render_chat_list()
        self.actions.render_dashboard_chats()
        self.actions.refresh_project_choices(self.actions.current_project_root())
        target = snapshot.get("active_chat_id")
        deleted_ids = {chat.get("id") for chat in snapshot.get("chats", [])
                       if isinstance(chat, dict)}
        if (restored and target in deleted_ids
                and self.active_chat_id() in (None, target)
                and any(chat["id"] == target for chat in self.chats)):
            self.actions.load_chat(target)
        self.toast.show('Restored project.' if project and not restored else
                         f"Restored {len(restored)} conversation{'s' if len(restored) != 1 else ''}.")
