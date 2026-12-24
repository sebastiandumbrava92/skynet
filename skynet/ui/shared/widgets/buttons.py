from __future__ import annotations

from PySide6.QtCore import (
    QEvent,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QMessageBox,
    QPushButton,
    QWidget,
)

from skynet.ui.shared.theme import (
    color,
    icon,
    icon_pixmap,
    mode_icon,
)


def clear_dialog_button_icons(buttons: QDialogButtonBox | QMessageBox) -> None:
    """Strip platform-provided standard icons from dialog action buttons."""
    for button in buttons.buttons():
        button.setIcon(QIcon())


def copy_with_feedback(text, button=None, timeout=1200):
    """Copy ``text`` and briefly acknowledge it through ``button``.

    Buttons keep their original label and tooltip so actions such as
    "Copy payload" become "Copied payload" for a moment without shifting the
    surrounding layout or replacing the button's icon.
    """
    text = str(text or "")
    QApplication.clipboard().setText(text)
    if button is None:
        return
    token = getattr(button, "_copy_feedback_token", 0) + 1
    button._copy_feedback_token = token
    if not hasattr(button, "_copy_feedback_base"):
        button._copy_feedback_base = (button.text(), button.toolTip())
    original, tooltip = button._copy_feedback_base
    button.setText(
        original.replace("Copy", "Copied", 1) if "Copy" in original else "Copied")
    button.setToolTip("Copied to clipboard.")

    def restore():
        if getattr(button, "_copy_feedback_token", None) != token:
            return
        try:
            button.setText(original)
            button.setToolTip(tooltip)
        except RuntimeError:
            pass
        finally:
            try:
                del button._copy_feedback_base
            except (AttributeError, RuntimeError):
                pass

    QTimer.singleShot(timeout, restore)


class GlyphButton(QPushButton):
    """A frameless glyph that brightens on hover.

    The control keeps button semantics and an accessible name, but paints no
    surface of its own. Only the glyph reacts to the pointer, so copy and menu
    actions inside cards and transcript containers read as quiet annotations
    rather than chrome.
    """

    _object_name = 'glyphButton'
    _default_tooltip = 'More'

    def __init__(self, parent=None, *, tooltip='', glyph='more',
                 glyph_size=13, size=20):
        super().__init__(parent)
        self.setObjectName(self._object_name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(size, size)
        self.setIconSize(QSize(glyph_size, glyph_size))
        self._glyph_name = str(glyph or 'more')
        self._glyph_size = glyph_size
        self._base_tooltip = str(tooltip or self._default_tooltip)
        self.setToolTip(self._base_tooltip)
        self.setAccessibleName(self._base_tooltip)
        self._refresh_icon()

    def _icon_state(self):
        if not self.isEnabled():
            return self._glyph_name, color('text_disabled')
        tint = color('text') if self.underMouse() else color('text_faint')
        return self._glyph_name, tint

    def _refresh_icon(self):
        if not hasattr(self, '_glyph_size'):
            return
        name, tint = self._icon_state()
        self.setIcon(icon(name, tint, self._glyph_size))

    def set_label(self, tooltip):
        """Update the action label shown by the glyph's tooltip."""
        self._base_tooltip = str(tooltip or self._default_tooltip)
        self.setAccessibleName(self._base_tooltip)
        self.setToolTip(self._base_tooltip)

    def refresh_theme(self):
        """Repaint the glyph with the active theme's ink."""
        self._refresh_icon()

    def enterEvent(self, event):
        self._refresh_icon()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._refresh_icon()
        super().leaveEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange:
            self._refresh_icon()
        super().changeEvent(event)


class CopyGlyphButton(GlyphButton):
    """A frameless copy glyph that brightens on hover and confirms in place."""

    _object_name = 'copyGlyph'
    _default_tooltip = 'Copy'

    def __init__(self, parent=None, *, tooltip='Copy', glyph='copy',
                 glyph_size=13, size=20):
        self._confirmed = False
        self._feedback_token = 0
        super().__init__(
            parent, tooltip=tooltip, glyph=glyph,
            glyph_size=glyph_size, size=size)

    def _icon_state(self):
        if self._confirmed:
            return 'check', color('success')
        return super()._icon_state()

    def set_label(self, tooltip):
        """Update the action label without interrupting copy feedback."""
        self._base_tooltip = str(tooltip or self._default_tooltip)
        self.setAccessibleName(self._base_tooltip)
        if not self._confirmed:
            self.setToolTip(self._base_tooltip)

    def flash(self, timeout=1200):
        """Show a check glyph for a moment after a successful copy."""
        self._confirmed = True
        self._feedback_token += 1
        token = self._feedback_token
        self.setToolTip('Copied')
        self._refresh_icon()

        def restore():
            if getattr(self, '_feedback_token', None) != token:
                return
            self._confirmed = False
            try:
                self.setToolTip(self._base_tooltip)
                self._refresh_icon()
            except RuntimeError:
                pass

        QTimer.singleShot(timeout, restore)

    def is_confirmed(self):
        return self._confirmed


class MenuGlyphButton(GlyphButton):
    """A frameless overflow glyph that opens its menu and highlights on hover."""

    _object_name = 'menuGlyph'
    _default_tooltip = 'More actions'

    def __init__(self, parent=None, *, tooltip='', glyph='more',
                 glyph_size=13, size=20):
        super().__init__(
            parent, tooltip=tooltip, glyph=glyph,
            glyph_size=glyph_size, size=size)

    def setMenu(self, menu):
        # Popup windows are square by default, so a rounded QMenu would paint
        # its themed background over opaque corners. A translucent window lets
        # the styled border show through as a rounded surface in every
        # presentation style (Classic has a zero radius and stays rectangular).
        if menu is not None:
            menu.setAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground, True)
        super().setMenu(menu)


