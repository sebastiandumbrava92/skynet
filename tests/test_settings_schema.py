"""Settings registry contracts: uniqueness, bounds, and typed coercion."""

import pytest

from skynet.settings.schema import (
    CONTENT,
    DERIVED,
    DOMAINS,
    LIFECYCLES,
    PREFERENCE,
    RESET_POLICIES,
    SESSION,
    SETTING_SPECS,
    SettingsValidationError,
    coerce,
    default_for,
)


def test_registry_keys_are_unique_and_metadata_is_valid():
    assert len(SETTING_SPECS) == len(set(SETTING_SPECS))
    for key, entry in SETTING_SPECS.items():
        assert entry.key == key
        assert entry.domain in DOMAINS
        assert entry.lifecycle in LIFECYCLES
        assert entry.reset in RESET_POLICIES
        assert entry.kind in {"bool", "int", "float", "str", "list", "dict"}


def test_container_defaults_are_fresh_objects():
    first = default_for("recent_model_choices")
    second = default_for("recent_model_choices")
    assert first == second
    assert first is not second

    first_dict = default_for("project_preferences")
    second_dict = default_for("project_preferences")
    assert first_dict == second_dict
    assert first_dict is not second_dict


def test_composer_context_placement_default_and_coercion():
    assert default_for("composer_context_placement") == "composer"
    assert coerce("composer_context_placement", "toolbar") == "toolbar"
    with pytest.raises(SettingsValidationError):
        coerce("composer_context_placement", True)


def test_file_viewer_defaults_and_coercion():
    assert default_for("file_viewer_restore_tabs") is True
    assert default_for("file_viewer_wrap") is False
    assert coerce("file_viewer_font_size", 1) == 6
    assert coerce("file_viewer_font_size", 99) == 48
    assert coerce("file_viewer_recent_limit", 1) == 5
    assert coerce("file_viewer_recent_limit", 99) == 20
    assert coerce("file_viewer_memory_limit", 1) == 8
    assert coerce("file_viewer_memory_limit", 999) == 256


def test_presentation_style_defaults_to_capsule():
    assert default_for("presentation_style") == "capsule"


def test_composer_glow_defaults_to_perimeter():
    assert default_for("composer_glow_style") == "perimeter"
    assert default_for("composer_typing_glow") is True


def test_transcript_presentation_defaults_and_coercion():
    assert default_for("chat_collapse_work") is False
    assert default_for("chat_summarize_actions") is True
    assert default_for("chat_summarize_include_thinking") is True
    assert default_for("chat_hide_turn_summary") is True
    assert default_for("chat_truncate_prompts") is True
    assert default_for("chat_transcript_cache_size") == 2
    assert default_for("chat_view_cache_size") == 1
    assert coerce("chat_transcript_cache_size", -1) == 1
    assert coerce("chat_transcript_cache_size", 99) == 8
    assert coerce("chat_view_cache_size", 99) == 3
    assert coerce("chat_truncate_prompts", False) is False
    assert coerce("chat_collapse_work", True) is True
    assert coerce("chat_summarize_actions", False) is False
    with pytest.raises(SettingsValidationError):
        coerce("chat_summarize_include_thinking", 1.5)


def test_int_coercion_clamps_and_rejects_bools_and_fractions():
    assert coerce("text_scale", 10) == 100
    assert coerce("text_scale", 999) == 150
    assert coerce("text_scale", 120.0) == 120
    with pytest.raises(SettingsValidationError):
        coerce("text_scale", 120.5)
    with pytest.raises(SettingsValidationError):
        coerce("text_scale", True)


def test_float_coercion_rejects_non_finite_values():
    assert coerce("temperature", 1) == 1.0
    with pytest.raises(SettingsValidationError):
        coerce("temperature", float("nan"))
    with pytest.raises(SettingsValidationError):
        coerce("temperature", True)


def test_container_and_text_coercion_rejects_wrong_types():
    assert coerce("recent_model_choices", ["a"]) == ["a"]
    with pytest.raises(SettingsValidationError):
        coerce("recent_model_choices", "a")
    with pytest.raises(SettingsValidationError):
        coerce("project_preferences", [])
    with pytest.raises(SettingsValidationError):
        coerce("appearance", 1)
    with pytest.raises(KeyError):
        coerce("not_a_real_setting", 1)


def test_lifecycle_lanes_are_distinct():
    assert {PREFERENCE, CONTENT, SESSION, DERIVED} == LIFECYCLES
    assert len({PREFERENCE, CONTENT, SESSION, DERIVED}) == 4
