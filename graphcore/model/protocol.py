"""Read-only views over graphcore documents and legacy application models.

Mesh and NetScope already have working models with different attribute names.
Rather than force either application to rewrite its document before it can use
graphcore, every algorithm here is written against a :class:`GraphView` and
:func:`as_view` can adapt all three shapes:

* ``graphcore.model.Graph``            — ``nodes`` / ``edges``
* NetScope ``NetworkMap``              — ``assets`` / ``links``
* Mesh ``Mapping``                     — ``people`` / ``relationships``

A view is cheap: it only records references and builds adjacency on demand.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

_CONFIDENCE_RANK = {
    "measured": 0,
    "confirmed": 0,
    "reported": 1,
    "probable": 1,
    "inferred": 2,
    "unverified": 3,
}

_CATEGORY_RANK = {
    "structure": 0,
    "work": 1,
    "membership": 2,
    "advisory": 3,
    "identity": 4,
    "family": 5,
    "route": 6,
    "political": 7,
    "financial": 8,
    "other": 9,
}


def node_identifier(node: Any) -> str:
    return str(getattr(node, "id", ""))


def node_label(node: Any) -> str:
    """Best available human label across graphcore, NetScope, and Mesh nodes."""
    if node is None:
        return "?"
    for attribute in ("display_name", "label", "name"):
        value = getattr(node, attribute, None)
        text = str(value or "").strip()
        if text:
            return text
    address = str(getattr(node, "address", "") or "").strip()
    return address or node_identifier(node) or "?"


def node_kind(node: Any) -> str:
    return str(getattr(node, "kind", "") or "node")


def edge_identifier(edge: Any) -> str:
    return str(getattr(edge, "id", ""))


def edge_source(edge: Any) -> str:
    return str(getattr(edge, "source", ""))


def edge_target(edge: Any) -> str:
    return str(getattr(edge, "target", ""))


def edge_kind(edge: Any) -> str:
    return str(getattr(edge, "kind", "") or "connected to")


def edge_confidence(edge: Any) -> str:
    return str(getattr(edge, "confidence", "") or "")


def edge_category(edge: Any) -> str:
    spec = getattr(edge, "spec", None)
    category = getattr(spec, "category", None)
    return str(category or "other")


def _collection(source: Any, names: tuple[str, ...]) -> Any:
    for name in names:
        value = getattr(source, name, None)
        if isinstance(value, Mapping):
            return value
        if isinstance(value, (list, tuple)):
            return list(value)
    return None


@dataclass
class GraphView:
    """A uniform, read-only view of a graph document."""

    nodes: dict[str, Any]
    edges: list[Any]
    confidence_rank: Mapping[str, int] = field(default_factory=lambda: _CONFIDENCE_RANK)
    category_rank: Mapping[str, int] = field(default_factory=lambda: _CATEGORY_RANK)
    _adjacency: dict[str, set[str]] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        # Only keep edges whose endpoints are present, exactly as the apps do.
        self.edges = [
            edge for edge in self.edges
            if edge_source(edge) in self.nodes and edge_target(edge) in self.nodes
        ]

    # -- lookups --------------------------------------------------------
    def node(self, node_id: str) -> Any | None:
        return self.nodes.get(node_id)

    def label(self, node_id: str) -> str:
        return node_label(self.nodes.get(node_id))

    def kind(self, node_id: str) -> str:
        return node_kind(self.nodes.get(node_id))

    def edges_for(self, node_id: str) -> list[Any]:
        return [
            edge for edge in self.edges
            if edge_source(edge) == node_id or edge_target(edge) == node_id
        ]

    def other(self, edge: Any, node_id: str) -> str:
        return edge_target(edge) if edge_source(edge) == node_id else edge_source(edge)

    def adjacency(self) -> dict[str, set[str]]:
        """Undirected adjacency, cached for the lifetime of the view."""
        if self._adjacency is not None:
            return self._adjacency
        adjacency: dict[str, set[str]] = {node_id: set() for node_id in self.nodes}
        for edge in self.edges:
            source, target = edge_source(edge), edge_target(edge)
            if source in adjacency and target in adjacency:
                adjacency[source].add(target)
                adjacency[target].add(source)
        self._adjacency = adjacency
        return adjacency

    def neighbors(self, node_id: str) -> set[str]:
        return set(self.adjacency().get(node_id, ()))


def as_view(graph: Any) -> GraphView:
    """Adapt a graphcore, NetScope, or Mesh document into a :class:`GraphView`."""
    if isinstance(graph, GraphView):
        return graph

    nodes = _collection(graph, ("nodes", "assets", "people"))
    edges = _collection(graph, ("edges", "links", "relationships"))
    if nodes is None or edges is None:
        raise TypeError(
            "Expected a graph with nodes/edges, assets/links, or people/relationships."
        )

    profile = getattr(graph, "profile", None)
    confidence_rank = _CONFIDENCE_RANK
    category_rank = _CATEGORY_RANK
    if profile is not None:
        confidence_rank = profile.confidence_rank()
        category_rank = profile.category_rank()

    return GraphView(
        nodes=dict(nodes),
        edges=list(edges),
        confidence_rank=confidence_rank,
        category_rank=category_rank,
    )


def endpoint_ids(edges: Iterable[Any]) -> set[str]:
    """Return every node id mentioned by an edge."""
    result: set[str] = set()
    for edge in edges:
        result.add(edge_source(edge))
        result.add(edge_target(edge))
    return result
