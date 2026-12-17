"""Conversation search: highlighting, result navigation, and jump behavior."""

import re
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QTextBrowser, QTextEdit

from skynet.chat import is_cancelled_queue_message
from skynet.domain import Chat, Message
from skynet.domain.chat_data import (
    message_search_text,
)
from skynet.ui.chat.pagination import JUMP_CONTEXT_AFTER
from skynet.ui.shared.theme import color as theme_color


class ConversationSearchFeature:
    """Own conversation search state and view updates.

    ``surface`` supplies the search widgets and the transcript state the view
    mutates; see ``HostConversationSearchSurface`` for the composed adapter.
    """

    def __init__(self, surface, *, active_chat=None):
        self.surface = surface
        self.active_chat = active_chat if active_chat is not None else (lambda: None)

    def _clear_search_highlights(self):
        surface = self.surface
        chat = self.active_chat() or {}
        messages = chat.get('messages', [])
        for index, frame in surface.frames.items():
            frame.setStyleSheet('')
            for view in [*frame.findChildren(QTextBrowser), *frame.findChildren(QPlainTextEdit)]:
                view.setExtraSelections([])
            for view in frame.findChildren(QLabel):
                if view.objectName() == 'userText' and index < len(messages):
                    plain = view.property("plainText")
                    if not isinstance(plain, str):
                        plain = messages[index].get('content', '')
                    view.setTextFormat(Qt.TextFormat.PlainText)
                    view.setText(plain)

    def _reset_conversation_search(self):
        surface = self.surface
        self._close_conversation_search()
        surface.input.blockSignals(True)
        surface.input.clear()
        surface.input.blockSignals(False)
        surface.results.clear()
        surface.indices = []
        surface.search_chat_id = None
        surface.count.clear()
        self._sync_minimap_search()

    def _close_conversation_search(self):
        surface = self.surface
        surface.panel.hide()
        surface.results.hide()
        self._clear_search_highlights()
        surface.input.blockSignals(True)
        surface.input.clear()
        surface.input.blockSignals(False)
        surface.results.clear()
        surface.indices = []
        surface.search_chat_id = None
        surface.count.clear()
        self._sync_minimap_search()
        surface.composer.setFocus()

    def _open_conversation_search(self):
        surface = self.surface
        surface.navigate_chat()
        surface.panel.show()
        surface.input.setFocus()
        surface.input.selectAll()
        self._search_conversation()

    def _search_conversation(self, *_args):
        surface = self.surface
        raw_chat = self.active_chat()
        chat = Chat.from_dict(raw_chat) if isinstance(raw_chat, dict) else raw_chat
        surface.search_chat_id = chat.id if chat else None
        query = surface.input.text().casefold()
        self._clear_search_highlights()
        surface.results.blockSignals(True)
        surface.results.clear()
        surface.indices = []
        if query:
            for index, message in enumerate(chat.messages if chat else []):
                if is_cancelled_queue_message(message):
                    continue
                message = message if isinstance(message, Message) else Message.from_dict(message)
                text = message_search_text(message)
                offset = text.casefold().find(query)
                if offset >= 0:
                    surface.indices.append(index)
                    snippet = text[max(0, offset - 35):offset + len(query) + 100].replace('\n', ' ')
                    surface.results.addItem(f'{index + 1} · {message.role or "message"}: {snippet}')
        surface.results.blockSignals(False)
        surface.count.setText(
            f'{len(surface.indices)} matching messages' if query
            else 'Enter text to search all messages')
        if surface.indices:
            surface.results.setCurrentRow(0)
            self._size_search_results()
        else:
            surface.results.hide()
        self._sync_minimap_search(
            surface.indices[0] if surface.indices else None)

    def _size_search_results(self):
        results = self.surface.results
        count = results.count()
        if not count:
            results.hide()
            return
        row_height = results.sizeHintForRow(0)
        if row_height <= 0:
            row_height = 28
        height = min(135, row_height * min(count, 4) + 8)
        results.setFixedHeight(max(row_height, height))
        results.show()

    def _move_search(self, step):
        results = self.surface.results
        count = results.count()
        if count:
            results.setCurrentRow(
                (results.currentRow() + step) % count)

    @staticmethod
    def _turn_for_message(turns, index):
        chosen = turns[0]
        for turn in turns:
            if turn <= index:
                chosen = turn
            else:
                break
        return chosen

    def _sync_minimap_search(self, active_message_index=None):
        surface = self.surface
        minimap = surface.minimap
        if minimap is None:
            return
        turns = minimap.turn_indices()
        if not turns:
            minimap.set_search_matches((), None)
            return
        indices = surface.indices or []
        if active_message_index is None and indices:
            active_message_index = indices[0]
        matches = {self._turn_for_message(turns, index) for index in indices}
        active_turn = (self._turn_for_message(turns, active_message_index)
                       if active_message_index is not None else None)
        minimap.set_search_matches(matches, active_turn)

    def _jump_search_result(self, row):
        surface = self.surface
        if row < 0 or surface.search_chat_id != surface.active_chat_id:
            return
        index = surface.indices[row]
        self._sync_minimap_search(index)
        chat = self.active_chat()
        end = min(len(chat['messages']), index + JUMP_CONTEXT_AFTER)
        surface.panel.show()
        surface.window_end[chat['id']] = end
        surface.visible_counts[chat['id']] = max(
            12, surface.initial_visible_messages)
        surface.set_follow_output(False)
        surface.render_chat()
        revision = surface.scroll_revision
        chat_id = chat['id']

        def reveal():
            if (revision != surface.scroll_revision
                    or chat_id != surface.active_chat_id
                    or surface.panel.isHidden()):
                return
            frame = surface.frames.get(index)
            if frame is not None:
                # Search may jump to a card whose content is still deferred.
                # Render it now so the highlight pass sees the document text.
                for callable_ in getattr(frame, "_deferred_render_callables", ()):
                    try:
                        callable_()
                    except RuntimeError:
                        pass
                frame._deferred_render_callables = []
                surface.discard_deferred_frame(frame)
                surface.ensure_frame_visible(frame)
                frame.setStyleSheet(
                    'QFrame#userMessage, QFrame#assistantMessage { border: 2px solid '
                    + theme_color('accent') + '; }')
                for view in [*frame.findChildren(QTextBrowser),
                             *frame.findChildren(QPlainTextEdit)]:
                    selections = []
                    cursor = QTextCursor(view.document())
                    while True:
                        cursor = view.document().find(surface.input.text(), cursor)
                        if cursor.isNull():
                            break
                        selection = QTextEdit.ExtraSelection()
                        selection.cursor = cursor
                        selection.format = QTextCharFormat()
                        selection.format.setBackground(QColor(theme_color('selection')))
                        selection.format.setForeground(QColor(theme_color('text')))
                        selections.append(selection)
                    view.setExtraSelections(selections)
                for view in frame.findChildren(QLabel):
                    if view.objectName() == 'userText':
                        value = escape(view.text())
                        pattern = re.compile(
                            re.escape(escape(surface.input.text())), re.IGNORECASE)
                        value = pattern.sub(
                            lambda match: '<span style="background-color:'
                            + theme_color('selection') + '">' + match[0] + '</span>',
                            value)
                        view.setTextFormat(Qt.TextFormat.RichText)
                        view.setText(value.replace('\n', '<br>'))
            surface.count.setText(
                f'{row + 1} of {len(surface.indices)} matching messages')

        QTimer.singleShot(0, surface.qt_context, reveal)
