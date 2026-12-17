"""The checked core keeps a measurable public return-annotation baseline."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "skynet"
PACKAGES = ("domain", "settings", "storage", "chat", "providers")
FLOOR = 0.35


def _public_functions():
    for package in PACKAGES:
        for path in (ROOT / package).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and not node.name.startswith("_")):
                    yield node


@pytest.mark.slow
def test_public_return_annotation_baseline():
    functions = list(_public_functions())
    annotated = sum(function.returns is not None for function in functions)
    assert functions
    assert annotated / len(functions) >= FLOOR


def test_checked_packages_are_listed_in_mypy():
    from pathlib import Path as _Path

    config = (_Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(
        encoding="utf-8")
    for package in PACKAGES:
        assert (f'"skynet/{package}"' in config
                or f'"skynet/{package}/' in config)
