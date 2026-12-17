"""Persistence adapters between turn records and the existing recovery shape."""

from __future__ import annotations

from collections.abc import Mapping

from skynet.domain import RequestState

from .record import TurnRecord


def to_request_state(record: TurnRecord) -> RequestState:
    return record.to_request_state()


def from_request_state(state: RequestState, request_id: str = "") -> TurnRecord:
    return TurnRecord.from_request_state(state, request_id)


def to_recovery_mapping(records: Mapping[str, TurnRecord]) -> dict:
    return {
        request_id: to_request_state(record).to_dict()
        for request_id, record in records.items()
    }


def from_recovery_mapping(values: Mapping | None) -> dict[str, TurnRecord]:
    source = values if isinstance(values, Mapping) else {}
    records: dict[str, TurnRecord] = {}
    for request_id, payload in source.items():
        if not isinstance(payload, Mapping):
            continue
        state = RequestState.from_dict(dict(payload))
        records[str(request_id)] = from_request_state(state, str(request_id))
    return records
