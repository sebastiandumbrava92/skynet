"""Snapshot-based undo and redo for graph documents.

The history is deliberately model-agnostic: anything with a ``to_dict`` method
can be recorded. Snapshots are plain dictionaries, so they are cheap to compare
and cannot share mutable state with the live document.
"""

from __future__ import annotations

from typing import Any


class History:
    """Keep a bounded list of document snapshots."""

    def __init__(self, document: Any, *, limit: int = 80) -> None:
        self.limit = max(2, int(limit))
        self._entries: list[tuple[str, dict[str, Any]]] = []
        self._index = -1
        self.reset(document)

    def reset(self, document: Any) -> None:
        self._entries = [("Initial state", document.to_dict())]
        self._index = 0

    def record(self, document: Any, label: str = "Edit") -> bool:
        """Append the current state if it differs from the current snapshot."""
        payload = document.to_dict()
        if self._entries and self._entries[self._index][1] == payload:
            return False
        del self._entries[self._index + 1:]
        self._entries.append((label, payload))
        if len(self._entries) > self.limit:
            overflow = len(self._entries) - self.limit
            del self._entries[:overflow]
        self._index = len(self._entries) - 1
        return True

    def can_undo(self) -> bool:
        return self._index > 0

    def can_redo(self) -> bool:
        return self._index + 1 < len(self._entries)

    def undo(self) -> dict[str, Any] | None:
        if not self.can_undo():
            return None
        self._index -= 1
        return self._entries[self._index][1]

    def redo(self) -> dict[str, Any] | None:
        if not self.can_redo():
            return None
        self._index += 1
        return self._entries[self._index][1]

    def current_label(self) -> str:
        if 0 <= self._index < len(self._entries):
            return self._entries[self._index][0]
        return ""

    def undo_label(self) -> str:
        if self.can_undo():
            return self._entries[self._index][0]
        return ""

    def redo_label(self) -> str:
        if self.can_redo():
            return self._entries[self._index + 1][0]
        return ""

    def depth(self) -> tuple[int, int]:
        return self._index, len(self._entries)
