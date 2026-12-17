"""A New chat draft survives leaving the Chat page."""

from PySide6.QtGui import QTextCursor


def _open_window(qtbot):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_new_chat_restores_the_draft_after_visiting_settings(qtbot, profile_home):
    window = _open_window(qtbot)
    page = window.chat_page_feature
    try:
        window.shell_feature.navigate("Chat")
        prompt = "A prompt I am still writing"
        page.composer.setPlainText(prompt)
        page.composer.moveCursor(QTextCursor.MoveOperation.End)

        window.shell_feature.navigate("Settings")
        window.shell_feature.sidebar_new_chat_button.click()
        qtbot.wait(20)

        assert window.shell_feature.current_page == "Chat"
        assert window.active_chat_id is None
        assert page.composer.toPlainText() == prompt
        assert page.composer.textCursor().position() == len(prompt)
    finally:
        _close_window(qtbot, window)


def test_new_chat_starts_blank_after_leaving_a_conversation(qtbot, profile_home):
    window = _open_window(qtbot)
    page = window.chat_page_feature
    try:
        chat = window.conversations.create(
            id="draft-source", title="Draft source", messages=[])
        page._load_chat(chat["id"])
        page.composer.setPlainText("Conversation draft")

        window.product_feature.new_chat()
        qtbot.wait(20)

        assert window.active_chat_id is None
        assert page.composer.toPlainText() == ""
        assert window._drafts[chat["id"]] == "Conversation draft"
    finally:
        _close_window(qtbot, window)
