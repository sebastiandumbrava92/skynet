"""OpenCode transcript reconciliation rules.

These tests describe the recovery cases that Follow session exists for: a local
partial transcript, pending inbox work, and server messages that must become the
single authoritative copy.
"""

from skynet.providers.opencode.session_merge import (
    reconcile_session_messages,
    select_follow_seed,
)


def _message(role, content="", *, created=1.0, **fields):
    message = {"role": role, "content": content, "created": created}
    message.update(fields)
    return message


def _tool_ids(message):
    ids = []
    for event in message.get("tool_events") or []:
        if isinstance(event, dict) and event.get("id"):
            ids.append(event["id"])
    for step in message.get("execution_steps") or []:
        if not isinstance(step, dict) or step.get("kind") != "tools":
            continue
        for event in step.get("events") or []:
            if isinstance(event, dict) and event.get("id"):
                ids.append(event["id"])
    return ids


def test_recovered_partial_matches_server_copy_without_duplicating():
    local = [
        _message("user", "run the build", created=1.0, local_message_id="l1"),
        _message("assistant", "working", created=2.0, status="disconnected"),
    ]
    server = [
        _message("user", "run the build", created=1.0, server_message_id="m1"),
        _message(
            "assistant",
            "working on it",
            created=2.0,
            server_message_id="m2",
            server_complete=False,
        ),
    ]

    result = reconcile_session_messages(local, server)

    assert [message["server_message_id"] for message in result.messages] == ["m1", "m2"]
    assert result.messages[1]["server_complete"] is False
    assert result.preserved_local == ()
    assert len(result.matched_local) == 2


def test_longer_local_partial_survives_an_incomplete_server_copy():
    local = [
        _message("user", "run the build", created=1.0),
        _message("assistant", "working on it and more", created=2.0),
    ]
    server = [
        _message("user", "run the build", created=1.0, server_message_id="m1"),
        _message(
            "assistant",
            "working on it",
            created=2.0,
            server_message_id="m2",
            server_complete=False,
        ),
    ]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 2
    assert result.messages[1]["content"] == "working on it and more"
    assert result.messages[1]["server_message_id"] == "m2"
    assert result.messages[1]["server_complete"] is False


def test_completed_server_copy_wins_over_longer_local_text():
    local = [
        _message("assistant", "working on it and more", created=1.0),
    ]
    server = [
        _message(
            "assistant",
            "working on it",
            created=1.0,
            server_message_id="m1",
            server_complete=True,
        ),
    ]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 1
    assert result.messages[0]["content"] == "working on it"


def test_resume_identity_matches_a_watch_reply_to_its_server_copy():
    local = [
        _message(
            "assistant",
            "answer complete",
            created=1.0,
            resume_server_message_id="m1",
        ),
    ]
    server = [
        _message(
            "assistant",
            "answer",
            created=1.0,
            server_message_id="m1",
            server_complete=False,
        ),
    ]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 1
    assert result.messages[0]["server_message_id"] == "m1"
    assert result.messages[0]["content"] == "answer complete"
    assert "resume_server_message_id" not in result.messages[0]


