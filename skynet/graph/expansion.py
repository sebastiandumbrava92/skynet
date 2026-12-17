"""Expansion state rules for action-group nodes.

A group shows its member rows only when the user explicitly expands it.
Manual state is stored separately so changing semantic depth does not discard
the reader's choice.
"""

from __future__ import annotations


def group_expanded(meta) -> bool:
    """Return whether an action group should show its member rows."""
    if not isinstance(meta, dict):
        return False
    return bool(meta.get("manual_expanded"))
