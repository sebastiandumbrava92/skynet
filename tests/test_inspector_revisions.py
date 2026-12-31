"""Cached transcript revisions for Inspector Activity, Trace, and Graph."""

from __future__ import annotations

from skynet.ui.inspector.revision_cache import (
    conversation_digest,
    event_revision,
    message_revision,
)


def _chat():
    return {
        "id": "c1",
        "messages": [
            {"role": "user", "content": "do work"},
            {
                "role": "assistant",
                "content": "done",
                "model": "m",
                "created": 1.0,
                "execution_steps": [
                    {
                        "kind": "tools",
                        "events": [
                            {
                                "id": "t1",
                                "name": "read_file",
                                "kind": "read",
                                "state": "completed",
                                "output": "ok",
                                "arguments": {"path": "a.py"},
                                "metadata": {"path": "a.py"},
                            },
                        ],
                    },
                ],
            },
        ],
    }


def test_revision_cache_detects_in_place_mutations():
    chat = _chat()
    messages = chat["messages"]
    event = messages[1]["execution_steps"][0]["events"][0]

    digest = conversation_digest(messages)
    revision = message_revision(messages[1])
    event_value = event_revision(event)
    assert conversation_digest(messages) == digest
    assert message_revision(messages[1]) == revision

    event["state"] = "failed"
    assert event_revision(event) != event_value
    assert message_revision(messages[1]) != revision
    assert conversation_digest(messages) != digest

    stable = message_revision(messages[1])
    event["metadata"]["path"] = "b.py"
    assert message_revision(messages[1]) != stable

    stable = message_revision(messages[1])
    messages[1]["content"] = "done later"
    assert message_revision(messages[1]) != stable

    stable = message_revision(messages[1])
    messages[0]["content"] = "different prompt"
    assert message_revision(messages[1]) == stable
    assert conversation_digest(messages) != digest


def test_activity_snapshot_reuses_completed_turns_while_request_streams(
        monkeypatch):
    from skynet.ui.inspector import snapshot as snapshot_module

    snapshot_module._CACHE.clear()
    snapshot_module._BASE_CACHE.clear()
    chat = _chat()
    calls = []
    original = snapshot_module.build_activity

    def spy(chat, request=None, request_id=None, server_tasks=None, *,
            completed_turns=None):
        calls.append(completed_turns is not None)
        return original(
            chat, request=request, request_id=request_id,
            server_tasks=server_tasks, completed_turns=completed_turns)

    monkeypatch.setattr(snapshot_module, "build_activity", spy)
    request = {
        "kind": "chat", "model": "m", "content": "working",
        "tool_events": [{
            "id": "live-1", "name": "read_file", "kind": "read",
            "state": "running", "output": "",
        }],
    }
    try:
        first = snapshot_module.activity_snapshot(
            chat, request=request, request_id="r1")
        assert calls == [False, True]
        assert any(turn.key == "live:r1" for turn in first)

        request["content"] = "working more"
        second = snapshot_module.activity_snapshot(
            chat, request=request, request_id="r1")
        assert calls == [False, True, True]
        assert second is not first
        assert any(turn.key == "live:r1" for turn in second)

        chat["messages"][1]["execution_steps"][0]["events"][0]["state"] = "failed"
        third = snapshot_module.activity_snapshot(
            chat, request=request, request_id="r1")
        assert calls == [False, True, True, False, True]
        assert third is not second
    finally:
        snapshot_module._CACHE.clear()
        snapshot_module._BASE_CACHE.clear()
