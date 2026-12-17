"""Starter prompts stay short, unique, and useful as standalone routes."""

from skynet.ui.prompts.catalog import STARTER_CATEGORIES, STARTER_PROMPTS


def test_starter_prompts_are_short_and_unique():
    assert STARTER_PROMPTS

    ids = [prompt["id"] for prompt in STARTER_PROMPTS]
    names = [prompt["name"] for prompt in STARTER_PROMPTS]
    assert len(ids) == len(set(ids))
    assert len(names) == len(set(names))

    for prompt in STARTER_PROMPTS:
        assert prompt["id"].startswith("starter-")
        assert prompt["name"] == prompt["name"].strip()
        assert prompt["category"] in STARTER_CATEGORIES
        content = prompt["content"]
        assert content == content.strip()
        assert content.endswith(".")
        assert "\n" not in content
        assert len(content) <= 100


def test_every_category_has_prompts():
    used = {prompt["category"] for prompt in STARTER_PROMPTS}

    assert used == set(STARTER_CATEGORIES)


def test_improve_route_is_available():
    improve = next(
        (prompt for prompt in STARTER_PROMPTS if prompt["name"] == "Improve"),
        None)

    assert improve is not None
    assert "Enumerate features" in improve["content"]
    assert "highest potential for improvement" in improve["content"]


def test_route_coverage_includes_core_workflow_directions():
    names = {prompt["name"] for prompt in STARTER_PROMPTS}

    assert {
        "Implement",
        "Locate",
        "Verify",
        "Compare",
        "Refactor",
        "Ship",
        "Optimize",
    } <= names
