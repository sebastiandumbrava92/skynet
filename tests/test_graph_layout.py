"""Qt-free layout tests for diff-stack rows."""

from __future__ import annotations

import itertools

import pytest

pytest.importorskip("graphcore")

from skynet.graph import build_chat_graph
from skynet.graph.layout import layout_conversation, stabilize_layout


def _graph():
    chat = {
        "id": "layout",
        "title": "Layout",
        "project_root": "/repo",
        "model": "model",
    }
    events = []
    for index in range(8):
        events.append({
            "id": f"e{index}",
            "name": "edit_file",
            "kind": "edit",
            "state": "completed",
            "arguments": {
                "path": f"file_{index}.py",
                "old_string": "a",
                "new_string": "b",
            },
        })
    for version in range(1, 4):
        for index in range(2):
            events.append({
                "id": f"v{version}-{index}",
                "name": "edit_file",
                "kind": "edit",
                "state": "completed",
                "arguments": {
                    "path": f"file_{index}.py",
                    "old_string": "a",
                    "new_string": "b",
                },
            })
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "done",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": events}],
        },
    ]
    return build_chat_graph(chat, messages)


def _turn_graph(turns):
    """Build a graph from ``(tool_count, extra_assistant)`` turn specs."""
    chat = {
        "id": "turn-layout",
        "title": "Turn layout",
        "project_root": "/repo",
        "model": "model",
    }
    messages = []
    created = 1.0
    for turn, (tool_count, extra_assistant) in enumerate(turns):
        messages.append({
            "role": "user",
            "content": f"user {turn}",
            "created": created,
        })
        created += 1.0
        events = [{
            "id": f"e{turn}-{index}",
            "name": "edit_file",
            "kind": "edit",
            "state": "completed",
            "arguments": {
                "path": f"f{turn}_{index}.py",
                "old_string": "a",
                "new_string": "b",
            },
        } for index in range(tool_count)]
        messages.append({
            "role": "assistant",
            "content": f"assistant {turn}",
            "created": created,
            "execution_steps": [{"kind": "tools", "events": events}],
        })
        created += 1.0
        if extra_assistant:
            messages.append({
                "role": "assistant",
                "content": f"assistant {turn} extra",
                "created": created,
            })
            created += 1.0
    return build_chat_graph(chat, messages)


def _frontier_graph(events):
    chat = {
        "id": "frontier-layout",
        "title": "Frontier layout",
        "project_root": "/repo",
        "model": "model",
    }
    messages = [
        {"role": "user", "content": "start", "created": 1.0},
        {
            "role": "assistant",
            "content": "working",
            "created": 2.0,
            "execution_steps": [{"kind": "tools", "events": events}],
        },
    ]
    return build_chat_graph(chat, messages)


def _frontier_event(event_id, name, kind, path):
    return {
        "id": event_id,
        "name": name,
        "kind": kind,
        "state": "completed",
        "arguments": {
            "path": path,
            "old_string": "a",
            "new_string": "b",
        },
    }


def _top_nodes(graph):
    return sorted(
        (node for node in graph.nodes.values()
         if node.kind in ("prompt", "assistant")),
        key=lambda node: node.x,
    )


def _row_tops(graph):
    by_path: dict[str, list] = {}
    for node in graph.nodes.values():
        if node.kind == "diff":
            by_path.setdefault(str(node.meta["path"]), []).append(node)
    return sorted({round(min(node.y for node in nodes), 3)
                   for nodes in by_path.values()})


def test_turn_prompts_are_centered_between_adjacent_milestones():
    graph = _turn_graph([(0, False), (1, False), (4, False), (12, False)])
    top = _top_nodes(graph)

    for index, node in enumerate(top):
        if node.kind != "prompt" or index == 0:
            continue
        previous = top[index - 1]
        following = top[index + 1]
        assert node.x - previous.x == pytest.approx(following.x - node.x)


def test_repeated_turn_shapes_keep_the_same_rail_spacing():
    graph = _turn_graph([(1, False)] * 4)
    top = _top_nodes(graph)
    gaps = [following.x - node.x for node, following in itertools.pairwise(top)]

    assert gaps
    assert all(gap == pytest.approx(gaps[1]) for gap in gaps[1:])


def test_prompt_spacing_stays_symmetric_with_extra_assistant_milestones():
    graph = _turn_graph([(0, True), (2, True), (6, True)])
    top = _top_nodes(graph)

    for index, node in enumerate(top):
        if node.kind != "prompt" or index == 0:
            continue
        previous = top[index - 1]
        following = top[index + 1]
        assert node.x - previous.x == pytest.approx(following.x - node.x)


def test_first_prompt_leads_its_assistant_by_a_fixed_offset():
    graph = _turn_graph([(0, False)])
    prompt = next(node for node in graph.nodes.values() if node.kind == "prompt")
    assistant = next(
        node for node in graph.nodes.values() if node.kind == "assistant")

    assert assistant.x - prompt.x == pytest.approx(280.0)


def test_initial_prompt_keeps_its_position_when_the_first_reply_arrives():
    chat = {"id": "prompt-anchor", "title": "Prompt anchor"}
    before = build_chat_graph(
        chat, [{"role": "user", "content": "start"}])
    prompt_before = next(
        node for node in before.nodes.values() if node.kind == "prompt")
    previous = {node.id: (node.x, node.y)
                for node in before.nodes.values()}

    after = build_chat_graph(chat, [
        {"role": "user", "content": "start"},
        {"role": "assistant", "content": "reply"},
    ])
    stabilize_layout(after, previous)

    prompt = after.nodes[prompt_before.id]
    assistant = next(
        node for node in after.nodes.values() if node.kind == "assistant")
    assert (prompt.x, prompt.y) == (prompt_before.x, prompt_before.y)
    assert assistant.x - prompt.x == pytest.approx(280.0)
    assert assistant.y == prompt.y


