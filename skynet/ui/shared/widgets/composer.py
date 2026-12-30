"""Focused composer widgets."""

import math
import re

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QIcon,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QPlainTextEdit,
    QWidget,
)

from skynet.settings import normalize_composer_glow_style
from skynet.ui.shared.theme import color
from skynet.ui.shared.widgets.code_block import CodeBlock as CodeBlock
from skynet.ui.shared.widgets.context_menu import standardize_context_menu


class ComposerShell(QFrame):
    """The composer card; accepts file drops outside the text editor."""

    files_dropped = Signal(list)
    drop_state_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._glow_enabled = True
        self._glow_style = "perimeter"
        self._glow_intensity = 0.0
        self._sweep_angle = 0.0
        self._glow_anim = QVariantAnimation(self)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glow_anim.valueChanged.connect(self._on_glow_value)
        self._glow_anim.finished.connect(self._on_glow_finished)
        # The comet loops for as long as the border is lit, so the motion never
        # freezes at 360 degrees while the trailing glow is still fading out.
        self._sweep_anim = QVariantAnimation(self)
        self._sweep_anim.setDuration(900)
        self._sweep_anim.setLoopCount(-1)
        self._sweep_anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._sweep_anim.setStartValue(0.0)
        self._sweep_anim.setEndValue(360.0)
        self._sweep_anim.valueChanged.connect(self._on_sweep_value)
        self._glow_decay_timer = QTimer(self)
        self._glow_decay_timer.setSingleShot(True)
        self._glow_decay_timer.timeout.connect(self._decay_glow)
        self._center_overlay = None
        self._center_overlay_layout = None
        self._overlay_watchers = []
        self._positioning_center_overlay = False

    _OVERLAY_PADDING = 6
    _OVERLAY_LAYOUT_EVENTS = (
        QEvent.Type.LayoutRequest,
        QEvent.Type.Show,
        QEvent.Type.StyleChange,
        QEvent.Type.FontChange,
        QEvent.Type.ChildAdded,
        QEvent.Type.ChildRemoved,
    )
    _OVERLAY_CHILD_EVENTS = (
        QEvent.Type.Resize,
        QEvent.Type.Move,
        QEvent.Type.Show,
        QEvent.Type.Hide,
        QEvent.Type.ShowToParent,
        QEvent.Type.HideToParent,
        QEvent.Type.LayoutRequest,
        QEvent.Type.StyleChange,
        QEvent.Type.FontChange,
    )

    def set_center_overlay(self, widget, controls_layout):
        """Centre a mouse-transparent overlay in the controls row's free gap.

        The overlay is not part of the composer layouts, so it never shifts
        tokens, the mic or send. ``fit_width`` (when present) chooses the
        densest rack that fits a free gap; ties prefer the gap closest to the
        row centre. The rack stays centred on the row when that is clear of the
        controls, otherwise it centres in its gap. It follows layout changes
        such as token-count updates, control visibility, style changes, and
        window resizing.
        """
        self._clear_overlay_watchers()
        self._center_overlay = widget
        self._center_overlay_layout = controls_layout
        if widget is not None:
            widget.setParent(self)
            widget.raise_()
        self._watch_overlay_widgets()
        self._position_center_overlay()

    def _watch_overlay_widgets(self):
        for child in self.findChildren(QWidget):
            self._watch_overlay_widget(child)

    def _watch_overlay_widget(self, widget):
        watchers = getattr(self, "_overlay_watchers", None)
        if watchers is None:
            return
        if widget is None or widget in watchers:
            return
        try:
            widget.installEventFilter(self)
        except RuntimeError:
            return
        self._overlay_watchers.append(widget)

    def _clear_overlay_watchers(self):
        for widget in getattr(self, "_overlay_watchers", ()):
            try:
                widget.removeEventFilter(self)
            except RuntimeError:
                pass
        self._overlay_watchers = []

    def event(self, event):
        event_type = event.type()
        result = super().event(event)
        if event_type == QEvent.Type.ChildAdded:
            child = event.child()
            if (isinstance(child, QWidget)
                    and hasattr(self, "_overlay_watchers")):
                self._watch_overlay_widget(child)
                for descendant in child.findChildren(QWidget):
                    self._watch_overlay_widget(descendant)
        if event_type in self._OVERLAY_LAYOUT_EVENTS:
            self._reposition_visible_overlay(event_type == QEvent.Type.Show)
        return result

    def eventFilter(self, watched, event):
        event_type = event.type()
        if event_type in self._OVERLAY_CHILD_EVENTS:
            self._reposition_visible_overlay(event_type == QEvent.Type.Show)
        return super().eventFilter(watched, event)

    def _reposition_visible_overlay(self, force=False):
        if (getattr(self, "_positioning_center_overlay", False)
                or getattr(self, "_center_overlay", None) is None):
            return
        if force or self._center_overlay.isVisible():
            self._position_center_overlay()

    def _center_overlay_free_gaps(self, widget, row):
        """Return free horizontal spans in ``row`` as ``(left, right)`` pairs.

        Coordinates are shell-relative with an exclusive right edge. Any
        visible widget vertically intersecting the row blocks its horizontal
        span, so labels, buttons, and nested controls all count as obstacles.
        """
        row_left = row.left()
        row_right = row.right() + 1
        obstacles = []
        for child in self.findChildren(QWidget):
            if child is widget or widget.isAncestorOf(child):
                continue
            try:
                visible = child.isVisibleTo(self)
            except RuntimeError:
                continue
            if not visible or child.width() <= 0 or child.height() <= 0:
                continue
            origin = child.mapTo(self, QPoint(0, 0))
            top = origin.y()
            bottom = top + child.height() - 1
            if bottom < row.top() or top > row.bottom():
                continue
            left = max(row_left, origin.x())
            right = min(row_right, origin.x() + child.width())
            if right > left:
                obstacles.append((left, right))
        obstacles.sort()
        merged = []
        for left, right in obstacles:
            if merged and left <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], right))
            else:
                merged.append((left, right))
        free = []
        cursor = row_left
        for left, right in merged:
            if left > cursor:
                free.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < row_right:
            free.append((cursor, row_right))
        return free

    def _position_center_overlay(self):
        if self._positioning_center_overlay:
            return
        widget = self._center_overlay
        row_layout = self._center_overlay_layout
        if widget is None or row_layout is None:
            return
        self._positioning_center_overlay = True
        try:
            root_layout = self.layout()
            if root_layout is not None:
                root_layout.activate()
            row = row_layout.geometry()
            if not row.isValid() or row.width() <= 0:
                return
            gaps = self._center_overlay_free_gaps(widget, row)
            padding = self._OVERLAY_PADDING
            row_center2 = row.left() + row.right()
            fit = getattr(widget, "fit_width", None)
            chosen = None
            if callable(fit):
                best_score = None
                for left, right in gaps:
                    usable = right - left - 2 * padding
                    if usable <= 0:
                        continue
                    if not fit(usable):
                        continue
                    width = widget.width()
                    gap_center2 = left + right - 1
                    score = (
                        width,
                        -abs(gap_center2 - row_center2),
                        right - left,
                    )
                    if best_score is None or score > best_score:
                        best_score = score
                        chosen = (left, right, usable)
                if chosen is None:
                    # No density fits. Keep the meter mounted but unpainted
                    # and park it outside the clipped shell so its geometry
                    # cannot overlap the row controls until more room appears.
                    fit(0)
                    widget.move(-widget.width(), -widget.height())
                    return
                fit(chosen[2])
            elif gaps:
                left, right = max(gaps, key=lambda gap: gap[1] - gap[0])
                chosen = (left, right, 0)
            else:
                chosen = (row.left(), row.right() + 1, 0)

            left, right = chosen[0], chosen[1]
            width = widget.width()
            height = widget.height()
            if width > row.width():
                x = row.left()
            else:
                row_center_x = row.center().x()
                centered_x = row_center_x - (width - 1) // 2
                centered_fits = (
                    left <= row_center_x < right
                    and centered_x - left >= padding
                    and right - (centered_x + width) >= padding
                )
                if centered_fits:
                    x = centered_x
                else:
                    x = left + (right - left - width) // 2
                x = max(row.left(), min(x, row.right() - width + 1))
            if height > row.height():
                y = row.top()
            else:
                y = row.top() + (row.height() - height) // 2
                y = max(row.top(), min(y, row.bottom() - height + 1))
            widget.move(x, y)
            widget.raise_()
        finally:
            self._positioning_center_overlay = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_center_overlay()

    @property
    def glow_intensity(self):
        return self._glow_intensity

    @property
    def glow_style(self):
        return self._glow_style

    def set_glow_style(self, style):
        normalized = normalize_composer_glow_style(style)
        self._glow_style = normalized
        if normalized != "sweep":
            self._sweep_anim.stop()
        self.set_glow_enabled(normalized != "off")
        if normalized == "sweep" and self._glow_intensity > 0.005:
            self._ensure_sweep()

    def set_glow_enabled(self, enabled):
        self._glow_enabled = bool(enabled)
        if not self._glow_enabled:
            self.reset_glow()

    def reset_glow(self):
        """Stop any glow motion and return the border to rest."""
        self._glow_decay_timer.stop()
        self._glow_anim.stop()
        self._sweep_anim.stop()
        self._glow_intensity = 0.0
        self.update()

    def _ensure_sweep(self):
        if (self._glow_enabled and self._glow_style == "sweep"
                and self._sweep_anim.state() != QVariantAnimation.State.Running):
            self._sweep_anim.start()

    def pulse_typing(self):
        """Glow border at 50% while typing, then decay after idle."""
        if not self._glow_enabled or self._glow_style == "off":
            return
        self._animate_glow(0.5, duration_ms=110)
        self._ensure_sweep()
        self._glow_decay_timer.start(350)

    def pulse_submit(self):
        """Glow border at 100% on Enter submit, then decay."""
        if not self._glow_enabled or self._glow_style == "off":
            return
        self._animate_glow(1.0, duration_ms=90)
        self._ensure_sweep()
        self._glow_decay_timer.start(400)

    def _animate_glow(self, target, *, duration_ms):
        self._glow_anim.stop()
        self._glow_anim.setDuration(duration_ms)
        self._glow_anim.setStartValue(self._glow_intensity)
        self._glow_anim.setEndValue(float(target))
        self._glow_anim.start()

    def _decay_glow(self):
        self._animate_glow(0.0, duration_ms=260)

    def _on_glow_value(self, value):
        self._glow_intensity = float(value)
        self.update()

    def _on_glow_finished(self):
        # The border has finished fading to rest, so park the comet too.
        if self._glow_intensity <= 0.005:
            self._sweep_anim.stop()

    def _on_sweep_value(self, value):
        self._sweep_angle = float(value)
        self.update()

    _RADIUS_RE = re.compile(
        r"QFrame#composerShell\s*\{[^}]*border-radius:\s*(\d+(?:\.\d+)?)px",
        re.DOTALL,
    )

    def _glow_radius(self, rect: QRectF) -> float:
        radius = getattr(self, "_glow_radius_cache", None)
        if radius is None:
            app = QApplication.instance()
            app_qss = app.styleSheet() if isinstance(app, QApplication) else ""
            qss = "\n".join(s for s in (app_qss, self.styleSheet()) if s)
            matches = self._RADIUS_RE.findall(qss)
            radius = float(matches[-1]) if matches else 16.0
            self._glow_radius_cache = radius
        return min(radius, rect.height() / 2.0)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.StyleChange:
            self._glow_radius_cache = None
        super().changeEvent(event)

    # The comet's bright head sits at gradient stop 0.62, well clear of the
    # conical gradient's 0/1 seam. That keeps the head a smooth rounded falloff
    # instead of the hard radial cut a head parked on the seam produces. The
    # tail runs toward the smaller stops so it trails behind the counter-clockwise
    # travel instead of being dragged in front of the head.
    _SWEEP_PEAK = 0.62
    _SWEEP_STOPS = (
        (0.000, 0.00),
        (0.240, 0.00),
        (0.370, 0.00),
        (0.450, 0.12),
        (0.530, 0.28),
        (0.585, 0.55),
        (0.620, 1.00),
        (0.625, 0.85),
        (0.640, 0.38),
        (0.670, 0.10),
        (0.720, 0.02),
        (0.940, 0.00),
        (1.000, 0.00),
    )
    # Progressively wider, fainter strokes soften the comet into a bloom
    # instead of leaving a single hard-edged stripe on the border.
    _SWEEP_BLOOM = ((3.8, 0.10), (2.4, 0.20), (1.6, 0.34))

    def _paint_sweep(self, painter, rect, radius, accent, intensity):
        base = self._alpha(accent, 0.14 * intensity)
        painter.setPen(QPen(base, 1.4))
        painter.drawRoundedRect(rect, radius, radius)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        # Traverse the clockwise rounded path backwards to match the
        # counter-clockwise spin used by BusySpinner.
        phase = (1.0 - (self._sweep_angle % 360.0) / 360.0) % 1.0
        head = path.pointAtPercent(phase)
        # Pin the gradient's bright stop to the head's actual spot on the
        # perimeter, so the light travels at an even pace instead of racing
        # across the long edges of a wide composer.
        head_angle = math.degrees(math.atan2(
            rect.center().y() - head.y(), head.x() - rect.center().x()))
        start = head_angle - self._SWEEP_PEAK * 360.0

        def comet(scale):
            grad = QConicalGradient(rect.center(), start)
            for stop, value in self._SWEEP_STOPS:
                grad.setColorAt(stop, self._alpha(accent, value * intensity * scale))
            return QBrush(grad)

        width = 1.9 + 1.2 * intensity
        style = Qt.PenStyle.SolidLine
        cap = Qt.PenCapStyle.RoundCap
        join = Qt.PenJoinStyle.RoundJoin
        for spread, scale in self._SWEEP_BLOOM:
            painter.setPen(QPen(comet(scale), width * spread, style, cap, join))
            painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QPen(comet(1.0), width, style, cap, join))
        painter.drawRoundedRect(rect, radius, radius)

        # A soft round head keeps the comet reading as a light rather than a
        # clipped stripe.
        head_radius = 3.0 + 1.6 * intensity
        glow = QRadialGradient(head, head_radius)
        glow.setColorAt(0.0, self._alpha(accent, 0.85 * intensity))
        glow.setColorAt(0.45, self._alpha(accent, 0.40 * intensity))
        glow.setColorAt(1.0, self._alpha(accent, 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(head, head_radius, head_radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow_intensity <= 0.005:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(color("accent"))
        intensity = self._glow_intensity
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        radius = self._glow_radius(rect)
        if self._glow_style == "halo":
            # A soft edge-hugging bloom. Concentric inset strokes fade toward
            # the card's center, so the light stays on the frame instead of
            # tinting the prompt, and the effect scales with any card width.
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            painter.save()
            painter.setClipPath(path)
            steps = 9
            for step in range(steps):
                inset = step * 1.5
                fade = (1.0 - step / steps) ** 1.8
                stroke = self._alpha(accent, 0.30 * intensity * fade)
                painter.setPen(QPen(stroke, 2.2))
                inner_radius = max(2.0, radius - inset)
                painter.drawRoundedRect(
                    rect.adjusted(inset, inset, -inset, -inset),
                    inner_radius, inner_radius)
            painter.restore()
            rim = self._alpha(accent, 0.55 * intensity)
            painter.setPen(QPen(rim, 1.1))
            painter.drawRoundedRect(rect, radius, radius)
            return
        if self._glow_style == "sweep":
            self._paint_sweep(painter, rect, radius, accent, intensity)
            return
        outer = self._alpha(accent, 0.28 * intensity)
        inner = self._alpha(accent, 0.75 * intensity)
        painter.setPen(QPen(outer, 2.0 + 2.5 * intensity))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QPen(inner, 1.5))
        painter.drawRoundedRect(rect, radius, radius)

    @staticmethod
    def _alpha(source, alpha):
        result = QColor(source)
        result.setAlphaF(max(0.0, min(1.0, float(alpha))))
        return result

    def _set_drop_active(self, active):
        value = 'true' if active else 'false'
        if self.property('dropActive') == value:
            return
        self.setProperty('dropActive', value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.drop_state_changed.emit(bool(active))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._set_drop_active(True)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        self._set_drop_active(False)
        paths = [url.toLocalFile() for url in event.mimeData().urls()
                 if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class Composer(QPlainTextEdit):
    submitted = Signal()
    queue_requested = Signal()
    focus_changed = Signal(bool)
    files_dropped = Signal(list)
    drop_state_changed = Signal(bool)
    escape_pressed = Signal()
    typing_activity = Signal()

    def __init__(self, parent=None, *, min_height=62, min_lines=2):
        super().__init__(parent)
        self._min_height = max(1, int(min_height))
        self._min_lines = max(1, int(min_lines))
        self.setMinimumHeight(self._min_height)
        self.setMaximumHeight(220)
        self._apply_presentation_metrics()
        self.queue_shortcut_enabled = False
        self.send_key = "enter"
        self.setAcceptDrops(True)
        self.textChanged.connect(self._resize_to_text)
        self.document().documentLayout().documentSizeChanged.connect(self._resize_to_text)

    def _apply_presentation_metrics(self):
        self.setMinimumHeight(self._min_height)
        self._resize_to_text()

    def apply_presentation_metrics(self, *, min_height, min_lines):
        """Apply style-owned height metrics without touching text content."""
        self._min_height = max(1, int(min_height))
        self._min_lines = max(1, int(min_lines))
        self._apply_presentation_metrics()

    def _resize_to_text(self, *_args):
        if getattr(self, '_resizing', False):
            return
        self._resizing = True
        try:
            lines = max(
                self._min_lines,
                self.document().documentLayout().documentSize().height())
            target = max(
                self._min_height,
                min(220, int(lines * self.fontMetrics().lineSpacing()) + 22))
            if self.height() != target:
                self.setFixedHeight(target)
        finally:
            self._resizing = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_to_text()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    def _set_drop_active(self, active):
        value = 'true' if active else 'false'
        if self.property('dropActive') == value:
            return
        self.setProperty('dropActive', value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.drop_state_changed.emit(bool(active))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._set_drop_active(True)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        self._set_drop_active(False)
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _minimal_context_menu(self):
        """Return the editor menu without platform icons or shortcut hints."""
        menu = self.createStandardContextMenu()
        for action in menu.actions():
            if action.isSeparator():
                continue
            action.setIcon(QIcon())
            action.setText(action.text().split('\t', 1)[0])
        return standardize_context_menu(menu)

    def contextMenuEvent(self, event):
        menu = self._minimal_context_menu()
        menu.exec(event.globalPos())
        menu.deleteLater()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent):
        if (self.queue_shortcut_enabled and event.key() == Qt.Key.Key_Tab
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.queue_requested.emit()
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Down
                and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                             | Qt.KeyboardModifier.AltModifier
                                             | Qt.KeyboardModifier.MetaModifier)):
            cursor = self.textCursor()
            below = QTextCursor(cursor)
            # While there is a line below, move through it normally (including
            # soft-wrapped and multi-line drafts). Once the cursor is on the
            # last line, Down jumps to the end of the draft instead of doing
            # nothing.
            if (not cursor.hasSelection()
                    and not below.movePosition(QTextCursor.MoveOperation.Down)):
                # Shift+Down jumps to the end like a plain Down, but keeps the
                # anchor so the skipped text is selected just like a normal
                # keyboard selection.
                mode = (QTextCursor.MoveMode.KeepAnchor
                        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                        else QTextCursor.MoveMode.MoveAnchor)
                cursor.movePosition(QTextCursor.MoveOperation.End, mode)
                self.setTextCursor(cursor)
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape:
            self.escape_pressed.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            if self.send_key == "ctrl+enter":
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self._pulse_shell_submit()
                    self.submitted.emit()
                    event.accept()
                    return
                self._pulse_shell_typing()
                super().keyPressEvent(event)
                return
            self._pulse_shell_submit()
            self.submitted.emit()
            event.accept()
            return
        if self._is_typing_key(event):
            self._pulse_shell_typing()
        super().keyPressEvent(event)

    @staticmethod
    def _is_typing_key(event: QKeyEvent):
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            return True
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                | Qt.KeyboardModifier.AltModifier
                                | Qt.KeyboardModifier.MetaModifier):
            return False
        return bool(event.text())

    def _composer_shell(self):
        parent = self.parent()
        while parent is not None:
            if isinstance(parent, ComposerShell):
                return parent
            parent = parent.parent()
        return None

    def _pulse_shell_typing(self):
        self.typing_activity.emit()
        shell = self._composer_shell()
        if shell is not None:
            shell.pulse_typing()

    def _pulse_shell_submit(self):
        shell = self._composer_shell()
        if shell is not None:
            shell.pulse_submit()

