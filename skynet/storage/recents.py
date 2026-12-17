"""Persistent recent-conversation ordering for the sidebar.

The model deliberately stays Qt-free so ordering, pinning, and hiding can be
tested without constructing widgets.  Callers pass live chat IDs in and get
ordered IDs out; presentation code is responsible for titles, statuses, and
relative times.
"""

from __future__ import annotations

RECENT_LIMIT = 24
RECENT_SEED_LIMIT = 8


def _normalise_ids(values, limit=None):
    if not isinstance(values, (list, tuple, set)):
        return []
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, str) or not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
        if limit is not None and len(result) >= limit:
            break
    return result


class RecentChats:
    """Ordered recent IDs plus pin, hide, and unread state.

    Invariants:

    - ``recent_ids`` is newest-first and contains every pinned ID.
    - ``pinned_ids`` preserves the order in which conversations were pinned.
    - ``hidden_ids`` is a subset of ``recent_ids`` and never includes a pin.
    - ``unread_ids`` is a subset of ``recent_ids`` and tracks completed turns
      the user has not viewed yet.
    """

    def __init__(self, recent_ids=(), pinned_ids=(), hidden_ids=(), unread_ids=()):
        self._recent = _normalise_ids(recent_ids, RECENT_LIMIT)
        self._pinned = _normalise_ids(pinned_ids, RECENT_LIMIT)
        self._hidden = _normalise_ids(hidden_ids, RECENT_LIMIT)
        self._unread = _normalise_ids(unread_ids, RECENT_LIMIT)
        self._repair()

    @classmethod
    def from_settings(cls, settings):
        settings = settings if isinstance(settings, dict) else {}
        return cls(
            settings.get("recent_chat_ids", ()),
            settings.get("recent_pinned_ids", ()),
            settings.get("recent_hidden_ids", ()),
            settings.get("recent_unread_ids", ()),
        )

    def to_settings(self):
        return {
            "recent_chat_ids": list(self._recent),
            "recent_pinned_ids": list(self._pinned),
            "recent_hidden_ids": list(self._hidden),
            "recent_unread_ids": list(self._unread),
        }

    def load(self, values):
        if not isinstance(values, dict):
            return
        self._recent = _normalise_ids(values.get("recent_chat_ids", ()), RECENT_LIMIT)
        self._pinned = _normalise_ids(values.get("recent_pinned_ids", ()), RECENT_LIMIT)
        self._hidden = _normalise_ids(values.get("recent_hidden_ids", ()), RECENT_LIMIT)
        self._unread = _normalise_ids(values.get("recent_unread_ids", ()), RECENT_LIMIT)
        self._repair()

    def _repair(self):
        # Pins must be recent; repaired pins are moved to the front so they
        # remain visible even if the old payload was inconsistent.
        for chat_id in list(self._pinned):
            if chat_id not in self._recent:
                self._recent.insert(0, chat_id)
        self._trim()

    def _trim(self):
        if len(self._recent) > RECENT_LIMIT:
            keep = list(self._recent[:RECENT_LIMIT])
            for chat_id in self._recent[RECENT_LIMIT:]:
                if chat_id in self._pinned and chat_id not in keep:
                    keep.append(chat_id)
            self._recent = keep
        self._pinned = [chat_id for chat_id in self._pinned if chat_id in self._recent]
        self._hidden = [chat_id for chat_id in self._hidden
                        if chat_id in self._recent and chat_id not in self._pinned]
        self._unread = [chat_id for chat_id in self._unread if chat_id in self._recent]

    # -- reads ---------------------------------------------------------

    def __len__(self):
        return len(self._recent)

    def contains(self, chat_id):
        return chat_id in self._recent and chat_id not in self._hidden

    def is_pinned(self, chat_id):
        return chat_id in self._pinned

    def is_hidden(self, chat_id):
        return chat_id in self._hidden

    def is_unread(self, chat_id):
        return chat_id in self._unread

    def visible_ids(self, existing_ids=None):
        valid = set(existing_ids) if existing_ids is not None else None
        pinned = [chat_id for chat_id in self._pinned
                  if chat_id not in self._hidden
                  and (valid is None or chat_id in valid)]
        pinned_set = set(pinned)
        rest = [chat_id for chat_id in self._recent
                if chat_id not in pinned_set
                and chat_id not in self._hidden
                and (valid is None or chat_id in valid)]
        return pinned + rest

    def hidden_ids(self):
        return list(self._hidden)

    def pinned_ids(self):
        return list(self._pinned)

    def unread_ids(self):
        return list(self._unread)

    def recent_ids(self):
        return list(self._recent)

    # -- writes --------------------------------------------------------

    def seed(self, chat_ids):
        """Populate an empty model from already-sorted chat IDs."""
        if self._recent:
            return
        self._recent = _normalise_ids(chat_ids, RECENT_LIMIT)
        self._repair()

    def mark_active(self, chat_id):
        """Promote a conversation when the user sends it new input.

        Opening a conversation does not call this; selection alone must not
        reorder Recents.
        """
        if not isinstance(chat_id, str) or not chat_id:
            return
        if chat_id in self._hidden:
            self._hidden.remove(chat_id)
        if chat_id in self._recent:
            self._recent.remove(chat_id)
        self._recent.insert(0, chat_id)
        self._trim()

    def mark_unread(self, chat_id):
        """Flag a completed turn the user has not viewed yet."""
        if chat_id not in self._recent or chat_id in self._unread:
            return False
        self._unread.append(chat_id)
        return True

    def mark_read(self, chat_id):
        """Clear the completed-turn marker once the chat is viewed."""
        if chat_id not in self._unread:
            return False
        self._unread.remove(chat_id)
        return True

    def hide(self, chat_id):
        """Hide a recent until it receives new user input."""
        if chat_id not in self._recent or chat_id in self._pinned:
            return False
        if chat_id not in self._hidden:
            self._hidden.append(chat_id)
        return True

    def unhide(self, chat_id):
        if chat_id in self._hidden:
            self._hidden.remove(chat_id)
            return True
        return False

    def pin(self, chat_id):
        if not isinstance(chat_id, str) or not chat_id:
            return False
        if chat_id in self._hidden:
            self._hidden.remove(chat_id)
        if chat_id not in self._recent:
            self._recent.insert(0, chat_id)
            self._trim()
        if chat_id not in self._pinned:
            self._pinned.insert(0, chat_id)
        return True

    def unpin(self, chat_id):
        if chat_id in self._pinned:
            self._pinned.remove(chat_id)
            return True
        return False

    def clear(self):
        """Drop every recent, pin, hide, and unread marker without deleting chats."""
        if not (self._recent or self._pinned or self._hidden or self._unread):
            return False
        self._recent.clear()
        self._pinned.clear()
        self._hidden.clear()
        self._unread.clear()
        return True

    def remove(self, chat_ids):
        """Prune deleted conversations from every list."""
        removed = set(chat_ids)
        if not removed:
            return
        self._recent = [chat_id for chat_id in self._recent if chat_id not in removed]
        self._pinned = [chat_id for chat_id in self._pinned if chat_id not in removed]
        self._hidden = [chat_id for chat_id in self._hidden if chat_id not in removed]
        self._unread = [chat_id for chat_id in self._unread if chat_id not in removed]

    def prune(self, existing_ids):
        existing = set(existing_ids)
        known = set(self._recent) | set(self._pinned) | set(self._hidden)
        self.remove([chat_id for chat_id in known if chat_id not in existing])