def test_appended_turn_inherits_the_preserved_vertical_band():
    chat = {"id": "band-shift", "title": "Band shift"}
    before = build_chat_graph(
        chat, [{"role": "user", "content": "first"}])
    previous = {node.id: (node.x, node.y)
                for node in before.nodes.values()}

    first_turn = build_chat_graph(chat, [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "one"},
    ])
    stabilize_layout(first_turn, previous)
    previous = {node.id: (node.x, node.y)
                for node in first_turn.nodes.values()}

    second_turn = build_chat_graph(chat, [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "one"},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "two"},
    ])
    stabilize_layout(second_turn, previous)

    top = {
        int(node.meta["turn"]): node
        for node in second_turn.nodes.values()
        if node.kind == "prompt"
    }
    agents = {
        int(node.meta["turn"]): node
        for node in second_turn.nodes.values()
        if node.kind == "agent"
    }
    assert top[1].y == top[2].y
    assert agents[1].y == agents[2].y


def test_stable_layout_preserves_milestones_when_actions_arrive():
    before = _turn_graph([(0, False)])
    positions = {
        node.id: (node.x, node.y) for node in before.nodes.values()
    }
    anchors = {
        node.id: (node.x, node.y) for node in before.nodes.values()
        if node.kind in ("prompt", "assistant", "agent")
    }

    after = _turn_graph([(1, False)])
    stabilize_layout(after, positions)

    for node_id, position in anchors.items():
        assert (after.nodes[node_id].x, after.nodes[node_id].y) == position
    group = next(
        node for node in after.nodes.values() if node.kind == "action_group")
    agent = next(
        node for node in after.nodes.values() if node.kind == "agent")
    assert abs(group.x - agent.x) <= 300.0


def test_stable_layout_appends_a_new_turn_without_moving_old_turns():
    before = _turn_graph([(0, False), (1, False)])
    positions = {
        node.id: (node.x, node.y) for node in before.nodes.values()
    }
    old_top = {
        node.id: node.x for node in before.nodes.values()
        if node.kind in ("prompt", "assistant")
    }

    after = _turn_graph([(0, False), (1, False), (0, False)])
    stabilize_layout(after, positions)

    for node_id, x in old_top.items():
        assert after.nodes[node_id].x == x
    top = _top_nodes(after)
    assert top[-1].x > top[-2].x
    prompt = top[-2]
    assert prompt.kind == "prompt"
    assert prompt.x - top[-3].x == pytest.approx(top[-1].x - prompt.x)


def test_action_shelf_stays_compact_and_does_not_stretch_the_rail():
    graph = _turn_graph([(0, False), (12, False), (2, False)])
    agent = next(
        node for node in graph.nodes.values()
        if node.kind == "agent" and node.meta.get("turn") == 2)
    groups = [
        node for node in graph.nodes.values()
        if node.kind == "action_group"
        and node.meta.get("turn") == agent.meta.get("turn")
    ]
    top = _top_nodes(graph)
    gaps = [following.x - node.x for node, following in itertools.pairwise(top)]

    assert groups
    assert all(abs(group.x - agent.x) <= 300.0 for group in groups)
    assert max(gaps[1:]) <= 600.0


def test_frontier_adds_groups_and_diffs_without_moving_earlier_nodes():
    before = _frontier_graph([
        _frontier_event("r1", "read_file", "read", "a.py"),
        _frontier_event("e1", "edit_file", "edit", "a.py"),
    ])
    positions = {
        node.id: (node.x, node.y) for node in before.nodes.values()
    }
    before_groups = {
        node.display_name: (node.x, node.y)
        for node in before.nodes.values() if node.kind == "action_group"
    }
    before_diff = next(
        (node.x, node.y) for node in before.nodes.values()
        if node.kind == "diff" and node.meta["path"].endswith("a.py"))

    after = _frontier_graph([
        _frontier_event("r1", "read_file", "read", "a.py"),
        _frontier_event("e1", "edit_file", "edit", "a.py"),
        _frontier_event("e2", "edit_file", "edit", "b.py"),
    ])
    stabilize_layout(after, positions)

    after_groups = {
        node.display_name: (node.x, node.y)
        for node in after.nodes.values() if node.kind == "action_group"
    }
    for name, position in before_groups.items():
        assert after_groups[name] == position
    after_diff = next(
        (node.x, node.y) for node in after.nodes.values()
        if node.kind == "diff" and node.meta["path"].endswith("a.py"))
    new_diff = next(
        (node.x, node.y) for node in after.nodes.values()
        if node.kind == "diff" and node.meta["path"].endswith("b.py"))
    assert after_diff == before_diff
    assert new_diff != before_diff


def test_second_diff_row_stays_close_when_stacks_are_collapsed():
    graph = _graph()

    rows = _row_tops(graph)

    assert len(rows) == 2
    assert rows[1] - rows[0] <= 180.0


def test_collapsed_stack_keeps_hidden_versions_at_the_row_top():
    graph = _graph()
    grouped: dict[str, list] = {}
    for node in graph.nodes.values():
        if node.kind == "diff":
            grouped.setdefault(str(node.meta["path"]), []).append(node)

    for nodes in grouped.values():
        if len(nodes) > 1:
            assert len({round(node.y, 3) for node in nodes}) == 1


def test_expanding_a_stack_moves_later_rows_down():
    graph = _graph()
    collapsed = _row_tops(graph)
    paths = sorted({
        str(node.meta["path"]) for node in graph.nodes.values()
        if node.kind == "diff"
    })

    layout_conversation(graph, set(paths[:2]), center=False)
    expanded = _row_tops(graph)

    assert expanded[1] > collapsed[1]
