"""Qt-free tests for the chat action-graph builder."""

from __future__ import annotations

import pytest

pytest.importorskip("graphcore")

from skynet.graph import (
    build_chat_graph,
    conversation_stats,
    request_signature,
)
from skynet.graph.profile import CHAT_PROFILE


def _chat():
    return {
        "id": "chat-graph",
        "title": "Graph fixture",
        "project_root": "/repo",
        "model": "provider/model",
    }


def _tool(event_id, name, kind, *, path="", old="", new="", query=""):
    arguments = {}
    if path:
        arguments["path"] = path
    if old or new:
        arguments["old_string"] = old
        arguments["new_string"] = new
    if query:
        arguments["query"] = query
    return {
        "id": event_id,
        "name": name,
        "kind": kind,
        "state": "completed",
        "started": 1.0,
        "finished": 1.4,
        "arguments": arguments,
    }


def _messages():
    return [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "",
            "created": 2.0,
            "execution_steps": [
                {"kind": "thinking", "text": "planning", "started": 2.0, "finished": 2.2},
                {"kind": "tools", "events": [
                    _tool("read-1", "read_file", "read", path="a.py"),
                ]},
            ],
        },
        {
            "role": "assistant",
            "content": "first reply",
            "created": 3.0,
            "execution_steps": [
                {"kind": "tools", "events": [
                    _tool("edit-1", "edit_file", "edit", path="a.py", old="a", new="b"),
                ]},
            ],
        },
        {"role": "user", "content": "next", "created": 4.0},
        {
            "role": "assistant",
            "content": "second reply",
            "created": 5.0,
            "execution_steps": [
                {"kind": "tools", "events": [
                    _tool("edit-2", "edit_file", "edit", path="a.py", old="b", new="c"),
                ]},
            ],
        },
    ]


def test_builder_builds_milestones_groups_and_diff_chain():
    graph = build_chat_graph(_chat(), _messages())
    stats = conversation_stats(graph)

    assert stats["prompts"] == 2
    assert stats["assistants"] == 2
    assert stats["agents"] == 2
    assert stats["diffs"] == 2
    assert stats["files"] == 1
    assert stats["tools"] == 3

    assistants = [node for node in graph.nodes.values() if node.kind == "assistant"]
    agents = [node for node in graph.nodes.values() if node.kind == "agent"]
    groups = [node for node in graph.nodes.values() if node.kind == "action_group"]
    diffs = [node for node in graph.nodes.values() if node.kind == "diff"]

    assert len(assistants) == 2
    assert len(agents) == 2
    assert {node.meta["group_kind"] for node in groups} == {
        "reasoning", "read", "edit"}
    reasoning = next(
        node for node in groups if node.meta["group_kind"] == "reasoning")
    assert reasoning.display_name == "Thinking"
    assert sorted(node.meta["version"] for node in diffs) == [1, 2]
    assert all(node.meta["version_count"] == 2 for node in diffs)
    assert all(node.meta["stack_expanded"] is False for node in diffs)

    evolves = [edge for edge in graph.edges if edge.kind == "evolves"]
    assert len(evolves) == 1
    assert evolves[0].meta["cross_turn"] is True

    current = [edge for edge in graph.edges if edge.kind == "current"]
    assert len(current) == 2


def test_builder_records_activation_metadata():
    graph = build_chat_graph(_chat(), _messages())

    prompts = [node for node in graph.nodes.values() if node.kind == "prompt"]
    assistants = sorted(
        (node for node in graph.nodes.values() if node.kind == "assistant"),
        key=lambda node: node.meta["message_index"],
    )
    groups = [node for node in graph.nodes.values() if node.kind == "action_group"]
    diffs = [node for node in graph.nodes.values() if node.kind == "diff"]

    assert [node.meta["message_index"] for node in prompts] == [0, 3]
    assert [node.meta["message_index"] for node in assistants] == [2, 4]
    assert all(node.meta["message_index"] == 2 for node in groups
               if node.meta["group_kind"] == "edit"
               and node.meta["segment"] == 1)
    assert all(node.meta["event_id"] for node in diffs)
    assert all(node.meta["path"] == "/repo/a.py" for node in diffs)
    edit = next(node for node in groups if node.meta["group_kind"] == "edit")
    assert edit.meta["event_id"] == "edit-1"
    assert edit.meta["members"][0]["event_id"] == "edit-1"


def test_profile_categories_keep_sequence_and_state_counts():
    graph = build_chat_graph(_chat(), _messages())
    counts = dict(graph.category_counts())

    assert counts["sequence"] > 0
    assert counts["state"] > 0
    assert CHAT_PROFILE.categories == ("sequence", "state", "work", "other")


def test_live_request_adds_a_provisional_hub():
    chat = _chat()
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
    ]
    request = {
        "content": "streaming",
        "execution_steps": [{"kind": "tools", "events": [
            _tool("live-read", "read_file", "read", path="b.py"),
        ]}],
        "model": "provider/live-model",
    }

    graph = build_chat_graph(chat, messages, request=request)
    assistants = [node for node in graph.nodes.values() if node.kind == "assistant"]
    groups = [node for node in graph.nodes.values() if node.kind == "action_group"]

    assert len(assistants) == 1
    assert assistants[0].meta["content"] == "streaming"
    assert any(node.meta["group_kind"] == "read" for node in groups)


