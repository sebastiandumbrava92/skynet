"""Prompt delivery keeps existing composer text unless the user sends it."""

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.chat.composer import ComposerFeature
from skynet.ui.ports.host_actions import HostPageActions


class _SettingsService:
    def __init__(self, settings):
        self.settings = settings

    def set(self, key, value, *, save="debounced", delay_ms=None):
        self.settings[key] = value
        return value


class _Surface:
    def __init__(self, qtbot, *, active_chat_id="chat-1"):
        self.widget = QWidget()
        qtbot.addWidget(self.widget)
        self.composer = QPlainTextEdit()
        qtbot.addWidget(self.composer)
        self.active_chat_id = active_chat_id
        self.sent = []
        self.sent_messages = []
        self.new_chats = 0
        self.saved_prompts_popup = None
        self.saved_prompts_scroll = None
        self.saved_prompts_body = None
        self.saved_prompt_entry = None
        self.saved_prompts_button = None

    def new_chat(self):
        self.new_chats += 1
        self.active_chat_id = None
        self.composer.clear()

    def dashboard_submit_prompt(self, chat_id, text, delivery):
        self.sent.append((chat_id, text, delivery))
        return True

    def send_message(self):
        self.sent_messages.append(self.composer.toPlainText())
        self.composer.clear()

    def copy_text(self, text, message):
        pass


def _composer(surface):
    settings = {"saved_prompts": ["Continue"], "saved_prompts_seeded": True}
    return ComposerFeature(
        surface,
        settings=settings,
        settings_service=_SettingsService(settings))


def test_insert_prompt_preserves_an_existing_draft(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)
    surface.composer.setPlainText("Draft text")
    surface.composer.moveCursor(QTextCursor.MoveOperation.End)

    feature._insert_prompt("Prompt text")

    assert surface.composer.toPlainText() == "Draft text\n\nPrompt text"


def test_insert_prompt_at_the_start_separates_the_existing_draft(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)
    surface.composer.setPlainText("Draft text")
    surface.composer.moveCursor(QTextCursor.MoveOperation.Start)

    feature._insert_prompt("Prompt text")

    assert surface.composer.toPlainText() == "Prompt text\n\nDraft text"


def test_insert_prompt_fills_an_empty_composer(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)

    feature._insert_prompt("Prompt text")

    assert surface.composer.toPlainText() == "Prompt text"


def test_start_prompt_opens_a_new_chat_before_inserting(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)
    surface.composer.setPlainText("Old draft")

    feature._start_prompt("Prompt text")

    assert surface.new_chats == 1
    assert surface.composer.toPlainText() == "Prompt text"


def test_submit_prompt_uses_the_active_chat(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)

    feature._submit_prompt("Prompt text", "queue")

    assert surface.sent == [("chat-1", "Prompt text", "queue")]


def test_submit_prompt_creates_the_first_message_without_a_chat(qtbot):
    surface = _Surface(qtbot, active_chat_id=None)
    feature = _composer(surface)

    feature._submit_prompt("Prompt text")

    assert surface.sent_messages == ["Prompt text"]


class _Shell:
    def __init__(self):
        self.pages = []

    def navigate(self, page):
        self.pages.append(page)


class _ChatPage:
    def __init__(self):
        self.calls = []

    def insert_prompt(self, text):
        self.calls.append(("insert", text))

    def start_prompt(self, text):
        self.calls.append(("new", text))

    def submit_prompt(self, text):
        self.calls.append(("send", text))


class _Host:
    def __init__(self):
        self.shell_feature = _Shell()
        self.chat_page_feature = _ChatPage()


def test_host_action_routes_prompt_delivery_modes():
    host = _Host()
    actions = HostPageActions(host)

    actions.use_prompt("insert me")
    actions.use_prompt("send me", "send")
    actions.use_prompt("new chat", "new")

    assert host.shell_feature.pages == ["Chat", "Chat", "Chat"]
    assert host.chat_page_feature.calls == [
        ("insert", "insert me"),
        ("send", "send me"),
        ("new", "new chat"),
    ]


def test_composer_saved_prompt_rows_use_prompt_vocabulary(qtbot):
    surface = _Surface(qtbot)
    feature = _composer(surface)

    row = feature._saved_prompt_row("Continue")
    tooltips = {
        button.toolTip() for button in row.findChildren(QPushButton)}

    assert "Submit prompt (steer while a response is running)" in tooltips
    assert "Queue prompt" in tooltips
    assert "Copy prompt" in tooltips
    assert "Remove prompt" in tooltips
    assert not any("snippet" in text.lower() for text in tooltips)


def test_empty_saved_prompt_popup_uses_prompt_vocabulary(qtbot):
    surface = _Surface(qtbot)
    body = QWidget()
    qtbot.addWidget(body)
    surface.saved_prompts_body = QVBoxLayout(body)
    surface.saved_prompts_scroll = QScrollArea()
    qtbot.addWidget(surface.saved_prompts_scroll)
    settings = {"saved_prompts": [], "saved_prompts_seeded": True}
    feature = ComposerFeature(
        surface,
        settings=settings,
        settings_service=_SettingsService(settings))

    feature._populate_saved_prompts()

    assert [
        label.text() for label in body.findChildren(QLabel)
    ] == ["No prompts yet. Add one above."]
