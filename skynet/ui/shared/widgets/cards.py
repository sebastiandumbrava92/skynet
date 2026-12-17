from __future__ import annotations

import time

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from skynet.ui.shared.theme import (
    brand_icon_pixmap,
    color,
    is_dark_theme,
    theme_colors,
)
from skynet.ui.shared.widgets.buttons import DismissButton


class BrandOrb(QWidget):
    """A crisp inset brand tile shared by workspace introductions."""

    def __init__(self, diameter=58, parent=None):
        super().__init__(parent)
        self.diameter = int(diameter)
        self.setFixedSize(self.diameter, self.diameter)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(4, 4, -4, -4)
        radius = max(8, self.diameter * 0.24)
        painter.setPen(QPen(QColor(color('border_strong')), 1))
        painter.setBrush(QColor(color('surface_alt')))
        painter.drawRoundedRect(rect, radius, radius)
        # A restrained inset edge gives the mark depth without a glowing halo.
        inset = rect.adjusted(3, 3, -3, -3)
        edge = QColor(color('accent'))
        edge.setAlpha(15)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(inset, max(5, radius - 3), max(5, radius - 3))
        mark_size = max(14, int(self.diameter * 0.43))
        mark = brand_icon_pixmap('brain', mark_size, color('accent'), 2.0)
        painter.drawPixmap((self.width() - mark_size) // 2,
                           (self.height() - mark_size) // 2, mark)
        painter.end()


class ThemeSwatch(QPushButton):
    """Paint a miniature interface preview for an appearance choice."""

    def __init__(self, theme_key, title, description, parent=None):
        super().__init__(parent)
        self.theme_key = theme_key
        self.title = title
        self.description = description
        self.setObjectName('themeSwatch')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f'{title} theme')

    def paintEvent(self, _event):
        palette_colors = theme_colors(self.theme_key)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        active = self.isChecked()
        border = QColor(color('accent') if active else
                        (color('border_strong') if self.underMouse() else color('border')))
        painter.setPen(QPen(border, 2 if active else 1))
        painter.setBrush(QColor(color('surface_raised') if active else color('surface')))
        painter.drawRoundedRect(rect, 12, 12)

        preview = rect.adjusted(9, 9, -9, -38)
        sidebar_width = max(26, int(preview.width() * 0.28))
        canvas = QColor(palette_colors['canvas'])
        painter.setPen(QPen(QColor(palette_colors['border']), 1))
        painter.setBrush(canvas)
        painter.drawRoundedRect(preview, 8, 8)
        path = QPainterPath()
        path.addRoundedRect(preview, 8, 8)
        painter.save()
        painter.setClipPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette_colors['sidebar']))
        painter.drawRect(preview.left(), preview.top(), sidebar_width, preview.height())
        accent = QColor(palette_colors['accent'])
        painter.setBrush(accent)
        painter.drawRoundedRect(preview.left() + 7, preview.top() + 8, 9, 9, 3, 3)
        text_color = QColor(palette_colors['text_faint'])
        for index in range(4):
            painter.setBrush(text_color)
            painter.drawRoundedRect(preview.left() + 7, preview.top() + 25 + index * 7,
                                    max(8, sidebar_width - 18), 3, 1.5, 1.5)
        content_x = preview.left() + sidebar_width + 8
        content_width = max(8, preview.right() - content_x - 7)
        painter.setBrush(QColor(palette_colors['surface']))
        painter.drawRoundedRect(content_x, preview.top() + 8, content_width, 18, 5, 5)
        painter.setBrush(QColor(palette_colors['text']))
        painter.drawRoundedRect(content_x + 6, preview.top() + 13,
                                max(8, int(content_width * 0.55)), 4, 2, 2)
        painter.setBrush(QColor(palette_colors['text_muted']))
        painter.drawRoundedRect(content_x, preview.top() + 32,
                                int(content_width * 0.82), 4, 2, 2)
        painter.setBrush(QColor(palette_colors['surface_alt']))
        painter.drawRoundedRect(content_x, preview.top() + 42,
                                int(content_width * 0.60), 8, 4, 4)
        painter.setBrush(accent)
        painter.drawRoundedRect(content_x + content_width - 16, preview.bottom() - 13, 12, 7, 3, 3)
        painter.restore()

        if active:
            marker = QRect(rect.right() - 27, rect.top() + 10, 17, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color('accent')))
            painter.drawEllipse(marker)
            check_font = QFont(self.font())
            check_font.setWeight(QFont.Weight.Bold)
            check_font.setPointSize(max(7, check_font.pointSize() - 2))
            painter.setFont(check_font)
            painter.setPen(QColor(color('accent_text')))
            painter.drawText(marker, Qt.AlignmentFlag.AlignCenter, '✓')

        title_font = QFont(self.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        title_font.setPointSize(max(8, title_font.pointSize() - 1))
        painter.setFont(title_font)
        painter.setPen(QColor(color('text')))
        painter.drawText(rect.adjusted(12, 0, -12, -18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.title)
        note_font = QFont(self.font())
        note_font.setPointSize(max(7, note_font.pointSize() - 2))
        painter.setFont(note_font)
        painter.setPen(QColor(color('text_faint')))
        note_rect = rect.adjusted(12, 0, -12, -4)
        elided_desc = painter.fontMetrics().elidedText(
            self.description, Qt.TextElideMode.ElideRight, max(1, note_rect.width()))
        painter.drawText(note_rect,
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, elided_desc)
        painter.end()


class PresentationStyleCard(QPushButton):
    """Paint a miniature structural preview for a presentation style."""

    def __init__(self, style_id, title, description, parent=None):
        super().__init__(parent)
        self.style_id = style_id
        self.title = title
        self.description = description
        self.setObjectName('presentationStyleCard')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f'{title} presentation style')

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        active = self.isChecked()
        border = QColor(color('accent') if active else
                        (color('border_strong') if self.underMouse() else color('border')))
        painter.setPen(QPen(border, 2 if active else 1))
        painter.setBrush(QColor(color('surface_raised') if active else color('surface')))
        painter.drawRoundedRect(rect, 12, 12)

        preview = rect.adjusted(9, 9, -9, -38)
        if self.style_id == 'layered':
            self._paint_layered_preview(painter, preview)
        elif self.style_id in ('capsule', 'compact'):
            self._paint_compact_preview(painter, preview)
        else:
            self._paint_classic_preview(painter, preview)

        if active:
            marker = QRect(rect.right() - 27, rect.top() + 10, 17, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color('accent')))
            painter.drawEllipse(marker)
            check_font = QFont(self.font())
            check_font.setWeight(QFont.Weight.Bold)
            check_font.setPointSize(max(7, check_font.pointSize() - 2))
            painter.setFont(check_font)
            painter.setPen(QColor(color('accent_text')))
            painter.drawText(marker, Qt.AlignmentFlag.AlignCenter, '✓')

        title_font = QFont(self.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        title_font.setPointSize(max(8, title_font.pointSize() - 1))
        painter.setFont(title_font)
        painter.setPen(QColor(color('text')))
        painter.drawText(rect.adjusted(12, 0, -12, -18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.title)
        note_font = QFont(self.font())
        note_font.setPointSize(max(7, note_font.pointSize() - 2))
        painter.setFont(note_font)
        painter.setPen(QColor(color('text_faint')))
        note_rect = rect.adjusted(12, 0, -12, -4)
        elided_desc = painter.fontMetrics().elidedText(
            self.description, Qt.TextElideMode.ElideRight, max(1, note_rect.width()))
        painter.drawText(note_rect,
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, elided_desc)
        painter.end()

    @staticmethod
    def _clip_preview(painter, preview, radius):
        path = QPainterPath()
        path.addRoundedRect(preview, radius, radius)
        painter.save()
        painter.setClipPath(path)

    def _paint_classic_preview(self, painter, preview):
        radius = 7
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('canvas')))
        painter.drawRoundedRect(preview, radius, radius)
        self._clip_preview(painter, preview, radius)

        sidebar_width = max(24, int(preview.width() * 0.29))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color('sidebar')))
        painter.drawRect(preview.left(), preview.top(), sidebar_width, preview.height())

        painter.setBrush(QColor(color('text_faint')))
        for index in range(3):
            painter.drawRoundedRect(
                preview.left() + 6, preview.top() + 25 + index * 8,
                max(8, sidebar_width - 14), 3, 1.5, 1.5)

        painter.setPen(QPen(QColor(color('border')), 1))
        painter.drawLine(preview.left() + sidebar_width, preview.top(),
                         preview.left() + sidebar_width, preview.bottom())

        content_x = preview.left() + sidebar_width + 8
        content_width = max(8, preview.right() - content_x - 7)
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface')))
        painter.drawRoundedRect(
            content_x, preview.top() + 8, content_width, 18, 5, 5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color('text')))
        painter.drawRoundedRect(
            content_x + 5, preview.top() + 13,
            max(8, int(content_width * 0.55)), 3, 1.5, 1.5)
        painter.setBrush(QColor(color('text_muted')))
        painter.drawRoundedRect(
            content_x, preview.top() + 32,
            int(content_width * 0.80), 3, 1.5, 1.5)
        painter.setBrush(QColor(color('surface_alt')))
        painter.drawRoundedRect(
            content_x, preview.top() + 40,
            int(content_width * 0.62), 9, 5, 5)
        painter.restore()

    def _paint_layered_preview(self, painter, preview):
        radius = 10
        painter.setPen(QPen(QColor(color('border_strong')), 1))
        painter.setBrush(QColor(color('canvas')))
        painter.drawRoundedRect(preview, radius, radius)
        self._clip_preview(painter, preview, radius)

        dock = preview.adjusted(5, 5, 0, -5)
        dock.setWidth(max(22, int(preview.width() * 0.25)))
        workspace = preview.adjusted(dock.width() + 10, 5, -5, -5)

        shadow = QColor(0, 0, 0, 28 if is_dark_theme() else 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawRoundedRect(workspace.adjusted(-1, 1, 1, 2), 9, 9)
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface_raised')))
        painter.drawRoundedRect(dock, 7, 7)

        painter.setPen(QPen(QColor(color('border_strong')), 1))
        painter.setBrush(QColor(color('surface')))
        painter.drawRoundedRect(workspace, 9, 9)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color('text_faint')))
        for index in range(3):
            painter.drawRoundedRect(
                dock.left() + 6, dock.top() + 24 + index * 7,
                max(8, dock.width() - 14), 2, 1, 1)

        content_x = workspace.left() + 7
        content_width = max(8, workspace.right() - content_x - 6)
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface_raised')))
        painter.drawRoundedRect(
            content_x, workspace.top() + 7, content_width, 17, 6, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color('text')))
        painter.drawRoundedRect(
            content_x + 5, workspace.top() + 12,
            max(8, int(content_width * 0.52)), 3, 1.5, 1.5)
        painter.setBrush(QColor(color('text_muted')))
        painter.drawRoundedRect(
            content_x, workspace.top() + 30,
            int(content_width * 0.76), 3, 1.5, 1.5)
        painter.setBrush(QColor(color('surface_raised')))
        painter.drawRoundedRect(
            content_x, workspace.bottom() - 18, content_width, 11, 5, 5)
        painter.restore()

    def _paint_compact_preview(self, painter, preview):
        radius = 8
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('canvas')))
        painter.drawRoundedRect(preview, radius, radius)
        self._clip_preview(painter, preview, radius)

        dock = preview.adjusted(5, 5, 0, -5)
        dock.setWidth(max(22, int(preview.width() * 0.25)))
        workspace = preview.adjusted(dock.width() + 10, 5, -5, -5)

        shadow = QColor(0, 0, 0, 28 if is_dark_theme() else 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawRoundedRect(workspace.adjusted(-1, 1, 1, 2), 11, 11)
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface_raised')))
        painter.drawRoundedRect(dock, 7, 7)

        painter.setPen(QPen(QColor(color('border_strong')), 1))
        painter.setBrush(QColor(color('surface')))
        painter.drawRoundedRect(workspace, 11, 11)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color('text_faint')))
        for index in range(3):
            painter.drawRoundedRect(
                dock.left() + 6, dock.top() + 24 + index * 7,
                max(8, dock.width() - 14), 2, 1, 1)

        content_x = workspace.left() + 7
        content_width = max(8, workspace.right() - content_x - 6)
        painter.setBrush(QColor(color('text')))
        painter.drawRoundedRect(
            content_x, workspace.top() + 10,
            max(8, int(content_width * 0.48)), 3, 1.5, 1.5)
        painter.setBrush(QColor(color('text_muted')))
        painter.drawRoundedRect(
            content_x, workspace.top() + 19,
            int(content_width * 0.72), 3, 1.5, 1.5)
        painter.drawRoundedRect(
            content_x, workspace.top() + 27,
            int(content_width * 0.60), 3, 1.5, 1.5)

        capsule = QRect(
            content_x + int(content_width * 0.16), workspace.bottom() - 15,
            int(content_width * 0.78), 10)
        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface_raised')))
        painter.drawRoundedRect(capsule, 5, 5)

        painter.setPen(QPen(QColor(color('border')), 1))
        painter.setBrush(QColor(color('surface')))
        painter.drawRoundedRect(
            content_x, preview.bottom() - 15, content_width, 11, 6, 6)
        painter.restore()


