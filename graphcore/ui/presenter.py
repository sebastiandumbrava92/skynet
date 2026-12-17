"""Presentation seam between a graph node and a Qt card.

The two applications render different cards from the same geometry. NetScope
shows an address, a status tone, and a port count; Mesh shows a role, an
organization, and an influence score. The canvas should not know either. It
asks a :class:`CardPresenter` for the visible content and geometry it needs,
and the application supplies the domain logic.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from ..model.protocol import node_kind, node_label


@dataclass(frozen=True, slots=True)
class CardContent:
    """Everything a card needs to paint, independent of the domain."""

    title: str
    subtitle: str = ""
    meta: str = ""
    footer: str = ""
    initials: str = ""
    tile: str = ""
    accent: str = ""
    # Optional semantic outline for live/failed/waiting states. Empty keeps the
    # neutral card border; the accent above can still carry the status hue.
    status_color: str = ""
    badge: str = ""
    layout: str = "tile"  # "tile" (NetScope) or "avatar" (Mesh)
    title_size: int = 12
    subtitle_size: int = 9
    meta_size: int = 9
    initials_size: int = 10
    details: tuple[str, ...] = ()


@runtime_checkable
class CardPresenter(Protocol):
    """Domain adapter used by the generic canvas."""

    def card(self, node: Any, *, degree: int = 0, graph: Any = None) -> CardContent:
        """Return the visible content for one node."""

    def size(self, node: Any) -> tuple[float, float]:
        """Return the card size in scene units."""

    def matches(self, node: Any, query: str) -> bool:
        """Return whether a node matches a search query."""

    def tooltip(self, node: Any) -> str:
        """Return the node tooltip."""


class BasePresenter:
    """Default implementation; applications override what they need."""

    def __init__(
        self,
        accents: Mapping[str, str] | None = None,
        *,
        sizes: Mapping[str, tuple[float, float]] | None = None,
        default_size: tuple[float, float] = (178.0, 68.0),
        families: tuple[str, ...] = (),
    ) -> None:
        self.accents = dict(accents or {})
        self.sizes = dict(sizes or {})
        self.default_size = default_size
        self.families = families

    def size(self, node: Any) -> tuple[float, float]:
        return self.sizes.get(node_kind(node), self.default_size)

    def matches(self, node: Any, query: str) -> bool:
        matcher = getattr(node, "matches", None)
        if callable(matcher):
            return bool(matcher(query))
        needle = query.strip().lower()
        if not needle:
            return True
        node_label_text = node_label(node).lower()
        return needle in node_label_text

    def tooltip(self, node: Any) -> str:
        kind = node_kind(node)
        detail = (
            str(getattr(node, "address", "") or "")
            or str(getattr(node, "organization", "") or "")
            or str(getattr(node, "role", "") or "")
        )
        return (
            f"{node_label(node)} · {kind.title()}\n"
            f"{detail}\n"
            "Click to inspect · double-click to edit"
        )

    def card(self, node: Any, *, degree: int = 0, graph: Any = None) -> CardContent:
        kind = node_kind(node)
        title = node_label(node)
        subtitle = (
            str(getattr(node, "address", "") or "")
            or str(getattr(node, "organization", "") or "")
            or str(getattr(node, "role", "") or "")
        )
        parts: list[str] = []
        status = str(getattr(node, "status", "") or "").strip()
        if status:
            parts.append(status)
        port_count = int(getattr(node, "port_count", 0) or 0)
        if port_count:
            parts.append(f"{port_count} port" + ("" if port_count == 1 else "s"))
        if degree:
            parts.append(f"{degree} link" + ("" if degree == 1 else "s"))
        initials = str(getattr(node, "initials", "") or "")
        return CardContent(
            title=title,
            subtitle=subtitle,
            footer=" · ".join(parts),
            initials=initials,
            tile=kind.upper()[:3],
            accent=self.accents.get(kind, ""),
            badge=kind,
        )


class DefaultPresenter(BasePresenter):
    """Concrete default; kept for compatibility with earlier graphcore users."""