def test_live_request_uses_buffered_streaming_text():
    chat = _chat()
    messages = [{"role": "user", "content": "start", "created": 1.0}]
    request = {
        "content": "",
        "content_parts": ["streamed ", "reply"],
        "thinking_parts": ["checking"],
        "execution_steps": [],
        "model": "provider/live-model",
    }

    graph = build_chat_graph(chat, messages, request=request)
    assistant = next(
        node for node in graph.nodes.values() if node.kind == "assistant")

    assert assistant.meta["content"] == "streamed reply"
    assert request["content"] == ""


def test_live_turn_record_adds_a_provisional_hub():
    from skynet.chat.lifecycle import TurnPhase, TurnRecord

    chat = _chat()
    messages = [{"role": "user", "content": "start", "created": 1.0}]
    record = TurnRecord(
        request_id="r1",
        chat_id=chat["id"],
        phase=TurnPhase.STREAMING,
        model="provider/live-model",
    )
    record.append_text("content", "streamed reply")
    record["execution_steps"] = [{"kind": "tools", "events": [
        _tool("live-edit", "edit_file", "edit", path="b.py", old="a", new="b"),
    ]}]

    graph = build_chat_graph(chat, messages, request=record)
    assistant = next(
        node for node in graph.nodes.values() if node.kind == "assistant")
    groups = [node for node in graph.nodes.values() if node.kind == "action_group"]
    diffs = [node for node in graph.nodes.values() if node.kind == "diff"]

    assert assistant.meta["content"] == "streamed reply"
    assert any(node.meta["group_kind"] == "edit" for node in groups)
    assert any(node.meta["path"].endswith("b.py") for node in diffs)


def test_each_segment_uses_its_own_assistant_state():
    chat = _chat()
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "first",
            "created": 2.0,
            "model": "provider/one",
            "status": "completed",
            "metrics": {"input_tokens": 100, "output_tokens": 5},
        },
        {
            "role": "assistant",
            "content": "second",
            "created": 3.0,
            "model": "provider/two",
            "status": "streaming",
            "metrics": {"input_tokens": 200, "output_tokens": 6},
        },
    ]

    graph = build_chat_graph(chat, messages)
    agents = sorted(
        (node for node in graph.nodes.values() if node.kind == "agent"),
        key=lambda node: node.meta["segment"],
    )

    assert [node.meta["status"] for node in agents] == [
        "completed", "streaming"]
    assert [node.meta["model"] for node in agents] == [
        "provider/one", "provider/two"]
    assert [node.meta["context_tokens"] for node in agents] == [100, 200]


def test_action_group_state_tracks_member_state():
    chat = _chat()
    running = _tool("live-read", "read_file", "read", path="b.py")
    running["state"] = "running"
    failed = _tool("bad-read", "read_file", "read", path="c.py")
    failed["state"] = "failed"
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {"role": "assistant", "content": "working", "created": 2.0,
         "execution_steps": [{"kind": "tools", "events": [running]}]},
    ]
    graph = build_chat_graph(chat, messages)
    group = next(
        node for node in graph.nodes.values() if node.kind == "action_group")
    assert group.meta["state"] == "running"

    running["state"] = "completed"
    graph = build_chat_graph(chat, messages)
    group = next(
        node for node in graph.nodes.values() if node.kind == "action_group")
    assert group.meta["state"] == "complete"

    failed["state"] = "failed"
    messages[1]["execution_steps"] = [{"kind": "tools", "events": [failed]}]
    graph = build_chat_graph(chat, messages)
    group = next(
        node for node in graph.nodes.values() if node.kind == "action_group")
    assert group.meta["state"] == "failed"


def test_request_signature_tracks_streaming_text_and_tool_state():
    first = {
        "content_parts": ["streaming"],
        "execution_steps": [{"kind": "tools", "events": [
            _tool("live-read", "read_file", "read", path="b.py"),
        ]}],
    }
    second = {
        "content_parts": ["streaming", " more"],
        "execution_steps": [{"kind": "tools", "events": [
            {**_tool("live-read", "read_file", "read", path="b.py"),
             "state": "running"},
        ]}],
    }

    assert request_signature(first) != request_signature(second)


def test_request_signature_tracks_tool_metadata_and_model():
    first = {
        "content_parts": ["streaming"],
        "model": "provider/one",
        "execution_steps": [{"kind": "tools", "events": [
            {**_tool("live-edit", "edit_file", "edit", path="b.py"),
             "metadata": {"changed": True}},
        ]}],
    }
    metadata_changed = {
        **first,
        "execution_steps": [{"kind": "tools", "events": [
            {**_tool("live-edit", "edit_file", "edit", path="b.py"),
             "metadata": {"changed": False}},
        ]}],
    }
    model_changed = {**first, "model": "provider/two"}

    assert request_signature(first) != request_signature(metadata_changed)
    assert request_signature(first) != request_signature(model_changed)


