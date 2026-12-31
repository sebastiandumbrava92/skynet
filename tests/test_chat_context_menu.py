"""Message context menus cover content that appears after the card is built."""

from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.chat.message_view import MessageContextMenuRouter, MessageViewFeature
from skynet.ui.chat.messages import ChatMessagesMixin
from skynet.ui.shared.widgets.components import CopyGlyphButton
from skynet.ui.shared.widgets.markdown import MarkdownView


def _right_click(widget):
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, QPoint(4, 4),
        widget.mapToGlobal(QPoint(4, 4)))
    QApplication.sendEvent(widget, event)


def test_message_menu_follows_widgets_added_after_the_card(qtbot):
    frame = QWidget()
    qtbot.addWidget(frame)
    frame.show()
    shown = []
    router = MessageContextMenuRouter(
        frame, lambda target, position: shown.append(target))
    router.install()

    container = QWidget(frame)
    layout = QVBoxLayout(container)
    output = QTextBrowser(container)
    layout.addWidget(output)
    output.ensurePolished()

    # Command cards build their output view lazily, so it arrives after the
    # card has already been wired for its message menu. Right-clicking the
    # scroll area's viewport must still open the message menu, not the
    # default text-editor menu.
    _right_click(output.viewport())
    assert shown == [output]


class _Actions:
    def __init__(self):
        self.inspected = []

    def context_action(self, menu, text, callback):
        action = menu.addAction(text)
        action.setData(callback)
        return action

    def copy_text(self, *_args, **_kwargs):
        return None

    def retry_response(self, *_args, **_kwargs):
        return None

    def copy_chat_markdown(self, *_args, **_kwargs):
        return None

    def open_inspector(self, tab, **kwargs):
        self.inspected.append((tab, kwargs))


class _Messages(ChatMessagesMixin):
    def __init__(self):
        self.parent = QWidget()
        self.actions = _Actions()
        self.chats = [{
            "id": "chat-menu",
            "messages": [
                {"role": "user", "content": "prompt"},
                {"role": "assistant", "content": "reply"},
            ],
        }]

    def _view_attached_files(self, _files):
        return None


def test_message_menu_opens_graph_at_the_selected_turn(qtbot):
    messages = _Messages()
    qtbot.addWidget(messages.parent)
    widget = QLabel("reply")
    qtbot.addWidget(widget)

    menu = messages._build_message_context_menu(widget, "chat-menu", 1)
    action = next(
        item for item in menu.actions()
        if item.text() == "Inspect graph for this turn")

    action.data()()

    assert messages.actions.inspected == [
        ("Graph", {"focus_message_index": 1}),
    ]


class _LiveViews:
    def __init__(self):
        self._values = {}

    def set(self, request_id, name, value):
        self._values[(request_id, name)] = value

    def get(self, request_id, name, default=None):
        return self._values.get((request_id, name), default)


class _CardSurface:
    def __init__(self):
        self.chat_scroll_content = QWidget()
        self.live_views = _LiveViews()
        self.context_menus = []

    def message_time_text(self, created):
        return '14:05' if created else ''

    def copy_text(self, *_args, **_kwargs):
        return None

    def message_execution_steps(self, _message):
        return []

    def message_tool_events(self, _message, _steps=None):
        return []

    def refresh_response_activity(self, _request):
        return None

    def show_subagent_transcript(self, *_args):
        return None

    def open_file_viewer(self, *_args):
        return None

    def open_chat(self, *_args):
        return None

    def message_context_menu(self, target, chat_id, message_index, position):
        self.context_menus.append((target, chat_id, message_index, position))


def test_user_message_footer_routes_to_the_message_menu(qtbot):
    surface = _CardSurface()
    feature = MessageViewFeature(surface)
    wrapper = feature.build_card(
        {'role': 'user', 'content': 'Hello', 'created': 1.0},
        chat_id='chat-menu', message_index=0)
    qtbot.addWidget(wrapper)
    wrapper.show()
    qtbot.wait(10)

    copy = wrapper.findChild(CopyGlyphButton)
    assert copy is not None
    _right_click(copy)

    assert len(surface.context_menus) == 1
    target, chat_id, message_index, _position = surface.context_menus[0]
    assert chat_id == 'chat-menu'
    assert message_index == 0
    assert target is not None


def test_live_card_without_footer_actions_routes_context_menu(qtbot):
    surface = _CardSurface()
    feature = MessageViewFeature(
        surface, requests={'turn-1': {'chat_id': 'chat-menu'}})
    wrapper = feature.build_card(
        {'role': 'assistant', 'content': 'Working'},
        live_id='turn-1')
    qtbot.addWidget(wrapper)
    wrapper.show()
    qtbot.wait(10)

    view = wrapper.findChild(MarkdownView)
    assert view is not None
    _right_click(view.viewport())

    assert len(surface.context_menus) == 1
    _target, chat_id, message_index, _position = surface.context_menus[0]
    assert chat_id == 'chat-menu'
    assert message_index is None


def test_standardized_menu_drops_glyphs_and_submenu_icons(qtbot):
    from PySide6.QtWidgets import QMenu

    from skynet.ui.shared.theme import color, icon
    from skynet.ui.shared.widgets.context_menu import standardize_context_menu

    menu = QMenu()
    qtbot.addWidget(menu)
    action = menu.addAction('Copy message')
    action.setIcon(icon('copy', color('text'), 14))
    submenu = menu.addMenu('More')
    nested = submenu.addAction('Nested')
    nested.setIcon(icon('copy', color('text'), 14))

    standardize_context_menu(menu)

    assert action.icon().isNull()
    assert nested.icon().isNull()
