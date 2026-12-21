"""Configuration normalization keeps legacy shapes but enforces safe values."""

from skynet.settings import cfg_text, normalize_config, normalize_profile
from skynet.settings.config_primitives import (
    _cfg_bool,
    _cfg_http_url,
    _cfg_integer,
)
from skynet.settings.config_profiles import is_opencode_agent_provider, models_endpoint


def test_empty_config_gets_defaults_and_version():
    config = normalize_config({})

    assert config["connections"] == []
    assert config["chats"] == []
    assert isinstance(config["settings"], dict)
    assert config["selected_connection_id"] == ""
    assert config["version"]


def test_completion_notifications_default_on_and_explicit_off_is_kept():
    assert normalize_config({})["settings"]["desktop_notifications"] is True

    disabled = normalize_config({
        "settings": {"desktop_notifications": False},
    })["settings"]
    assert disabled["desktop_notifications"] is False


def test_keep_awake_while_running_defaults_on_and_preserves_explicit_off():
    assert normalize_config({})["settings"]["keep_awake_while_running"] is True

    disabled = normalize_config({
        "settings": {"keep_awake_while_running": False},
    })["settings"]
    assert disabled["keep_awake_while_running"] is False


def test_transcript_presentation_defaults_are_normalized():
    settings = normalize_config({})["settings"]

    assert settings["chat_collapse_work"] is False
    assert settings["chat_summarize_actions"] is True
    assert settings["chat_summarize_include_thinking"] is True
    assert settings["chat_hide_turn_summary"] is True
    assert settings["chat_truncate_prompts"] is True


def test_duplicate_profile_ids_are_made_unique():
    config = normalize_config({
        "connections": [
            {"id": "same", "name": "one", "provider": "OpenAI-compatible"},
            {"id": "same", "name": "two", "provider": "OpenAI-compatible"},
        ],
    })

    ids = [profile["id"] for profile in config["connections"]]
    assert len(ids) == 2
    assert ids[0] != ids[1]


def test_remote_plain_http_key_is_dropped_without_override():
    profile = normalize_profile({
        "name": "remote",
        "provider": "OpenAI-compatible",
        "url": "http://example.com/v1",
        "api_key": "secret",
    })

    assert profile["api_key"] == ""
    assert profile["location"] == "remote"


def test_remote_plain_http_key_is_kept_with_explicit_override():
    profile = normalize_profile({
        "name": "remote",
        "provider": "OpenAI-compatible",
        "url": "http://example.com/v1",
        "api_key": "secret",
        "allow_insecure_http": True,
    })

    assert profile["api_key"] == "secret"


def test_local_ollama_gets_context_length_and_local_location():
    profile = normalize_profile({
        "name": "local",
        "provider": "Ollama",
        "url": "http://127.0.0.1:11434",
    })

    assert profile["location"] == "local"
    assert profile["context_length"] >= 512
    assert not is_opencode_agent_provider(profile)
    assert models_endpoint(profile) == "/tags"


def test_openai_models_endpoint_and_provider_helpers():
    profile = normalize_profile({
        "name": "hosted",
        "provider": "OpenCode Local",
        "url": "https://example.com",
    })

    assert is_opencode_agent_provider(profile)
    assert models_endpoint(profile) == "/models"


def test_unknown_top_level_keys_are_preserved():
    config = normalize_config({"future": {"kept": True}})

    assert config["future"] == {"kept": True}


def test_chats_are_normalized_with_ids_and_messages():
    config = normalize_config({
        "chats": [{
            "title": "hello",
            "messages": [{"role": "user", "content": "hi"}],
        }],
    })

    chat = config["chats"][0]
    assert chat["id"]
    assert chat["messages"][0]["content"] == "hi"


def test_prompt_library_keeps_category_metadata():
    settings = normalize_config({
        "settings": {
            "prompt_library": [{
                "id": "p1",
                "name": "Plan",
                "content": "Outline the work.",
                "category": "Momentum",
            }],
        },
    })["settings"]

    assert settings["prompt_library"][0]["category"] == "Momentum"


def test_prompt_library_normalization_does_not_truncate_large_libraries():
    prompts = [
        {
            "id": f"prompt-{index}",
            "name": f"Prompt {index}",
            "content": f"Content {index}.",
        }
        for index in range(150)
    ]

    settings = normalize_config({
        "settings": {"prompt_library": prompts},
    })["settings"]

    assert len(settings["prompt_library"]) == 150
    assert settings["prompt_library"][-1]["name"] == "Prompt 149"


def test_composer_context_placement_defaults_and_validates():
    assert (normalize_config({})["settings"]["composer_context_placement"]
            == "composer")
    assert (normalize_config({
        "settings": {"composer_context_placement": "toolbar"},
    })["settings"]["composer_context_placement"] == "toolbar")
    assert (normalize_config({
        "settings": {"composer_context_placement": "elsewhere"},
    })["settings"]["composer_context_placement"] == "composer")


def test_scalar_primitives_are_conservative():
    assert _cfg_http_url("https://example.com/v1") == "https://example.com/v1"
    assert _cfg_http_url("file:///etc/passwd") == ""
    assert _cfg_http_url("https://user:pass@example.com") == ""
    assert _cfg_http_url("https://example.com/?q=1") == ""
    assert _cfg_integer("12", 1, 0, 10) == 10
    assert _cfg_integer(True, 5) == 5
    assert _cfg_bool("yes", False) is True
    assert _cfg_bool("sometimes", True) is True
    assert cfg_text(7, "fallback") == "fallback"


def test_inspector_tab_preserves_graph_and_rejects_unknown():
    graph = normalize_config({"settings": {"inspector_tab": "Graph"}})["settings"]
    shell = normalize_config({"settings": {"inspector_tab": "Shell"}})["settings"]
    unknown = normalize_config({"settings": {"inspector_tab": "Nonexistent"}})["settings"]

    assert graph["inspector_tab"] == "Graph"
    assert shell["inspector_tab"] == "Shell"
    assert unknown["inspector_tab"] == "Activity"


def test_file_viewer_tabs_preserve_ignore_ws_and_all_context():
    settings = normalize_config({"settings": {
        "file_viewer_tab": {"ignore_ws": True, "all_context": True},
        "file_viewer_tabs": [{
            "path": "a.py",
            "absolute_path": "/tmp/a.py",
            "ignore_ws": True,
            "all_context": True,
        }],
    }})["settings"]

    assert settings["file_viewer_tab"]["ignore_ws"] is True
    assert settings["file_viewer_tab"]["all_context"] is True
    assert settings["file_viewer_tabs"][0]["ignore_ws"] is True
    assert settings["file_viewer_tabs"][0]["all_context"] is True
