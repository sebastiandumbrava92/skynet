"""Qt-free tests for stable graph fingerprints."""

from __future__ import annotations

from skynet.graph.signature import value_digest


def test_digest_is_stable_across_mapping_order():
    first = {"a": 1, "b": [2, 3], "c": {"nested": True}}
    second = {"c": {"nested": True}, "b": [2, 3], "a": 1}

    assert value_digest(first) == value_digest(second)


def test_digest_changes_when_values_change():
    assert value_digest({"changed": True}) != value_digest({"changed": False})
    assert value_digest([1, 2, 3]) != value_digest([1, 3, 2])
    assert value_digest("a") != value_digest("b")


def test_digest_handles_shared_and_cyclic_values():
    shared = ["x"]
    assert value_digest([shared, shared]) == value_digest([["x"], ["x"]])

    cyclic = {}
    cyclic["self"] = cyclic
    assert isinstance(value_digest(cyclic), int)
