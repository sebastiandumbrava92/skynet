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

from skynet.ui.chat.message_view import MessageContextMenuRouter
from skynet.ui.chat.messages import ChatMessagesMixin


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
