"""graphcore — the shared spine of Mesh and NetScope.

The package is deliberately layered so the domain-free parts can be adopted
without touching either application's on-disk format:

``graphcore.model``
    Generic nodes, edges, registries, indexes, and aggregates.
``graphcore.model.analysis``
    Algorithms that run over any object exposing ``nodes``/``edges`` (or the
    legacy ``assets``/``links`` and ``people``/``relationships`` pairs).
``graphcore.model.layout``
    Layout primitives: force-directed, grid, and shelf packing.
``graphcore.model.store`` / ``history``
    The local-first JSON workspace and snapshot undo, parameterized by profile.
``graphcore.sources``
    The ``GraphSource`` seam for future embedded engines and query panels.
``graphcore.ui.presenter``
    The ``CardPresenter`` seam between a graph and a Qt canvas.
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
