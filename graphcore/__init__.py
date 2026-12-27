"""Trimmed vendored copy of graphcore used by Skynet's Inspect graph.

Only the generic graph model, read-only view protocols, and the Qt
canvas/presenter seams are included. Skynet-specific graph building, layout,
and theming live under ``skynet.graph`` and ``skynet.ui.inspector``.
"""

from .model.graph import (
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

__all__ = [
    "DEFAULT_PROFILE",
    "ConfidenceScale",
    "Edge",
    "Graph",
    "GraphProfile",
    "KindRegistry",
    "KindSpec",
    "LinkKind",
    "LinkKindRegistry",
    "Node",
    "new_id",
    "stable_id",
]

__version__ = "0.1.0"
