"""Small constructor-injection helper shared by Qt-free and UI code."""

from __future__ import annotations

from typing import Any


def pick(value: Any, host: Any, name: str, default: Any = None) -> Any:
    """Return an injected value, falling back to one host attribute.

    Features accept optional collaborators so tests and alternate compositions
    can supply a narrow object. The fallback keeps the live window composition
    working while call sites migrate to explicit injection.
    """
    return value if value is not None else getattr(host, name, default)
