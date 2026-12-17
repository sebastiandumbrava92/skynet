"""Milestone-hub layout for the chat action graph."""

from __future__ import annotations

import math
from typing import Any

from graphcore.model.graph import Graph

from .expansion import group_expanded

# Horizontal rhythm for the top rail. A turn's cluster only reserves space for
# its actual action shelf and diff grid; the prompt is placed in the gap
# between milestones rather than widening the cluster artificially.
_CLUSTER_GAP = 170.0
_MIN_CLUSTER_WIDTH = 420.0
_PROMPT_LEAD = 280.0
_PROMPT_ONLY_ADVANCE = 590.0

# Vertical bands keep every turn on the same scan lines.
_TOP_Y = 0.0
_AGENT_Y = 360.0
_ACTION_COLUMN_DX = 290.0
_ACTION_ROW_GAP = 110.0
_ACTION_SLOT_ROWS = (
    _AGENT_Y,
    _AGENT_Y + _ACTION_ROW_GAP,
    _AGENT_Y - _ACTION_ROW_GAP,
    _AGENT_Y - 2.0 * _ACTION_ROW_GAP,
)
_ACTION_CLUSTER_WIDTH = 830.0
_ACTION_EXPANDED_DX = 280.0
_ACTION_EXPANDED_WIDTH = 830.0
_ACTION_EXPANDED_GAP = 24.0
_ACTION_DETAIL_ROW = 16.0
_ACTION_DETAIL_BASE = 92.0
_ACTION_DETAIL_MAX = 8
_DIFF_BASE_Y = 650.0
_DIFF_COLUMN_WIDTH = 240.0
_DIFF_COLUMNS = 4
_DIFF_ROW_GAP = 70.0
_DIFF_STACK_CARD = 94.0
_DIFF_SLOT_OFFSETS = (0.0, -120.0, 120.0, -240.0, 240.0, -360.0, 360.0)

_NODE_HALF_HEIGHT = {
    "prompt": 49.0,
    "assistant": 49.0,
    "agent": 54.0,
    "action_group": 45.0,
    "diff": 44.0,
}


_NODE_HALF_WIDTH = {
    "prompt": 115.0,
    "assistant": 115.0,
    "agent": 125.0,
    "action_group": 105.0,
    "diff": 105.0,
}


def _clusters(graph: Graph) -> list[dict]:
    """Group nodes into independent turn segments for stable placement."""
    by_segment: dict[Any, dict] = {}
    prompts_by_turn: dict[int, Any] = {}
    for node in graph.nodes.values():
        meta = node.meta if isinstance(node.meta, dict) else {}
        turn = int(meta.get("turn") or 0)
        segment = int(meta.get("segment") or 0)
        if node.kind == "prompt":
            prompts_by_turn[turn] = node
            continue
        if node.kind not in ("assistant", "agent", "action_group", "diff"):
            continue
        cluster = by_segment.setdefault(segment, {
            "segment": segment,
            "turn": turn,
            "nodes": [],
        })
        cluster["nodes"].append(node)

    for turn, prompt in prompts_by_turn.items():
        matching = [
            segment for segment, cluster in by_segment.items()
            if cluster["turn"] == turn
        ]
        if matching:
            by_segment[min(matching)]["nodes"].append(prompt)
        else:
            by_segment[(turn, -1)] = {
                "segment": None,
                "turn": turn,
                "nodes": [prompt],
            }

    clusters = list(by_segment.values())
    clusters.sort(key=lambda cluster: min(
        int((node.meta or {}).get("sequence") or 0)
        for node in cluster["nodes"]))
    return clusters


def _cluster_extent(cluster) -> tuple[float, float]:
    left = min(
        node.x - _NODE_HALF_WIDTH.get(node.kind, 105.0)
        for node in cluster["nodes"])
    right = max(
        node.x + _NODE_HALF_WIDTH.get(node.kind, 105.0)
        for node in cluster["nodes"])
    return left, right


