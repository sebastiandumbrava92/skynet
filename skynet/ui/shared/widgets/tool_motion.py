"""Presentation motion for tool cards, independent of tool execution."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

from skynet.ui.shared.widgets.text_regions import (
    text_append_cells,
    text_append_region,
)


class ToolEventMotion(QObject):
    """Reveal live cards, state changes and visible tool output.

    Every card owns a separate token namespace. Release its snapshots before
    applying an event so streaming output can never sit behind stale pixels.
    History and approval controls are presented immediately.
    """

    def __init__(self, parent, motion=None, scope=None):
        super().__init__(parent)
        self.motion = motion
        self.live = False
        self.prefix = f"tools:{scope or id(parent)}:"
        parent.installEventFilter(self)

    def token(self, key):
        # Length-prefix IDs so an ID containing ':' cannot match another card.
        return f"{self.prefix}{len(key)}:{key}:"

    def release(self, key=None):
        if self.motion is not None:
            try:
                self.motion.release_prefix(self.prefix if key is None else self.token(key))
            except RuntimeError:
                # The window's director may be deleted before its tool views.
                pass

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Destroy):
            self.release()
        return super().eventFilter(watched, event)

    def enabled(self, card):
        return (self.live and self.motion is not None
                and self.motion.resolved.text_enabled
                and card._event.get('state') != 'awaiting_approval')

    def editors(self, card):
        return card.findChildren(QTextEdit) + card.findChildren(QPlainTextEdit)

    def before_update(self, key, card):
        self.release(key)
        if (card is None or not self.live or self.motion is None
                or not self.motion.resolved.text_enabled):
            return None
        editors = tuple(self.editors(card))
        return (card._event.get('state'),
                {editor: editor.toPlainText() for editor in editors},
                editors)

    def after_update(self, key, card, previous):
        if not self.enabled(card):
            return
        token = self.token(key)
        if previous is None:
            self.motion.mount(card, token + 'enter')
            return
        state, texts, editors = previous
        if state != card._event.get('state'):
            # Keep output and approval actions visible during state changes.
            label = getattr(card, 'state', None) or getattr(card, 'meta', None) or card.toggle
            self.motion.mount(label, token + 'state')
        for index, editor in enumerate(editors):
            old = texts.get(editor)
            new = editor.toPlainText()
            if old is None or new == old or not new.strip() or not editor.isVisible():
                continue
            if editor.textCursor().hasSelection():
                continue
            limit = self.motion.resolved.max_chars
            appended = new.startswith(old)
            if limit is not None and len(new[len(old):] if appended else new) > limit:
                continue
            if appended and isinstance(editor, QTextEdit):
                region = text_append_region(editor, old, new)
                if region is not None:
                    self.motion.append(
                        editor.viewport(), token + f'output:{index}',
                        region=region,
                        cells=text_append_cells(editor, old, new))
            else:
                self.motion.mount(editor.viewport(), token + f'output:{index}')

    def bind(self, key, card):
        card.toggle.toggled.connect(lambda expanded: self.expansion(key, card, expanded))
        for editor in self.editors(card):
            editor.verticalScrollBar().valueChanged.connect(lambda _value, k=key: self.release(k))
            editor.horizontalScrollBar().valueChanged.connect(lambda _value, k=key: self.release(k))

    def expansion(self, key, card, expanded):
        self.release(key)
        if expanded and self.enabled(card):
            body = getattr(card, 'body', None) or getattr(card, 'details', None)
            if body is not None:
                self.motion.mount(body, self.token(key) + 'expand')
