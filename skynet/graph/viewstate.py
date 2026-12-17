"""Pure visibility rules for the chat action graph.

The Graph tab is a live analyzer, not the prototype's playback view. It always
shows the latest conversation state; the only visibility rule is diff-stack
collapse.
"""

from __future__ import annotations


def diff_paths(graph) -> set[str]:
    """Return every file path that has at least one diff node."""
    return {
        str(node.meta.get("path") or "")
        for node in graph.nodes.values()
        if node.kind == "diff" and node.meta.get("path")
    }


def visible_node_ids(graph, expanded_paths=()) -> set[str]:
    """Return visible node ids with collapsed diff stacks showing one version.

    Expanding a path keeps every version visible. The function also writes the
    current ``stack_expanded`` flag onto diff nodes so the presenter can label
    cards.
    """
    expanded = {str(path) for path in expanded_paths or () if path}
    visible = set(graph.nodes)
    by_path: dict[str, list] = {}
    for node in graph.nodes.values():
        if node.kind == "diff" and node.meta.get("path"):
            by_path.setdefault(str(node.meta["path"]), []).append(node)
    for path, nodes in by_path.items():
        is_expanded = path in expanded
        for node in nodes:
            node.meta["stack_expanded"] = is_expanded
        if is_expanded or len(nodes) < 2:
            continue
        latest = max(nodes, key=lambda node: int(node.meta.get("version") or 0))
        for node in nodes:
            if node is not latest:
                visible.discard(node.id)
    return visible


def _path_matches(candidate: str | None, target: str) -> bool:
    cand = str(candidate or "").replace("\\", "/").strip()
    if not cand:
        return False
    if cand == target:
        return True
    return cand.endswith("/" + target) or target.endswith("/" + cand)


def file_impact_nodes(graph, path: str) -> set[str]:
    """Return all node ids across the conversation that touched ``path``.

    Includes every diff for ``path``, every action group referencing ``path``,
    and the owning prompt/assistant/agent hubs for those turns and segments so
    blast-radius highlighting forms a connected subgraph.
    """
    target = str(path or "").replace("\\", "/").strip()
    if not target or graph is None:
        return set()
    matched: set[str] = set()
    segments: set[int] = set()
    turns: set[int] = set()
    for node in graph.nodes.values():
        meta = node.meta if isinstance(node.meta, dict) else {}
        hit = False
        if node.kind == "diff" and _path_matches(meta.get("path"), target):
            hit = True
        elif node.kind == "action_group":
            files = meta.get("files") or ()
            if (any(_path_matches(f, target) for f in files)
                    or _path_matches(meta.get("target"), target)):
                hit = True
            else:
                for member in meta.get("members") or ():
                    if not isinstance(member, dict):
                        continue
                    if (any(_path_matches(f, target) for f in (member.get("files") or ()))
                            or _path_matches(member.get("target"), target)):
                        hit = True
                        break
        if hit:
            matched.add(node.id)
            segment = meta.get("segment")
            if isinstance(segment, int):
                segments.add(segment)
            turn = meta.get("turn")
            if isinstance(turn, int):
                turns.add(turn)
    if not matched:
        return set()
    for node in graph.nodes.values():
        meta = node.meta if isinstance(node.meta, dict) else {}
        if ((node.kind in ("assistant", "agent")
             and meta.get("segment") in segments)
                or (node.kind == "prompt" and meta.get("turn") in turns)):
            matched.add(node.id)
    return matched
