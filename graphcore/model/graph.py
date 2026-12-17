"""Generic graph document: nodes, edges, registries, and aggregates.

This module intentionally knows nothing about hosts, ASNs, people, or
organizations. Applications describe their domain with a :class:`GraphProfile`
(which kinds exist, how they are labelled, how big their cards are, and which
link kinds exist) and graphcore does the rest.

The serialized form is readable JSON with ``nodes`` and ``edges``. The
:meth:`Graph.from_dict` reader also accepts the two legacy shapes already on
disk: NetScope's ``assets``/``links`` and Mesh's ``people``/``relationships``.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1

DEFAULT_NODE_SIZE = (178.0, 68.0)
DEFAULT_GROUP_SIZE = (218.0, 88.0)


# ----------------------------------------------------------------------
# Identity helpers
# ----------------------------------------------------------------------
def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def stable_id(prefix: str, value: str) -> str:
    """Return an id that is stable across repeated imports."""
    digest = hashlib.sha1(str(value).strip().lower().encode("utf-8")).hexdigest()
    return f"{prefix}_{digest[:12]}"


# ----------------------------------------------------------------------
# Registries
# ----------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class KindSpec:
    """A class of node in the graph."""

    key: str
    label: str
    plural: str = ""
    prefix: str = "n"
    description: str = ""
    size: tuple[float, float] = DEFAULT_NODE_SIZE
    container: bool = False

    def __post_init__(self) -> None:
        if not self.plural:
            object.__setattr__(self, "plural", self.label + "s")


class KindRegistry:
    """A small, ordered set of :class:`KindSpec` values."""

    def __init__(self, specs: Iterable[KindSpec], *, default: str = "") -> None:
        ordered = list(specs)
        self._specs: dict[str, KindSpec] = {spec.key: spec for spec in ordered}
        self._order: tuple[str, ...] = tuple(spec.key for spec in ordered)
        self.default = default or (self._order[0] if self._order else "node")

    # -- lookup ---------------------------------------------------------
    def __contains__(self, key: object) -> bool:
        return key in self._specs

    def __getitem__(self, key: str) -> KindSpec:
        return self._specs[key]

    def __iter__(self) -> Iterator[KindSpec]:
        return iter(self._specs.values())

    def __len__(self) -> int:
        return len(self._specs)

    def get(self, key: str, default: KindSpec | None = None) -> KindSpec:
        if key in self._specs:
            return self._specs[key]
        if default is not None:
            return default
        if self._specs:
            return self._specs.get(self.default) or next(iter(self._specs.values()))
        # An empty registry still has a usable, self-describing fallback.
        label = self.default.replace("_", " ").title() or "Node"
        return KindSpec(self.default or "node", label)

    def normalize(self, key: object) -> str:
        text = str(key or "").strip().lower()
        return text if text in self._specs else self.default

    @property
    def keys(self) -> tuple[str, ...]:
        return self._order

    @property
    def labels(self) -> dict[str, str]:
        return {spec.key: spec.label for spec in self._specs.values()}

    @property
    def plural_labels(self) -> dict[str, str]:
        return {spec.key: spec.plural for spec in self._specs.values()}

    def size(self, key: str) -> tuple[float, float]:
        return self.get(key).size


@dataclass(frozen=True, slots=True)
class LinkKind:
    """A named, typed relationship between two nodes."""

    label: str
    category: str = "other"
    symmetric: bool = False
    description: str = ""


class LinkKindRegistry:
    """Link-kind lookup with a safe fallback."""

    def __init__(self, kinds: Iterable[LinkKind], *, default: str = "connected to") -> None:
        ordered = list(kinds)
        self._kinds: dict[str, LinkKind] = {kind.label: kind for kind in ordered}
        self._order: tuple[str, ...] = tuple(kind.label for kind in ordered)
        self.default = default if default in self._kinds else (
            self._order[0] if self._order else "connected to")

    def __contains__(self, key: object) -> bool:
        return key in self._kinds

    def __getitem__(self, key: str) -> LinkKind:
        return self._kinds[key]

    def __iter__(self) -> Iterator[LinkKind]:
        return iter(self._kinds.values())

    def __len__(self) -> int:
        return len(self._kinds)

    def get(self, key: str, default: LinkKind | None = None) -> LinkKind:
        if key in self._kinds:
            return self._kinds[key]
        if default is not None:
            return default
        if self._kinds:
            return self._kinds.get(self.default) or next(iter(self._kinds.values()))
        return LinkKind(self.default or "connected to")

    def normalize(self, key: object) -> str:
        text = str(key or "").strip()
        return text if text in self._kinds else self.default

    @property
    def labels(self) -> tuple[str, ...]:
        return self._order

    @property
    def categories(self) -> tuple[str, ...]:
        seen: list[str] = []
        for kind in self._kinds.values():
            if kind.category not in seen:
                seen.append(kind.category)
        return tuple(seen)


class ConfidenceScale:
    """A named evidence scale with a normalization rule and rank order."""

    def __init__(
        self,
        levels: Iterable[str] = ("measured", "reported", "inferred", "unverified"),
        *,
        default: str = "measured",
        labels: Mapping[str, str] | None = None,
    ) -> None:
        self.levels: tuple[str, ...] = tuple(str(level).strip().lower() for level in levels)
        self.default = (
            default if default in self.levels
            else (self.levels[-1] if self.levels else "")
        )
        self.labels = dict(labels or {level: level.title() for level in self.levels})

    @property
    def rank(self) -> dict[str, int]:
        return {level: index for index, level in enumerate(self.levels)}

    def normalize(self, value: Any) -> str:
        text = str(value or "").strip().lower()
        return text if text in self.levels else self.default


# ----------------------------------------------------------------------
# Default profile
# ----------------------------------------------------------------------
DEFAULT_KINDS = KindRegistry((
    KindSpec("node", "Node", "Nodes", "n"),
    KindSpec("group", "Group", "Groups", "g", container=True, size=DEFAULT_GROUP_SIZE),
), default="node")

DEFAULT_LINK_KINDS = LinkKindRegistry((
    LinkKind("contains", "structure", description="One node contains another."),
    LinkKind("announced by", "structure", description="A group is announced by another."),
    LinkKind("member of", "membership", description="A node belongs to a group."),
    LinkKind("resolves to", "identity", description="A name resolves to a node."),
    LinkKind("routes via", "route", description="Traffic reaches a node through another."),
    LinkKind("connected to", "other", symmetric=True, description="A general association."),
), default="connected to")

DEFAULT_CATEGORIES: tuple[str, ...] = (
    "structure", "membership", "identity", "route", "other",
)


@dataclass(frozen=True, slots=True)
class GraphProfile:
    """Everything graphcore needs to know about one application's domain."""

    name: str = "graph"
    kinds: KindRegistry = field(default_factory=lambda: DEFAULT_KINDS)
    link_kinds: LinkKindRegistry = field(default_factory=lambda: DEFAULT_LINK_KINDS)
    confidence: ConfidenceScale = field(default_factory=ConfidenceScale)
    categories: tuple[str, ...] = DEFAULT_CATEGORIES

    def node_size(self, kind: str) -> tuple[float, float]:
        return self.kinds.size(kind)

    def kind_label(self, kind: str) -> str:
        return self.kinds.get(kind).label

    def category_rank(self) -> dict[str, int]:
        return {category: index for index, category in enumerate(self.categories)}

    def confidence_rank(self) -> dict[str, int]:
        return self.confidence.rank