class MessageFrame(QFrame):
    """Reveal secondary controls on pointer hover."""

    def __init__(self, parent=None, motion=None):
        super().__init__(parent)
        self.motion = motion

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Deferred transcript cards can receive their final height after the
        # inner layout was first built. Re-activate so footers stay attached
        # to their content instead of being spread across the extra space.
        layout = self.layout()
        if layout is not None:
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            layout.activate()

    def set_hover_widgets(self, widgets):
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        if not hasattr(self, '_hover_effects'):
            self._hover_effects = []
        for widget in widgets:
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
            effect.setOpacity(0.0)
            self._hover_effects.append(effect)
        self._refresh_actions()

    def set_actions(self, actions):
        self.actions = actions
        self.set_hover_widgets([actions])

    def _refresh_actions(self):
        visible = self.underMouse()
        for effect in getattr(self, '_hover_effects', []):
            self._animate_effect(effect, 1.0 if visible else 0.0)

    def _animate_effect(self, effect, target):
        if self.motion is not None:
            self.motion.animate_value(
                ("hover", id(effect)), effect.opacity(), target,
                effect.setOpacity)
            return
        reduced = bool(QApplication.instance().property('skynet_reduced_motion')) \
            if QApplication.instance() is not None else False
        if reduced:
            effect.setOpacity(target)
            return
        if not hasattr(self, '_hover_animations'):
            self._hover_animations = []
        animation = QPropertyAnimation(effect, b'opacity', self)
        animation.setDuration(110)
        animation.setStartValue(effect.opacity())
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda value=animation: self._hover_animations.remove(value)
            if value in self._hover_animations else None)
        self._hover_animations.append(animation)
        animation.start()

    def enterEvent(self, event):
        for effect in getattr(self, '_hover_effects', []):
            self._animate_effect(effect, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._refresh_actions()
        super().leaveEvent(event)


class Toast(QFrame):
    """Transient, non-modal status message with an optional undo-style action."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('toast')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 9, 9, 9)
        layout.setSpacing(10)
        self.message = QLabel()
        self.message.setObjectName('toastText')
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message, 1)
        self.action_button = QPushButton()
        self.action_button.setObjectName('toastAction')
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_button.hide()
        self.action_button.clicked.connect(self._run_action)
        layout.addWidget(self.action_button)
        self.close_button = DismissButton(self, glyph_size=11)
        self.close_button.setFixedSize(24, 24)
        self.close_button.setAccessibleName('Dismiss notification')
        self.close_button.setToolTip('Dismiss notification')
        self.close_button.clicked.connect(self.dismiss)
        layout.addWidget(self.close_button)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self._callback = None
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 90 if is_dark_theme() else 45))
        self.setGraphicsEffect(shadow)
        self.hide()

    def _clear_prompt_owners(self):
        """Drop stale request ownership when a different message takes over.

        Prompt toasts are persistent and are dismissed by the request that
        owns them. Replacing one with another message (or dismissing it) must
        not leave the old request ID behind, or that request's completion can
        hide an unrelated toast later.
        """
        self.approval_request_id = None
        self.form_request_id = None

    def show_message(self, text, action_text='', callback=None, timeout=5000):
        effect = self.graphicsEffect()
        if effect is not None:
            effect.setColor(QColor(0, 0, 0, 90 if is_dark_theme() else 45))
        self._clear_prompt_owners()
        self.message.setText(text)
        self._callback = callback if action_text else None
        self.action_button.setText(action_text)
        self.action_button.setVisible(bool(action_text and callback))
        self.timer.stop()
        parent = self.parentWidget()
        width = 420
        if parent is not None:
            width = min(max(300, self.sizeHint().width()), max(300, parent.width() - 48))
        self.setFixedWidth(width)
        self.adjustSize()
        self._reposition()
        self.show()
        self.raise_()
        if timeout:
            self.timer.start(max(1200, int(timeout)))

    def dismiss(self):
        self.timer.stop()
        self._callback = None
        self._clear_prompt_owners()
        self.hide()

    def hideEvent(self, event):
        # The parent window can hide us (for example, close-to-tray). Qt stops
        # showing the child but does not mark it explicitly hidden, so the next
        # window show would resurrect the toast with its timer already stopped.
        # A timed toast is stale by then; dismiss it explicitly. Persistent
        # prompt toasts have no active timer and intentionally survive the hide.
        if self.timer.isActive():
            self.dismiss()
        else:
            self.timer.stop()
        super().hideEvent(event)

    def _run_action(self):
        callback = self._callback
        self._callback = None
        self._clear_prompt_owners()
        self.hide()
        if callback:
            callback()

    def _reposition(self):
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 24
        top = margin
        # Ask for the existing menu widget instead of calling QMainWindow.menuBar():
        # menuBar() creates a real QMenuBar and replaces (and deletes) a custom
        # widget installed with setMenuWidget(), which is our window title bar.
        existing_menu = getattr(parent, 'menuWidget', None)
        try:
            bar = existing_menu() if callable(existing_menu) else None
            if bar is not None and bar.isVisible():
                top += bar.height()
        except (AttributeError, RuntimeError):
            pass
        self.move(max(8, (parent.width() - self.width()) // 2), max(8, top))


class ActivityIndicator(QWidget):
    """A quiet, animated footer that follows the current response output."""

    def __init__(self, parent=None, show_timer=True):
        super().__init__(parent)
        self.phase = 0
        self.text = 'Answering…'
        self.show_timer = show_timer
        self.started = time.monotonic()
        self.motion = None
        self._ticker = None
        self.setObjectName('responseActivity')
        self.setFixedHeight(28)
        self.setMinimumWidth(160)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._advance)

    def set_motion(self, motion):
        self.motion = motion
        if self.isVisible():
            self._sync_ticker()

    def _reduced(self):
        if self.motion is not None:
            return not self.motion.resolved.interface_enabled
        app = QApplication.instance()
        return bool(app.property('skynet_reduced_motion')) if app is not None else False

    def _interval(self):
        return 1000 if self._reduced() else 80

    def _sync_ticker(self):
        ticker = getattr(self.motion, "ticker", None)
        if ticker is not None:
            self.timer.stop()
            self._ticker = ticker
            ticker.register(self, self._interval, self._advance)
            return
        if self._ticker is not None:
            self._ticker.unregister(self)
            self._ticker = None
        self.timer.setInterval(self._interval())
        if self.isVisible() and not self.timer.isActive():
            self.timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_ticker()

    def hideEvent(self, event):
        if self._ticker is not None:
            self._ticker.unregister(self)
            self._ticker = None
        self.timer.stop()
        super().hideEvent(event)

    def _advance(self):
        if not self._reduced():
            self.phase = (self.phase + 20) % 360
        self.update()

    def setText(self, text):
        text = str(text or '')
        if text == self.text:
            return
        self.text = text
        self.setAccessibleName(text)
        self.setToolTip(text)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color('text_faint')), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QRect(2, (self.height() - 12) // 2, 12, 12), -self.phase * 16, 265 * 16)
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        if self.show_timer:
            seconds = max(0, int(time.monotonic() - self.started))
            elapsed = f'{seconds // 60}m {seconds % 60:02d}s' if seconds >= 60 else f'{seconds}s'
            elapsed_width = metrics.horizontalAdvance(elapsed) + 8
            text_rect = self.rect().adjusted(23, 0, -elapsed_width - 16, 0)
        else:
            elapsed = ''
            elapsed_width = 0
            text_rect = self.rect().adjusted(23, 0, -8, 0)
        painter.setPen(QColor(color('text_muted')))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         metrics.elidedText(self.text, Qt.TextElideMode.ElideRight, max(0, text_rect.width())))
        if self.show_timer:
            painter.setPen(QColor(color('text_faint')))
            painter.drawText(self.rect().adjusted(self.width() - elapsed_width, 0, -2, 0),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, elapsed)
        painter.end()