def _node_box(node, x=None, y=None) -> tuple[float, float, float, float]:
    return (
        node.x if x is None else float(x),
        node.y if y is None else float(y),
        _NODE_HALF_WIDTH.get(node.kind, 105.0),
        _NODE_HALF_HEIGHT.get(node.kind, 45.0),
    )


def _overlaps_any(box, boxes, padding=12.0) -> bool:
    x, y, half_w, half_h = box
    for other_x, other_y, other_w, other_h in boxes:
        if (abs(x - other_x) < half_w + other_w + padding
                and abs(y - other_y) < half_h + other_h + padding):
            return True
    return False


def _place_frontier_nodes(cluster, previous_positions, expanded_paths) -> None:
    """Place only new nodes in a preserved cluster.

    Existing nodes keep their exact coordinates. New action groups take the
    next free shelf slot; new diff paths take the next free stack slot. New
    versions of an existing path join that path's column.
    """
    existing = [
        node for node in cluster["nodes"]
        if node.id in previous_positions
    ]
    new = [
        node for node in cluster["nodes"]
        if node.id not in previous_positions
    ]
    if not new:
        return
    boxes = [_node_box(node) for node in existing]
    agent = next(
        (node for node in existing if node.kind == "agent"),
        next((node for node in existing if node.kind == "assistant"), None),
    )
    agent_x = agent.x if agent is not None else cluster["nodes"][0].x
    agent_y = agent.y if agent is not None else _AGENT_Y

    for node in sorted(
            (node for node in new if node.kind == "action_group"),
            key=lambda item: int((item.meta or {}).get("sequence") or 0)):
        box = _node_box(node)
        if not _overlaps_any(box, boxes):
            boxes.append(box)
            continue
        placed = False
        for index in range(8):
            x, y = action_slot(index, agent_x, agent_y)
            candidate = _node_box(node, x, y)
            if not _overlaps_any(candidate, boxes):
                node.x, node.y = x, y
                boxes.append(candidate)
                placed = True
                break
        if not placed:
            boxes.append(_node_box(node))

    expanded = {str(path) for path in expanded_paths or () if path}
    for node in sorted(
            (node for node in new if node.kind == "diff"),
            key=lambda item: (
                str((item.meta or {}).get("path") or ""),
                int((item.meta or {}).get("version") or 0),
            )):
        meta = node.meta if isinstance(node.meta, dict) else {}
        path = str(meta.get("path") or "")
        same_path = [
            item for item in existing
            if item.kind == "diff"
            and str((item.meta or {}).get("path") or "") == path
        ]
        if same_path:
            node.x = same_path[0].x
            if path in expanded:
                top = min(item.y for item in same_path)
                for item in sorted(
                        same_path,
                        key=lambda item: int(
                            (item.meta or {}).get("version") or 0),
                        reverse=True):
                    item.y += _DIFF_STACK_CARD
                node.y = top
            else:
                node.y = min(item.y for item in same_path)
            boxes.append(_node_box(node))
            continue

        base_y = agent_y + (_DIFF_BASE_Y - _AGENT_Y)
        placed = False
        for row in range(8):
            y = base_y + row * (_DIFF_STACK_CARD + _DIFF_ROW_GAP)
            for dx in _DIFF_SLOT_OFFSETS:
                x = agent_x + dx
                candidate = _node_box(node, x, y)
                if not _overlaps_any(candidate, boxes):
                    node.x, node.y = x, y
                    boxes.append(candidate)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            boxes.append(_node_box(node))


def _adjust_prompt_rail(graph: Graph) -> None:
    """Re-center prompts after clusters have been shifted."""
    top = sorted(
        (node for node in graph.nodes.values()
         if node.kind in ("prompt", "assistant")),
        key=lambda node: node.x,
    )
    for index, node in enumerate(top):
        if node.kind != "prompt" or index + 1 >= len(top):
            continue
        following = top[index + 1]
        if following.kind != "assistant":
            continue
        previous = top[index - 1] if index else None
        node.x = (
            (previous.x + following.x) / 2.0
            if previous is not None else following.x - _PROMPT_LEAD)


