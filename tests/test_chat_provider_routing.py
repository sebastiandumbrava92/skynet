"""Conversation prompts must stay on the provider that owns the conversation.

The connection and model pickers are global across every open conversation.
Changing them while another provider is active (for example, starting an Ollama
conversation while an OpenCode conversation is still running) must not make a
later prompt to the original conversation target the newly selected provider.
"""

from skynet.app.window import SkynetWindow

OLLAMA = {
    "id": "ollama",
    "name": "Local Ollama",
    "provider": "Ollama",
    "location": "local",
    "url": "http://localhost:11434",
    "models": ["qwen3:8b"],
    "default_model": "qwen3:8b",
    "selected_model": "qwen3:8b",
}
OPENCODE = {
    "id": "opencode",
    "name": "OpenCode Local",
    "provider": "OpenCode Local",
    "location": "local",
    "url": "http://127.0.0.1:4096",
    "models": ["opencode-go/kimi"],
    "default_model": "opencode-go/kimi",
    "selected_model": "opencode-go/kimi",
}


def _window_with_conversation(qtbot):
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.connections[:] = [dict(OLLAMA), dict(OPENCODE)]
    window.chat_page_feature.connections = window.connections
    window.chat_runtime_feature.connections = window.connections
    window.workspace_feature.connections = window.connections
    window.workspace_feature.refresh_connection_choices(
        select=OPENCODE["id"], save=False)
    chat = window.conversations.create(
        id="chat-opencode",
        title="OpenCode agent",
        connection_id=OPENCODE["id"],
        connection_name=OPENCODE["name"],
        model="opencode-go/kimi",
        messages=[{"role": "user", "content": "keep working"}],
    )
    window.session_chat_ids.add(chat["id"])
    window.active_chat_id = chat["id"]
    return window, chat


def _select_picker(window, combo_name, connection_id):
    combo = getattr(window.shell_feature, combo_name)
    index = next(
        (position for position in range(combo.count())
         if isinstance(combo.itemData(position), dict)
         and combo.itemData(position).get("connection_id") == connection_id),
        None,
    ) if combo_name == "model_combo" else combo.findData(connection_id)
    assert index is not None and index >= 0
    combo.blockSignals(True)
    combo.setCurrentIndex(index)
    combo.blockSignals(False)


def test_active_conversation_provider_wins_over_global_pickers(qtbot, profile_home):
    window, chat = _window_with_conversation(qtbot)
    # Another provider is now selected globally, as happens after starting an
    # Ollama conversation while this OpenCode conversation is still active.
    _select_picker(window, "connection_combo", OLLAMA["id"])
    _select_picker(window, "model_combo", OLLAMA["id"])

    target = window.chat_runtime_feature._send_target(None, text="continue")

    assert target is not None
    assert target["profile"]["id"] == OPENCODE["id"]
    assert target["model"] == "opencode-go/kimi"
    assert target["chat"]["id"] == chat["id"]

    window._quit_requested = True
    window.close()


def test_new_chat_still_uses_the_global_picker(qtbot, profile_home):
    window, _chat = _window_with_conversation(qtbot)
    window.active_chat_id = None
    _select_picker(window, "connection_combo", OLLAMA["id"])
    _select_picker(window, "model_combo", OLLAMA["id"])

    target = window.chat_runtime_feature._send_target(None, text="hello")

    assert target is not None
    assert target["profile"]["id"] == OLLAMA["id"]
    assert target["model"] == "qwen3:8b"

    window._quit_requested = True
    window.close()


def test_queued_prompt_keeps_its_own_provider(qtbot, profile_home):
    window, chat = _window_with_conversation(qtbot)
    _select_picker(window, "connection_combo", OLLAMA["id"])
    _select_picker(window, "model_combo", OLLAMA["id"])

    target = window.chat_runtime_feature._send_target({
        "chat_id": chat["id"],
        "text": "queued",
        "files": [],
        "connection_id": OPENCODE["id"],
        "model": "opencode-go/kimi",
    })

    assert target is not None
    assert target["profile"]["id"] == OPENCODE["id"]

    window._quit_requested = True
    window.close()
