"""Conversation projection helpers used by chat, export, and search."""

import json
from datetime import datetime

from skynet.domain.chat_data import (
    chat_message_count,
    chat_search_fields,
    compact_message_for_storage,
    message_character_count,
    search_fields_match,
    search_scopes,
    search_terms,
    thinking_for_message,
    tool_events_for_message,
    turn_completion_text,
    user_message_content,
)
from skynet.domain.tool_kinds import TOOL_EVENT_KINDS, tool_event_kind


def test_user_message_content_appends_attached_file_snapshots():
    message = {
        "role": "user",
        "content": "review this",
        "context_files": [{"path": "a.py", "content": "x = 1"}],
    }

    text = user_message_content(message)

    assert text.startswith("review this")
    assert "Attached project files" in text
    assert json.loads(text[text.index("["):]) == message["context_files"]


def test_user_message_content_handles_empty_and_typed_messages():
    assert user_message_content(None) == ""
    assert user_message_content({"role": "user"}) == ""


def test_search_terms_and_scopes_are_stable():
    assert search_terms(" Alpha   beta ", "phrase") == ["alpha   beta"]
    assert search_terms(" Alpha   beta ", "all") == ["alpha", "beta"]
    assert search_terms("", "any") == []
    assert search_scopes(None) == ["user", "assistant", "thinking", "tools", "files", "meta"]
    assert search_scopes(["assistant", "bogus"]) == ["assistant"]


def test_search_fields_match_honors_scope_and_mode():
    fields = {
        "user": "write a test",
        "assistant": "the test passes",
        "thinking": "hidden",
        "tools": "",
        "files": "",
        "meta": "",
    }

    assert search_fields_match(fields, "test", ["user"], "phrase")
    assert not search_fields_match(fields, "write passes", ["user"], "all")
    assert search_fields_match(fields, "write passes", ["user", "assistant"], "any")
    assert search_fields_match(fields, "write passes", ["user", "assistant"], "all")


def test_chat_search_fields_includes_metadata_and_messages():
    chat = {
        "title": "Deploy notes",
        "project_root": "/work/app",
        "model": "llama",
        "messages": [
            {"role": "user", "content": "How do I deploy?"},
            {"role": "assistant", "content": "Use the release tag."},
        ],
    }

    fields = chat_search_fields(chat)

    assert "deploy notes" in fields["meta"]
    assert "/work/app" in fields["meta"]
    assert "how do i deploy" in fields["user"]
    assert "use the release tag" in fields["assistant"]
    assert "deploy" in fields["all"]


def test_chat_search_fields_can_narrow_scope():
    chat = {"title": "hello", "messages": [{"role": "assistant", "content": "world"}]}

    fields = chat_search_fields(chat, scope="messages")

    assert fields["meta"] == "hello"
    assert fields["thinking"] == ""
    assert fields["assistant"] == "world"
    assert "world" in fields["all"]


def test_compact_message_removes_duplicate_trace_copies_losslessly():
    message = {
        "role": "assistant",
        "content": "result",
        "thinking": "why",
        "tool_events": [{"id": "t1", "name": "read_file", "state": "completed"}],
        "execution_steps": [
            {"kind": "thinking", "text": "why"},
            {"kind": "tools", "events": [
                {"id": "t1", "name": "read_file", "state": "completed"},
            ]},
        ],
    }

    compact_message_for_storage(message)

    assert "thinking" not in message
    assert "tool_events" not in message
    assert thinking_for_message(message) == "why"
    assert tool_events_for_message(message) == [
        {"id": "t1", "name": "read_file", "state": "completed"},
    ]


def test_compact_message_preserves_flat_events_not_in_the_trace():
    message = {
        "tool_events": [
            {"id": "t1", "name": "read_file"},
            {"id": "t2", "name": "run_command"},
        ],
        "execution_steps": [{"kind": "tools", "events": [{"id": "t1", "name": "read_file"}]}],
    }

    compact_message_for_storage(message)

    assert message["tool_events"] == [{"id": "t2", "name": "run_command"}]


def test_counts_handle_lazy_message_metadata():
    assert chat_message_count({"message_count": 7, "messages": []}) == 7
    assert chat_message_count({"messages": [{"content": "a"}, {"content": "bb"}]}) == 2
    assert message_character_count({"content": "hello", "thinking": "why"}) >= 5
    assert tool_event_kind("read_file") == "read"
    assert tool_event_kind("unknown") == "tool"
    assert TOOL_EVENT_KINDS["run_command"] == "shell"


def test_turn_completion_text_uses_completion_then_created_time():
    completed = 1_764_528_060.0
    expected = datetime.fromtimestamp(completed).strftime("%b %d, %Y at %H:%M")

    assert turn_completion_text({
        "created": 1_764_000_000.0,
        "completed": completed,
    }) == expected
    assert turn_completion_text({"created": completed}) == expected


def test_turn_completion_text_rejects_missing_or_invalid_timestamps():
    assert turn_completion_text(None) == ""
    assert turn_completion_text({}) == ""
    assert turn_completion_text({"created": None}) == ""
    assert turn_completion_text({"created": "not-a-time"}) == ""
    assert turn_completion_text({"created": 0}) == ""