def stabilize_layout(
        graph: Graph,
        previous_positions: dict[str, tuple[float, float]] | None = None,
        expanded_paths=(),
) -> dict[str, tuple[float, float]]:
    """Preserve existing nodes across a live rebuild.

    New clusters are appended after the last placed cluster. Within a preserved
    cluster, only new frontier nodes are placed; existing cards keep their exact
    coordinates.
    """
    if not previous_positions:
        return {
            node.id: (node.x, node.y)
            for node in graph.nodes.values()
        }

    clusters = _clusters(graph)
    max_right = float("-inf")
    band_dy = 0.0
    pending = []
    for cluster in clusters:
        anchor = next(
            (node for node in cluster["nodes"]
             if node.kind in ("agent", "assistant")
             and node.id in previous_positions),
            None,
        )
        if anchor is None:
            # A brand-new chat can show just the prompt before the first
            # assistant card exists. When the reply arrives, keep that prompt
            # where the user already sees it and shift the new milestone
            # cluster around it instead of leaving the prompt behind.
            anchor = next(
                (node for node in cluster["nodes"]
                 if node.kind == "prompt"
                 and node.id in previous_positions),
                None,
            )
        if anchor is None:
            pending.append(cluster)
            continue
        previous = previous_positions[anchor.id]
        dx = previous[0] - anchor.x
        dy = previous[1] - anchor.y
        for node in cluster["nodes"]:
            if node.id in previous_positions:
                node.x, node.y = previous_positions[node.id]
            else:
                node.x += dx
                node.y += dy
        _place_frontier_nodes(cluster, previous_positions, expanded_paths)
        max_right = max(max_right, _cluster_extent(cluster)[1])
        band_dy = dy

    for cluster in pending:
        left, right = _cluster_extent(cluster)
        if max_right == float("-inf"):
            shift = 0.0
        else:
            shift = max_right + _CLUSTER_GAP - left
        # New clusters inherit the vertical band of the preserved layout.
        # Without this, anchoring the first prompt moves earlier rows down
        # while the appended turn keeps its centered coordinates, so turn
        # rails drift apart during a live update.
        for node in cluster["nodes"]:
            node.x += shift
            node.y += band_dy
        max_right = max(max_right, right + shift)

    _adjust_prompt_rail(graph)
    return {
        node.id: (node.x, node.y)
        for node in graph.nodes.values()
    }


