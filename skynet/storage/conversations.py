"""Conversation aggregate ownership.

The repository owns conversation mutation and dirty tracking. UI code should
use these operations instead of mutating conversation dictionaries directly.
"""

import logging
import threading
import time
import uuid
from copy import deepcopy

from skynet.settings import CONFIG_VERSION
from skynet.storage.paths import StorageError

log = logging.getLogger(__name__)


class ConversationRepository:
    """Query and mutate conversations through explicit operations.

    The repository tracks dirty and deleted conversation IDs so saves copy and
    write only changed rows. Direct mutators can call :meth:`mark_dirty` when
    they intentionally edit a chat dictionary in place.
    """

    def __init__(self, chats):
        self.chats = chats
        self._lock = threading.Lock()
        self._revision = 0
        self._dirty: dict[str, int] = {}
        self._deleted: dict[str, int] = {}
        self._append_changes: dict[str, tuple[int, int, list[tuple[int, dict]]]] = {}
        self._full_changes: dict[str, int] = {}
        self._secure_delete_revision: int | None = None

    def _next_revision(self) -> int:
        self._revision += 1
        return self._revision

    @staticmethod
    def _add_message_model(chat, model) -> None:
        if not isinstance(chat, dict) or not isinstance(model, str) or not model:
            return
        models = chat.get("message_models")
        if not isinstance(models, list):
            models = []
            chat["message_models"] = models
        if model not in models:
            models.append(model)

    @classmethod
    def _rebuild_message_models(cls, chat, messages=None) -> None:
        """Keep the facet model list current without loading lazy payloads."""
        if not isinstance(chat, dict):
            return
        existing = chat.get("message_models")
        messages = chat.get("messages") if messages is None else messages
        if (getattr(messages, "_lazy_messages", False)
                and not getattr(messages, "loaded", False)):
            if isinstance(existing, list):
                cls._add_message_model(chat, chat.get("model"))
            return
        models: list[str] = []
        seen: set[str] = set()

        def add(value) -> None:
            if isinstance(value, str) and value and value not in seen:
                seen.add(value)
                models.append(value)

        add(chat.get("model"))
        for message in messages if isinstance(messages, list) else ():
            if isinstance(message, dict):
                add(message.get("model"))
        chat["message_models"] = models

    def mark_dirty(self, chat_id, *, preserve_append=False):
        """Mark one conversation as needing persistence.

        Metadata-only updates can preserve a pending append-only change so the
        writer still copies just the new messages instead of the whole
        transcript. Content changes must keep ``preserve_append=False``.
        """
        if not isinstance(chat_id, str) or not chat_id:
            return
        with self._lock:
            revision = self._next_revision()
            self._dirty[chat_id] = revision
            self._deleted.pop(chat_id, None)
            if chat_id in self._full_changes:
                self._full_changes[chat_id] = revision
                self._append_changes.pop(chat_id, None)
                return
            if preserve_append and chat_id in self._append_changes:
                _old_revision, base, appends = self._append_changes[chat_id]
                self._append_changes[chat_id] = (revision, base, appends)
                return
            self._append_changes.pop(chat_id, None)
            self._full_changes[chat_id] = revision

    def _mark_append(self, chat_id, ordinal, message):
        """Mark an appended message without forcing a full transcript copy."""
        if not isinstance(chat_id, str) or not chat_id:
            return
        with self._lock:
            revision = self._next_revision()
            self._dirty[chat_id] = revision
            self._deleted.pop(chat_id, None)
            if chat_id in self._full_changes:
                self._full_changes[chat_id] = revision
                return
            existing = self._append_changes.get(chat_id)
            base = existing[1] if existing is not None else ordinal
            appends = list(existing[2]) if existing is not None else []
            appends.append((ordinal, message))
            self._append_changes[chat_id] = (revision, base, appends)

    def _mark_deleted(self, chat_id):
        if not isinstance(chat_id, str) or not chat_id:
            return
        with self._lock:
            revision = self._next_revision()
            self._dirty.pop(chat_id, None)
            self._append_changes.pop(chat_id, None)
            self._full_changes.pop(chat_id, None)
            self._deleted[chat_id] = revision

    def mark_all_dirty(self):
        """Mark every current conversation for a full history write."""
        with self._lock:
            revision = self._next_revision()
            for chat in self.chats:
                if isinstance(chat, dict) and isinstance(chat.get("id"), str):
                    chat_id = chat["id"]
                    self._dirty[chat_id] = revision
                    self._append_changes.pop(chat_id, None)
                    self._full_changes[chat_id] = revision

    def dirty_ids(self) -> list[str]:
        with self._lock:
            return list(self._dirty)

    def deleted_ids(self) -> list[str]:
        with self._lock:
            return list(self._deleted)

    def request_secure_delete(self):
        """Ask the next successful history write to compact the database."""
        with self._lock:
            self._secure_delete_revision = self._next_revision()

    def ack_appends(self, chat_id, revision, count):
        """Acknowledge only the appended messages captured by one snapshot."""
        with self._lock:
            state = self._append_changes.get(chat_id)
            if state is not None:
                state_revision, base, appends = state
                if state_revision == revision:
                    self._append_changes.pop(chat_id, None)
                elif len(appends) >= count:
                    self._append_changes[chat_id] = (
                        state_revision, base + count, appends[count:])
        chat = self.find(chat_id)
        messages = chat.get("messages") if isinstance(chat, dict) else None
        ack_paged = getattr(messages, "ack_persisted_appends", None)
        if callable(ack_paged):
            ack_paged(count)

    def ack_saved(self, dirty_revisions, deleted_revisions, secure_revision=None,
                  *, secure_erased=True):
        """Clear revisions that were successfully written by the writer."""
        acked_ids: list[str] = []
        with self._lock:
            for chat_id, revision in (dirty_revisions or {}).items():
                if self._dirty.get(chat_id) == revision:
                    self._dirty.pop(chat_id, None)
                    acked_ids.append(chat_id)
                    if self._full_changes.get(chat_id) == revision:
                        self._full_changes.pop(chat_id, None)
                    appended = self._append_changes.get(chat_id)
                    if appended is not None and appended[0] == revision:
                        self._append_changes.pop(chat_id, None)
            for chat_id, revision in (deleted_revisions or {}).items():
                if self._deleted.get(chat_id) == revision:
                    self._deleted.pop(chat_id, None)
            if (secure_erased
                    and secure_revision is not None
                    and self._secure_delete_revision == secure_revision):
                self._secure_delete_revision = None
        for chat_id in acked_ids:
            chat = self.find(chat_id)
            messages = chat.get("messages") if isinstance(chat, dict) else None
            ack_all = getattr(messages, "ack_persisted_all", None)
            if callable(ack_all):
                ack_all()

    def all(self):
        return self.chats

    def find(self, chat_id):
        return next((chat for chat in self.chats if chat.get("id") == chat_id), None)

    def find_session(self, session_id, connection_id=None):
        for chat in self.chats:
            if chat.get("opencode_session_id") != session_id:
                continue
            if connection_id is not None and chat.get("connection_id") != connection_id:
                continue
            return chat
        return None

    def create(self, chat_id=None, **fields):
        chat_id = chat_id or str(uuid.uuid4())
        chat = {"id": chat_id, "messages": []}
        chat.update(fields)
        self._rebuild_message_models(chat)
        self.chats.append(chat)
        self.mark_dirty(chat_id)
        return chat

    def add(self, chat):
        self._rebuild_message_models(chat)
        self.chats.append(chat)
        self.mark_dirty(chat.get("id") if isinstance(chat, dict) else None)
        return chat

    def delete(self, chat_id):
        chat = self.find(chat_id)
        if chat is not None:
            self.chats.remove(chat)
        self._mark_deleted(chat_id)
        return chat

    def remove_many(self, chat_ids):
        """Remove conversations by ID and return the removed objects."""
        chat_ids = set(chat_ids)
        removed = [chat for chat in self.chats if chat.get("id") in chat_ids]
        self.chats[:] = [chat for chat in self.chats if chat.get("id") not in chat_ids]
        for chat in removed:
            self._mark_deleted(chat.get("id"))
        return removed

    def restore(self, chats):
        self.chats.extend(chats)
        for chat in chats:
            self._rebuild_message_models(chat)
            self.mark_dirty(chat.get("id") if isinstance(chat, dict) else None)
        return chats

    def append_message(self, chat_id, message):
        chat = self.find(chat_id)
        if chat is None:
            return None
        messages = chat.setdefault("messages", [])
        ordinal = len(messages)
        messages.append(message)
        self._add_message_model(chat, chat.get("model"))
        if isinstance(message, dict):
            self._add_message_model(chat, message.get("model"))
        self._mark_append(chat_id, ordinal, message)
        return message

    def update_message(self, chat_id, message, *, remove=(), **fields):
        """Update one message's fields and mark the conversation dirty."""
        chat = self.find(chat_id)
        if chat is None or not isinstance(message, dict):
            return None
        removed = tuple(remove)
        if (all(message.get(key) == value for key, value in fields.items())
                and not any(key in message for key in removed)):
            return message
        for key in removed:
            message.pop(key, None)
        message.update(fields)
        self.mark_dirty(chat_id)
        return message

    def pop_last_message(self, chat_id):
        """Remove and return the newest message, or ``None`` when empty."""
        chat = self.find(chat_id)
        messages = chat.get("messages") if isinstance(chat, dict) else None
        if not isinstance(messages, list) or not messages:
            return None
        message = messages.pop()
        self.mark_dirty(chat_id)
        return message

    def pop_message_at(self, chat_id, index):
        """Remove and return one message by position, or ``None`` when absent."""
        chat = self.find(chat_id)
        messages = chat.get("messages") if isinstance(chat, dict) else None
        if (not isinstance(messages, list)
                or not isinstance(index, int)
                or isinstance(index, bool)):
            return None
        try:
            message = messages.pop(index)
        except IndexError:
            return None
        self.mark_dirty(chat_id)
        return message

    def restore_message(self, chat_id, message, index=None):
        """Insert a message back into the transcript and mark a full rewrite."""
        chat = self.find(chat_id)
        if chat is None:
            return None
        messages = chat.setdefault("messages", [])
        if not isinstance(messages, list):
            messages = chat["messages"] = []
        if index is None:
            messages.append(message)
        else:
            messages.insert(max(0, min(int(index), len(messages))), message)
        self.mark_dirty(chat_id)
        return message

    def replace_messages(self, chat_id, messages):
        """Replace the transcript list after an in-place reorder."""
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["messages"] = list(messages)
        self.mark_dirty(chat_id)
        return chat

    def rename(self, chat_id, title):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["title"] = title
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def set_project(self, chat_id, root, *, clear_session=True):
        """Set the project root and invalidate a server session on change."""
        chat = self.find(chat_id)
        if chat is None:
            return None
        if clear_session and chat.get("project_root", "") != root:
            chat.pop("opencode_session_id", None)
        chat["project_root"] = root
        chat["updated"] = time.time()
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def set_model(self, chat_id, connection_id, model, connection_name="",
                  *, clear_session=True, clear_subagents=True):
        """Set the active connection/model and reset provider-owned state."""
        chat = self.find(chat_id)
        if chat is None:
            return None
        changed_connection = chat.get("connection_id") != connection_id
        if clear_session and changed_connection:
            chat.pop("opencode_session_id", None)
        if clear_subagents and changed_connection:
            chat.pop("subagents", None)
        chat["connection_id"] = connection_id
        if connection_name:
            chat["connection_name"] = connection_name
        chat["model"] = model
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def set_session(self, chat_id, session_id):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["opencode_session_id"] = session_id
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def clear_session(self, chat_id):
        chat = self.find(chat_id)
        if chat is None:
            return None
        if "opencode_session_id" not in chat:
            return chat
        chat.pop("opencode_session_id", None)
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def set_subagents(self, chat_id, subagents):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["subagents"] = subagents
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def set_queued_messages(self, chat_id, messages):
        chat = self.find(chat_id)
        if chat is None:
            return None
        if messages:
            chat["queued_messages"] = list(messages)
        else:
            chat.pop("queued_messages", None)
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def touch(self, chat_id, *, updated=None, last_user_submission=False):
        """Record activity without changing the visible conversation content."""
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["updated"] = time.time() if updated is None else updated
        if last_user_submission:
            chat["last_user_submission"] = chat["updated"]
        self.mark_dirty(chat_id, preserve_append=True)
        return chat

    def ensure_last_user_submission(self):
        """Backfill the recency key for profiles written before it existed."""
        for chat in self.chats:
            if not isinstance(chat, dict):
                continue
            if "last_user_submission" not in chat:
                chat["last_user_submission"] = chat.get("updated", 0)

    def update(self, chat_id, **fields):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat.update(fields)
        if "messages" in fields:
            self._rebuild_message_models(chat, fields["messages"])
        if "model" in fields:
            self._add_message_model(chat, fields["model"])
        self.mark_dirty(
            chat_id, preserve_append="messages" not in fields)
        return chat

    def build_save_snapshot(self, connections, settings, selected_connection_id="",
                            recovery=None):
        """Build a persistence payload with copies of dirty chats only."""
        with self._lock:
            dirty_revisions = dict(self._dirty)
            deleted_revisions = dict(self._deleted)
            secure_revision = self._secure_delete_revision
            append_snapshot = dict(self._append_changes)
            full_snapshot = set(self._full_changes)
        dirty_chats = []
        append_changes = {}
        append_acks = {}
        if isinstance(settings, dict) and settings.get("save_history") is False:
            # The writer clears history when saving is disabled. Resolve lazy
            # readable payloads before handing it that snapshot, so unopened
            # chats remain usable this session. A broken transcript must never
            # prevent the privacy setting or the disk clear from being saved.
            for chat in self.chats:
                if isinstance(chat, dict):
                    messages = chat.get("messages")
                    if getattr(messages, "_lazy_messages", False):
                        try:
                            load_all = getattr(messages, "all", None)
                            if callable(load_all):
                                load_all()
                            else:
                                len(messages or ())
                        except StorageError:
                            continue
        else:
            for chat in self.chats:
                if not isinstance(chat, dict) or chat.get("id") not in dirty_revisions:
                    continue
                chat_id = chat["id"]
                revision = dirty_revisions.get(chat_id)
                appended = append_snapshot.get(chat_id)
                if (appended is not None
                        and chat_id not in full_snapshot
                        and appended[0] == revision):
                    # Append-only snapshot: copy metadata and the new messages,
                    # not the whole transcript. The writer falls back to a full
                    # rewrite if the database row count does not match.
                    try:
                        metadata = {
                            key: deepcopy(value)
                            for key, value in chat.items()
                            if key != "messages"
                        }
                    except (TypeError, ValueError):
                        dirty_chats.append(deepcopy(chat))
                        continue
                    dirty_chats.append(metadata)
                    append_changes[chat_id] = {
                        "base_count": appended[1],
                        "message_count": len(chat.get("messages", [])),
                        "messages": [
                            (ordinal, deepcopy(message))
                            for ordinal, message in appended[2]
                        ],
                    }
                    append_acks[chat_id] = (revision, len(appended[2]))
                    continue
                # Loading drops cached metadata from the owning dictionary.
                # Do it before deepcopy starts iterating that dictionary.
                messages = chat.get("messages")
                if getattr(messages, "_lazy_messages", False):
                    try:
                        load_all = getattr(messages, "all", None)
                        if callable(load_all):
                            load_all()
                        else:
                            len(messages or ())
                    except StorageError as exc:
                        log.warning(
                            "Skipping unreadable conversation %s during save: %s",
                            chat_id,
                            exc,
                        )
                        continue
                # Copy the raw state cheaply here. The writer thread performs
                # schema normalization and compaction before serialization.
                try:
                    snapshot_chat = {
                        key: deepcopy(value)
                        for key, value in chat.items()
                        if key != "messages"
                    }
                    if "messages" in chat:
                        snapshot_chat["messages"] = deepcopy(
                            list(messages or ()))
                    dirty_chats.append(snapshot_chat)
                except (TypeError, ValueError):
                    dirty_chats.append(deepcopy(chat))
        snapshot = {
            "version": CONFIG_VERSION,
            # Raw copied conversations; normalization runs on the writer.
            "_normalized_chats": False,
            "_append_changes": append_changes,
            "connections": deepcopy(connections),
            "chats": dirty_chats,
            "deleted_chat_ids": list(deleted_revisions),
            "secure_delete": secure_revision is not None,
            "settings": deepcopy(settings),
            "selected_connection_id": selected_connection_id,
            "recovery": deepcopy(recovery) if isinstance(recovery, dict) else {},
        }

        def _ack(failed_ids=None, *, secure_erased=True):
            failed = set(failed_ids or ())
            if failed:
                acked_dirty = {
                    cid: rev for cid, rev in dirty_revisions.items()
                    if cid not in failed
                }
                acked_appends = {
                    cid: item for cid, item in append_acks.items()
                    if cid not in failed
                }
            else:
                acked_dirty = dirty_revisions
                acked_appends = append_acks
            for chat_id, (revision, count) in acked_appends.items():
                self.ack_appends(chat_id, revision, count)
            self.ack_saved(
                acked_dirty, deleted_revisions, secure_revision,
                secure_erased=secure_erased)

        snapshot["_after_save"] = _ack
        return snapshot
