"""Qt-free tests for diff-stack visibility."""

from __future__ import annotations

import pytest

pytest.importorskip("graphcore")

from skynet.graph import build_chat_graph
from skynet.graph.viewstate import diff_paths, visible_node_ids


def _graph():
    chat = {
        "id": "viewstate",
        "title": "View state",
        "project_root": "/repo",
        "model": "model",
    }

    def edit(event_id, old, new):
        return {
            "id": event_id,
            "name": "edit_file",
            "kind": "edit",
            "state": "completed",
            "arguments": {
                "path": "a.py",
                "old_string": old,
                "new_string": new,
            },
        }

    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "first",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": [
                edit("e1", "a", "b"),
            ]}],
        },
        {"role": "user", "content": "next", "created": 3.0},
        {
            "role": "assistant",
            "content": "second",
            "created": 4.0,
            "execution_steps": [{"kind": "tools", "events": [
                edit("e2", "b", "c"),
            ]}],
        },
    ]
    return build_chat_graph(chat, messages)


def test_collapsed_stack_exposes_only_the_newest_version():
    graph = _graph()
    path = "/repo/a.py"
    diffs = sorted(
        (node for node in graph.nodes.values()
         if node.kind == "diff" and node.meta["path"] == path),
        key=lambda node: node.meta["version"],
    )

    visible = visible_node_ids(graph, set())

    assert diffs[0].id not in visible
    assert diffs[1].id in visible
    assert diffs[0].meta["stack_expanded"] is False
    assert diffs[1].meta["stack_expanded"] is False


def test_expanded_stack_exposes_every_version():
    graph = _graph()
    path = "/repo/a.py"
    diffs = [node for node in graph.nodes.values()
             if node.kind == "diff" and node.meta["path"] == path]

    visible = visible_node_ids(graph, {path})

    assert {node.id for node in diffs} <= visible
    assert all(node.meta["stack_expanded"] is True for node in diffs)


def test_every_non_diff_node_stays_visible():
    graph = _graph()

    visible = visible_node_ids(graph, set())

    assert {
        node.id for node in graph.nodes.values() if node.kind != "diff"
    } <= visible
    assert diff_paths(graph) == {"/repo/a.py"}
