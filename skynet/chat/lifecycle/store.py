"""Mutable store of canonical turn records.

Live requests are keyed by request ID. Assigning a mapping converts it to a
``TurnRecord`` immediately, so every consumer reads one typed object while the
remaining dictionary-shaped call sites keep working.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, MutableMapping

from .record import TurnRecord


class TurnStore(MutableMapping[str, TurnRecord]):
    """Own active turns by request ID."""

    def __init__(self, values: Mapping | None = None):
        self._records: dict[str, TurnRecord] = {}
        for request_id, value in dict(values or {}).items():
            self[request_id] = value

    def __setitem__(self, request_id: str, value) -> None:
        if isinstance(value, TurnRecord):
            record = value
            record.request_id = str(request_id)
        elif isinstance(value, Mapping):
            record = TurnRecord.from_request(str(request_id), value)
        else:
            raise TypeError("turn values must be TurnRecord or mappings")
        self._records[str(request_id)] = record

    def __getitem__(self, request_id: str) -> TurnRecord:
        return self._records[str(request_id)]

    def __delitem__(self, request_id: str) -> None:
        del self._records[str(request_id)]

    def __iter__(self) -> Iterator[str]:
        return iter(self._records)

    def __len__(self) -> int:
        return len(self._records)
