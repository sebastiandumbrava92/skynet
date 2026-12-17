"""Graph edge builders for the chat action graph builder."""

from __future__ import annotations

import itertools

from graphcore.model.graph import Graph, Node, stable_id


def _add_causal_edges(graph: Graph) -> None:
    """Connect dataflow chains across action groups.

    Adds two semantic causal edges without altering layout positions:
    - ``informed``: a read/search group touching a file that an edit group in
      the same segment subsequently modifies.
    - ``retries``: a failed/denied action group followed by another group of
      the same kind (or an edit after a failed command) in the next segment.
    """
    groups_by_segment: dict[int, dict[str, Node]] = {}
    for node in graph.nodes.values():
        if node.kind != "action_group":
            continue
        meta = node.meta if isinstance(node.meta, dict) else {}
        segment = int(meta.get("segment") or 0)
        group_kind = str(meta.get("group_kind") or "")
        if group_kind:
            groups_by_segment.setdefault(segment, {})[group_kind] = node

    failed_states = {"failed", "denied", "disconnected"}
    ordered_segments = sorted(groups_by_segment)
    for seg_pos, segment in enumerate(ordered_segments):
        groups = groups_by_segment[segment]
        edit_node = groups.get("edit")
        if edit_node is not None:
            edit_meta = edit_node.meta if isinstance(edit_node.meta, dict) else {}
            edit_files = set(edit_meta.get("files") or ())
            edit_seq = int(edit_meta.get("sequence") or 0)
            for source_kind in ("read", "search"):
                source_node = groups.get(source_kind)
                if source_node is None:
                    continue
                src_meta = source_node.meta if isinstance(source_node.meta, dict) else {}
                src_files = set(src_meta.get("files") or ())
                src_seq = int(src_meta.get("sequence") or 0)
                if (edit_files & src_files) and src_seq <= edit_seq:
                    graph.add_edge(
                        source_node.id,
                        edit_node.id,
                        "informed",
                        meta={"fade": True, "causal": True},
                        edge_id=stable_id("edge", f"{source_node.id}:informed:{edit_node.id}"),
                    )
        if seg_pos + 1 < len(ordered_segments):
            next_groups = groups_by_segment[ordered_segments[seg_pos + 1]]
            for kind, node in groups.items():
                meta = node.meta if isinstance(node.meta, dict) else {}
                state = str(meta.get("state") or node.status or "").lower()
                if state not in failed_states:
                    continue
                target = next_groups.get(kind) or (
                    next_groups.get("edit") if kind == "shell" else None
                )
                if target is not None and target.id != node.id:
                    graph.add_edge(
                        node.id,
                        target.id,
                        "retries",
                        meta={"fade": True, "causal": True},
                        edge_id=stable_id("edge", f"{node.id}:retries:{target.id}"),
                    )


def _connect_top_rail(
    graph: Graph,
    prompts_by_turn: dict[int, str],
    segment_turn: dict[int, int],
    segment_order: list[int],
    assistant_by_segment: dict[int, str],
) -> None:
    """Connect prompts and assistant milestones sequentially across turns."""
    top_by_turn: dict[int, list[str]] = {}
    for turn_number in sorted(set(prompts_by_turn) | set(segment_turn.values())):
        top: list[str] = []
        prompt_id = prompts_by_turn.get(turn_number)
        if prompt_id:
            top.append(prompt_id)
        for segment_index in sorted(segment_order):
            if int(segment_turn.get(segment_index) or 0) == turn_number:
                segment_assistant_id = assistant_by_segment.get(segment_index)
                if segment_assistant_id:
                    top.append(segment_assistant_id)
        top_by_turn[turn_number] = top

    previous_end = ""
    for turn_number in sorted(top_by_turn):
        top = top_by_turn[turn_number]
        if not top:
            continue
        if previous_end:
            graph.add_edge(
                previous_end,
                top[0],
                "next",
                edge_id=stable_id("edge", f"{previous_end}:next:{top[0]}"),
            )
        for left, right in itertools.pairwise(top):
            kind = "replies" if left == prompts_by_turn.get(turn_number) else "next"
            graph.add_edge(
                left,
                right,
                kind,
                edge_id=stable_id("edge", f"{left}:{kind}:{right}"),
            )
        previous_end = top[-1]
