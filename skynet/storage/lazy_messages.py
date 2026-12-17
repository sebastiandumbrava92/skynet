"""A list that loads one conversation's messages on first access."""

from __future__ import annotations

from copy import deepcopy


class LazyMessages(list):
    """Defer reading a conversation payload until its messages are needed.

    The history list only needs conversation metadata. Keeping message bodies
    behind this list means startup never parses payloads for conversations the
    user has not opened. The class is a real ``list`` so existing call sites,
    codecs, JSON serialization, and ``deepcopy`` keep working.
    """

    _lazy_messages = True

    def __init__(self, loader, chat_id, on_load=None):
        super().__init__()
        self._loader = loader
        self._chat_id = chat_id
        self._on_load = on_load
        self._loaded = False
        self._loading = False

    @property
    def loaded(self):
        return self._loaded

    def unload(self) -> bool:
        """Drop materialized messages while keeping the loader for a reload.

        Returns ``True`` when messages were released. Loading state is left
        alone so an in-progress load cannot be invalidated.
        """
        if self._loading or not self._loaded:
            return False
        list.clear(self)
        self._loaded = False
        return True

    def _ensure(self):
        if self._loaded or self._loading:
            return self
        self._loading = True
        try:
            messages = self._loader(self._chat_id)
        finally:
            self._loading = False
        self._loaded = True
        if isinstance(messages, list) and messages is not self:
            list.extend(self, messages)
        callback, self._on_load = self._on_load, None
        if callback is not None:
            callback()
        return self

    # -- reads ---------------------------------------------------------------
    def __iter__(self):
        self._ensure()
        return list.__iter__(self)

    def __len__(self):
        self._ensure()
        return list.__len__(self)

    def __getitem__(self, index):
        self._ensure()
        return list.__getitem__(self, index)

    def __contains__(self, value):
        self._ensure()
        return list.__contains__(self, value)

    def __eq__(self, other):
        self._ensure()
        if isinstance(other, LazyMessages):
            other._ensure()
        return list.__eq__(self, other)

    def __ne__(self, other):
        self._ensure()
        if isinstance(other, LazyMessages):
            other._ensure()
        return list.__ne__(self, other)

    def __repr__(self):
        self._ensure()
        return list.__repr__(self)

    def __reversed__(self):
        self._ensure()
        return list.__reversed__(self)

    def __sizeof__(self):
        return list.__sizeof__(self)

    def count(self, value):
        self._ensure()
        return list.count(self, value)

    def index(self, value, *args):
        self._ensure()
        return list.index(self, value, *args)

    def copy(self):
        self._ensure()
        return list(self)

    def __add__(self, other):
        self._ensure()
        return list.__add__(self, other)

    def __radd__(self, other):
        self._ensure()
        return list(other) + list(self)

    def __mul__(self, count):
        self._ensure()
        return list.__mul__(self, count)

    def __rmul__(self, count):
        self._ensure()
        return list.__rmul__(self, count)

    def __copy__(self):
        self._ensure()
        return list(self)

    def __deepcopy__(self, memo):
        self._ensure()
        return deepcopy(list(self), memo)

    def __reduce_ex__(self, protocol):
        self._ensure()
        return list.__reduce_ex__(self, protocol)

    # -- mutations -----------------------------------------------------------
    def __setitem__(self, index, value):
        self._ensure()
        return list.__setitem__(self, index, value)

    def __delitem__(self, index):
        self._ensure()
        return list.__delitem__(self, index)

    def append(self, value):
        self._ensure()
        return list.append(self, value)

    def extend(self, values):
        self._ensure()
        return list.extend(self, values)

    def insert(self, index, value):
        self._ensure()
        return list.insert(self, index, value)

    def pop(self, index=-1):
        self._ensure()
        return list.pop(self, index)

    def remove(self, value):
        self._ensure()
        return list.remove(self, value)

    def clear(self):
        self._ensure()
        return list.clear(self)

    def sort(self, *args, **kwargs):
        self._ensure()
        return list.sort(self, *args, **kwargs)

    def reverse(self):
        self._ensure()
        return list.reverse(self)

    def __iadd__(self, values):
        self._ensure()
        return list.__iadd__(self, values)

    def __imul__(self, count):
        self._ensure()
        return list.__imul__(self, count)
