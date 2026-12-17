"""In-memory ownership of active turn records."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping

from .events import TurnEvent
from .record import TurnRecord
from .reducer import Transition, reduce_turn
from .store import TurnStore

log = logging.getLogger(__name__)

TurnObserver = Callable[[Transition, TurnEvent], None]


class TurnRegistry:
    """Own active turns and notify presentation observers after transitions."""

    def __init__(self, records: Mapping[str, TurnRecord] | TurnStore | None = None):
        self._store = records if isinstance(records, TurnStore) else TurnStore(records)
        self._observers: list[TurnObserver] = []

    @property
    def store(self) -> TurnStore:
        return self._store

    def add(self, record: TurnRecord) -> TurnRecord:
        self._store[record.request_id] = record
        return record

    def get(self, request_id: str) -> TurnRecord | None:
        return self._store.get(request_id)

    def pop(self, request_id: str) -> TurnRecord | None:
        return self._store.pop(request_id, None)

    def dispatch(self, request_id: str, event: TurnEvent) -> Transition:
        record = self._store.get(request_id)
        if record is None:
            return Transition(
                TurnRecord(request_id=request_id), ignored="unknown turn")
        transition = reduce_turn(record, event)
        if not transition.changed:
            return transition
        self._store[request_id] = transition.record
        self._notify(transition, event)
        return transition

    def subscribe(self, observer: TurnObserver) -> Callable[[], None]:
        self._observers.append(observer)

        def unsubscribe() -> None:
            try:
                self._observers.remove(observer)
            except ValueError:
                pass

        return unsubscribe

    def _notify(self, transition: Transition, event: TurnEvent) -> None:
        for observer in tuple(self._observers):
            try:
                observer(transition, event)
            except Exception:  # boundary: best-effort
                log.exception("Turn observer failed")

    def __contains__(self, request_id: object) -> bool:
        return request_id in self._store

    def __iter__(self) -> Iterator[str]:
        return iter(self._store)

    def __len__(self) -> int:
        return len(self._store)

    def items(self):
        return self._store.items()

    def values(self):
        return self._store.values()
