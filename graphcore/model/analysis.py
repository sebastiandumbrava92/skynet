"""Graph algorithms that work on graphcore and legacy application models.

Everything here is dependency-free and deterministic. Functions accept a
``Graph``, a :class:`~graphcore.model.protocol.GraphView`, or any object with
``nodes``/``edges``, ``assets``/``links``, or ``people``/``relationships``.
"""

from __future__ import annotations

import itertools
from collections import Counter, deque
from typing import Any

from .protocol import (
    as_view,
    edge_confidence,
    edge_identifier,
    edge_kind,
    edge_source,
    edge_target,
)

HEAVY_METRIC_LIMIT = 6000


# ----------------------------------------------------------------------
# Paths
# ----------------------------------------------------------------------
def adjacency(graph: Any) -> dict[str, set[str]]:
    """Return an undirected adjacency map for the graph."""
    return as_view(graph).adjacency()


def shortest_path(graph: Any, source: str, target: str) -> list[str] | None:
    """Return the fewest-hop path between two nodes, or None."""
    view = as_view(graph)
    if source not in view.nodes or target not in view.nodes:
        return None
    if source == target:
        return [source]
    adjacency_map = view.adjacency()
    previous: dict[str, str | None] = {source: None}
    queue: deque[str] = deque([source])
    while queue:
        current = queue.popleft()
        for neighbour in sorted(adjacency_map.get(current, ())):
            if neighbour in previous:
                continue
            previous[neighbour] = current
            if neighbour == target:
                path: list[str] = []
                cursor: str | None = target
                while cursor is not None:
                    path.append(cursor)
                    cursor = previous[cursor]
                path.reverse()
                return path
            queue.append(neighbour)
    return None


def path_edges(graph: Any, path: list[str]) -> list[Any]:
    """Pick the most readable edge for every hop in a path."""
    view = as_view(graph)
    by_pair: dict[frozenset[str], list[Any]] = {}
    for edge in view.edges:
        by_pair.setdefault(frozenset((edge_source(edge), edge_target(edge))), []).append(edge)

    result: list[Any] = []
    for left, right in itertools.pairwise(path):
        candidates = list(by_pair.get(frozenset((left, right)), ()))
        if not candidates:
            continue
        candidates.sort(key=lambda edge: (
            view.confidence_rank.get(edge_confidence(edge), 99),
            0 if edge_source(edge) == left else 1,
            edge_kind(edge),
        ))
        result.append(candidates[0])
    return result


def describe_path(graph: Any, path: list[str]) -> str:
    """Turn a path into human-readable hops."""
    if len(path) < 2:
        return "The same node."
    view = as_view(graph)
    hops: list[str] = []
    for edge in path_edges(view, path):
        hops.append(
            f"{view.label(edge_source(edge))} {edge_kind(edge)} "
            f"{view.label(edge_target(edge))}"
        )
    return " → ".join(hops)


# ----------------------------------------------------------------------
# Centrality
# ----------------------------------------------------------------------
def heavy_metrics_available(graph: Any, *, limit: int = HEAVY_METRIC_LIMIT) -> bool:
    return len(as_view(graph).nodes) <= limit


def betweenness_centrality(
    graph: Any, *, limit: int = HEAVY_METRIC_LIMIT
) -> dict[str, float]:
    """Brandes' algorithm for unweighted, undirected betweenness."""
    view = as_view(graph)
    adjacency_map = view.adjacency()
    scores = {node_id: 0.0 for node_id in adjacency_map}
    if len(adjacency_map) > limit:
        return scores
    for origin in adjacency_map:
        stack: list[str] = []
        predecessors: dict[str, list[str]] = {node_id: [] for node_id in adjacency_map}
        sigma = {node_id: 0.0 for node_id in adjacency_map}
        sigma[origin] = 1.0
        distance = {node_id: -1 for node_id in adjacency_map}
        distance[origin] = 0
        queue: deque[str] = deque([origin])
        while queue:
            vertex = queue.popleft()
            stack.append(vertex)
            # Sorted traversal keeps the floating-point accumulation order
            # stable across processes (PYTHONHASHSEED) and Python versions.
            for neighbour in sorted(adjacency_map[vertex]):
                if distance[neighbour] < 0:
                    distance[neighbour] = distance[vertex] + 1
                    queue.append(neighbour)
                if distance[neighbour] == distance[vertex] + 1:
                    sigma[neighbour] += sigma[vertex]
                    predecessors[neighbour].append(vertex)
        delta = {node_id: 0.0 for node_id in adjacency_map}
        while stack:
            vertex = stack.pop()
            for predecessor in predecessors[vertex]:
                if sigma[vertex]:
                    delta[predecessor] += (
                        sigma[predecessor] / sigma[vertex]) * (1.0 + delta[vertex])
            if vertex != origin:
                scores[vertex] += delta[vertex]
    return {node_id: value / 2.0 for node_id, value in scores.items()}


def closeness_centrality(
    graph: Any, *, limit: int = HEAVY_METRIC_LIMIT
) -> dict[str, float]:
    view = as_view(graph)
    adjacency_map = view.adjacency()
    if len(adjacency_map) > limit:
        return {node_id: 0.0 for node_id in adjacency_map}
    count = len(adjacency_map)
    scores: dict[str, float] = {}
    for origin in adjacency_map:
        distance = {origin: 0}
        queue: deque[str] = deque([origin])
        while queue:
            vertex = queue.popleft()
            for neighbour in sorted(adjacency_map[vertex]):
                if neighbour not in distance:
                    distance[neighbour] = distance[vertex] + 1
                    queue.append(neighbour)
        total = sum(distance.values())
        scores[origin] = (
            (len(distance) - 1) / total * ((len(distance) - 1) / max(1, count - 1))
            if total else 0.0
        )
    return scores