def test_resume_identity_is_preserved_when_the_server_copy_is_absent():
    local = [
        _message(
            "assistant",
            "local fallback",
            created=1.0,
            resume_server_message_id="m2",
        ),
    ]
    server = [
        _message("user", "next", created=2.0, server_message_id="m1"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message.get("content") for message in result.messages] == [
        "next",
        "local fallback",
    ]
    assert result.messages[1]["resume_server_message_id"] == "m2"
    assert len(result.preserved_local) == 1


def test_reconciliation_is_idempotent():
    local = [
        _message("user", "hello", created=1.0),
        _message("assistant", "hi", created=2.0),
    ]
    server = [
        _message("user", "hello", created=1.0, server_message_id="m1"),
        _message("assistant", "hi there", created=2.0, server_message_id="m2"),
    ]

    first = reconcile_session_messages(local, server)
    second = reconcile_session_messages(first.messages, server)

    assert second.messages == first.messages
    assert second.preserved_local == ()


def test_repeated_identical_prompts_are_matched_in_order():
    local = [
        _message("user", "same", created=1.0),
        _message("user", "same", created=2.0),
    ]
    server = [
        _message("user", "same", created=1.0, server_message_id="m1"),
        _message("user", "same", created=2.0, server_message_id="m2"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message["server_message_id"] for message in result.messages] == ["m1", "m2"]
    assert result.preserved_local == ()


def test_pending_local_message_is_preserved_even_with_matching_content():
    local = [
        _message(
            "user",
            "queued prompt",
            created=1.0,
            inbox_delivery="queue",
            inbox_status="waiting",
        ),
    ]
    server = [
        _message("user", "queued prompt", created=1.0, server_message_id="m1"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message.get("server_message_id") for message in result.messages] == [
        "m1",
        None,
    ]
    assert result.messages[1]["inbox_status"] == "waiting"
    assert len(result.preserved_local) == 1


def test_explicit_pending_ids_keep_an_unlabelled_local_message():
    local = [_message("user", "queued", created=1.0)]
    server = [_message("user", "queued", created=1.0, server_message_id="m1")]

    result = reconcile_session_messages(local, server, pending_ids={"local:0"})

    assert [message.get("server_message_id") for message in result.messages] == [
        "m1",
        None,
    ]
    assert len(result.preserved_local) == 1


def test_local_message_with_absent_server_id_is_dropped_when_not_pending():
    local = [
        _message(
            "user",
            "stale",
            created=1.0,
            server_message_id="gone",
            local_message_id="l1",
        ),
    ]
    server = [
        _message("user", "current", created=2.0, server_message_id="m1"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message["server_message_id"] for message in result.messages] == ["m1"]
    assert result.preserved_local == ()
    assert result.dropped_local


def test_local_message_with_absent_server_id_is_preserved_when_pending():
    local = [
        _message(
            "user",
            "still waiting",
            created=1.0,
            server_message_id="gone",
            inbox_status="waiting",
        ),
    ]
    server = [
        _message("user", "current", created=2.0, server_message_id="m1"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message.get("server_message_id") for message in result.messages] == [
        "m1",
        "gone",
    ]
    assert len(result.preserved_local) == 1


def test_local_attachments_survive_a_server_match():
    local = [
        _message(
            "user",
            "use this",
            created=1.0,
            server_message_id="m1",
            local_message_id="l1",
            context_files=[{"path": "notes.txt", "content": "hello"}],
        ),
    ]
    server = [
        _message("user", "use this", created=1.0, server_message_id="m1"),
    ]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 1
    assert result.messages[0]["context_files"] == [
        {"path": "notes.txt", "content": "hello"}
    ]
    assert result.messages[0]["local_message_id"] == "l1"


def test_local_only_message_is_placed_between_its_anchors():
    local = [
        _message("user", "first", created=1.0),
        _message("assistant", "local only", created=2.0),
        _message("user", "second", created=3.0),
    ]
    server = [
        _message("user", "first", created=1.0, server_message_id="m1"),
        _message("user", "second", created=3.0, server_message_id="m2"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message.get("content") for message in result.messages] == [
        "first",
        "local only",
        "second",
    ]
    assert result.messages[1].get("server_message_id") is None


def test_pending_queue_message_stays_at_the_tail():
    local = [
        _message("user", "first", created=1.0),
        _message(
            "user",
            "queued",
            created=2.0,
            inbox_delivery="queue",
            inbox_status="waiting",
        ),
    ]
    server = [
        _message("user", "first", created=1.0, server_message_id="m1"),
        _message("assistant", "answer", created=2.0, server_message_id="m2"),
    ]

    result = reconcile_session_messages(local, server)

    assert [message.get("content") for message in result.messages] == [
        "first",
        "answer",
        "queued",
    ]


def test_tool_only_messages_match_by_event_identity():
    local_event = {"id": "tool-1", "kind": "shell", "state": "running"}
    server_event = {
        "id": "tool-1",
        "kind": "shell",
        "state": "completed",
        "output": "done",
    }
    local = [
        _message(
            "assistant",
            "",
            created=1.0,
            tool_events=[local_event],
            status="disconnected",
        ),
    ]
    server = [
        _message(
            "assistant",
            "",
            created=1.0,
            server_message_id="m1",
            tool_events=[server_event],
            server_complete=False,
        ),
    ]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 1
    assert result.messages[0]["server_message_id"] == "m1"
    assert _tool_ids(result.messages[0]) == ["tool-1"]
    assert result.messages[0]["tool_events"][0]["state"] == "completed"


def test_short_user_prompt_is_not_prefix_matched_to_longer_prompt():
    local = [_message("user", "a", created=1.0)]
    server = [_message("user", "answer", created=1.0, server_message_id="m1")]

    result = reconcile_session_messages(local, server)

    assert [message.get("content") for message in result.messages] == [
        "answer",
        "a",
    ]
    assert len(result.preserved_local) == 1


def test_more_complete_local_tool_event_wins_while_server_is_incomplete():
    local = [
        _message(
            "assistant",
            "",
            created=1.0,
            tool_events=[{
                "id": "tool-1",
                "kind": "shell",
                "state": "completed",
                "output": "done",
            }],
        ),
    ]
    server = [
        _message(
            "assistant",
            "",
            created=1.0,
            server_message_id="m1",
            server_complete=False,
            tool_events=[{
                "id": "tool-1",
                "kind": "shell",
                "state": "running",
                "output": "part",
            }],
            execution_steps=[{
                "kind": "tools",
                "events": [{
                    "id": "tool-1",
                    "kind": "shell",
                    "state": "running",
                    "output": "part",
                }],
            }],
        ),
    ]

    result = reconcile_session_messages(local, server)

    event = result.messages[0]["tool_events"][0]
    assert event["state"] == "completed"
    assert event["output"] == "done"
    step_event = result.messages[0]["execution_steps"][0]["events"][0]
    assert step_event["state"] == "completed"


def test_more_complete_server_tool_event_wins_when_server_is_complete():
    local = [
        _message(
            "assistant",
            "",
            created=1.0,
            tool_events=[{
                "id": "tool-1",
                "kind": "shell",
                "state": "completed",
                "output": "done",
            }],
        ),
    ]
    server = [
        _message(
            "assistant",
            "",
            created=1.0,
            server_message_id="m1",
            server_complete=True,
            tool_events=[{
                "id": "tool-1",
                "kind": "shell",
                "state": "running",
                "output": "part",
            }],
        ),
    ]

    result = reconcile_session_messages(local, server)

    event = result.messages[0]["tool_events"][0]
    assert event["state"] == "running"
    assert event["output"] == "part"


def test_local_only_tool_event_is_preserved_when_server_is_incomplete():
    local = [
        _message(
            "assistant",
            "",
            created=1.0,
            tool_events=[
                {
                    "id": "tool-1",
                    "kind": "shell",
                    "state": "running",
                },
                {
                    "id": "tool-2",
                    "kind": "shell",
                    "state": "completed",
                    "output": "local only",
                },
            ],
        ),
    ]
    server = [
        _message(
            "assistant",
            "",
            created=1.0,
            server_message_id="m1",
            server_complete=False,
            tool_events=[{
                "id": "tool-1",
                "kind": "shell",
                "state": "running",
            }],
        ),
    ]

    result = reconcile_session_messages(local, server)

    events = {
        event["id"]: event for event in result.messages[0]["tool_events"]
    }
    assert events["tool-1"]["state"] == "running"
    assert events["tool-2"]["state"] == "completed"


def test_different_roles_are_not_weak_matched():
    local = [_message("user", "same", created=1.0)]
    server = [_message("assistant", "same", created=1.0, server_message_id="m1")]

    result = reconcile_session_messages(local, server)

    assert [message.get("server_message_id") for message in result.messages] == [
        "m1",
        None,
    ]
    assert len(result.preserved_local) == 1


def test_select_follow_seed_uses_last_incomplete_server_assistant():
    messages = [
        _message("user", "go", created=1.0, server_message_id="m1"),
        _message(
            "assistant",
            "working",
            created=2.0,
            server_message_id="m2",
            server_complete=False,
        ),
        _message(
            "user",
            "queued",
            created=3.0,
            inbox_delivery="queue",
            inbox_status="waiting",
        ),
    ]

    index, seed = select_follow_seed(messages)

    assert index == 1
    assert seed is not None
    assert seed["server_message_id"] == "m2"


def test_select_follow_seed_ignores_local_only_messages_by_default():
    messages = [
        _message(
            "assistant",
            "local partial",
            created=1.0,
            status="disconnected",
        ),
    ]

    index, seed = select_follow_seed(messages)

    assert index is None
    assert seed is None


def test_select_follow_seed_can_fall_back_to_a_recovered_local_partial():
    messages = [
        _message("user", "go", created=1.0, server_message_id="m1"),
        _message(
            "assistant",
            "local partial",
            created=2.0,
            status="disconnected",
        ),
    ]

    index, seed = select_follow_seed(messages, include_local=True)

    assert index == 1
    assert seed is not None
    assert seed["content"] == "local partial"


def test_select_follow_seed_prefers_a_server_copy_over_a_local_partial():
    messages = [
        _message(
            "assistant",
            "local partial",
            created=2.0,
            status="disconnected",
        ),
        _message(
            "assistant",
            "server partial",
            created=2.0,
            server_message_id="m2",
            server_complete=False,
        ),
    ]

    index, seed = select_follow_seed(messages, include_local=True)

    assert index == 1
    assert seed["server_message_id"] == "m2"