DEFAULT_PROFILE = GraphProfile()


# ----------------------------------------------------------------------
# Nodes and edges
# ----------------------------------------------------------------------
@dataclass(slots=True)
class Node:
    """One node in the graph, whatever its domain kind."""

    id: str
    kind: str = "node"
    label: str = ""
    address: str = ""
    organization: str = ""
    status: str = ""
    role: str = ""
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    source: str = ""
    confidence: str = "measured"
    first_seen: str = ""
    last_seen: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    updated_at: float = field(default_factory=time.time)

    # -- display helpers ------------------------------------------------
    @property
    def display_name(self) -> str:
        return self.label.strip() or self.address.strip() or "Unnamed node"

    @property
    def initials(self) -> str:
        parts = [part for part in self.display_name.replace("-", " ").split() if part]
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    @property
    def port_count(self) -> int:
        ports = self.meta.get("ports") if isinstance(self.meta, dict) else None
        return len(ports) if isinstance(ports, list) else 0

    @property
    def status_tone(self) -> str:
        text = self.status.strip().lower()
        if text in {"alive", "reachable", "measured", "confirmed", "active"}:
            return "ok"
        if text in {"no_response", "unresolved", "unverified", "inferred", "stale"}:
            return "warn"
        if text in {"blocked", "error", "expired", "conflict"}:
            return "danger"
        return "muted"

    def matches(self, query: str) -> bool:
        needle = query.strip().lower()
        if not needle:
            return True
        metadata = " ".join(str(value) for value in _flatten_values(self.meta)).lower()
        haystack = " ".join((
            self.label, self.address, self.organization, self.status,
            self.role, self.source, *self.tags, self.notes, metadata,
        )).lower()
        return needle in haystack

    # -- serialization --------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "address": self.address,
            "organization": self.organization,
            "status": self.status,
            "role": self.role,
            "tags": list(self.tags),
            "notes": self.notes,
            "source": self.source,
            "confidence": self.confidence,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "meta": _json_safe(self.meta),
            "x": self.x,
            "y": self.y,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], *, profile: GraphProfile | None = None) -> Node:
        spec_profile = profile or DEFAULT_PROFILE
        kind = _infer_kind(raw, spec_profile)
        meta = _clean_meta(raw.get("meta"))
        # Mesh stores some first-class details in dedicated keys; keep them
        # without losing them when a document is read into the generic model.
        for key in ("age", "location", "assets", "influence", "citations"):
            if key in raw and key not in meta and raw[key] not in (None, ""):
                meta[key] = _json_safe(raw[key])
        return cls(
            id=str(raw.get("id") or new_id(spec_profile.kinds.get(kind).prefix)),
            kind=kind,
            label=str(raw.get("label") or raw.get("name") or "Unnamed node"),
            address=str(raw.get("address") or ""),
            organization=str(raw.get("organization") or ""),
            status=str(raw.get("status") or ""),
            role=str(raw.get("role") or ""),
            tags=_clean_tags(raw.get("tags")),
            notes=str(raw.get("notes") or ""),
            source=str(raw.get("source") or ""),
            confidence=spec_profile.confidence.normalize(raw.get("confidence")),
            first_seen=str(raw.get("first_seen") or ""),
            last_seen=str(raw.get("last_seen") or raw.get("last_verified") or ""),
            meta=meta,
            x=float(raw.get("x") or 0.0),
            y=float(raw.get("y") or 0.0),
            updated_at=float(raw.get("updated_at") or time.time()),
        )


