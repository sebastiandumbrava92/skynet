"""Application-wide focus rules.

Skynet is pointer-driven: keyboard focus exists where a text caret is required
or where a view explicitly supports keyboard navigation. Every other widget
rejects focus so the UI cannot acquire an implicit keyboard-navigation
highlight, and Tab/Backtab never move focus between controls.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)

TEXT_FOCUS_TYPES = (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)
KEYBOARD_FOCUS_PROPERTY = "skynet_keyboard_focus"


def accepts_text_focus(widget) -> bool:
    """Return whether ``widget`` needs focus to host a text caret."""
    if isinstance(widget, QComboBox):
        return bool(widget.isEditable())
    return isinstance(widget, TEXT_FOCUS_TYPES)


def supports_text_selection(widget) -> bool:
    """Return whether ``widget`` can hold a text selection to copy.

    Labels and other views made selectable through their interaction flags
    still need keyboard focus: Qt delivers Ctrl+C to the focused widget, so
    stripping focus here would send the copy shortcut to the composer instead
    of the highlighted prompt or reply.
    """
    flags = getattr(widget, "textInteractionFlags", None)
    if flags is None:
        return False
    try:
        value = flags()
    except (TypeError, RuntimeError):
        return False
    return bool(value & (Qt.TextInteractionFlag.TextSelectableByMouse
                         | Qt.TextInteractionFlag.TextSelectableByKeyboard))


def allow_keyboard_focus(widget) -> None:
    """Exempt a keyboard-navigable view from the text-only focus policy."""
    if not isinstance(widget, QWidget):
        return
    widget.setProperty(KEYBOARD_FOCUS_PROPERTY, True)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


def enforce_focus_policy(widget) -> None:
    """Keep focus for text entry and explicit keyboard views; strip the rest."""
    if not isinstance(widget, QWidget):
        return
    # macOS draws its own focus ring outside the stylesheet.
    widget.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
    if widget.property(KEYBOARD_FOCUS_PROPERTY):
        return
    # Scroll areas forward focus from their viewport to the owning view. Keep
    # that viewport focusable when the view itself is keyboard-navigable.
    proxy = widget.focusProxy()
    if isinstance(proxy, QWidget) and proxy.property(KEYBOARD_FOCUS_PROPERTY):
        return
    if accepts_text_focus(widget):
        return
    if supports_text_selection(widget):
        return
    if widget.focusPolicy() != Qt.FocusPolicy.NoFocus:
        widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class FocusNavigationGuard(QObject):
    """Consume Tab and Backtab before Qt walks the focus chain."""

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.KeyPress:
            return False
        if event.key() not in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return False
        focus = QApplication.focusWidget()
        # Editors may use Tab to indent unless configured otherwise.
        if (isinstance(focus, (QPlainTextEdit, QTextEdit))
                and not focus.tabChangesFocus()):
            return False
        event.accept()
        return True


def install_focus_guard(app) -> FocusNavigationGuard | None:
    """Install one Tab-navigation guard per application instance."""
    if app is None:
        return None
    existing = app.property("skynet_focus_guard")
    if existing is not None:
        return existing
    guard = FocusNavigationGuard(app)
    app.installEventFilter(guard)
    app.setProperty("skynet_focus_guard", guard)
    return guard
