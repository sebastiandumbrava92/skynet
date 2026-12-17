"""Closing while a model turn is executing requires confirmation."""

from __future__ import annotations


def _running_request():
    return {"chat_id": "chat-1", "kind": "chat"}


def test_close_while_an_agent_is_running_can_be_cancelled(
        qtbot, profile_home, monkeypatch):
    from skynet.app import window as window_module
    from skynet.app.window import SkynetWindow

    prompts = []

    def ask(window, title, text, **kwargs):
        prompts.append((title, text, kwargs))
        return False

    monkeypatch.setattr(window_module, "confirm_action", ask)

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.requests["request-1"] = _running_request()
    window._quit_requested = True

    assert window.close() is False
    assert len(prompts) == 1
    title, text, kwargs = prompts[0]
    assert title == "Close while running?"
    assert "An agent is still running." in text
    assert kwargs["cancel_text"] == "Keep running"
    assert window.isVisible()

    window.requests.pop("request-1")
    assert window.close() is True
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_close_while_an_agent_is_running_proceeds_when_confirmed(
        qtbot, profile_home, monkeypatch):
    from skynet.app import window as window_module
    from skynet.app.window import SkynetWindow

    prompts = []

    def ask(window, title, text, **kwargs):
        prompts.append(title)
        return True

    monkeypatch.setattr(window_module, "confirm_action", ask)

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.requests["request-1"] = _running_request()
    window._quit_requested = True

    assert window.close() is True
    assert prompts == ["Close while running?"]
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
