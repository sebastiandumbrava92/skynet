"""TurnRecord mapping compatibility and recovery round trips."""

import pytest

from skynet.chat.lifecycle import (
    ApprovalRequested,
    TurnKind,
    TurnPhase,
    TurnRecord,
    TurnRegistry,
    TurnStore,
    from_recovery_mapping,
    to_recovery_mapping,
)


def _request():
    return {
        "chat_id": "c1",
        "kind": "chat",
        "connection_id": "p1",
        "connection_name": "Local",
        "model": "llama",
        "content": "hello",
        "thinking": "why",
        "tool_events": [{"id": "t1", "name": "read_file", "state": "completed"}],
        "execution_steps": [{"kind": "tools", "events": []}],
        "metrics": {"context_tokens": 12},
        "future": {"kept": True},
    }


def test_from_request_reads_legacy_fields_and_extras():
    record = TurnRecord.from_request("r1", _request())

    assert record.request_id == "r1"
    assert record.chat_id == "c1"
    assert record.kind is TurnKind.CHAT
    assert record.phase is TurnPhase.STREAMING
    assert record.text("content") == "hello"
    assert record.text("thinking") == "why"
    assert record.extra["future"] == {"kept": True}


def test_mapping_surface_matches_legacy_request_shape():
    record = TurnRecord.from_request("r1", _request())

    assert record["content"] == "hello"
    assert record["status"] == ""
    assert record["kind"] == "chat"
    assert record["content_parts"] == ["hello"]
    assert record["content_length"] == 5

    record["content"] = "changed"
    record.append_text("thinking", " more")
    assert record["content"] == "changed"
    assert record["thinking"] == "why more"


def test_status_assignment_marks_terminal():
    record = TurnRecord.from_request("r1", _request())

    record["status"] = "stopped"

    assert record.phase is TurnPhase.TERMINAL
    assert record.outcome is not None
    assert record["status"] == "stopped"


def test_recovery_mapping_round_trip():
    record = TurnRecord.from_request("r1", _request())
    record.phase = TurnPhase.TERMINAL
    record["status"] = "completed"

    payload = to_recovery_mapping({"r1": record})
    restored = from_recovery_mapping(payload)["r1"]

    assert restored.request_id == "r1"
    assert restored.chat_id == "c1"
    assert restored.text("content") == "hello"
    assert restored.text("thinking") == "why"
    assert restored.tool_events == record.tool_events
    assert restored["status"] == "completed"


def test_recovery_mapping_ignores_non_mapping_payloads():
    assert from_recovery_mapping({"bad": "value", "worse": []}) == {}


def test_turn_store_converts_mappings_and_rejects_other_values():
    store = TurnStore({"r1": _request()})

    assert isinstance(store["r1"], TurnRecord)
    with pytest.raises(TypeError):
        store["r2"] = "not a request"


def test_registry_dispatches_and_notifies_observers():
    store = TurnStore({"r1": _request()})
    registry = TurnRegistry(store)
    seen = []
    registry.subscribe(lambda transition, event: seen.append((transition, event)))

    transition = registry.dispatch("r1", ApprovalRequested())

    assert transition.changed
    assert seen
    assert registry.get("r1") is transition.record
