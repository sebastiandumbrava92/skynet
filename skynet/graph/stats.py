"""Counts and summaries for the chat action graph."""

from __future__ import annotations

from collections import Counter

from graphcore.model.graph import Graph


def conversation_stats(graph: Graph) -> dict[str, int]:
    groups = [node for node in graph.nodes.values() if node.kind == "action_group"]
    counts = Counter(node.kind for node in graph.nodes.values())
    actions = sum(int(node.meta.get("count") or 0) for node in groups)
    thinking = sum(
        int(node.meta.get("count") or 0) for node in groups
        if node.meta.get("group_kind") == "reasoning"
    )
    subagents = sum(
        int(node.meta.get("count") or 0) for node in groups
        if node.meta.get("group_kind") == "subagent"
    )
    diff_paths = {
        str(node.meta.get("path")) for node in graph.nodes.values()
        if node.kind == "diff" and node.meta.get("path")
    }
    return {
        "prompts": counts.get("prompt", 0),
        "assistants": counts.get("assistant", 0),
        "agents": counts.get("agent", 0),
        "turns": counts.get("prompt", 0),
        "thinking": thinking,
        "tools": actions - thinking - subagents,
        "diffs": counts.get("diff", 0),
        "files": len(diff_paths),
        "subagents": subagents,
        "actions": actions,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
    }


def max_sequence(graph: Graph) -> int:
    return max((int(node.meta.get("sequence") or 0)
                for node in graph.nodes.values()), default=1)
