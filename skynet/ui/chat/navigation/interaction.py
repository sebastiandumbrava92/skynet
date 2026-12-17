"""Mouse, wheel, and context-menu interaction for the turn navigator."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu, QToolTip

from skynet.ui.chat.navigation.support import (
    _HIT_RADIUS,
    _MENU_GROUP_SIZE,
    _MENU_NEARBY,
    _SHORTCUT_HINT,
    prompt_text,
)


class NavigatorInteractionMixin:
    # -- interaction -------------------------------------------------

    def mouseMoveEvent(self, event):
        y = event.position().y()
        over_latest = self._over_latest(y)
        was_latest = self._latest_hover_target > 0.5
        self._set_latest_hover(over_latest)
        index = None if over_latest else self._nearest_turn(y, _HIT_RADIUS)
        changed = index != self._hover_index
        if changed:
            self._hover_index = index
            self._start_animation()
            self.update()
        if over_latest:
            if not was_latest or changed:
                point = self.mapToGlobal(
                    QPoint(self.width() + 8, int(self._latest_y()) - 10))
                text = 'Latest reply' if self._turns else 'Jump to latest'
                if self._turns:
                    text = f'{text}\n\n{_SHORTCUT_HINT}'
                QToolTip.showText(point, text, self)
        elif index is not None:
            if changed:
                dot_y = self._y_for_index(index)
                point = self.mapToGlobal(
                    QPoint(self.width() + 8, int(dot_y) - 10))
                QToolTip.showText(point, self._tooltip_text(index), self)
        elif changed or was_latest:
            QToolTip.hideText()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._set_latest_hover(False)
        if self._hover_index is not None:
            self._hover_index = None
            self._start_animation()
            self.update()
        QToolTip.hideText()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            y = event.position().y()
            if self._over_latest(y):
                QToolTip.hideText()
                self.latest_activated.emit()
            else:
                index = self._nearest_turn(y, _HIT_RADIUS)
                if index is not None:
                    QToolTip.hideText()
                    self.turn_activated.emit(index)
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        bar = self._scroll_bar
        if bar is None:
            event.ignore()
            return
        delta = event.pixelDelta().y()
        if not delta:
            delta = event.angleDelta().y()
        if delta:
            self.clear_focus()
            bar.setValue(bar.value() - delta)
        event.accept()

    def contextMenuEvent(self, event):
        if not self._turns:
            return
        menu = QMenu(self)
        menu.setObjectName('turnMinimapMenu')
        menu.setToolTipsVisible(True)
        anchor_index = self._nearest_turn(event.pos().y())
        anchor_order = self._order_by_index.get(anchor_index)
        if anchor_order is None:
            anchor_order = self._order_by_index.get(self._active_index, 0)
        header = menu.addAction(
            f'Turn {anchor_order + 1} of {len(self._turns)}')
        header.setEnabled(False)
        first = menu.addAction('First turn')
        first.triggered.connect(
            lambda: self.turn_activated.emit(self._turns[0].index))
        last = menu.addAction('Last turn')
        last.triggered.connect(
            lambda: self.turn_activated.emit(self._turns[-1].index))
        menu.addSeparator()
        start = max(0, anchor_order - _MENU_NEARBY)
        stop = min(len(self._turns), anchor_order + _MENU_NEARBY + 1)
        for order in range(start, stop):
            self._add_turn_action(menu, order)
        if len(self._turns) > stop - start:
            menu.addSeparator()
            all_menu = menu.addMenu('All turns…')
            for group_start in range(0, len(self._turns), _MENU_GROUP_SIZE):
                group_stop = min(
                    len(self._turns), group_start + _MENU_GROUP_SIZE)
                group = all_menu.addMenu(
                    f'Turns {group_start + 1}–{group_stop}')
                group.setProperty('turnGroupPopulated', False)
                group.aboutToShow.connect(
                    lambda group=group, start=group_start:
                    self._populate_turn_group(group, start))
        try:
            menu.exec(event.globalPos())
        finally:
            # The menu is parented to the navigator so it inherits the app
            # style. Delete it once closed instead of accumulating children.
            menu.deleteLater()

    def _add_turn_action(self, menu, order):
        turn = self._turns[order]
        text = prompt_text(turn) or '(empty prompt)'
        action = menu.addAction(f'{order + 1}. {text}')
        action.setCheckable(True)
        action.setChecked(turn.index == self._active_index)
        action.setToolTip(self._tooltip_text(turn.index))
        action.triggered.connect(
            lambda _checked=False, index=turn.index:
            self.turn_activated.emit(index))
        return action

    def _populate_turn_group(self, group, start):
        if group.property('turnGroupPopulated'):
            return
        group.setProperty('turnGroupPopulated', True)
        group.clear()
        stop = min(len(self._turns), start + _MENU_GROUP_SIZE)
        for order in range(start, stop):
            self._add_turn_action(group, order)

    def _tooltip_text(self, index):
        turn = self._turn_by_index.get(index)
        if turn is None:
            return ''
        order = self._order_by_index.get(index, 0)
        prompt = prompt_text(turn) or '(empty prompt)'
        meta = [f'Turn {order + 1} of {len(self._turns)}']
        if turn.time:
            meta.append(turn.time)
        if turn.running:
            meta.append('running')
        elif turn.status:
            meta.append(turn.status)
        if turn.model:
            meta.append(turn.model)
        if turn.tools:
            noun = 'tool call' if turn.tools == 1 else 'tool calls'
            meta.append(f'{turn.tools} {noun}')
        if turn.attachments:
            meta.append('attachments')
        if turn.elapsed:
            meta.append(f'{turn.elapsed:.1f}s')
        if turn.reply_chars:
            chars = turn.reply_chars
            meta.append(
                f'{chars / 1000:.1f}k chars' if chars >= 1000
                else f'{chars} chars')
        lines = [prompt, ' · '.join(meta)]
        if index in self._search_turns:
            lines.append('Search match')
        # The shortcut belongs to the whole minimap, not to this vertex, but
        # showing it here keeps it discoverable without letting a delayed
        # widget tooltip replace the content preview.
        lines.extend(('', _SHORTCUT_HINT))
        return '\n'.join(lines)
