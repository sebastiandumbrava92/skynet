"""Deterministic layout primitives with no third-party dependencies.

The applications own their layout *strategy* (Mesh uses a force simulation;
NetScope composes prefix clusters), but the expensive, reusable pieces live
here: the force simulation, an organic time-biased layout for evolving graphs,
overlap relaxation, grid placement, and shelf packing. Every function is
deterministic for a given seed and input order.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .protocol import edge_source, edge_target, node_identifier

SizeOf = Callable[[str], tuple[float, float]]
SortKey = Callable[[Any], Any]


# ----------------------------------------------------------------------
# Force-directed
# ----------------------------------------------------------------------
def force_layout(
    nodes: Iterable[Any],
    edges: Iterable[Any] = (),
    *,
    width: float = 1700.0,
    height: float = 1100.0,
    iterations: int = 320,
    seed: int = 7,
    min_dx: float = 232.0,
    min_dy: float = 126.0,
    isolate_columns: int = 5,
    isolate_cell: tuple[float, float] = (240.0, 135.0),
) -> dict[str, tuple[float, float]]:
    """Return pleasing, deterministic positions for a graph.

    Connected nodes are placed with a compact Fruchterman–Reingold variant.
    Unconnected nodes are set aside in a tidy block beneath the graph instead of
    being flung outward by repulsion. A rectangular relaxation pass guarantees
    cards do not overlap.
    """
    node_list = list(nodes)
    identifiers = [node_identifier(node) for node in node_list]
    count = len(identifiers)
    if count == 0:
        return {}
    if count == 1:
        return {identifiers[0]: (0.0, 0.0)}

    rng = random.Random(seed)
    known = set(identifiers)
    pairs = [
        (edge_source(edge), edge_target(edge))
        for edge in edges
        if edge_source(edge) in known
        and edge_target(edge) in known
        and edge_source(edge) != edge_target(edge)
    ]
    degree = {node_id: 0 for node_id in identifiers}
    for source, target in pairs:
        degree[source] += 1
        degree[target] += 1
    active = [node_id for node_id in identifiers if degree[node_id] > 0]
    isolates = [node_id for node_id in identifiers if degree[node_id] == 0]
    positions: dict[str, list[float]] = {}

    if len(active) >= 2:
        radius = min(width, height) * 0.34
        for index, node_id in enumerate(active):
            angle = (2 * math.pi * index / len(active)) + rng.uniform(-0.18, 0.18)
            r = radius * rng.uniform(0.72, 1.0)
            positions[node_id] = [math.cos(angle) * r, math.sin(angle) * r]

        active_set = set(active)
        active_edges = [
            (source, target) for source, target in pairs
            if source in active_set and target in active_set
        ]

        area = width * height
        k = math.sqrt(area / max(1, len(active))) * 0.7
        temperature = k * 0.45
        cooling = temperature / (iterations + 1)
        x_bound = width * 0.47
        y_bound = height * 0.47

        for _ in range(iterations):
            displacement = {node_id: [0.0, 0.0] for node_id in positions}

            items = list(positions.items())
            for index, (id_a, pos_a) in enumerate(items):
                for id_b, pos_b in items[index + 1:]:
                    dx = pos_a[0] - pos_b[0]
                    dy = pos_a[1] - pos_b[1]
                    distance = math.hypot(dx, dy)
                    if distance < 0.01:
                        dx, dy = rng.uniform(-1, 1), rng.uniform(-1, 1)
                        distance = math.hypot(dx, dy) or 1.0
                    force = (k * k) / distance
                    fx = dx / distance * force
                    fy = dy / distance * force
                    displacement[id_a][0] += fx
                    displacement[id_a][1] += fy
                    displacement[id_b][0] -= fx
                    displacement[id_b][1] -= fy

            for source, target in active_edges:
                pos_a, pos_b = positions[source], positions[target]
                dx = pos_a[0] - pos_b[0]
                dy = pos_a[1] - pos_b[1]
                distance = math.hypot(dx, dy) or 1.0
                force = (distance * distance) / k
                fx = dx / distance * force
                fy = dy / distance * force
                displacement[source][0] -= fx
                displacement[source][1] -= fy
                displacement[target][0] += fx
                displacement[target][1] += fy

            for node_id, (x, y) in positions.items():
                displacement[node_id][0] -= x * 0.045
                displacement[node_id][1] -= y * 0.045
                limit = math.hypot(*displacement[node_id]) or 1.0
                step = min(limit, temperature)
                positions[node_id][0] += displacement[node_id][0] / limit * step
                positions[node_id][1] += displacement[node_id][1] / limit * step
                positions[node_id][0] = max(-x_bound, min(x_bound, positions[node_id][0]))
                positions[node_id][1] = max(-y_bound, min(y_bound, positions[node_id][1]))

            temperature = max(temperature - cooling, 0.4)

    elif active:
        positions[active[0]] = [0.0, 0.0]

    if len(positions) > 1:
        relax_overlaps(positions, min_dx=min_dx, min_dy=min_dy)

    if isolates:
        if positions:
            xs = [point[0] for point in positions.values()]
            ys = [point[1] for point in positions.values()]
            start_x, max_y = min(xs), max(ys)
            for index, node_id in enumerate(isolates):
                column = index % max(1, isolate_columns)
                row = index // max(1, isolate_columns)
                positions[node_id] = [
                    start_x + column * isolate_cell[0],
                    max_y + isolate_cell[1] + 30.0 + row * isolate_cell[1],
                ]
        else:
            columns = max(1, min(isolate_columns, len(isolates)))
            for index, node_id in enumerate(isolates):
                column = index % columns
                row = index // columns
                positions[node_id] = [
                    (column - (columns - 1) / 2) * isolate_cell[0],
                    (row - (len(isolates) - 1) / columns / 2) * isolate_cell[1],
                ]

    return fit_to_bounds(positions, width, height)


def organic_layout(
    nodes: Iterable[Any],
    edges: Iterable[Any] = (),
    *,
    x_targets: Mapping[str, float] | None = None,
    seed_positions: Mapping[str, tuple[float, float]] | None = None,
    width: float = 1800.0,
    height: float = 1200.0,
    iterations: int = 180,
    seed: int = 7,
    time_pull: float = 0.075,
    center_pull: float = 0.008,
    repulsion: float = 1.0,
    spring: float = 0.9,
    min_dx: float = 210.0,
    min_dy: float = 100.0,
) -> dict[str, tuple[float, float]]:
    """Return a stable, force-directed layout with an optional time bias.

    Unlike :func:`force_layout`, this layout does not arrange unconnected nodes
    in a separate block and does not impose lanes. ``x_targets`` adds a weak
    spring toward a horizontal position (useful for a chronology); the graph
    structure and repulsion decide the vertical shape. ``seed_positions`` lets
    a caller keep an existing map stable while adding nodes, which is the
    incremental-update case.

    The result is deterministic for a given seed, input order, and seed
    positions.
    """
    node_list = list(nodes)
    identifiers = [node_identifier(node) for node in node_list]
    count = len(identifiers)
    if count == 0:
        return {}
    if count == 1:
        return {identifiers[0]: (0.0, 0.0)}

    rng = random.Random(seed)
    known = set(identifiers)
    pairs = [
        (edge_source(edge), edge_target(edge))
        for edge in edges
        if edge_source(edge) in known
        and edge_target(edge) in known
        and edge_source(edge) != edge_target(edge)
    ]
    adjacency: dict[str, set[str]] = {node_id: set() for node_id in identifiers}
    for source, target in pairs:
        adjacency[source].add(target)
        adjacency[target].add(source)

    targets = {
        node_id: float((x_targets or {}).get(node_id, 0.0))
        for node_id in identifiers
    }
    seeded = seed_positions or {}
    positions: dict[str, list[float]] = {}
    for node_id in identifiers:
        if node_id in seeded:
            x, y = seeded[node_id]
            positions[node_id] = [float(x), float(y)]

    for index, node_id in enumerate(identifiers):
        if node_id in positions:
            continue
        anchors = sorted(adjacency[node_id] & positions.keys())
        if anchors:
            base = positions[anchors[0]]
        else:
            base = [targets[node_id], 0.0]
        positions[node_id] = [
            base[0] + rng.uniform(-0.35, 0.35) * min_dx,
            base[1] + rng.uniform(-0.5, 0.5) * min_dy,
        ]

    effective_iterations = iterations
    if count > 240:
        effective_iterations = max(60, int(iterations * 240 / count))
    k = math.sqrt(width * height / max(1, count)) * 0.55
    temperature = k * 0.62
    cooling = temperature / (effective_iterations + 1)

    use_grid = count > 120
    order = {node_id: index for index, node_id in enumerate(identifiers)}
    for _ in range(effective_iterations):
        displacement = {node_id: [0.0, 0.0] for node_id in identifiers}
        items = list(positions.items())

        def repel(
            id_a: str,
            pos_a: list[float],
            id_b: str,
            pos_b: list[float],
            disp: dict[str, list[float]],
        ) -> None:
            dx = pos_a[0] - pos_b[0]
            dy = pos_a[1] - pos_b[1]
            distance = math.hypot(dx, dy)
            if distance < 0.01:
                dx, dy = rng.uniform(-1, 1), rng.uniform(-1, 1)
                distance = math.hypot(dx, dy) or 1.0
            force = (k * k / distance) * repulsion
            fx = dx / distance * force
            fy = dy / distance * force
            disp[id_a][0] += fx
            disp[id_a][1] += fy
            disp[id_b][0] -= fx
            disp[id_b][1] -= fy

        if use_grid:
            cell_size = max(k, 1.0)
            grid: dict[tuple[int, int], list[str]] = {}
            for node_id, (x, y) in positions.items():
                cell = (math.floor(x / cell_size), math.floor(y / cell_size))
                grid.setdefault(cell, []).append(node_id)
            for id_a, pos_a in items:
                cell_x = math.floor(pos_a[0] / cell_size)
                cell_y = math.floor(pos_a[1] / cell_size)
                for offset_x in (-1, 0, 1):
                    for offset_y in (-1, 0, 1):
                        for id_b in grid.get((cell_x + offset_x, cell_y + offset_y), ()):
                            if order[id_b] <= order[id_a]:
                                continue
                            repel(id_a, pos_a, id_b, positions[id_b], displacement)
        else:
            for index, (id_a, pos_a) in enumerate(items):
                for id_b, pos_b in items[index + 1:]:
                    repel(id_a, pos_a, id_b, pos_b, displacement)

        for source, target in pairs:
            pos_a, pos_b = positions[source], positions[target]
            dx = pos_a[0] - pos_b[0]
            dy = pos_a[1] - pos_b[1]
            distance = math.hypot(dx, dy) or 1.0
            force = (distance * distance / k) * spring
            fx = dx / distance * force
            fy = dy / distance * force
            displacement[source][0] -= fx
            displacement[source][1] -= fy
            displacement[target][0] += fx
            displacement[target][1] += fy

        for node_id, (x, y) in positions.items():
            displacement[node_id][0] += (targets[node_id] - x) * time_pull
            displacement[node_id][1] += -y * center_pull
            limit = math.hypot(*displacement[node_id]) or 1.0
            step = min(limit, temperature)
            positions[node_id][0] += displacement[node_id][0] / limit * step
            positions[node_id][1] += displacement[node_id][1] / limit * step

        temperature = max(temperature - cooling, 0.25)

    relax_overlaps(positions, min_dx=min_dx, min_dy=min_dy, iterations=90)
    xs = [point[0] for point in positions.values()]
    ys = [point[1] for point in positions.values()]
    center_x = (min(xs) + max(xs)) / 2.0
    center_y = (min(ys) + max(ys)) / 2.0
    return {
        node_id: (x - center_x, y - center_y)
        for node_id, (x, y) in positions.items()
    }


def relax_overlaps(
    positions: dict[str, list[float]],
    *,
    min_dx: float = 232.0,
    min_dy: float = 126.0,
    iterations: int = 120,
) -> None:
    """Push rectangular cards apart after the point-mass simulation."""
    identifiers = list(positions)
    for _ in range(iterations):
        moved = False
        for index, id_a in enumerate(identifiers):
            pos_a = positions[id_a]
            for id_b in identifiers[index + 1:]:
                pos_b = positions[id_b]
                dx = pos_a[0] - pos_b[0]
                dy = pos_a[1] - pos_b[1]
                overlap_x = min_dx - abs(dx)
                overlap_y = min_dy - abs(dy)
                if overlap_x <= 0 or overlap_y <= 0:
                    continue
                if overlap_x <= overlap_y:
                    direction = 1.0 if dx >= 0 else -1.0
                    if abs(dx) < 0.01:
                        direction = 1.0
                    push = (overlap_x / 2.0) + 0.6
                    pos_a[0] += direction * push
                    pos_b[0] -= direction * push
                else:
                    direction = 1.0 if dy >= 0 else -1.0
                    if abs(dy) < 0.01:
                        direction = 1.0
                    push = (overlap_y / 2.0) + 0.6
                    pos_a[1] += direction * push
                    pos_b[1] -= direction * push
                moved = True
        if not moved:
            break


def fit_to_bounds(
    positions: dict[str, list[float]],
    width: float,
    height: float,
    *,
    margin: tuple[float, float] = (170.0, 120.0),
    max_scale: float = 1.3,
) -> dict[str, tuple[float, float]]:
    """Center the layout and scale it up (never down) into the given box."""
    xs = [point[0] for point in positions.values()]
    ys = [point[1] for point in positions.values()]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)
    usable_w = max(width - margin[0] * 2, 1.0)
    usable_h = max(height - margin[1] * 2, 1.0)
    scale = min(usable_w / span_x, usable_h / span_y)
    # Never shrink below 1.0: card sizes are fixed in scene units, so shrinking
    # positions alone would make cards overlap.
    scale = min(scale, max_scale) if scale > 1.0 else 1.0
    center_x = (min_x + max_x) / 2
    center_y = (min_y + max_y) / 2
    return {
        node_id: ((x - center_x) * scale, (y - center_y) * scale)
        for node_id, (x, y) in positions.items()
    }


# ----------------------------------------------------------------------
# Grid
# ----------------------------------------------------------------------
def grid_layout(
    nodes: Iterable[Any],
    *,
    columns: int = 5,
    cell: tuple[float, float] = (230.0, 120.0),
    sort_key: SortKey | None = None,
) -> dict[str, tuple[float, float]]:
    """Place nodes on a centered grid in stable order."""
    node_list = list(nodes) if sort_key is None else sorted(nodes, key=sort_key)
    columns = max(1, int(columns))
    positions: dict[str, tuple[float, float]] = {}
    total_rows = max(0, (len(node_list) - 1) // columns)
    for index, node in enumerate(node_list):
        column = index % columns
        row = index // columns
        positions[node_identifier(node)] = (
            (column - (columns - 1) / 2) * cell[0],
            (row - total_rows / 2) * cell[1],
        )
    return positions


def grid_columns(count: int, *, ratio: float = 1.5, maximum: int = 8) -> int:
    """A pleasant square-ish column count for ``count`` items."""
    if count <= 0:
        return 1
    return max(1, min(maximum, math.ceil(math.sqrt(count * ratio))))


# ----------------------------------------------------------------------
# Shelf packing
# ----------------------------------------------------------------------
@dataclass
class Box:
    """A rectangular cluster while it is being packed."""

    key: str = ""
    width: float = 240.0
    height: float = 120.0
    x: float = 0.0
    y: float = 0.0
    members: list[Any] = field(default_factory=list)


def shelf_pack(boxes: Iterable[Box], target_width: float, *, gap: float = 50.0) -> None:
    """Pack boxes left-to-right into shelves, mutating their ``x``/``y``."""
    x = 0.0
    y = 0.0
    row_height = 0.0
    for box in boxes:
        if x and x + box.width > target_width:
            x = 0.0
            y += row_height + gap
            row_height = 0.0
        box.x = x
        box.y = y
        x += box.width + gap
        row_height = max(row_height, box.height)


def pack_target_width(boxes: Iterable[Box], *, minimum: float = 3000.0) -> float:
    """Choose a shelf width from the total packed area."""
    total_area = sum(box.width * box.height for box in boxes)
    return max(minimum, math.sqrt(max(1.0, total_area)) * 1.28)


def assert_inside(boxes: Iterable[Box], width: float, *, tolerance: float = 1.0) -> bool:
    """Small helper for tests: every box starts inside the shelf width."""
    return all(box.x <= width + tolerance for box in boxes)


def size_of(_kind: str) -> tuple[float, float]:
    """Default size provider used when an application has no registry."""
    return (178.0, 68.0)
