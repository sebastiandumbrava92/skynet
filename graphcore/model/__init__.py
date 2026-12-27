"""Generic graph model and read-only view protocols retained from graphcore."""

from .graph import (
    DEFAULT_PROFILE,
    ConfidenceScale,
    Edge,
    Graph,
    GraphProfile,
    KindRegistry,
    KindSpec,
    LinkKind,
    LinkKindRegistry,
    Node,
    new_id,
    stable_id,
)
from .protocol import GraphView, as_view, node_identifier, node_kind, node_label

__all__ = [
    "DEFAULT_PROFILE",
    "ConfidenceScale",
    "Edge",
    "Graph",
    "GraphProfile",
    "GraphView",
    "KindRegistry",
    "KindSpec",
    "LinkKind",
    "LinkKindRegistry",
    "Node",
    "as_view",
    "new_id",
    "node_identifier",
    "node_kind",
    "node_label",
    "stable_id",
]
