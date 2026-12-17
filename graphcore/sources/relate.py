"""Embedded Cypher source backed by ``relate-db``.

The database file is a *derived projection*: the JSON document remains the
system of record, and the projection can always be deleted and rebuilt. A
sidecar signature file lets us skip the import when nothing changed.

Requires the optional dependency::

    pip install relate-db
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..model.graph import (
    DEFAULT_PROFILE,
    Edge,
    Graph,
    GraphProfile,
    Node,
    _clean_meta,
    _clean_tags,
    _json_safe,
)
from ..model.protocol import as_view, edge_source, edge_target, node_identifier
from .base import QueryResult, SourceError

_BATCH = 500

# Writing a node's ``updated_at`` must not invalidate the derived projection.
_VOLATILE_KEYS = frozenset({"updated_at", "modified_at", "built_at", "elapsed_ms"})

_KNOWN_NODE_KEYS = {
    "id", "kind", "label", "address", "organization", "status", "role",
    "tags", "notes", "source", "confidence", "first_seen", "last_seen",
    "last_verified", "x", "y", "meta_json",
}
_KNOWN_EDGE_KEYS = {
    "id", "source", "target", "kind", "note", "confidence", "source_note",
    "first_seen", "last_seen", "meta_json",
}


def available() -> bool:
    """Return whether the optional relate-db package is importable."""
    try:
        import relate  # noqa: F401
    except Exception:  # noqa: BLE001  # pragma: no cover - import guard
        return False
    return True


def _signature_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _signature_value(item)
            for key, item in value.items() if key not in _VOLATILE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_signature_value(item) for item in value]
    return value


def graph_signature(graph: Any) -> str:
    """A stable signature for a graph-core or legacy document.

    Volatile bookkeeping fields such as ``updated_at`` are ignored: touching a
    document without changing its graph must not rebuild the projection.
    """
    poll = graph.to_dict() if hasattr(graph, "to_dict") else as_view(graph).nodes
    payload = json.dumps(_signature_value(poll), sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identifier(value: Any, *, fallback: str, upper: bool = False) -> str:
    text = re.sub(r"[^0-9A-Za-z_]", "_", str(value or "").strip())
    text = re.sub(r"_+", "_", text).strip("_")
    if upper:
        text = text.upper()
    if not text:
        text = fallback
    if text[0].isdigit():
        text = "_" + text
    return text


def _chunks(items: list[dict[str, Any]], size: int = _BATCH) -> Iterable[list[dict[str, Any]]]:
    for index in range(0, len(items), size):
        yield items[index:index + size]


def _parse_meta(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return _clean_meta(value)
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _relate_value(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        try:
            return _json_safe(value.to_dict())
        except Exception:  # noqa: BLE001  # pragma: no cover - defensive
            return str(value)
    if isinstance(value, (list, tuple)):
        return [_relate_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _relate_value(item) for key, item in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _value_to_node(raw: Any, profile: GraphProfile) -> Node | None:
    properties = dict(getattr(raw, "properties", {}) or {})
    labels = [
        str(label) for label in (getattr(raw, "labels", ()) or ())
        if str(label) not in ("Node", "_Meta")
    ]
    kind = str(properties.get("kind") or (labels[0].lower() if labels else "node"))
    node_id = str(
        properties.get("id")
        or properties.get("element_id")
        or f"n{getattr(raw, 'id', 0)}"
    )
    meta = _parse_meta(properties.get("meta_json"))
    for key, value in properties.items():
        if key not in _KNOWN_NODE_KEYS:
            meta.setdefault(key, _relate_value(value))
    label = (
        properties.get("label")
        or properties.get("name")
        or properties.get("title")
        or node_id
    )
    return Node(
        id=node_id,
        kind=kind,
        label=str(label),
        address=str(properties.get("address") or ""),
        organization=str(properties.get("organization") or ""),
        status=str(properties.get("status") or ""),
        role=str(properties.get("role") or ""),
        tags=_clean_tags(properties.get("tags")),
        notes=str(properties.get("notes") or ""),
        source=str(properties.get("source") or ""),
        confidence=str(
            properties.get("confidence") or profile.confidence.default),
        first_seen=str(properties.get("first_seen") or ""),
        last_seen=str(
            properties.get("last_seen") or properties.get("last_verified") or ""),
        meta=meta,
        x=float(properties.get("x") or 0.0),
        y=float(properties.get("y") or 0.0),
    )


def _value_to_edge(
    raw: Any, id_map: Mapping[int, str], profile: GraphProfile
) -> Edge | None:
    properties = dict(getattr(raw, "properties", {}) or {})
    internal = getattr(raw, "id", 0)
    source = properties.get("source") or id_map.get(getattr(raw, "start_node", -1))
    target = properties.get("target") or id_map.get(getattr(raw, "end_node", -1))
    if not source or not target:
        return None
    edge_type = str(getattr(raw, "type", "") or "LINK")
    kind = str(properties.get("kind") or edge_type.replace("_", " ").lower())
    meta = _parse_meta(properties.get("meta_json"))
    for key, value in properties.items():
        if key not in _KNOWN_EDGE_KEYS:
            meta.setdefault(key, _relate_value(value))
    return Edge(
        id=str(properties.get("id") or f"r{internal}"),
        source=str(source),
        target=str(target),
        kind=kind,
        note=str(properties.get("note") or ""),
        confidence=str(
            properties.get("confidence") or profile.confidence.default),
        source_note=str(properties.get("source_note") or ""),
        first_seen=str(properties.get("first_seen") or ""),
        last_seen=str(properties.get("last_seen") or ""),
        meta=meta,
    )


def graph_from_result(raw_graph: Any, profile: GraphProfile) -> Graph | None:
    """Convert a ``relate.ResultGraph`` into a graphcore document."""
    if raw_graph is None:
        return None
    nodes: dict[str, Node] = {}
    id_map: dict[int, str] = {}
    for raw in getattr(raw_graph, "nodes", ()) or ():
        node = _value_to_node(raw, profile)
        if node is None:
            continue
        nodes[node.id] = node
        id_map[getattr(raw, "id", -1)] = node.id
    edges: list[Edge] = []
    for raw in getattr(raw_graph, "relationships", ()) or ():
        edge = _value_to_edge(raw, id_map, profile)
        if edge is not None and edge.source in nodes and edge.target in nodes:
            edges.append(edge)
    if not nodes:
        return None
    return Graph(
        name="Query result",
        description="Cypher result rendered on the shared canvas.",
        nodes=nodes,
        edges=edges,
        source_kind="relate",
        profile=profile,
    )


class RelateSource:
    """An embedded Cypher source that projects a graphcore document."""

    name = "relate"

    def __init__(
        self,
        path: Path | str,
        *,
        profile: GraphProfile | None = None,
        examples: Iterable[str] = (),
        extra_node_properties: Any = None,
    ) -> None:
        self.path = Path(path)
        self.profile = profile or DEFAULT_PROFILE
        self.examples = tuple(examples)
        self._extra_node_properties = extra_node_properties
        self._db: Any = None
        self._meta_path = Path(str(self.path) + ".meta.json")

    # -- lifecycle ------------------------------------------------------
    def _connect(self) -> Any:
        if self._db is not None:
            return self._db
        try:
            import relate
        except Exception as exc:  # pragma: no cover - import guard
            raise SourceError(
                "relate-db is not installed. Run: pip install relate-db"
            ) from exc
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = relate.connect(str(self.path))
        return self._db

    def close(self) -> None:
        if self._db is not None:
            try:
                self._db.close()
            finally:
                self._db = None

    # -- projection -----------------------------------------------------
    def ensure_projection(
        self,
        graph: Any,
        *,
        signature: str | None = None,
        force: bool = False,
    ) -> bool:
        """Build the projection when the source document changed."""
        sig = signature or graph_signature(graph)
        if not force and self._projection_matches(sig):
            return False
        self.rebuild(graph, signature=sig)
        return True

    def _projection_matches(self, signature: str) -> bool:
        if not self.path.exists() or not self._meta_path.exists():
            return False
        try:
            meta = json.loads(self._meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return meta.get("signature") == signature

    def rebuild(self, graph: Any, *, signature: str) -> None:
        self.close()
        for path in (self.path, self._meta_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise SourceError(f"Could not replace projection: {exc}") from exc
        db = self._connect()
        try:
            db.execute(
                "CREATE INDEX node_id IF NOT EXISTS FOR (n:Node) ON (n.id)")
            for key in ("kind", "address", "organization", "status"):
                db.execute(
                    f"CREATE INDEX node_{key} IF NOT EXISTS "
                    f"FOR (n:Node) ON (n.{key})")
            db.execute(
                "CREATE FULLTEXT INDEX node_search IF NOT EXISTS "
                "FOR (n:Node) ON EACH "
                "[n.label, n.name, n.address, n.organization, n.role, n.notes]")
            db.execute("CALL db.awaitIndexes(10)")
            view = as_view(graph)
            self._import_nodes(db, list(view.nodes.values()))
            self._import_edges(db, list(view.edges))
        except Exception as exc:
            self.close()
            raise SourceError(f"Could not build the query projection: {exc}") from exc
        meta = {
            "signature": signature,
            "profile": self.profile.name,
            "nodes": len(view.nodes),
            "edges": len(view.edges),
            "built_at": time.time(),
        }
        self._meta_path.write_text(
            json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")

    def _import_nodes(self, db: Any, nodes: list[Any]) -> None:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for node in nodes:
            label = _identifier(
                self.profile.kind_label(str(getattr(node, "kind", "node"))),
                fallback="Node",
            )
            grouped[label].append(self._node_row(node))
        for label, rows in grouped.items():
            token = label if label != "Node" else ""
            query = (
                "UNWIND $rows AS row CREATE (n:Node"
                + (f":{token}" if token else "")
                + ") SET n = row"
            )
            for batch in _chunks(rows):
                db.execute(query, {"rows": batch})

    def _import_edges(self, db: Any, edges: list[Any]) -> None:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in edges:
            edge_type = _identifier(edge_kind_of(edge), fallback="LINK", upper=True)
            grouped[edge_type].append(self._edge_row(edge))
        for edge_type, rows in grouped.items():
            query = (
                f"UNWIND $rows AS row "
                f"MATCH (a:Node {{id: row.source}}), (b:Node {{id: row.target}}) "
                f"CREATE (a)-[r:{edge_type}]->(b) SET r = row"
            )
            for batch in _chunks(rows):
                db.execute(query, {"rows": batch})

    def _node_row(self, node: Any) -> dict[str, Any]:
        kind = str(
            getattr(node, "kind", "") or self.profile.kinds.default or "node")
        label = str(
            getattr(node, "label", "") or getattr(node, "name", "") or "")
        row: dict[str, Any] = {
            "id": node_identifier(node),
            "kind": kind,
            "label": label,
            # A generic alias so dataset-style queries can use ``n.name``.
            "name": label,
            "x": float(getattr(node, "x", 0.0) or 0.0),
            "y": float(getattr(node, "y", 0.0) or 0.0),
        }
        if self._extra_node_properties is not None:
            extra = self._extra_node_properties(node) or {}
            for key, value in extra.items():
                if value in (None, ""):
                    continue
                if isinstance(value, (str, int, float, bool)):
                    row[str(key)] = value
                elif isinstance(value, (list, tuple)):
                    row[str(key)] = [str(item) for item in value]
                else:
                    row[str(key)] = json.dumps(_json_safe(value), sort_keys=True)
        for key in ("address", "organization", "status", "role", "notes",
                    "source", "confidence", "first_seen", "last_seen"):
            value = getattr(node, key, "")
            if value:
                row[key] = str(value)
        tags = getattr(node, "tags", None)
        if tags:
            row["tags"] = [str(tag) for tag in tags]
        try:
            port_count = int(getattr(node, "port_count", 0) or 0)
        except (TypeError, ValueError):
            port_count = 0
        if port_count:
            row["port_count"] = port_count
        meta = getattr(node, "meta", None)
        if isinstance(meta, Mapping) and meta:
            row["meta_json"] = json.dumps(_json_safe(dict(meta)), sort_keys=True)
        return row

    def _edge_row(self, edge: Any) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": str(getattr(edge, "id", "")),
            "source": edge_source(edge),
            "target": edge_target(edge),
            "kind": edge_kind_of(edge),
        }
        for key in ("note", "confidence", "source_note", "first_seen", "last_seen"):
            value = getattr(edge, key, "")
            if value:
                row[key] = str(value)
        meta = getattr(edge, "meta", None)
        if isinstance(meta, Mapping) and meta:
            row["meta_json"] = json.dumps(_json_safe(dict(meta)), sort_keys=True)
        return row

    # -- reading --------------------------------------------------------
    def load(self) -> Graph:
        db = self._connect()
        node_cursor = db.execute("MATCH (n:Node) RETURN n")
        node_cursor.fetchall()
        node_graph = node_cursor.graph()
        edge_cursor = db.execute("MATCH ()-[r]->() RETURN r")
        edge_cursor.fetchall()
        edge_graph = edge_cursor.graph()
        nodes: dict[str, Node] = {}
        id_map: dict[int, str] = {}
        for raw in list(getattr(node_graph, "nodes", ()) or ()) + list(
                getattr(edge_graph, "nodes", ()) or ()):
            node = _value_to_node(raw, self.profile)
            if node is None:
                continue
            nodes.setdefault(node.id, node)
            id_map[getattr(raw, "id", -1)] = node.id
        edges: list[Edge] = []
        for raw in getattr(edge_graph, "relationships", ()) or ():
            edge = _value_to_edge(raw, id_map, self.profile)
            if edge is not None and edge.source in nodes and edge.target in nodes:
                edges.append(edge)
        return Graph(
            name=self.path.stem,
            description="Relate projection",
            nodes=nodes,
            edges=edges,
            source_path=str(self.path),
            source_kind="relate",
            profile=self.profile,
        )

    # -- schema introspection -------------------------------------------
    def _rows(self, expression: str) -> list[dict[str, Any]]:
        db = self._connect()
        try:
            cursor = db.execute(expression)
            return [
                {str(key): _relate_value(value) for key, value in row.items()}
                for row in cursor.fetchall()
            ]
        except Exception as exc:  # pragma: no cover - engine errors vary
            raise SourceError(str(exc)) from exc

    def labels(self) -> list[str]:
        rows = self._rows("CALL db.labels() YIELD label RETURN label")
        return sorted({str(row["label"]) for row in rows if row.get("label")})

    def relationship_types(self) -> list[str]:
        rows = self._rows(
            "CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType")
        return sorted({
            str(row["relationshipType"])
            for row in rows if row.get("relationshipType")
        })

    def property_keys(self) -> list[str]:
        rows = self._rows(
            "CALL db.propertyKeys() YIELD propertyKey RETURN propertyKey")
        return sorted({str(row["propertyKey"]) for row in rows if row.get("propertyKey")})

    def indexes(self) -> list[dict[str, Any]]:
        return self._rows(
            "SHOW INDEXES YIELD name, type, labelsOrTypes, properties, state "
            "RETURN name, type, labelsOrTypes, properties, state ORDER BY name")

    def visualization(self) -> Graph | None:
        """Return a small schema graph suitable for the shared canvas."""
        db = self._connect()
        try:
            cursor = db.execute("CALL db.schema.visualization()")
            cursor.fetchall()
            raw_graph = cursor.graph()
        except Exception as exc:  # pragma: no cover - engine errors vary
            raise SourceError(str(exc)) from exc
        return graph_from_result(raw_graph, self.profile)

    def query(
        self, expression: str, params: Mapping[str, Any] | None = None
    ) -> QueryResult:
        if not expression.strip():
            raise SourceError("Enter a Cypher query first.")
        db = self._connect()
        started = time.perf_counter()
        try:
            cursor = db.execute(expression, dict(params or {}))
            rows = cursor.fetchall()
            columns = tuple(cursor.columns or ())
            raw_graph = cursor.graph()
            summary = cursor.consume()
            stats = dict(getattr(summary, "counters", None) or {})
            plan = getattr(summary, "plan", None)
        except Exception as exc:
            raise SourceError(str(exc)) from exc
        elapsed = (time.perf_counter() - started) * 1000.0
        graph = graph_from_result(raw_graph, self.profile)
        message = self._stats_message(stats, len(rows))
        return QueryResult(
            columns=columns,
            rows=[{str(key): _relate_value(value) for key, value in row.items()}
                  for row in rows],
            graph=graph,
            elapsed_ms=elapsed,
            message=message,
            plan=plan,
        )

    @staticmethod
    def _stats_message(stats: Mapping[str, Any], row_count: int) -> str:
        parts: list[str] = []
        for key, label in (
            ("nodes_created", "node"),
            ("nodes_deleted", "node"),
            ("relationships_created", "relationship"),
            ("relationships_deleted", "relationship"),
            ("properties_set", "property"),
            ("labels_added", "label"),
            ("indexes_added", "index"),
        ):
            value = int(stats.get(key) or 0)
            if value:
                parts.append(f"{value} {label}" + ("" if value == 1 else "s"))
        summary = f"{row_count} row" + ("" if row_count == 1 else "s")
        if parts:
            summary += " · " + ", ".join(parts)
        return summary


def edge_kind_of(edge: Any) -> str:
    spec = getattr(edge, "kind", None)
    if spec:
        return str(spec)
    return str(getattr(edge, "type", "connected to") or "connected to")
