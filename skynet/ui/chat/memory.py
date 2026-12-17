"""Chat transcript eviction and manual memory release."""

from __future__ import annotations

import gc
import logging
from dataclasses import dataclass

from PySide6.QtCore import QTimer

from skynet.platform.memory import read_memory_stats, trim_allocator

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MemoryRelease:
    """Outcome of one transcript/view release pass."""

    released_transcripts: int = 0
    released_views: int = 0
    kept_transcripts: int = 0
    kept_views: int = 0
    rss_before: int | None = None
    rss_after: int | None = None
    trimmed: bool = False


class ChatMemoryMixin:
    """Release inactive conversation memory without touching live state."""

    def note_transcript_access(self, chat_id):
        """Remember the most recently materialized transcript."""
        if not chat_id:
            return
        order = getattr(self, "_transcript_order", None)
        if not isinstance(order, list):
            order = self._transcript_order = []
        try:
            order.remove(chat_id)
        except ValueError:
            pass
        order.append(chat_id)
        del order[:-64]

    @staticmethod
    def _messages_resident(messages):
        return bool(
            getattr(messages, "_lazy_messages", False)
            and (getattr(messages, "loaded", False)
                 or getattr(messages, "has_window", False)))

    @staticmethod
    def _recent_messages(messages, count=64):
        window = getattr(messages, "window", None)
        if callable(window):
            total = len(messages)
            return window(max(0, total - count), total)
        return messages

    def loaded_transcript_ids(self):
        loaded = []
        for chat in self.chats:
            messages = chat.get("messages") if isinstance(chat, dict) else None
            if self._messages_resident(messages):
                loaded.append(chat["id"])
        return loaded

    def _busy_chat_ids(self):
        host = self.host
        keep = set()
        active = getattr(host, "active_chat_id", None)
        if active:
            keep.add(active)
        controller = getattr(host, "mirror_controller", None)
        if controller is not None:
            keep.update(controller.mirror_chat_ids())
        registry = getattr(host, "session_registry", None)
        if registry is not None:
            keep.update(registry.bound_chat_ids())
        rendered = getattr(self, "_rendered_chat_id", None)
        if rendered:
            keep.add(rendered)
        search = getattr(self, "_search_chat_id", None)
        if search:
            keep.add(search)
        pending = getattr(self, "_older_pending", None)
        if isinstance(pending, dict) and pending.get("chat_id"):
            keep.add(pending["chat_id"])
        conversations = getattr(host, "conversations", None)
        dirty_ids = getattr(conversations, "dirty_ids", None)
        if callable(dirty_ids):
            try:
                keep.update(dirty_ids())
            except Exception:  # boundary: best-effort
                log.debug("Could not read dirty conversation IDs", exc_info=True)
        for record in getattr(self, "requests", {}).values():
            getter = getattr(record, "get", None)
            chat_id = getter("chat_id") if callable(getter) else None
            if chat_id:
                keep.add(chat_id)
        queue = getattr(self, "queue", None)
        has = getattr(queue, "has", None)
        if callable(has):
            for chat in self.chats:
                try:
                    if has(chat["id"]):
                        keep.add(chat["id"])
                except Exception:  # noqa: BLE001, S112 - release must stay best-effort
                    continue
        for chat_id in (getattr(host, "subagent_follows", {}) or {}):
            if chat_id:
                keep.add(chat_id)
        for chat in self.chats:
            messages = chat.get("messages") if isinstance(chat, dict) else None
            if not self._messages_resident(messages):
                continue
            for message in self._recent_messages(messages):
                if isinstance(message, dict) and message.get("inbox_status") in (
                        "submitting", "waiting"):
                    keep.add(chat["id"])
                    break
        return keep

    def _release_transcripts(self, keep):
        order = getattr(self, "_transcript_order", None)
        if not isinstance(order, list):
            order = self._transcript_order = []
        position = {chat_id: index for index, chat_id in enumerate(order)}
        candidates = []
        for chat in self.chats:
            messages = chat.get("messages") if isinstance(chat, dict) else None
            if not self._messages_resident(messages):
                continue
            if chat["id"] in keep:
                continue
            candidates.append((position.get(chat["id"], -1), chat, messages))
        candidates.sort(key=lambda item: item[0])
        released = 0
        for _index, chat, messages in candidates:
            if not messages.unload():
                continue
            released += 1
            try:
                order.remove(chat["id"])
            except ValueError:
                pass
        return released

    def release_inactive_transcripts(self, limit=None):
        """Release transcripts beyond the configured cache limit.

        ``limit`` is the total number of loaded transcripts, including the
        active one. ``-1`` disables eviction. Live/busy chats are never
        released and may keep the process above the requested limit.
        """
        if limit is None:
            try:
                limit = int(self.settings.get("chat_transcript_cache_size", -1))
            except (TypeError, ValueError, AttributeError):
                limit = -1
        if limit < 0:
            return MemoryRelease(kept_transcripts=len(self.loaded_transcript_ids()))
        keep = self._busy_chat_ids()
        loaded = self.loaded_transcript_ids()
        wanted = max(1, int(limit))
        if len(loaded) <= wanted:
            return MemoryRelease(kept_transcripts=len(loaded))
        extra = len(loaded) - wanted
        released = 0
        # Keep the most recently accessed eligible chats. Busy chats are
        # removed from the candidate list entirely.
        while released < extra:
            order = getattr(self, "_transcript_order", [])
            position = {chat_id: index for index, chat_id in enumerate(order)}
            candidates = []
            for chat in self.chats:
                messages = chat.get("messages") if isinstance(chat, dict) else None
                if not self._messages_resident(messages):
                    continue
                if chat["id"] in keep:
                    continue
                candidates.append((position.get(chat["id"], -1), chat, messages))
            if not candidates:
                break
            candidates.sort(key=lambda item: item[0])
            _index, chat, messages = candidates[0]
            if not messages.unload():
                break
            released += 1
            try:
                order.remove(chat["id"])
            except ValueError:
                pass
        trimmed = trim_allocator() if released else False
        return MemoryRelease(
            released_transcripts=released,
            kept_transcripts=len(self.loaded_transcript_ids()),
            trimmed=trimmed,
        )

    def schedule_transcript_trim(self):
        """Trim after the current switch/render event completes."""
        try:
            limit = int(self.settings.get("chat_transcript_cache_size", -1))
        except (TypeError, ValueError, AttributeError):
            return
        if limit < 0:
            return
        QTimer.singleShot(0, self.release_inactive_transcripts)

    def release_inactive_memory(self, *, include_views=True):
        """Release all inactive transcripts and optionally cached views."""
        before = read_memory_stats()
        keep = self._busy_chat_ids()
        released = self._release_transcripts(keep)
        views_before = len(getattr(self, "_view_cache", {}))
        if include_views:
            self._drop_all_chat_views()
        views_after = len(getattr(self, "_view_cache", {}))
        gc.collect()
        trimmed = trim_allocator()
        after = read_memory_stats()
        return MemoryRelease(
            released_transcripts=released,
            released_views=views_before - views_after,
            kept_transcripts=len(self.loaded_transcript_ids()),
            kept_views=views_after,
            rss_before=before.rss,
            rss_after=after.rss,
            trimmed=trimmed,
        )

    def release_on_minimize(self):
        """Apply the opt-in minimize release policy."""
        if not bool(self.settings.get("chat_release_when_hidden", False)):
            return None
        return self.release_inactive_memory(include_views=True)

    def memory_status(self):
        """Return a small snapshot for Settings and Diagnostics."""
        stats = read_memory_stats()
        return {
            "rss": stats.rss,
            "peak": stats.peak,
            "swap": stats.swap,
            "loaded_transcripts": len(self.loaded_transcript_ids()),
            "cached_views": len(getattr(self, "_view_cache", {})),
        }
