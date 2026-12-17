"""Performance guardrails for dense action graphs."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("graphcore")

from skynet.graph import build_chat_graph
from skynet.ui.inspector.graph import GraphView


def _dense_chat(turns=12, actions_per_milestone=10):
    messages = []
    created = 1.0
    for turn in range(turns):
        messages.append({
            "role": "user",
            "content": f"prompt {turn}",
            "created": created,
        })
        created += 1
        for milestone in range(2):
            events = []
            for index in range(actions_per_milestone):
                number = turn * 100 + milestone * 50 + index
                kind = ("read", "search", "edit", "shell", "tool")[index % 5]
                arguments = {"query": f"query-{number}"}
                if kind in ("read", "edit"):
                    arguments["path"] = f"src/file_{number % 9}.py"
                if kind == "edit":
                    arguments.update(old_string="a", new_string="b")
                events.append({
                    "id": f"event-{number}",
                    "name": f"{kind}_file",
                    "kind": kind,
                    "state": "completed",
                    "started": created,
                    "finished": created + 0.2,
                    "arguments": arguments,
                    "output": "x" * 60,
                })
            messages.append({
                "role": "assistant",
                "content": f"reply {turn}.{milestone}" if milestone else "",
                "created": created,
                "execution_steps": [
                    {
                        "kind": "thinking",
                        "text": "planning " * 8,
                        "started": created,
                        "finished": created + 0.1,
                    },
                    {"kind": "tools", "events": events},
                ],
            })
            created += 1
    return {
        "id": "dense",
        "title": "Dense chat",
        "project_root": "/repo",
        "model": "model",
    }, messages


def test_dense_builder_stays_under_two_seconds():
    chat, messages = _dense_chat()
    started = time.perf_counter()
    graph = build_chat_graph(chat, messages)
    elapsed = time.perf_counter() - started

    groups = [
        node for node in graph.nodes.values()
        if node.kind == "action_group"
    ]
    actions = sum(int(node.meta.get("count") or 0) for node in groups)
    assert actions >= 200
    assert elapsed < 2.0


@pytest.mark.slow
def test_expand_and_collapse_stay_under_one_second(qtbot):
    chat, messages = _dense_chat()
    graph = build_chat_graph(chat, messages)
    view = GraphView(object())
    qtbot.addWidget(view)
    view._graph = graph
    view.canvas.set_graph(graph, preserve_view=False, fit=False)

    started = time.perf_counter()
    view._expand_all()
    expand_elapsed = time.perf_counter() - started

    started = time.perf_counter()
    view._collapse_all()
    collapse_elapsed = time.perf_counter() - started

    assert expand_elapsed < 1.0
    assert collapse_elapsed < 1.0
