"""Selection rules for the transcript's pinned action header.

The pinned header is a ghost of an expanded row's own header. It appears once
that header has scrolled out of the viewport but the row's body still crosses
the top edge, so a long block can be collapsed without scrolling back.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PinnedCandidate:
    """One expanded row that can own the pinned header."""

    index: int
    header_bottom: int
    body_bottom: int
    depth: int


def _coordinate(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return None


def pinned_candidate(
        rows: list[Mapping], viewport_top: int,
        *, linger: int = 0) -> PinnedCandidate | None:
    """Return the row that should own the pinned header, or ``None``.

    ``rows`` are mappings with ``header_bottom`` and ``body_bottom``
    coordinates in viewport space plus an integer ``depth``. A row qualifies
    when its header is fully above ``viewport_top`` and its body still crosses
    that edge. Nested rows are ranked by depth so the outermost expanded
    container wins: collapsing it puts the whole block away in one click.

    ``linger`` widens both edges by the same amount. The chat page passes a
    couple of pixels once a row is already pinned, so a trackpad nudge cannot
    blink the ghost off and straight back on.
    """
    linger = max(0, int(linger))
    header_limit = viewport_top + linger
    body_limit = viewport_top - linger
    best = None
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            continue
        header_bottom = _coordinate(row.get("header_bottom"))
        body_bottom = _coordinate(row.get("body_bottom"))
        if header_bottom is None or body_bottom is None:
            continue
        if header_bottom > header_limit or body_bottom <= body_limit:
            continue
        depth = _coordinate(row.get("depth"))
        depth = 0 if depth is None else depth
        if best is None or depth < best.depth:
            best = PinnedCandidate(index, header_bottom, body_bottom, depth)
    return best
