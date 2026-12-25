"""Message cards keep transcript chrome out of the reading column."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from skynet.ui.chat.message_view import MessageViewFeature
from skynet.ui.shared.widgets.components import CopyGlyphButton, MessageFrame
from skynet.ui.shared.widgets.markdown import ResponseView


class _Surface:
    def __init__(self):
        self.chat_scroll_content = QWidget()
        self.copied = None

    def message_time_text(self, created):
        return '14:05'

    def copy_text(self, text, note=''):
        self.copied = (text, note)

    def message_execution_steps(self, message):
        return []

    def message_tool_events(self, message, steps=None):
        return []


def _build_card(qtbot, message, **kwargs):
    surface = _Surface()
    feature = MessageViewFeature(surface)
    wrapper = feature.build_card(message, **kwargs)
    qtbot.addWidget(wrapper)
    if isinstance(wrapper, MessageFrame):
        frame = wrapper
    else:
        frame = (wrapper.findChild(MessageFrame, 'userMessage')
                 or wrapper.findChild(MessageFrame, 'assistantMessage'))
    assert frame is not None
    return surface, wrapper, frame


def _label_texts(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_user_message_has_no_speaker_header(qtbot):
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': 'Hello', 'created': 1.0},
        chat_id='chat-1', message_index=0)

    texts = _label_texts(frame)
    assert 'You' not in texts
    assert not frame.findChildren(QLabel, 'roleLabel')
    assert not frame.findChildren(QLabel, 'userAvatar')


def test_user_message_footer_sits_outside_the_bubble(qtbot):
    surface, wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': 'Hello', 'created': 1.0},
        chat_id='chat-1', message_index=0)

    copy = wrapper.findChild(CopyGlyphButton)
    assert copy is not None
    footer = copy.parentWidget()
    assert not frame.isAncestorOf(footer)
    labels = footer.findChildren(QLabel)
    assert [label.text() for label in labels] == ['14:05']
    layout = footer.layout()
    assert layout.indexOf(labels[0]) < layout.indexOf(copy)

    copy.click()
    assert surface.copied == ('Hello', 'Message copied.')
    assert copy.is_confirmed()


def test_user_footer_sits_directly_below_the_bubble(qtbot):
    _surface, wrapper, frame = _build_card(
        qtbot,
        {'role': 'user', 'content': 'Hello', 'created': 1.0},
        chat_id='chat-1', message_index=0)

    root = QWidget()
    qtbot.addWidget(root)
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(wrapper)
    layout.addStretch(1)
    root.resize(800, 300)
    root.show()
    qtbot.wait(10)

    copy = wrapper.findChild(CopyGlyphButton)
    footer = copy.parentWidget()
    bubble_bottom = frame.mapTo(wrapper, frame.rect().bottomLeft()).y()
    footer_top = footer.mapTo(wrapper, footer.rect().topLeft()).y()
    assert footer_top > bubble_bottom
    assert footer_top - bubble_bottom <= 8


def test_compaction_notice_shows_status_and_expands_summary(qtbot):
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {
            'role': 'compaction',
            'content': '## Summary\n- compacted details',
            'status': 'completed',
            'reason': 'auto',
            'created': 1.0,
        },
        chat_id='chat-1', message_index=0)

    texts = _label_texts(frame)
    assert 'Context compacted' in texts
    assert 'Automatic' in texts
    toggle = frame.findChild(QPushButton)
    assert toggle is not None
    assert toggle.text() == 'Show summary'

    markdown = frame.findChild(ResponseView)
    assert markdown is not None
    assert markdown.isHidden()

    toggle.click()

    assert toggle.text() == 'Hide summary'
    assert not markdown.isHidden()


def test_compaction_failure_notice_includes_error(qtbot):
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {
            'role': 'compaction',
            'content': '',
            'status': 'failed',
            'error': 'Context limit exceeded',
            'created': 1.0,
        },
        chat_id='chat-1', message_index=0)

    texts = _label_texts(frame)
    assert 'Context compaction failed' in texts
    assert 'Compaction failed: Context limit exceeded' in texts


def test_agent_message_has_no_agent_or_model_header(qtbot):
    _surface, _wrapper, frame = _build_card(
        qtbot,
        {
            'role': 'assistant',
            'content': 'Done',
            'created': 1.0,
            'model': 'test-model',
            'connection_name': 'Local',
        },
        chat_id='chat-1', message_index=0)

    texts = _label_texts(frame)
    assert 'Agent' not in texts
    assert 'test-model' not in texts
    assert not frame.findChildren(QLabel, 'roleLabel')
    assert frame.findChild(CopyGlyphButton) is not None
