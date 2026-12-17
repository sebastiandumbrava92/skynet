"""The seam between a graph source and a frontend.

A ``GraphSource`` is anything that can produce a graph and answer an optional
expression. Today that is a JSON document or an in-memory graph; tomorrow it can
be an embedded Cypher engine (Relate, FalkorDBLite) or a SQLite importer. The
canvas and pages only need the returned ``Graph``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ..model.graph import Graph, GraphProfile


class SourceError(RuntimeError):
    """Raised when a source cannot load or execute a query."""


@dataclass(frozen=True, slots=True)
class QueryResult:
    """A uniform result for table and graph views."""

    columns: tuple[str, ...] = ()
    rows: list[dict[str, Any]] = field(default_factory=list)
    graph: Graph | None = None
    elapsed_ms: float = 0.0
    message: str = ""
    plan: Any = None  # relate.plan/v1 document for EXPLAIN / PROFILE


@runtime_checkable
class GraphSource(Protocol):
    """A loadable, optionally queryable graph."""

    name: str

    def load(self) -> Any:
        """Return the current graph document."""

    def query(
        self, expression: str, params: Mapping[str, Any] | None = None
    ) -> QueryResult:
        """Run an optional query and return rows plus a result graph."""

    def close(self) -> None:
        """Release any resources held by the source."""


@runtime_checkable
class ProjectionSource(Protocol):
    """Optional capability: a source that keeps a query-side projection.

    ``GraphSource`` deliberately stays minimal so JSON and in-memory sources
    need no query engine. Engines that index a document (such as Relate)
    implement this additional seam; consumers check for it before calling.
    """

    def ensure_projection(
        self, document: Any, *, signature: str | None = None
    ) -> bool:
        """Prepare the projection; return True when it was rebuilt."""


@runtime_checkable
class SchemaSource(Protocol):
    """Optional capability: a source that can describe its own schema.

    Used by UI drawers to show labels, relationship types, property keys,
    indexes, and a schema graph instead of hard-coding a domain model.
    """

    def labels(self) -> list[str]:
        """Node labels present in the source."""

    def relationship_types(self) -> list[str]:
        """Relationship types present in the source."""

    def property_keys(self) -> list[str]:
        """Property keys present in the source."""

    def indexes(self) -> list[dict[str, Any]]:
        """Declared indexes, as plain dictionaries."""

    def visualization(self) -> Graph | None:
        """A small graph describing the schema, when supported."""


class JsonGraphSource:
    """A local readable JSON document."""

    def __init__(self, path: Path | str, *, profile: GraphProfile | None = None) -> None:
        self.path = Path(path)
        self.profile = profile
        self.name = self.path.stem

    def load(self) -> Graph:
        import json

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise SourceError(f"Document not found: {self.path}") from exc
        except (OSError, ValueError) as exc:
            raise SourceError(f"Could not read document: {exc}") from exc
        try:
            return Graph.from_dict(raw, profile=self.profile)
        except (TypeError, ValueError) as exc:
            raise SourceError(f"Document is not valid: {exc}") from exc

    def query(
        self, expression: str, params: Mapping[str, Any] | None = None
    ) -> QueryResult:
        raise SourceError("A JSON document does not support queries.")

    def close(self) -> None:
        return None


class MemoryGraphSource:
    """An in-memory graph, useful for previews and tests."""

    def __init__(self, graph: Graph, *, name: str = "graph") -> None:
        self._graph = graph
        self.name = name

    def load(self) -> Graph:
        return self._graph

    def query(
        self, expression: str, params: Mapping[str, Any] | None = None
    ) -> QueryResult:
        raise SourceError("A memory graph does not support queries.")

    def close(self) -> None:
        return None
