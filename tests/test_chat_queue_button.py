"""The composer queue button stays hidden until a running turn has text to queue."""

from __future__ import annotations


def _open_chat_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.shell_feature.navigate("Chat")
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_queue_button_requires_running_turn_and_draft_text(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        assert page.queue_composer_button.isHidden()

        page.composer.queue_shortcut_enabled = True
        page.composer.setPlainText("queue me")
        assert not page.queue_composer_button.isHidden()

        page.composer.setPlainText("")
        assert page.queue_composer_button.isHidden()

        page.composer.setPlainText("idle draft")
        page.composer.queue_shortcut_enabled = False
        page._update_composer_meta()
        assert page.queue_composer_button.isHidden()
    finally:
        _close_window(qtbot, window)
