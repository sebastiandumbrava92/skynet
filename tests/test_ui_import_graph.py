"""The UI package graph is acyclic and shared is a leaf."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "skynet" / "ui"


def _top(path: Path) -> str:
    parts = path.relative_to(ROOT).parts
    return parts[0] if len(parts) > 1 else "__root__"


def _runtime_edges():
    edges = defaultdict(set)
    for path in ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        source = _top(path)
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom):
                continue
            if not node.module or not node.module.startswith("skynet.ui."):
                continue
            target = node.module.split(".")[2]
            if target != source:
                edges[source].add(target)
    return edges


def _cycles(edges):
    index = {}
    low = {}
    stack = []
    on_stack = set()
    components = []
    counter = [0]

    def visit(vertex):
        index[vertex] = low[vertex] = counter[0]
        counter[0] += 1
        stack.append(vertex)
        on_stack.add(vertex)
        for neighbor in edges[vertex]:
            if neighbor not in index:
                visit(neighbor)
                low[vertex] = min(low[vertex], low[neighbor])
            elif neighbor in on_stack:
                low[vertex] = min(low[vertex], index[neighbor])
        if low[vertex] == index[vertex]:
            component = []
            while True:
                item = stack.pop()
                on_stack.discard(item)
                component.append(item)
                if item == vertex:
                    break
            components.append(component)

    for vertex in list(edges):
        if vertex not in index:
            visit(vertex)
    return [component for component in components if len(component) > 1]


@pytest.mark.slow
def test_ui_runtime_graph_is_acyclic():
    edges = _runtime_edges()
    assert _cycles(edges) == []


@pytest.mark.slow
def test_shared_has_no_feature_imports():
    edges = _runtime_edges()
    assert edges["shared"] == set()