def release_focus_before_removal(widget, fallback=None):
    """Move focus to a stable owner before ``widget`` is hidden or deleted.

    Qt otherwise transfers focus to the next widget in the focus chain, which
    makes a neighbouring card look automatically focused. When focus is inside
    ``widget``, send it to ``fallback`` or the nearest focusable ancestor.
    Returns whether focus belonged to ``widget``.
    """
    focused = QApplication.focusWidget()
    if focused is None or not (focused is widget or widget.isAncestorOf(focused)):
        return False
    explicit_target = fallback is not None
    target = fallback
    if target is None:
        parent = widget.parentWidget()
        while parent is not None:
            if (parent.focusPolicy() != Qt.FocusPolicy.NoFocus
                    and parent.isVisible() and parent.isEnabled()):
                target = parent
                break
            parent = parent.parentWidget()
    if (target is not None and target is not widget
            and not widget.isAncestorOf(target)
            and (explicit_target or target.focusPolicy() != Qt.FocusPolicy.NoFocus)
            and target.isVisible() and target.isEnabled()):
        target.setFocus(Qt.FocusReason.OtherFocusReason)
        current = QApplication.focusWidget()
        if current is not None and (current is target or target.isAncestorOf(current)):
            return True
    focused.clearFocus()
    return True


class SubmitButton(QPushButton):
    """The composer send control, kept as a paper plane while a response runs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIconSize(QSize(18, 18))
        self.set_busy(False)

    def set_busy(self, busy):
        self.refresh_theme()

    def refresh_theme(self):
        """Rebuild both icon modes so the disabled control stays legible.

        Qt tints icons only through the pixmaps we provide. A single
        ``accent_text`` pixmap leaves the idle send button drawing light text
        on the light theme's disabled background, which reads as an empty
        button. Supplying a dedicated ``Disabled`` pixmap keeps the paper
        plane visible but muted until there is something to send.
        """
        size = self.iconSize().width()
        self.setIcon(mode_icon(
            'send', size,
            normal=color('accent_text'),
            disabled=color('text_faint')))


class BusySpinner(QWidget):
    """Small shared request indicator; animate only while visible and active."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName('Model is working')
        self._active = False
        self._phase = 0
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def set_active(self, active):
        self._active = bool(active)
        self.setVisible(self._active)
        self._sync_timer()

    def _sync_timer(self):
        timer = getattr(self, '_timer', None)
        if timer is None:
            return
        if (self._active and self.isVisible()
                and not QApplication.instance().property('skynet_reduced_motion')):
            if not timer.isActive():
                timer.start()
        else:
            timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        timer = getattr(self, '_timer', None)
        if timer is not None:
            timer.stop()
        super().hideEvent(event)

    def _advance(self):
        if QApplication.instance().property('skynet_reduced_motion'):
            self._timer.stop()
            return
        self._phase = (self._phase + 30) % 360
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color('accent')), 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(self.rect().adjusted(1, 1, -1, -1), self._phase * 16, 255 * 16)
        painter.end()


class DismissButton(QPushButton):
    """A glyph-only remove control with a white hover indication.

    ``reveal=False`` keeps the control clickable while hiding the glyph until
    its owner asks for it, which lets hover-only actions stay quiet without
    changing the layout.
    """

    def __init__(self, parent=None, glyph_size=14, reveal=True):
        super().__init__(parent)
        self.setObjectName('dismissButton')
        self.setIconSize(QSize(glyph_size, glyph_size))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._reveal = bool(reveal)

    def set_reveal(self, reveal):
        reveal = bool(reveal)
        if self._reveal != reveal:
            self._reveal = reveal
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._reveal and not self.underMouse():
            return
        size = self.iconSize().width()
        tint = (color('text') if self.isEnabled() and self.underMouse()
                else color('text_muted' if self.isEnabled() else 'text_disabled'))
        painter = QPainter(self)
        painter.drawPixmap((self.width() - size) // 2, (self.height() - size) // 2,
                           icon_pixmap('x', size, tint, 1.5))
        painter.end()
