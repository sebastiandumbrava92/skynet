"""Structural guardrails for conversation ownership and the save command."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "skynet"
APP = ROOT / "app"
STORAGE = ROOT / "storage"


def _python_files():
    return sorted(ROOT.rglob("*.py"))


def _outside_storage(path: Path) -> bool:
    return STORAGE not in path.parents


@pytest.mark.slow
def test_conversation_fields_are_only_assigned_by_storage():
    offenders = []
    for path in _python_files():
        if not _outside_storage(path):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if (isinstance(target, ast.Subscript)
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "chat"):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "direct chat assignments: " + ", ".join(offenders)


@pytest.mark.slow
def test_conversation_fields_are_only_popped_by_storage():
    offenders = []
    for path in _python_files():
        if not _outside_storage(path):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "pop"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "chat"):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "direct chat pops: " + ", ".join(offenders)


@pytest.mark.slow
def test_dirty_tracking_is_internal_to_the_repository():
    offenders = []
    for path in _python_files():
        if not _outside_storage(path):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "mark_dirty"):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "external dirty markers: " + ", ".join(offenders)


@pytest.mark.slow
def test_features_do_not_getattr_private_host_state():
    offenders = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "getattr"):
                continue
            if len(node.args) < 2 or not isinstance(node.args[1], ast.Constant):
                continue
            receiver = node.args[0]
            private = node.args[1].value
            is_host = (
                (isinstance(receiver, ast.Name) and receiver.id == "host")
                or (isinstance(receiver, ast.Attribute)
                    and receiver.attr in {"host", "_host"})
            )
            if is_host and isinstance(private, str) and private.startswith("_"):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "private host getattr: " + ", ".join(offenders)


def test_blanket_exception_handlers_are_documented_boundaries():
    offenders = []
    for path in _python_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "except Exception" not in line:
                continue
            if "noqa" not in line and "boundary" not in line:
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert not offenders, "undocumented blanket exceptions: " + ", ".join(offenders)


@pytest.mark.slow
def test_raw_threads_are_confined_to_documented_helpers():
    allowed = {
        ROOT / "platform" / "tasks.py",
        APP / "save_coordinator.py",
        ROOT / "tools" / "runtime.py",
    }
    offenders = []
    for path in _python_files():
        if path in allowed:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "Thread"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "threading"):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "raw threads: " + ", ".join(offenders)


def test_only_the_workspace_submits_a_profile_snapshot():
    workspace = (ROOT / "ui" / "workspace" / "feature.py").read_text(encoding="utf-8")
    product = (ROOT / "ui" / "product" / "state.py").read_text(encoding="utf-8")

    assert "coordinator.submit(snapshot)" in workspace
    assert "coordinator.submit(snapshot)" not in product
    assert "def _save_data" in product
    assert "self.persist_snapshot()" in product


def _is_feature_name(node) -> bool:
    return isinstance(node, ast.Name) and node.id.endswith("_feature")


def _is_feature_attribute(node) -> bool:
    return isinstance(node, ast.Attribute) and node.attr.endswith("_feature")


def _private_feature_accesses(*directories: Path):
    offenders = []
    for directory in directories:
        for path in directory.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Attribute) and node.attr.startswith("_")):
                    continue
                if _is_feature_name(node.value) or _is_feature_attribute(node.value):
                    offenders.append(
                        f"{path.relative_to(ROOT)}:{node.lineno}:{node.attr}")
    return offenders


def test_composition_root_uses_only_public_feature_api():
    offenders = _private_feature_accesses(APP)
    assert not offenders, "private feature access: " + ", ".join(offenders)


@pytest.mark.slow
def test_all_packages_use_only_public_feature_api():
    offenders = _private_feature_accesses(ROOT)
    assert not offenders, "private feature access: " + ", ".join(offenders)
