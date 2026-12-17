"""Load built-in theme variants from declarative JSON palette definitions."""

from __future__ import annotations

import json
from importlib import resources

from .data import THEMES, _variant


def _load_variants() -> None:
    raw = resources.files(__package__).joinpath("palettes.json").read_text(encoding="utf-8")
    definitions = json.loads(raw)
    for name, spec in definitions.items():
        THEMES[name] = _variant(spec["base"], **spec["tokens"])


_load_variants()
