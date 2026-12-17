"""A list-compatible conversation message window with paged loading.

The class keeps the logical message count without materializing the whole
transcript. Indexing loads the page containing that ordinal; iteration is an
explicit full-history operation for search, export, context estimation, and
saving. Chat rendering should use indexing or :meth:`window`.
"""

from __future__ import annotations

import threading
from copy import deepcopy

DEFAULT_PAGE_SIZE = 32


class PagedMessages(list):
    """Sparse, windowed message sequence for one conversation.

    Subclassing ``list`` keeps the many existing ``isinstance(..., list)``
    checks working. The internal list stays empty; length, iteration, indexing,
    and mutation are overridden so callers see the logical transcript.
    """

    _lazy_messages = True

    def __init__(self, chat_id, total, *, load_recent, load_before, load_all,
                 on_first_load=None, page_size=DEFAULT_PAGE_SIZE):
        super().__init__()
        self._chat_id = chat_id
        self._base_total = max(0, int(total or 0))
        self._total = self._base_total
        self._load_recent = load_recent
        self._load_before = load_before
        self._load_all = load_all
        self._on_first_load = on_first_load
        self._page_size = max(1, int(page_size or DEFAULT_PAGE_SIZE))
        self._window: dict[int, dict] = {}
        self._appended: list[dict] = []
        self._complete = False
        self._all: list[dict] | None = None
        self._dirty_materialized = False
        self._lock = threading.RLock()

    # -- metadata -----------------------------------------------------------

    @property
    def loaded(self):
        """True only when the entire transcript is materialized."""
        return self._complete

    @property
    def has_window(self):
        """True when at least one disk page or full transcript is resident."""
        with self._lock:
            return self._complete or bool(self._window)

    @property
    def complete(self):
        return self._complete

    def ack_persisted_appends(self, count: int) -> None:
        """Advance base count after append-only rows are persisted to SQLite."""
        with self._lock:
            if count <= 0:
                return
            if self._complete and self._all is not None:
                self._dirty_materialized = False
                return
            committed = min(int(count), len(self._appended))
            if committed <= 0:
                return
            persisted = self._appended[:committed]
            del self._appended[:committed]
            for offset, message in enumerate(persisted):
                if isinstance(message, dict):
                    self._window[self._base_total + offset] = message
            self._base_total += committed
            self._total = self._base_total + len(self._appended)

    def ack_persisted_all(self) -> None:
        """Mark a materialized transcript as persisted so it may be unloaded."""
        with self._lock:
            self._dirty_materialized = False

    def _first_load(self):
        callback, self._on_first_load = self._on_first_load, None
        if callback is not None:
            callback()

    def _store_page(self, start, messages):
        for offset, message in enumerate(messages):
            if isinstance(message, dict):
                self._window[start + offset] = message

    def _load_page(self, index):
        with self._lock:
            if self._complete or self._all is not None:
                return
            if not self._base_total:
                return
            base = self._base_total
            if index >= base - self._page_size:
                messages = list(self._load_recent(
                    min(self._page_size, base)) or [])
                self._store_page(max(0, base - len(messages)), messages)
                return
            before = min(base, index + self._page_size)
            messages = list(self._load_before(before, self._page_size) or [])
            self._store_page(max(0, before - len(messages)), messages)
            if index not in self._window and messages:
                # The requested ordinal was outside the returned page; load a page
                # centered on it rather than falling back to a full transcript.
                before = min(base, index + 1)
                messages = list(self._load_before(before, self._page_size) or [])
                self._store_page(max(0, before - len(messages)), messages)

    def all(self):
        """Materialize and return the complete transcript."""
        with self._lock:
            if self._complete and self._all is not None:
                if self._appended:
                    # Defensive merge: appends made while the transcript was
                    # complete should already live in ``_all``, but never hide one.
                    self._all.extend(self._appended)
                    self._appended = []
                    self._base_total = len(self._all)
                    self._total = self._base_total
                return self._all
            messages = list(self._load_all() or [])
            # Preserve in-place mutations made through page objects; reloading
            # from disk creates fresh dicts and would otherwise discard them.
            for index, message in self._window.items():
                if 0 <= index < len(messages):
                    if messages[index] != message:
                        self._dirty_materialized = True
                    messages[index] = message
            if self._appended:
                messages.extend(self._appended)
                self._dirty_materialized = True
            self._all = messages
            self._base_total = len(messages)
            self._total = len(messages)
            self._appended = []
            self._window.clear()
            self._complete = True
            self._first_load()
            return messages

    def _sync_complete_totals(self) -> None:
        """Keep counts consistent after mutating a materialized transcript."""
        if self._complete and self._all is not None:
            self._base_total = len(self._all)
            self._total = self._base_total
            self._dirty_materialized = True

    def window(self, start, end):
        """Return messages in ``[start, end)`` without loading the whole chat."""
        with self._lock:
            start = max(0, int(start))
            end = min(self._total, int(end))
            if end <= start:
                return []
            if self._complete and self._all is not None:
                return self._all[start:end]
            return [self[index] for index in range(start, end)]

    def before(self, ordinal, count):
        """Load a page ending before ``ordinal`` and return it ascending."""
        with self._lock:
            ordinal = max(0, min(self._total, int(ordinal)))
            count = max(0, int(count))
            if not count or not ordinal:
                return []
            if self._complete and self._all is not None:
                return self._all[max(0, ordinal - count):ordinal]
            result: list[dict] = []
            disk_end = min(ordinal, self._base_total)
            appended_slice: list[dict] = []
            if ordinal > self._base_total:
                app_start = max(0, ordinal - count - self._base_total)
                app_end = ordinal - self._base_total
                appended_slice = list(self._appended[app_start:app_end])
            remaining = count - len(appended_slice)
            if remaining > 0 and disk_end > 0:
                disk_messages = list(self._load_before(disk_end, remaining) or [])
                self._store_page(max(0, disk_end - len(disk_messages)), disk_messages)
                result.extend(disk_messages)
            result.extend(appended_slice)
            return result

    def unload(self):
        """Drop all materialized pages while keeping the logical count."""
        with self._lock:
            if not self.has_window or self._dirty_materialized:
                return False
            self._window.clear()
            self._all = None
            self._complete = False
            self._total = self._base_total + len(self._appended)
            return True

    # -- list protocol ------------------------------------------------------

    def __len__(self):
        return self._total

    def __bool__(self):
        return self._total > 0

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[position] for position in range(*index.indices(self._total))]
        if not isinstance(index, int):
            raise TypeError("message indices must be integers or slices")
        if index < 0:
            index += self._total
        if index < 0 or index >= self._total:
            raise IndexError(index)
        if self._complete and self._all is not None and self._appended:
            return self.all()[index]
        if index >= self._base_total:
            return self._appended[index - self._base_total]
        message = self._window.get(index)
        if message is not None:
            return message
        self._load_page(index)
        message = self._window.get(index)
        if message is None:
            # A malformed or partially migrated row: use the full transcript as
            # the last resort so indexing remains predictable.
            return self.all()[index]
        return message

    def __iter__(self):
        return iter(self.all())

    def __reversed__(self):
        return reversed(self.all())

    def __contains__(self, value):
        return value in self.all()

    def __eq__(self, other):
        return self.all() == (other.all() if isinstance(other, PagedMessages) else other)

    def __ne__(self, other):
        return not self == other

    def __repr__(self):
        return f"PagedMessages({self._chat_id!r}, {self._total} messages)"

    def __copy__(self):
        return list(self.all())

    def __deepcopy__(self, memo):
        return deepcopy(self.all(), memo)

    def __reduce_ex__(self, protocol):
        return (list, (self.all(),))

    def count(self, value):
        return self.all().count(value)

    def index(self, value, *args):
        return self.all().index(value, *args)

    def copy(self):
        return list(self.all())

    def __add__(self, other):
        return self.all() + list(other)

    def __radd__(self, other):
        return list(other) + self.all()

    def __mul__(self, count):
        return self.all() * count

    def __rmul__(self, count):
        return count * self.all()

    # -- mutations ----------------------------------------------------------

    def _materialize(self):
        self.all()
        assert self._all is not None
        return self._all

    def __setitem__(self, index, value):
        values = self._materialize()
        list.__setitem__(values, index, value)
        self._window.clear()
        self._sync_complete_totals()

    def __delitem__(self, index):
        values = self._materialize()
        list.__delitem__(values, index)
        self._window.clear()
        self._sync_complete_totals()

    def insert(self, index, value):
        values = self._materialize()
        list.insert(values, index, value)
        self._window.clear()
        self._sync_complete_totals()

    def append(self, value):
        # Appending is the common streaming path. Keep it out of the full
        # transcript materialization so partial snapshots remain possible.
        with self._lock:
            if self._complete and self._all is not None:
                self._all.append(value)
                self._sync_complete_totals()
                return
            self._appended.append(value)
            self._total = self._base_total + len(self._appended)

    def extend(self, values):
        target = self._materialize()
        list.extend(target, list(values))
        self._window.clear()
        self._sync_complete_totals()

    def pop(self, index=-1):
        values = self._materialize()
        value = list.pop(values, index)
        self._window.clear()
        self._sync_complete_totals()
        return value

    def remove(self, value):
        values = self._materialize()
        list.remove(values, value)
        self._window.clear()
        self._sync_complete_totals()

    def clear(self):
        with self._lock:
            self._materialize().clear()
            self._appended.clear()
            self._base_total = 0
            self._total = 0
            self._window.clear()
            self._dirty_materialized = True

    def sort(self, *args, **kwargs):
        values = self._materialize()
        list.sort(values, *args, **kwargs)
        self._window.clear()
        self._sync_complete_totals()

    def reverse(self):
        values = self._materialize()
        list.reverse(values)
        self._window.clear()
        self._sync_complete_totals()

    def __iadd__(self, values):
        self.extend(values)
        return self

    def __imul__(self, count):
        values = self._materialize()
        list.__imul__(values, count)
        self._window.clear()
        self._sync_complete_totals()
        return self
