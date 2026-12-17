"""Shape-preserving helpers shared by the domain codecs.

The application still persists and exchanges the pre-refactor JSON shape. These
helpers let typed records keep every unknown key so adopting a model at one
boundary cannot silently drop forward-compatible data.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import fields
from typing import Any


def split_known(data: dict, names: set[str]) -> tuple[dict, dict]:
    """Split a mapping into known fields and untouched extra keys."""

    source = data if isinstance(data, dict) else {}
    known = {key: value for key, value in source.items() if key in names}
    extra = {
        key: deepcopy(value)
        for key, value in source.items()
        if key not in names
    }
    return known, extra


def record_to_dict(record, converters: dict[str, Any] | None = None) -> dict:
    """Serialize a record, emitting only fields present in the source."""

    converters = converters or {}
    out = deepcopy(record.extra)
    skip = {"extra", "_present"}
    for item in fields(record):
        if item.name in skip or (record._present is not None and item.name not in record._present):
            continue
        value = getattr(record, item.name)
        converter = converters.get(item.name)
        if converter is not None:
            if isinstance(value, list):
                value = [converter(entry) for entry in value]
            elif value is not None:
                value = converter(value)
        out[item.name] = deepcopy(value)
    return out


def known_field_names(cls) -> set[str]:
    return {
        item.name for item in fields(cls)
        if item.name not in {"extra", "_present"}
    }
