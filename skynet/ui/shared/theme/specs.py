"""Explicit theme registry assembled from the built-in palette modules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from . import data
from . import variants as _theme_variants  # noqa: F401


@dataclass(frozen=True, slots=True)
class ThemeSpec:
    """Color-only theme definition: palette overrides."""

    id: str
    overrides: Mapping[str, str]


def _build_specs():
    return {
        theme_id: ThemeSpec(
            id=theme_id,
            overrides=dict(palette),
        )
        for theme_id, palette in data.THEMES.items()
    }


SPECS = _build_specs()
THEMES = {theme_id: dict(spec.overrides) for theme_id, spec in SPECS.items()}