def pagerank(
    graph: Any, *, damping: float = 0.85, iterations: int = 60
) -> dict[str, float]:
    adjacency_map = as_view(graph).adjacency()
    count = len(adjacency_map)
    if not count:
        return {}
    scores = {node_id: 1.0 / count for node_id in adjacency_map}
    for _ in range(iterations):
        updated = {node_id: (1.0 - damping) / count for node_id in adjacency_map}
        dangling = sum(
            scores[node_id] for node_id in adjacency_map if not adjacency_map[node_id])
        for node_id in adjacency_map:
            neighbours = adjacency_map[node_id]
            if not neighbours:
                continue
            share = damping * scores[node_id] / len(neighbours)
            for neighbour in sorted(neighbours):
                updated[neighbour] += share
        if dangling:
            for node_id in adjacency_map:
                updated[node_id] += damping * dangling / count
        scores = updated
    return scores


# ----------------------------------------------------------------------
# Components and communities
# ----------------------------------------------------------------------
def connected_components(graph: Any) -> list[list[str]]:
    adjacency_map = as_view(graph).adjacency()
    seen: set[str] = set()
    components: list[list[str]] = []
    for node_id in adjacency_map:
        if node_id in seen:
            continue
        component: list[str] = []
        queue: deque[str] = deque([node_id])
        seen.add(node_id)
        while queue:
            current = queue.popleft()
            component.append(current)
            for neighbour in adjacency_map[current]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    queue.append(neighbour)
        components.append(sorted(component))
    components.sort(key=lambda item: (-len(item), item[0]))
    return components


def articulation_points(graph: Any, *, limit: int = HEAVY_METRIC_LIMIT) -> list[str]:
    """Nodes whose removal increases the number of connected components."""
    adjacency_map = as_view(graph).adjacency()
    if len(adjacency_map) > limit:
        return []
    baseline = len(connected_components(graph))
    result: list[str] = []
    for node_id in adjacency_map:
        remaining = {
            key: {value for value in values if value != node_id}
            for key, values in adjacency_map.items() if key != node_id
        }
        seen: set[str] = set()
        components = 0
        for origin in remaining:
            if origin in seen:
                continue
            components += 1
            stack = [origin]
            seen.add(origin)
            while stack:
                current = stack.pop()
                for neighbour in remaining[current]:
                    if neighbour not in seen:
                        seen.add(neighbour)
                        stack.append(neighbour)
        if components > baseline:
            result.append(node_id)
    return result


def communities(graph: Any, *, iterations: int = 80) -> dict[str, int]:
    """Deterministic label propagation for lightweight community detection."""
    adjacency_map = as_view(graph).adjacency()
    labels = {node_id: node_id for node_id in adjacency_map}
    order = sorted(adjacency_map)
    for _ in range(iterations):
        changed = False
        for node_id in order:
            neighbours = adjacency_map[node_id]
            if not neighbours:
                continue
            counts = Counter(labels[neighbour] for neighbour in neighbours)
            best_count = max(counts.values())
            best_label = min(
                label for label, count in counts.items() if count == best_count)
            if labels[node_id] != best_label:
                labels[node_id] = best_label
                changed = True
        if not changed:
            break
    groups: dict[str, list[str]] = {}
    for node_id, label in labels.items():
        groups.setdefault(label, []).append(node_id)
    ordered = sorted(groups.values(), key=lambda members: (-len(members), members[0]))
    result: dict[str, int] = {}
    for index, members in enumerate(ordered, start=1):
        for node_id in members:
            result[node_id] = index
    return result


def community_groups(graph: Any) -> list[list[str]]:
    assignment = communities(graph)
    groups: dict[int, list[str]] = {}
    for node_id, index in assignment.items():
        groups.setdefault(index, []).append(node_id)
    return [sorted(members) for _index, members in sorted(groups.items())]


# ----------------------------------------------------------------------
# Neighborhoods and subgraphs
# ----------------------------------------------------------------------
def ego_network(graph: Any, node_id: str, hops: int = 1) -> set[str]:
    adjacency_map = as_view(graph).adjacency()
    if node_id not in adjacency_map:
        return set()
    reached = {node_id}
    frontier = {node_id}
    for _ in range(max(1, hops)):
        next_frontier: set[str] = set()
        for current in sorted(frontier):
            next_frontier.update(adjacency_map[current] - reached)
        reached.update(next_frontier)
        frontier = next_frontier
    return reached


def induced_edges(graph: Any, node_ids: set[str]) -> list[Any]:
    """Every edge whose two endpoints are inside ``node_ids``."""
    view = as_view(graph)
    return [
        edge for edge in view.edges
        if edge_source(edge) in node_ids and edge_target(edge) in node_ids
    ]


def induced_subgraph(graph: Any, node_ids: set[str]) -> tuple[dict[str, Any], list[Any]]:
    """Return ``(nodes, edges)`` suitable for ``Graph.subgraph`` or a canvas."""
    view = as_view(graph)
    nodes = {node_id: view.nodes[node_id] for node_id in node_ids if node_id in view.nodes}
    return nodes, induced_edges(view, set(nodes))


def edge_ids(edges: list[Any]) -> list[str]:
    return [edge_identifier(edge) for edge in edges]