def action_slot(index: int, center_x: float, agent_y: float) -> tuple[float, float]:
    """Return stable action-shelf coordinates for one frontier slot.

    Slots are append-only: adding a fifth group does not move the first four.
    """
    row = min(index // 2, len(_ACTION_SLOT_ROWS) - 1)
    column = index % 2
    dx = _ACTION_COLUMN_DX if column == 0 else -_ACTION_COLUMN_DX
    y = _ACTION_SLOT_ROWS[row]
    return center_x + dx, agent_y + (y - _AGENT_Y)


def _action_detail_rows(group) -> int:
    meta = group.meta if isinstance(group.meta, dict) else {}
    if not group_expanded(meta):
        return 0
    members = [member for member in (meta.get("members") or [])
               if isinstance(member, dict)]
    rows = min(len(members), _ACTION_DETAIL_MAX)
    if len(members) > _ACTION_DETAIL_MAX:
        rows += 1
    return rows


def expanded_group_height(group) -> float:
    return _ACTION_DETAIL_BASE + _action_detail_rows(group) * _ACTION_DETAIL_ROW


def _place_action_groups(groups, center_x: float) -> None:
    """Place action groups in append-only slots around the agent.

    The old radial cloud grew horizontally with the group count, which pushed
    every later turn outward and made the top rail rhythm unpredictable. Slot
    order follows first appearance so a live frontier can add one group without
    re-centering the existing shelf.
    """
    if not groups:
        return
    ordered = sorted(
        groups,
        key=lambda node: int((node.meta or {}).get("sequence") or 0))
    if any(group_expanded(group.meta or {}) for group in ordered):
        _place_expanded_action_groups(ordered, center_x)
        return
    for index, group in enumerate(ordered):
        group.x, group.y = action_slot(index, center_x, _AGENT_Y)


def _place_expanded_action_groups(groups, center_x: float) -> None:
    """Stack expanded group cards in one column with room for their rows."""
    y = _TOP_Y + 160.0
    for group in groups:
        height = expanded_group_height(group)
        group.x = center_x + _ACTION_EXPANDED_DX
        group.y = y + height / 2.0
        y += height + _ACTION_EXPANDED_GAP


def _index_layout_nodes(graph):
    """Bucket graph nodes by role so the layout loop can stay small."""
    prompts: dict[int, Any] = {}
    assistants: dict[int, Any] = {}
    agents: dict[int, Any] = {}
    groups: dict[int, list[Any]] = {}
    diffs: dict[tuple[int, str], list[Any]] = {}
    segment_turn: dict[int, int] = {}
    for node in graph.nodes.values():
        turn = int(node.meta.get("turn") or 0)
        segment = int(node.meta.get("segment") or 0)
        if node.kind == "prompt":
            prompts[turn] = node
        elif node.kind == "assistant":
            assistants[segment] = node
            segment_turn[segment] = turn
        elif node.kind == "agent":
            agents[segment] = node
            segment_turn[segment] = turn
        elif node.kind == "action_group":
            groups.setdefault(segment, []).append(node)
            segment_turn[segment] = turn
        elif node.kind == "diff" and node.meta.get("path"):
            diffs.setdefault((segment, str(node.meta["path"])), []).append(node)
            segment_turn[segment] = turn
    return prompts, assistants, agents, groups, diffs, segment_turn


def _sorted_diff_stacks(diffs, segment):
    stacks = [
        (path, sorted(
            nodes,
            key=lambda node: int(node.meta.get("version") or 0),
            reverse=True,
        ))
        for (stack_segment, path), nodes in diffs.items()
        if stack_segment == segment
    ]
    stacks.sort(key=lambda item: item[0])
    return stacks


def _cluster_width(expanded_groups, turn_groups, grid_width):
    if expanded_groups:
        return max(_MIN_CLUSTER_WIDTH, _ACTION_EXPANDED_WIDTH)
    return max(
        _MIN_CLUSTER_WIDTH,
        _ACTION_CLUSTER_WIDTH if turn_groups else 0.0,
        grid_width,
    )


def _place_diff_stacks(stacks, expanded_groups, expanded, center_x, agent):
    if not stacks or agent is None:
        return
    if expanded_groups:
        x = center_x - _ACTION_EXPANDED_DX
        top = _AGENT_Y
        for path, nodes in stacks:
            step = _DIFF_STACK_CARD if path in expanded else 0.0
            height = (
                len(nodes) * _DIFF_STACK_CARD
                if path in expanded else _DIFF_STACK_CARD)
            for version_index, node in enumerate(nodes):
                node.x = x
                node.y = top + version_index * step
            top += height + _DIFF_ROW_GAP
        return

    columns = min(_DIFF_COLUMNS, len(stacks))
    rows = math.ceil(len(stacks) / columns)
    stack_heights = [
        (len(nodes) * _DIFF_STACK_CARD if path in expanded
         else _DIFF_STACK_CARD)
        for path, nodes in stacks
    ]
    row_heights = [
        max(stack_heights[row * columns:(row + 1) * columns], default=0.0)
        for row in range(rows)
    ]
    row_top = []
    top = _DIFF_BASE_Y
    for height in row_heights:
        row_top.append(top)
        top += height + _DIFF_ROW_GAP
    for index, (path, nodes) in enumerate(stacks):
        column = index % columns
        row = index // columns
        x = center_x + (column - (columns - 1) / 2.0) * _DIFF_COLUMN_WIDTH
        y = row_top[row]
        step = _DIFF_STACK_CARD if path in expanded else 0.0
        for version_index, node in enumerate(nodes):
            node.x = x
            node.y = y + version_index * step


def _center_graph(graph):
    xs = [node.x for node in graph.nodes.values()]
    ys = [node.y for node in graph.nodes.values()]
    center_x = (min(xs) + max(xs)) / 2.0
    center_y = (min(ys) + max(ys)) / 2.0
    for node in graph.nodes.values():
        node.x -= center_x
        node.y -= center_y


def _route_cross_turn_edges(graph):
    gutter_base = max((node.y for node in graph.nodes.values()), default=0.0) + 150.0
    cross_edges = [edge for edge in graph.edges if edge.meta.get("cross_turn")]
    cross_edges.sort(key=lambda edge: (edge.source, edge.target))
    for index, edge in enumerate(cross_edges):
        edge.meta["route"] = "gutter"
        edge.meta["gutter_y"] = gutter_base + index * 46.0
        edge.meta["fade"] = True


def layout_conversation(
        graph: Graph, expanded_paths=(), *, center: bool = True
) -> dict[str, tuple[float, float]]:
    """Arrange milestone hubs left to right with action clouds and diff stacks.

    ``expanded_paths`` controls how much vertical room a diff stack reserves.
    Collapsed stacks reserve one card so the next row stays close; expanding a
    stack reflows the rows below it. ``center=False`` keeps the layout's origin
    stable for incremental reflows in the live Graph tab.
    """
    if not graph.nodes:
        return {}

    expanded = {str(path) for path in expanded_paths or () if path}
    prompts, assistants, agents, groups, diffs, segment_turn = (
        _index_layout_nodes(graph))
    segments = sorted(set(assistants) | set(agents) | set(groups) | {
        segment for segment, _path in diffs
    })
    all_turns = sorted(set(prompts) | set(segment_turn.values()))
    x_cursor = 0.0
    previous_top_x = None
    for turn in all_turns:
        prompt = prompts.get(turn)
        turn_segments = [segment for segment in segments
                         if segment_turn.get(segment) == turn]
        if not turn_segments:
            if prompt is not None:
                prompt.x = (
                    previous_top_x + _PROMPT_LEAD
                    if previous_top_x is not None else x_cursor + 210.0)
                prompt.y = 0.0
                previous_top_x = prompt.x
            x_cursor += _PROMPT_ONLY_ADVANCE
            continue

        first = True
        for segment in turn_segments:
            assistant = assistants.get(segment)
            agent = agents.get(segment)
            turn_groups = groups.get(segment, [])
            stacks = _sorted_diff_stacks(diffs, segment)
            expanded_groups = any(
                group_expanded(group.meta or {})
                for group in turn_groups
            )
            columns = min(_DIFF_COLUMNS, len(stacks)) if stacks else 1
            grid_width = columns * _DIFF_COLUMN_WIDTH if stacks else 0.0
            cluster_width = _cluster_width(
                expanded_groups, turn_groups, grid_width)
            center_x = x_cursor + cluster_width / 2.0

            if assistant is not None:
                assistant.x, assistant.y = center_x, _TOP_Y
            if prompt is not None and first:
                # Put the user prompt halfway between the previous top-rail
                # node and this turn's first milestone. The old layout
                # anchored it a fixed distance before the assistant, making
                # the two sides of Assistant -> User -> Assistant asymmetric
                # and dependent on the next cluster's width.
                if previous_top_x is None:
                    prompt.x = center_x - _PROMPT_LEAD
                else:
                    prompt.x = (previous_top_x + center_x) / 2.0
                prompt.y = _TOP_Y
                previous_top_x = prompt.x
            if agent is not None:
                agent.x, agent.y = center_x, _AGENT_Y

            _place_action_groups(turn_groups, center_x)
            _place_diff_stacks(stacks, expanded_groups, expanded, center_x, agent)
            if assistant is not None:
                previous_top_x = center_x
            x_cursor += cluster_width + _CLUSTER_GAP
            first = False

    if center:
        _center_graph(graph)
    positions = {}
    for node in graph.nodes.values():
        positions[node.id] = (node.x, node.y)

    _route_cross_turn_edges(graph)
    return positions
