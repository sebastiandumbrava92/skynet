"""Conversation search: highlighting, result navigation, and jump behavior."""

import re
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QTextBrowser, QTextEdit

from skynet.chat import is_cancelled_queue_message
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
        self._search_index_key = None
        self._search_index_chat = None
        self._search_index = []
        self._highlighted_frames = {}

    def _clear_search_highlights(self):
        if not self._highlighted_frames:
            return
        chat = self.active_chat() or {}
        messages = chat.get('messages', [])
        highlighted = list(self._highlighted_frames.values())
        self._highlighted_frames.clear()
        for index, frame in highlighted:
            try:
                frame.setStyleSheet('')
                for view in [*frame.findChildren(QTextBrowser),
                             *frame.findChildren(QPlainTextEdit)]:
                    view.setExtraSelections([])
                for view in frame.findChildren(QLabel):
                    if view.objectName() == 'userText' and index < len(messages):
                        plain = view.property("plainText")
                        if not isinstance(plain, str):
                            plain = messages[index].get('content', '')
                        view.setTextFormat(Qt.TextFormat.PlainText)
                        view.setText(plain)
            except RuntimeError:
                continue

    def _message_search_entries(self, raw_chat, messages):
        """Return cached searchable message entries for the active chat."""
        last = messages[-1] if len(messages) else None
        if isinstance(last, dict):
            last_shape = (
                id(last), len(last.get('content') or ''),
                len(last.get('thinking') or ''),
                len(last.get('tool_events') or []),
                len(last.get('execution_steps') or []),
            )
        else:
            last_shape = id(last)
        if isinstance(raw_chat, dict):
            updated = raw_chat.get('updated')
            chat_id = raw_chat.get('id')
            title = raw_chat.get('title')
            model = raw_chat.get('model')
        else:
            updated = getattr(raw_chat, 'updated', None)
            chat_id = getattr(raw_chat, 'id', None)
            title = getattr(raw_chat, 'title', None)
            model = getattr(raw_chat, 'model', None)
        key = (
            chat_id, updated, title, model, id(messages), len(messages),
            last_shape,
        )
        if raw_chat is self._search_index_chat and key == self._search_index_key:
            return self._search_index
        entries = []
        for index, message in enumerate(messages):
            if is_cancelled_queue_message(message):
                continue
            text = message_search_text(message)
            if isinstance(message, dict):
                role = message.get('role')
            else:
                role = getattr(message, 'role', None)
            entries.append((
                index, str(role or 'message'), text, text.casefold()))
        self._search_index_chat = raw_chat
        self._search_index_key = key
        self._search_index = entries
        return entries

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
        self._search_index = []
        self._search_index_key = None
        self._search_index_chat = None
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
        self._search_index = []
        self._search_index_key = None
        self._search_index_chat = None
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
        if isinstance(raw_chat, dict):
            chat_id = raw_chat.get('id')
            messages = raw_chat.get('messages') or []
        else:
            chat_id = getattr(raw_chat, 'id', None) if raw_chat else None
            messages = getattr(raw_chat, 'messages', None) or []
        surface.search_chat_id = chat_id
        query = surface.input.text().casefold()
        self._clear_search_highlights()
        surface.results.blockSignals(True)
        surface.results.clear()
        surface.indices = []
        if query:
            for index, role, text, folded in self._message_search_entries(
                    raw_chat, messages):
                offset = folded.find(query)
                if offset >= 0:
                    surface.indices.append(index)
                    snippet = text[
                        max(0, offset - 35):offset + len(query) + 100
                    ].replace('\n', ' ')
                    surface.results.addItem(f'{index + 1} · {role}: {snippet}')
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
        # The window starts ``visible_count`` messages before its end, so keep
        # enough room for the matched message itself plus its trailing context.
        surface.visible_counts[chat['id']] = max(
            12, surface.initial_visible_messages, JUMP_CONTEXT_AFTER + 1)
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
                self._highlighted_frames[id(frame)] = (index, frame)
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
                        query = surface.input.text()
                        plain = view.text()
                        if query:
                            # Match on plain text before escaping, so a query
                            # such as "amp" cannot land inside an HTML entity
                            # like ``&amp;`` and corrupt the rendered prompt.
                            pattern = re.compile(
                                re.escape(query), re.IGNORECASE)
                            parts = []
                            last = 0
                            for match in pattern.finditer(plain):
                                parts.append(escape(plain[last:match.start()]))
                                parts.append(
                                    '<span style="background-color:'
                                    + theme_color('selection') + '">'
                                    + escape(match.group(0)) + '</span>')
                                last = match.end()
                            parts.append(escape(plain[last:]))
                            value = ''.join(parts)
                        else:
                            value = escape(plain)
                        view.setTextFormat(Qt.TextFormat.RichText)
                        view.setText(value.replace('\n', '<br>'))
            surface.count.setText(
                f'{row + 1} of {len(surface.indices)} matching messages')

        QTimer.singleShot(0, surface.qt_context, reveal)