@dataclass(slots=True)
class Edge:
    """A typed, possibly directed edge between two nodes."""

    id: str
    source: str
    target: str
    kind: str = "connected to"
    note: str = ""
    confidence: str = "measured"
    source_note: str = ""
    first_seen: str = ""
    last_seen: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)

    def involves(self, node_id: str) -> bool:
        return node_id in (self.source, self.target)

    def other(self, node_id: str) -> str:
        return self.target if self.source == node_id else self.source

    @property
    def period(self) -> str:
        if self.first_seen and self.last_seen:
            if self.first_seen == self.last_seen:
                return self.first_seen
            return f"{self.first_seen} – {self.last_seen}"
        if self.first_seen:
            return f"from {self.first_seen}"
        if self.last_seen:
            return f"until {self.last_seen}"
        return ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "target": self.target,
            "kind": self.kind,
            "note": self.note,
            "confidence": self.confidence,
            "source_note": self.source_note,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "meta": _json_safe(self.meta),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], *, profile: GraphProfile | None = None) -> Edge:
        spec_profile = profile or DEFAULT_PROFILE
        meta = _clean_meta(raw.get("meta"))
        for key in ("start_year", "end_year", "citations", "last_verified"):
            if key in raw and key not in meta and raw[key] not in (None, ""):
                meta[key] = _json_safe(raw[key])
        return cls(
            id=str(raw.get("id") or new_id("e")),
            source=str(raw.get("source") or ""),
            target=str(raw.get("target") or ""),
            kind=spec_profile.link_kinds.normalize(raw.get("kind")),
            note=str(raw.get("note") or ""),
            confidence=spec_profile.confidence.normalize(raw.get("confidence")),
            source_note=str(raw.get("source_note") or ""),
            first_seen=str(raw.get("first_seen") or ""),
            last_seen=str(raw.get("last_seen") or ""),
            meta=meta,
            updated_at=float(raw.get("updated_at") or time.time()),
        )


