"""Long user prompts fold to a preview and expand in place."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from skynet.domain.chat_data import (
    PROMPT_PREVIEW_CHARS,
    PROMPT_PREVIEW_LINES,
    prompt_preview,
)
from skynet.ui.chat.message_view import MessageViewFeature
from skynet.ui.shared.widgets.components import CopyGlyphButton, MessageFrame


class _Surface:
    def __init__(self):
        self.chat_scroll_content = QWidget()
        self.copied = None
        self.prompt_toggles = []

    def message_time_text(self, created):
        return '14:05'

    def copy_text(self, text, note=''):
        self.copied = (text, note)

    def message_execution_steps(self, message):
        return []

    def message_tool_events(self, message, steps=None):
        return []

    def on_prompt_toggled(self, expanded, widget=None):
        self.prompt_toggles.append((expanded, widget))


def _long_prompt(lines=14):
    return '\n'.join(f'Prompt line {index}' for index in range(1, lines + 1))


def _build_card(qtbot, message, settings=None, **kwargs):
    surface = _Surface()
    feature = MessageViewFeature(surface, settings=settings or {})
    wrapper = feature.build_card(message, **kwargs)
    qtbot.addWidget(wrapper)
    frame = (wrapper.findChild(MessageFrame, 'userMessage')
             or wrapper.findChild(MessageFrame, 'assistantMessage'))
    assert frame is not None
    return surface, wrapper, frame


def test_prompt_preview_keeps_short_prompts_whole():
    text = 'short prompt'
    preview = prompt_preview(text)

    assert preview == {
        'text': text,
        'truncated': False,
        'hidden_lines': 0,
        'line_count': 1,
    }


def test_prompt_preview_folds_after_line_limit():
    text = _long_prompt(PROMPT_PREVIEW_LINES + 4)
    preview = prompt_preview(text)

    assert preview['truncated'] is True
    assert preview['line_count'] == PROMPT_PREVIEW_LINES + 4
    assert preview['hidden_lines'] == 4
    assert preview['text'] == (
        '\n'.join(f'Prompt line {index}'
                  for index in range(1, PROMPT_PREVIEW_LINES + 1)) + ' …')


def test_prompt_preview_folds_a_single_oversized_line_at_a_word():
    text = 'word ' * 200
    preview = prompt_preview(text)

    assert preview['truncated'] is True
    assert preview['hidden_lines'] == 0
    assert preview['line_count'] == 1
    assert preview['text'].endswith(' …')
    assert len(preview['text']) <= PROMPT_PREVIEW_CHARS + 2
    assert not preview['text'].startswith(' ')


def test_long_prompt_collapses_and_expands_in_place(qtbot):
    text = _long_prompt()
    surface, wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': text, 'created': 1.0},
        chat_id='chat-1', message_index=0)

    content = frame.findChild(QLabel, 'userText')
    toggle = frame.findChild(QPushButton, 'promptToggle')
    assert content.text().endswith(' …')
    assert toggle is not None
    assert toggle.text() == 'Show all 14 lines'
    layout = frame.layout()
    assert layout.indexOf(toggle) > layout.indexOf(content)

    toggle.click()

    assert content.text() == text
    assert toggle.text() == 'Show less'
    assert layout.indexOf(toggle) < layout.indexOf(content)
    assert surface.prompt_toggles[-1][0] is True
    assert 'Collapse' in toggle.toolTip() or 'Collapse' in toggle.accessibleName()

    # Copy actions always carry the complete prompt, not the preview.
    wrapper.findChild(CopyGlyphButton).click()
    assert surface.copied == (text, 'Message copied.')

    toggle.click()

    assert content.text().endswith(' …')
    assert toggle.text() == 'Show all 14 lines'
    assert layout.indexOf(toggle) > layout.indexOf(content)
    assert surface.prompt_toggles[-1][0] is False


def test_truncate_prompts_setting_off_keeps_full_prompt(qtbot):
    text = _long_prompt()
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': text, 'created': 1.0},
        settings={'chat_truncate_prompts': False},
        chat_id='chat-1', message_index=0)

    content = frame.findChild(QLabel, 'userText')
    assert content.text() == text
    assert frame.findChild(QPushButton, 'promptToggle') is None


def test_short_prompt_has_no_truncation_control(qtbot):
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': 'Hello', 'created': 1.0},
        chat_id='chat-1', message_index=0)

    assert frame.findChild(QLabel, 'userText').text() == 'Hello'
    assert frame.findChild(QPushButton, 'promptToggle') is None


def test_settings_chat_toggle_applies_prompt_truncation_live(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1100, 760)
    window.show()
    qtbot.wait(30)
    try:
        window.settings_service.set("chat_truncate_prompts", False, save="none")
        window.shell_feature.navigate("Settings")
        qtbot.wait(20)
        tabs = window.settings_feature.settings_tabs
        chat_index = next(
            index for index in range(tabs.count())
            if tabs.tabText(index) == "Chat")
        tabs.setCurrentIndex(chat_index)
        qtbot.wait(20)
        row = window.settings_feature.truncate_prompts_row
        assert row.isChecked() is False

        row.check.setChecked(True)
        assert window.settings["chat_truncate_prompts"] is True

        row.check.setChecked(False)
        assert window.settings["chat_truncate_prompts"] is False
    finally:
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
