"""Model override editor: inheritance, explicit overrides, and reset."""

from __future__ import annotations

from skynet.ui.models.options import ModelOptionsEditor


def _settings(**overrides):
    settings = {
        "temperature": 0.6,
        "default_system_prompt_id": "p1",
        "system_prompts": [{"id": "p1", "content": "Inherited system prompt"}],
    }
    settings.update(overrides)
    return settings


def test_local_ollama_exposes_context_ollama_options_and_prompt(qtbot):
    profile = {
        "provider": "Ollama",
        "location": "local",
        "context_length": 8192,
        "ollama_options": {"temperature": 0.4, "top_k": 40},
        "model_settings": {
            "llama3": {
                "context_length": 16384,
                "ollama_options": {"seed": 7, "temperature": 0.2},
                "system_prompt": "Custom prompt",
            },
        },
        "disabled_default_system_messages": {"llama3": True},
    }

    editor = ModelOptionsEditor(profile, "llama3", _settings())
    qtbot.addWidget(editor)

    assert editor.context is not None
    assert editor.context[0].isChecked()
    assert editor.context[1].value() == 16384
    assert editor.controls["temperature"][0].isChecked()
    assert editor.controls["temperature"][1].value() == 0.2
    assert editor.controls["seed"][0].isChecked()
    assert not editor.controls["top_k"][0].isChecked()
    assert editor.controls["top_k"][1].value() == 40
    assert editor.prompt_enabled.isChecked()
    assert editor.system_prompt.toPlainText() == "Custom prompt"
    assert editor.builtin.isChecked()

    values = editor.values()
    assert values["context_length"] == 16384
    assert values["ollama_options"] == {"seed": 7, "temperature": 0.2}
    assert values["system_prompt"] == "Custom prompt"


def test_local_ollama_uses_inherited_values_when_unchecked(qtbot):
    profile = {
        "provider": "Ollama",
        "location": "local",
        "context_length": 4096,
        "ollama_options": {"temperature": 0.3},
        "model_settings": {"llama3": {}},
    }

    editor = ModelOptionsEditor(profile, "llama3", _settings())
    qtbot.addWidget(editor)

    assert not editor.context[0].isChecked()
    assert not editor.controls["temperature"][0].isChecked()
    assert editor.controls["temperature"][1].value() == 0.3
    assert not editor.prompt_enabled.isChecked()
    assert not editor.system_prompt.isEnabled()

    editor.prompt_enabled.setChecked(True)
    assert editor.system_prompt.isEnabled()
    assert editor.system_prompt.toPlainText() == "Inherited system prompt"
    editor.controls["temperature"][0].setChecked(True)

    values = editor.values()
    assert "context_length" not in values
    assert values["ollama_options"] == {"temperature": 0.3}


def test_remote_openai_editor_only_exposes_temperature(qtbot):
    profile = {
        "provider": "OpenAI-compatible",
        "location": "remote",
        "model_settings": {"gpt-x": {"temperature": 0.9}},
    }

    editor = ModelOptionsEditor(profile, "gpt-x", _settings())
    qtbot.addWidget(editor)

    assert editor.context is None
    assert editor.controls == {}
    assert editor.temperature is not None
    assert editor.temperature[0].isChecked()
    assert editor.temperature[1].value() == 0.9
    assert editor.system_prompt is None
    assert not hasattr(editor, "prompt_enabled")
    assert editor.values()["temperature"] == 0.9


def test_opencode_agent_skips_temperature_and_prompt_overrides(qtbot):
    profile = {
        "provider": "OpenCode Local",
        "location": "local",
        "model_settings": {"agent": {"temperature": 0.1}},
    }

    editor = ModelOptionsEditor(profile, "agent", _settings())
    qtbot.addWidget(editor)

    assert editor.temperature is None
    assert editor.system_prompt is None
    assert not hasattr(editor, "prompt_enabled")
    assert editor.values() == {"temperature": 0.1}