# ----------------------------------------------------------------------
# Graph document
# ----------------------------------------------------------------------
@dataclass(slots=True)
class Graph:
    """A complete graph document plus the indexes used by the UI."""

    name: str = "Untitled graph"
    description: str = ""
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    source_path: str = ""
    source_hash: str = ""
    source_kind: str = "manual"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    schema: int = SCHEMA_VERSION
    profile: GraphProfile = field(default_factory=lambda: DEFAULT_PROFILE)
    _edge_index: set[tuple[str, str, str]] = field(
        default_factory=set, repr=False, compare=False)
    _adjacency: dict[str, set[str]] | None = field(
        default=None, repr=False, compare=False)
    _mutations: int = field(default=0, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._rebuild_index()

    # -- indexes --------------------------------------------------------
    def _edge_key(self, source: str, target: str, kind: str) -> tuple[str, str, str]:
        spec = self.profile.link_kinds.get(kind)
        if spec.symmetric:
            left, right = sorted((source, target))
            return (left, right, kind)
        return (source, target, kind)

    def _rebuild_index(self) -> None:
        self._edge_index = {
            self._edge_key(edge.source, edge.target, edge.kind) for edge in self.edges
        }
        self._invalidate()

    def _invalidate(self) -> None:
        self._adjacency = None
        self._mutations += 1

    def touch(self) -> None:
        self.updated_at = time.time()

    # -- nodes ----------------------------------------------------------
    def add_node(self, kind: str, label: str = "", **fields: Any) -> Node:
        kind = self.profile.kinds.normalize(kind)
        node_id = str(fields.pop("id", "") or new_id(self.profile.kinds.get(kind).prefix))
        node = Node(
            id=node_id,
            kind=kind,
            label=str(label or fields.get("address") or "Unnamed node").strip(),
            address=str(fields.get("address") or "").strip(),
            organization=str(fields.get("organization") or "").strip(),
            status=str(fields.get("status") or "").strip(),
            role=str(fields.get("role") or "").strip(),
            tags=_clean_tags(fields.get("tags")),
            notes=str(fields.get("notes") or "").strip(),
            source=str(fields.get("source") or "").strip(),
            confidence=self.profile.confidence.normalize(fields.get("confidence")),
            first_seen=str(fields.get("first_seen") or "").strip(),
            last_seen=str(fields.get("last_seen") or "").strip(),
            meta=_clean_meta(fields.get("meta")),
            x=float(fields.get("x") or 0.0),
            y=float(fields.get("y") or 0.0),
        )
        self.nodes[node.id] = node
        self._invalidate()
        self.touch()
        return node

    def update_node(self, node_id: str, **changes: Any) -> Node | None:
        node = self.nodes.get(node_id)
        if node is None:
            return None
        for key in ("label", "address", "organization", "status", "role", "notes",
                    "source", "first_seen", "last_seen"):
            if key in changes:
                value = str(changes.get(key) or "").strip()
                if key == "label":
                    value = value or node.address or "Unnamed node"
                setattr(node, key, value)
        if "kind" in changes:
            node.kind = self.profile.kinds.normalize(changes.get("kind"))
        if "confidence" in changes:
            node.confidence = self.profile.confidence.normalize(changes.get("confidence"))
        if "tags" in changes:
            node.tags = _clean_tags(changes.get("tags"))
        if "meta" in changes:
            node.meta = _clean_meta(changes.get("meta"))
        if "x" in changes:
            node.x = float(changes.get("x") or 0.0)
        if "y" in changes:
            node.y = float(changes.get("y") or 0.0)
        node.updated_at = time.time()
        self.touch()
        return node

    def move_node(self, node_id: str, x: float, y: float) -> None:
        node = self.nodes.get(node_id)
        if node is None:
            return
        if abs(node.x - x) < 0.01 and abs(node.y - y) < 0.01:
            return
        node.x, node.y = float(x), float(y)
        node.updated_at = time.time()
        self.touch()

    def delete_node(self, node_id: str) -> bool:
        if node_id not in self.nodes:
            return False
        del self.nodes[node_id]
        self.edges = [
            edge for edge in self.edges if node_id not in (edge.source, edge.target)
        ]
        self._rebuild_index()
        self.touch()
        return True

    def node(self, node_id: str) -> Node | None:
        return self.nodes.get(node_id)

    def nodes_of_kind(self, kind: str) -> list[Node]:
        return [node for node in self.nodes.values() if node.kind == kind]

    # -- edges ----------------------------------------------------------
    def add_edge(
        self,
        source: str,
        target: str,
        kind: str = "connected to",
        note: str = "",
        *,
        confidence: str = "measured",
        source_note: str = "",
        first_seen: str = "",
        last_seen: str = "",
        meta: Mapping[str, Any] | None = None,
        edge_id: str = "",
    ) -> Edge:
        if source not in self.nodes or target not in self.nodes:
            raise ValueError("Both nodes must exist before they can be linked.")
        if source == target:
            raise ValueError("A node cannot be linked to itself.")
        kind = self.profile.link_kinds.normalize(kind)
        key = self._edge_key(source, target, kind)
        if key in self._edge_index:
            raise ValueError("That edge already exists.")
        edge = Edge(
            id=edge_id or new_id("e"),
            source=source,
            target=target,
            kind=kind,
            note=note.strip(),
            confidence=self.profile.confidence.normalize(confidence),
            source_note=source_note.strip(),
            first_seen=first_seen.strip(),
            last_seen=last_seen.strip(),
            meta=_clean_meta(meta),
        )
        self.edges.append(edge)
        self._edge_index.add(key)
        self._invalidate()
        self.touch()
        return edge

    def update_edge(self, edge_id: str, **changes: Any) -> Edge | None:
        edge = next((item for item in self.edges if item.id == edge_id), None)
        if edge is None:
            return None
        target = edge.target
        if "target" in changes:
            candidate = str(changes.get("target") or "")
            if candidate in self.nodes and candidate != edge.source:
                target = candidate
        kind = edge.kind
        if "kind" in changes:
            kind = self.profile.link_kinds.normalize(changes.get("kind"))
        old_key = self._edge_key(edge.source, edge.target, edge.kind)
        new_key = self._edge_key(edge.source, target, kind)
        if new_key != old_key and new_key in self._edge_index:
            raise ValueError("That edge already exists.")
        edge.target = target
        edge.kind = kind
        if new_key != old_key:
            self._edge_index.discard(old_key)
            self._edge_index.add(new_key)
        for key in ("note", "source_note", "first_seen", "last_seen"):
            if key in changes:
                setattr(edge, key, str(changes.get(key) or "").strip())
        if "confidence" in changes:
            edge.confidence = self.profile.confidence.normalize(changes.get("confidence"))
        if "meta" in changes:
            edge.meta = _clean_meta(changes.get("meta"))
        edge.updated_at = time.time()
        self._invalidate()
        self.touch()
        return edge

    def delete_edge(self, edge_id: str) -> bool:
        before = len(self.edges)
        removed = [edge for edge in self.edges if edge.id == edge_id]
        self.edges = [edge for edge in self.edges if edge.id != edge_id]
        if len(self.edges) != before:
            for edge in removed:
                self._edge_index.discard(self._edge_key(edge.source, edge.target, edge.kind))
            self._invalidate()
            self.touch()
            return True
        return False

    def edge(self, edge_id: str) -> Edge | None:
        return next((item for item in self.edges if item.id == edge_id), None)

    def edges_for(self, node_id: str) -> list[Edge]:
        return [edge for edge in self.edges if edge.involves(node_id)]

    def connections_for(self, node_id: str) -> list[Edge]:
        category_rank = self.profile.category_rank()

        def sort_key(edge: Edge) -> tuple[int, str, str]:
            other = self.nodes.get(edge.other(node_id))
            return (
                category_rank.get(self.profile.link_kinds.get(edge.kind).category, 99),
                other.display_name.lower() if other else "~",
                edge.kind,
            )

        return sorted(self.edges_for(node_id), key=sort_key)

    # -- graph-wide views ------------------------------------------------
    def adjacency(self) -> dict[str, set[str]]:
        if self._adjacency is not None:
            return self._adjacency
        adjacency: dict[str, set[str]] = {node_id: set() for node_id in self.nodes}
        for edge in self.edges:
            if edge.source in adjacency and edge.target in adjacency:
                adjacency[edge.source].add(edge.target)
                adjacency[edge.target].add(edge.source)
        self._adjacency = adjacency
        return adjacency

    def neighbors(self, node_id: str) -> set[str]:
        return set(self.adjacency().get(node_id, ()))

    def degree(self, node_id: str) -> int:
        return len(self.edges_for(node_id))

    def degree_map(self) -> dict[str, int]:
        degrees = {node_id: 0 for node_id in self.nodes}
        for edge in self.edges:
            if edge.source in degrees:
                degrees[edge.source] += 1
            if edge.target in degrees:
                degrees[edge.target] += 1
        return degrees

    def kind_counts(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for node in self.nodes.values():
            counts[node.kind] = counts.get(node.kind, 0) + 1
        return [(kind, counts[kind]) for kind in self.profile.kinds.keys if counts.get(kind)]

    def link_kind_counts(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for edge in self.edges:
            counts[edge.kind] = counts.get(edge.kind, 0) + 1
        rank = self.profile.category_rank()

        def sort_key(item: tuple[str, int]) -> tuple[int, int, str]:
            kind = self.profile.link_kinds.get(item[0])
            return (rank.get(kind.category, 99), -item[1], item[0])

        return sorted(counts.items(), key=sort_key)

    def category_counts(self) -> list[tuple[str, int]]:
        counts = {category: 0 for category in self.profile.categories}
        for edge in self.edges:
            category = self.profile.link_kinds.get(edge.kind).category
            counts[category] = counts.get(category, 0) + 1
        return [(category, counts[category]) for category in self.profile.categories]

    def confidence_counts(self) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for edge in self.edges:
            counts[edge.confidence] = counts.get(edge.confidence, 0) + 1
        return [(level, counts.get(level, 0)) for level in self.profile.confidence.levels]

    def most_connected(self, limit: int = 10) -> list[tuple[Node, int]]:
        degrees = self.degree_map()
        ranked = [(node, degrees.get(node.id, 0)) for node in self.nodes.values()]
        ranked.sort(key=lambda item: (
            -item[1],
            self.profile.kinds.get(item[0].kind).container,
            item[0].display_name.lower(),
        ))
        return ranked[:limit]

    def stats(self) -> dict[str, float | int]:
        node_count = len(self.nodes)
        edge_count = len(self.edges)
        degrees = self.degree_map()
        connected = sum(1 for value in degrees.values() if value)
        total_degree = sum(degrees.values())
        possible = node_count * (node_count - 1) / 2 if node_count > 1 else 0
        return {
            "nodes": node_count,
            "edges": edge_count,
            "connected_nodes": connected,
            "isolated": node_count - connected,
            "average_degree": (total_degree / node_count) if node_count else 0.0,
            "density": (edge_count / possible * 100) if possible else 0.0,
        }

    def evidence_summary(self) -> dict[str, int]:
        counts = {level: 0 for level in self.profile.confidence.levels}
        for edge in self.edges:
            counts[edge.confidence] = counts.get(edge.confidence, 0) + 1
        return {
            **counts,
            "sourced_edges": sum(1 for edge in self.edges if edge.source_note),
            "sourced_nodes": sum(1 for node in self.nodes.values() if node.source),
        }

    def subgraph(self, node_ids: Iterable[str], *, name: str = "") -> Graph:
        """Return a copy containing only the given nodes and their internal edges."""
        wanted = set(node_ids)
        graph = Graph(
            name=name or self.name,
            description=self.description,
            source_path=self.source_path,
            source_hash=self.source_hash,
            source_kind=self.source_kind,
            profile=self.profile,
        )
        for node_id in wanted:
            node = self.nodes.get(node_id)
            if node is not None:
                graph.nodes[node_id] = Node.from_dict(node.to_dict(), profile=self.profile)
        for edge in self.edges:
            if edge.source in wanted and edge.target in wanted:
                graph.edges.append(Edge.from_dict(edge.to_dict(), profile=self.profile))
        graph._rebuild_index()
        return graph

    # -- serialization ---------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "profile": self.profile.name,
            "name": self.name,
            "description": self.description,
            "source_path": self.source_path,
            "source_hash": self.source_hash,
            "source_kind": self.source_kind,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "nodes": [node.to_dict() for node in self.nodes.values()],
            "edges": [edge.to_dict() for edge in self.edges],
        }

    @classmethod
    def from_dict(
        cls,
        raw: Mapping[str, Any],
        *,
        profile: GraphProfile | None = None,
    ) -> Graph:
        """Read graphcore JSON, NetScope ``assets``/``links``, or Mesh ``people``/``relationships``."""
        if not isinstance(raw, Mapping):
            raise TypeError("Graph document must contain a JSON object.")
        spec_profile = profile or DEFAULT_PROFILE
        nodes: dict[str, Node] = {}
        for item in _first_list(raw, ("nodes", "assets", "people")):
            if not isinstance(item, Mapping):
                continue
            node = Node.from_dict(item, profile=spec_profile)
            nodes[node.id] = node
        edges: list[Edge] = []
        for item in _first_list(raw, ("edges", "links", "relationships")):
            if not isinstance(item, Mapping):
                continue
            edge = Edge.from_dict(item, profile=spec_profile)
            if edge.source in nodes and edge.target in nodes and edge.source != edge.target:
                edges.append(edge)
        return cls(
            name=str(raw.get("name") or "Untitled graph"),
            description=str(raw.get("description") or ""),
            nodes=nodes,
            edges=edges,
            source_path=str(raw.get("source_path") or ""),
            source_hash=str(raw.get("source_hash") or ""),
            source_kind=str(raw.get("source_kind") or "manual"),
            created_at=float(raw.get("created_at") or time.time()),
            updated_at=float(raw.get("updated_at") or time.time()),
            schema=int(raw.get("schema") or SCHEMA_VERSION),
            profile=spec_profile,
        )


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _first_list(raw: Mapping[str, Any], keys: tuple[str, ...]) -> list[Any]:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, list):
            return value
    return []


def _infer_kind(raw: Mapping[str, Any], profile: GraphProfile) -> str:
    if raw.get("kind"):
        return profile.kinds.normalize(raw.get("kind"))
    if raw.get("name") and not raw.get("label"):
        if "person" in profile.kinds:
            return "person"
        if "organization" in profile.kinds and not raw.get("organization"):
            return "organization"
    return profile.kinds.default


def _clean_tags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts: Iterable[Any] = value.replace(";", ",").split(",")
    else:
        parts = value
    seen: list[str] = []
    for part in parts:
        tag = str(part).strip()
        if tag and tag.lower() not in {item.lower() for item in seen}:
            seen.append(tag)
    return seen


def _clean_meta(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    cleaned = _json_safe(dict(value))
    return cleaned if isinstance(cleaned, dict) else {}


def _json_safe(value: Any) -> Any:
    """Convert arbitrary values into JSON-safe primitives."""
    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return {}


def _flatten_values(value: Any) -> Iterable[Any]:
    if isinstance(value, Mapping):
        for item in value.values():
            yield from _flatten_values(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _flatten_values(item)
    elif value is not None:
        yield value
