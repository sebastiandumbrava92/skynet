"""Frontend seams shared by Mesh and NetScope.

Qt-backed members are resolved lazily. Importing this package — or the Qt-free
``presenter`` seam — must not pull in PySide6, so model-only and headless
consumers work without the ``ui`` extra.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = [
    "BasePresenter",
    "CanvasConfig",
    "CanvasTheme",
    "CardContent",
    "CardPresenter",
    "DefaultPresenter",
    "EdgeItem",
    "GraphCanvas",
    "GraphStyle",
    "NodeItem",
    "QueryPanel",
    "ThemeManager",
    "ThemeSpec",
    "clear_font_caches",
]

_LAZY_MEMBERS: dict[str, str] = {
    "BasePresenter": "presenter",
    "CanvasConfig": "canvas",
    "CanvasTheme": "canvas",
    "CardContent": "presenter",
    "CardPresenter": "presenter",
    "DefaultPresenter": "presenter",
    "EdgeItem": "canvas",
    "GraphCanvas": "canvas",
    "GraphStyle": "theme",
    "NodeItem": "canvas",
    "QueryPanel": "query",
    "ThemeManager": "theme",
    "ThemeSpec": "theme",
    "clear_font_caches": "canvas",
}


def __getattr__(name: str) -> Any:
    module_name = _LAZY_MEMBERS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{module_name}", __name__), name)
    globals()[name] = value  # avoid repeating the import on later access
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