def test_request_signature_tracks_flat_tool_events_without_steps():
    first = {"tool_events": [_tool("flat-read", "read_file", "read", path="a.py")]}
    second = {
        "tool_events": [
            {**_tool("flat-read", "read_file", "read", path="a.py"),
             "state": "failed"},
        ],
    }

    assert request_signature(first) != request_signature(second)


def test_layout_and_ids_are_deterministic():
    first = build_chat_graph(_chat(), _messages())
    second = build_chat_graph(_chat(), _messages())

    assert set(first.nodes) == set(second.nodes)
    assert {edge.id for edge in first.edges} == {edge.id for edge in second.edges}
    for node_id, node in first.nodes.items():
        other = second.nodes[node_id]
        assert (round(node.x, 3), round(node.y, 3)) == (
            round(other.x, 3), round(other.y, 3))


@pytest.mark.parametrize(
    ("state", "metadata", "name"),
    (
        ("failed", {}, "edit_file"),
        ("denied", {}, "edit_file"),
        ("awaiting_approval", {}, "edit_file"),
        ("completed", {"changed": False}, "edit_file"),
        ("completed", {"operation": "no changes"}, "edit_file"),
        ("completed", {}, "patch"),
    ),
)
def test_unsuccessful_edits_do_not_create_file_diffs(state, metadata, name):
    chat = _chat()
    event = _tool("attempt", name, "edit", path="a.py", old="a", new="b")
    event["state"] = state
    event["metadata"] = metadata
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "working",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": [event]}],
        },
    ]

    graph = build_chat_graph(chat, messages)
    stats = conversation_stats(graph)

    assert stats["diffs"] == 0
    assert stats["files"] == 0
    assert stats["tools"] == 1
    group = next(
        node for node in graph.nodes.values() if node.kind == "action_group")
    assert group.meta["count"] == 1


def test_message_offset_keeps_absolute_message_indices():
    graph = build_chat_graph(_chat(), _messages(), message_offset=10)

    prompts = sorted(
        node.meta["message_index"] for node in graph.nodes.values()
        if node.kind == "prompt")
    assistants = sorted(
        node.meta["message_index"] for node in graph.nodes.values()
        if node.kind == "assistant")
    groups = [
        node for node in graph.nodes.values()
        if node.kind == "action_group"
    ]

    assert prompts == [10, 13]
    assert assistants == [12, 14]
    assert all(node.meta["message_index"] >= 10 for node in groups)
    prompt = next(
        node for node in graph.nodes.values() if node.kind == "prompt")
    assert prompt.meta["turn_label"] == "Recent turn 1"


def test_completed_edit_still_creates_a_diff():
    chat = _chat()
    event = _tool("applied", "edit_file", "edit", path="a.py", old="a", new="b")
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "done",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": [event]}],
        },
    ]

    graph = build_chat_graph(chat, messages)
    stats = conversation_stats(graph)

    assert stats["diffs"] == 1
    assert stats["files"] == 1


def test_subagent_child_replaces_its_spawn_tool_event():
    chat = _chat()
    chat["subagents"] = {
        "child-session": {
            "parent_call_id": "spawn-1",
            "title": "Child agent",
            "agent": "explore",
            "status": "running",
            "content": "working",
            "started": 2.0,
        },
    }
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": [
                {
                    "id": "spawn-1",
                    "name": "task",
                    "kind": "subagent",
                    "state": "running",
                    "started": 2.0,
                },
            ]}],
        },
    ]

    graph = build_chat_graph(chat, messages)
    groups = [
        node for node in graph.nodes.values()
        if node.kind == "action_group"
        and node.meta.get("group_kind") == "subagent"
    ]

    assert len(groups) == 1
    assert groups[0].meta["count"] == 1
    member = groups[0].meta["members"][0]
    assert member["call_id"] == "child-session"
    assert member["event_id"] == "spawn-1"
    assert conversation_stats(graph)["subagents"] == 1


def test_live_request_subagents_are_projected_once():
    chat = _chat()
    request = {
        "subagents": {
            "child-session": {
                "parent_call_id": "spawn-1",
                "title": "Child agent",
                "agent": "explore",
                "status": "running",
                "content": "working",
            },
        },
        "execution_steps": [{"kind": "tools", "events": [
            {
                "id": "spawn-1",
                "name": "task",
                "kind": "subagent",
                "state": "running",
            },
        ]}],
    }
    messages = [{"role": "user", "content": "start", "created": 1.0}]

    graph = build_chat_graph(chat, messages, request=request)
    groups = [
        node for node in graph.nodes.values()
        if node.kind == "action_group"
        and node.meta.get("group_kind") == "subagent"
    ]

    assert len(groups) == 1
    assert groups[0].meta["count"] == 1
    assert groups[0].meta["members"][0]["call_id"] == "child-session"
