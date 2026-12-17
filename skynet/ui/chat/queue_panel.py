"""Composer-attached runway for prompts waiting to be sent.

The queue is intentionally quiet: a single summary line while a response is
running, expanding into an ordered stack the user can reorder, edit, or remove
without leaving the composer.
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPoint,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QDrag, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.focus import allow_keyboard_focus
from skynet.ui.shared.theme import (
    color,
    icon,
    icon_pixmap,
    presentation_style_spec,
)
from skynet.ui.shared.widgets.components import ElidedLabel

QUEUE_MIME = "application/x-skynet-queue-item"
MAX_VISIBLE_ROWS = 4


def _single_line(text) -> str:
    value = "  ".join(str(text or "").splitlines()).strip()
    return value or "(empty message)"


def _restyle(widget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


def _passive(widget) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


def _motion_enabled() -> bool:
    app = QApplication.instance()
    return app is None or not bool(app.property("skynet_reduced_motion"))


class _ClickableHeader(QWidget):
    """Header surface that toggles the runway without swallowing button clicks."""

    clicked = Signal()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class _QueueGrip(QWidget):
    """Six dots that start a row drag and repaint with the active theme."""

    def __init__(self, panel, index, parent):
        super().__init__(parent)
        self._panel = panel
        self._index = index
        self._press = None
        self.setFixedWidth(14)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag to reorder")
        self.setAccessibleName("Drag to reorder queued message")

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color("text_disabled")))
        center_x = self.width() // 2
        center_y = self.height() // 2
        for offset_x in (-2, 2):
            for offset_y in (-5, 0, 5):
                painter.drawEllipse(QPoint(center_x + offset_x, center_y + offset_y), 1, 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        delta = event.position().toPoint() - self._press
        if delta.manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._panel.start_drag(self._index)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._press = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class QueueRow(QFrame):
    """One queued prompt, with hover actions and local-only drag reordering."""

    def __init__(self, panel, *, kind, index, text, meta, message=None):
        super().__init__(panel)
        self.panel = panel
        self.kind = kind
        self.index = index
        self.message = message
        self._full_text = str(text or "")
        self._drop_target = False
        self.setObjectName("queueRow")
        self.setProperty("dropTarget", False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setAcceptDrops(kind == "local")
        allow_keyboard_focus(self)
        self.setAccessibleName(self._accessible_text())

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 4, 0)
        layout.setSpacing(6)

        if kind == "local":
            self.grip = _QueueGrip(panel, index, self)
        else:
            self.grip = QWidget(self)
            self.grip.setFixedWidth(14)
        layout.addWidget(self.grip)

        self.source_label = QLabel(self)
        self.source_label.setObjectName("queueIndex")
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source_label.setFixedWidth(16)
        _passive(self.source_label)
        layout.addWidget(self.source_label)

        self.text_label = ElidedLabel(_single_line(text), self)
        self.text_label.setObjectName("queueText")
        _passive(self.text_label)
        layout.addWidget(self.text_label, 1)

        self.meta_label = None
        if meta:
            self.meta_label = QLabel(str(meta), self)
            self.meta_label.setObjectName("queueMeta")
            self.meta_label.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            self.meta_label.setMaximumWidth(190)
            self.meta_label.setToolTip(str(meta))
            _passive(self.meta_label)
            layout.addWidget(self.meta_label)

        self.edit_button = None
        if kind == "local":
            self.edit_button = self._action_button("edit", "Edit queued message")
            self.edit_button.clicked.connect(
                lambda checked=False: self.panel.edit_requested.emit(self.index))
            layout.addWidget(self.edit_button)

        self.remove_button = self._action_button(
            "trash" if kind == "local" else "x",
            "Remove queued message" if kind == "local"
            else "Cancel queued OpenCode prompt")
        self.remove_button.clicked.connect(self._remove)
        layout.addWidget(self.remove_button)

        self.setToolTip(self._tooltip())
        self.apply_metrics(panel.row_height, panel.action_size)

    def _action_button(self, glyph, tooltip):
        button = QPushButton(self)
        button.setObjectName("queueRowAction")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setIcon(icon(
            glyph, color("text_faint"), max(10, self.panel.action_size - 8)))
        return button

    def _accessible_text(self):
        if self.kind == "local":
            return f"Queued message {self.index + 1}: {self._full_text}"
        return f"Queued in OpenCode: {self._full_text}"

    def _tooltip(self):
        if self.kind == "local":
            hint = "Double-click to edit · Ctrl+↑/↓ to reorder · Delete to remove"
        else:
            hint = "This prompt is queued on the OpenCode server."
        return f"{self._full_text}\n\n{hint}"

    def apply_metrics(self, row_height, action_size):
        self.setFixedHeight(row_height)
        self.grip.setFixedHeight(row_height)
        self.source_label.setFixedHeight(row_height)
        icon_size = max(10, action_size - 8)
        for button in (self.edit_button, self.remove_button):
            if button is None:
                continue
            button.setFixedSize(action_size, action_size)
            button.setIconSize(QSize(icon_size, icon_size))
        self.refresh_theme()

    def refresh_theme(self):
        if self.kind == "local":
            self.source_label.setText(str(self.index + 1))
            self.source_label.setToolTip(f"Position {self.index + 1} in the local queue")
        else:
            self.source_label.setPixmap(
                icon_pixmap("terminal", 11, color("text_faint")))
            self.source_label.setToolTip("Queued in OpenCode")
        icon_size = max(10, self.panel.action_size - 8)
        if self.edit_button is not None:
            self.edit_button.setIcon(
                icon("edit", color("text_faint"), icon_size))
        glyph = "trash" if self.kind == "local" else "x"
        self.remove_button.setIcon(icon(glyph, color("text_faint"), icon_size))
        self.grip.update()

    def _remove(self):
        if self.kind == "local":
            self.panel.remove_requested.emit(self.index)
        else:
            self.panel.cancel_requested.emit(self.message)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.kind == "local" and event.button() == Qt.MouseButton.LeftButton:
            self.panel.edit_requested.emit(self.index)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if self.kind == "local":
            control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if control and event.key() == Qt.Key.Key_Up and self.index > 0:
                self.panel.move_requested.emit(self.index, self.index - 1)
                event.accept()
                return
            if control and event.key() == Qt.Key.Key_Down:
                self.panel.move_requested.emit(self.index, self.index + 1)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                self.panel.remove_requested.emit(self.index)
                event.accept()
                return
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.panel.edit_requested.emit(self.index)
                event.accept()
                return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if self.kind == "local" and event.mimeData().hasFormat(QUEUE_MIME):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            self._set_drop_target(True)
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self.kind == "local" and event.mimeData().hasFormat(QUEUE_MIME):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self._set_drop_target(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._set_drop_target(False)
        if self.kind != "local" or not event.mimeData().hasFormat(QUEUE_MIME):
            super().dropEvent(event)
            return
        try:
            source = int(bytes(event.mimeData().data(QUEUE_MIME)).decode("utf-8"))
        except (TypeError, ValueError):
            return
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        if source != self.index:
            panel = self.panel
            target = self.index
            QTimer.singleShot(
                0, lambda: panel.move_requested.emit(source, target))

    def _set_drop_target(self, active):
        if self._drop_target == active:
            return
        self._drop_target = active
        self.setProperty("dropTarget", active)
        _restyle(self)


class QueueRunway(QFrame):
    """A compact summary and expandable stack of pending prompts."""

    remove_requested = Signal(int)
    edit_requested = Signal(int)
    move_requested = Signal(int, int)
    cancel_requested = Signal(object)
    resume_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("queueRunway")
        self.setProperty("expanded", False)
        self.setAccessibleName("Queued messages")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._chat_id = None
        self._running = False
        self._was_empty = True
        self._manual_expanded = None
        self._expanded = False
        self._signature = None
        self._local_entries = []
        self._inbox_entries = []
        self._row_widgets = []
        self._row_height = 34
        self._action_size = 24
        self._row_spacing = 2
        self._section_height = 20
        self._pending_focus = None
        self._anim_hide = False

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(14, 6, 10, 6)
        self._root.setSpacing(4)

        self._header = _ClickableHeader(self)
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.clicked.connect(self._toggle)
        self._header_layout = QHBoxLayout(self._header)
        self._header_layout.setContentsMargins(2, 0, 0, 0)
        self._header_layout.setSpacing(6)

        self._glyph = QLabel(self._header)
        self._glyph.setFixedSize(16, 16)
        self._glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _passive(self._glyph)
        self._header_layout.addWidget(self._glyph)

        self._title = QLabel("QUEUED", self._header)
        self._title.setObjectName("queueOverline")
        _passive(self._title)
        self._header_layout.addWidget(self._title)

        self._count_label = QLabel("0", self._header)
        self._count_label.setObjectName("queueCount")
        self._count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _passive(self._count_label)
        self._header_layout.addWidget(self._count_label)

        self._preview = ElidedLabel("", self._header)
        self._preview.setObjectName("queuePreview")
        _passive(self._preview)
        self._header_layout.addWidget(self._preview, 1)
        self._header_layout.addStretch(1)
        self._header_spacer_index = self._header_layout.count() - 1

        self._state_label = QLabel("", self._header)
        self._state_label.setObjectName("queueState")
        _passive(self._state_label)
        self._header_layout.addWidget(self._state_label)

        self._run_button = QPushButton("Run now", self._header)
        self._run_button.setObjectName("queueRun")
        self._run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_button.setAccessibleName("Run queued messages now")
        self._run_button.setToolTip("Send the queued messages now")
        self._run_button.clicked.connect(self.resume_requested.emit)
        self._header_layout.addWidget(self._run_button)

        self._toggle_button = QPushButton(self._header)
        self._toggle_button.setObjectName("queueToggle")
        self._toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_button.clicked.connect(self._toggle)
        self._header_layout.addWidget(self._toggle_button)

        self._divider = QFrame(self)
        self._divider.setObjectName("queueDivider")
        self._divider.setFrameShape(QFrame.Shape.HLine)
        self._divider.setFixedHeight(1)
        self._root.addWidget(self._header)
        self._root.addWidget(self._divider)

        self._body = QScrollArea(self)
        self._body.setObjectName("queueScroll")
        self._body.setFrameShape(QFrame.Shape.NoFrame)
        self._body.setWidgetResizable(True)
        self._body.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._body.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._body.viewport().setAutoFillBackground(False)
        self._rows = QWidget()
        self._rows.setObjectName("queueRows")
        self._rows_layout = QVBoxLayout(self._rows)
        self._rows_layout.setContentsMargins(0, 2, 2, 2)
        self._rows_layout.setSpacing(self._row_spacing)
        self._body.setWidget(self._rows)
        self._root.addWidget(self._body)

        self._height_animation = QVariantAnimation(self)
        self._height_animation.setDuration(140)
        self._height_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._height_animation.valueChanged.connect(
            lambda value: self._body.setFixedHeight(int(value)))
        self._height_animation.finished.connect(self._finish_height_animation)

        self.apply_presentation_metrics(presentation_style_spec().composer)
        self.refresh_theme()
        self._divider.hide()
        self._body.hide()
        self.hide()

    # -- public state -------------------------------------------------

    def count(self):
        return len(self._local_entries) + len(self._inbox_entries)

    def is_expanded(self):
        return self._expanded

    def focus_local(self, index):
        """Focus a local row after the next rebuild, or clear the request."""
        self._pending_focus = None if index is None else max(0, int(index))

    @property
    def row_height(self):
        return self._row_height

    @property
    def action_size(self):
        return self._action_size

    def set_items(self, chat_id, local_entries, inbox_entries, *, running):
        local_entries = list(local_entries or ())
        inbox_entries = list(inbox_entries or ())
        total = len(local_entries) + len(inbox_entries)
        if total == 0:
            self._chat_id = chat_id
            self._local_entries = []
            self._inbox_entries = []
            self._signature = None
            self._manual_expanded = None
            self._was_empty = True
            self._pending_focus = None
            self._set_expanded(False, animate=False)
            self.hide()
            return

        reset = self._chat_id != chat_id or self._was_empty
        if reset:
            self._manual_expanded = None
        self._chat_id = chat_id
        self._running = bool(running)
        self._was_empty = False

        signature = (
            chat_id,
            self._running,
            tuple((entry.get("text", ""), entry.get("meta", ""))
                  for entry in local_entries),
            tuple((entry.get("text", ""), entry.get("meta", ""),
                   id(entry.get("message")))
                  for entry in inbox_entries),
        )
        if signature == self._signature and not self.isHidden():
            self._update_header()
            return
        self._signature = signature
        self._local_entries = local_entries
        self._inbox_entries = inbox_entries
        self._rebuild_rows()

        want = (self._manual_expanded if self._manual_expanded is not None
                else not self._running)
        self._set_expanded(want, animate=self.isVisible())
        self._update_header()
        self.show()

    def apply_presentation_metrics(self, metrics):
        self._row_height = max(30, metrics.action_size + 2)
        self._action_size = max(20, metrics.action_size - 8)
        self._row_spacing = max(2, min(6, metrics.spacing + 2))
        self._section_height = max(16, self._row_height - 14)
        left = max(10, metrics.margins[0] - 4)
        right = max(8, metrics.margins[2] - 4)
        self._root.setContentsMargins(left, 6, right, 6)
        self._header_layout.setSpacing(min(8, metrics.spacing + 4))
        self._rows_layout.setSpacing(self._row_spacing)
        self.setMaximumWidth(metrics.max_width)
        self._run_button.setFixedHeight(self._action_size)
        self._toggle_button.setFixedSize(self._action_size, self._action_size)
        for row in self._row_widgets:
            row.apply_metrics(self._row_height, self._action_size)
        if self._expanded:
            self._body.setFixedHeight(self._desired_body_height())

    def refresh_theme(self):
        self._glyph.setPixmap(icon_pixmap("layers", 13, color("text_faint")))
        self._update_toggle_icon()
        for row in self._row_widgets:
            row.refresh_theme()

    # -- construction -------------------------------------------------

    def _rebuild_rows(self):
        scroll_bar = self._body.verticalScrollBar()
        previous_scroll = scroll_bar.value()
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._row_widgets = []

        for index, entry in enumerate(self._local_entries):
            row = QueueRow(
                self, kind="local", index=index,
                text=entry.get("text", ""), meta=entry.get("meta", ""))
            self._row_widgets.append(row)
            self._rows_layout.addWidget(row)

        if self._inbox_entries:
            if self._local_entries:
                divider = QFrame(self._rows)
                divider.setObjectName("queueSectionDivider")
                divider.setFrameShape(QFrame.Shape.HLine)
                divider.setFixedHeight(1)
                self._rows_layout.addWidget(divider)
            section = QLabel(
                f"IN OPENCODE · {len(self._inbox_entries)}", self._rows)
            section.setObjectName("queueSection")
            self._rows_layout.addWidget(section)
            for entry in self._inbox_entries:
                row = QueueRow(
                    self, kind="inbox", index=0,
                    text=entry.get("text", ""), meta=entry.get("meta", ""),
                    message=entry.get("message"))
                self._row_widgets.append(row)
                self._rows_layout.addWidget(row)

        self._rows_layout.addStretch(1)
        self._rows_layout.activate()
        QTimer.singleShot(0, scroll_bar, lambda: scroll_bar.setValue(previous_scroll))
        if self._pending_focus is not None:
            index = self._pending_focus
            self._pending_focus = None
            for row in self._row_widgets:
                if row.kind == "local" and row.index == index:
                    QTimer.singleShot(0, row, row.setFocus)
                    break

    # -- header -------------------------------------------------------

    def _update_header(self):
        total = self.count()
        self._count_label.setText(str(total))
        first_text = ""
        if self._local_entries:
            first_text = str(self._local_entries[0].get("text", ""))
        elif self._inbox_entries:
            first_text = str(self._inbox_entries[0].get("text", ""))
        self._preview.setText(_single_line(first_text))
        self._preview.setToolTip(first_text)
        self._preview.setVisible(bool(first_text) and not self._expanded)
        self._header.setToolTip(
            first_text if first_text and not self._expanded else "")
        self._header_layout.setStretch(
            self._header_spacer_index, 0 if self._preview.isVisible() else 1)

        if self._running:
            state = "sends after this reply"
        elif self._local_entries:
            state = "paused"
        else:
            state = "waiting in OpenCode"
        self._state_label.setText(state)
        self._run_button.setVisible(bool(self._local_entries) and not self._running)
        self._update_toggle_icon()

    def _update_toggle_icon(self):
        name = "chevron-up" if self._expanded else "chevron-down"
        self._toggle_button.setIcon(icon(name, color("text_faint"), 12))
        label = "Collapse queued messages" if self._expanded else "Expand queued messages"
        self._toggle_button.setToolTip(label)
        self._toggle_button.setAccessibleName(label)

    def _toggle(self):
        self._manual_expanded = not self._expanded
        self._set_expanded(self._manual_expanded, animate=True)

    # -- expansion ----------------------------------------------------

    def _desired_body_height(self):
        rows = self.count()
        if not rows:
            return 0
        visible = min(rows, MAX_VISIBLE_ROWS)
        height = (
            visible * self._row_height
            + max(0, visible - 1) * self._row_spacing
            + 4
        )
        if self._inbox_entries and len(self._local_entries) < MAX_VISIBLE_ROWS:
            height += self._section_height + self._row_spacing
            if self._local_entries:
                height += 1 + self._row_spacing
        return height

    def _set_expanded(self, expanded, *, animate):
        expanded = bool(expanded)
        if expanded != self._expanded:
            self._expanded = expanded
            self.setProperty("expanded", expanded)
            _restyle(self)
        self._divider.setVisible(expanded)
        self._update_toggle_icon()
        if expanded:
            target = self._desired_body_height()
            self._body.show()
            if animate and _motion_enabled() and self._body.height() < target:
                self._animate_height(self._body.height(), target, hide=False)
            else:
                self._height_animation.stop()
                self._anim_hide = False
                self._body.setFixedHeight(target)
        else:
            if animate and _motion_enabled() and self._body.isVisible():
                self._animate_height(self._body.height(), 0, hide=True)
            else:
                self._height_animation.stop()
                self._anim_hide = False
                self._body.setFixedHeight(0)
                self._body.hide()
        self._update_header()

    def _animate_height(self, start, end, *, hide):
        self._height_animation.stop()
        self._anim_hide = bool(hide)
        self._body.setFixedHeight(int(start))
        self._height_animation.setStartValue(int(start))
        self._height_animation.setEndValue(int(end))
        self._height_animation.start()

    def _finish_height_animation(self):
        if self._anim_hide:
            self._body.setFixedHeight(0)
            self._body.hide()
        self._anim_hide = False

    # -- drag ---------------------------------------------------------

    def start_drag(self, source):
        row = next(
            (item for item in self._row_widgets
             if item.kind == "local" and item.index == source), None)
        if row is None:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(QUEUE_MIME, str(source).encode("utf-8"))
        drag.setMimeData(mime)
        pixmap = row.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(QPoint(16, pixmap.height() // 2))
        drag.exec(Qt.DropAction.MoveAction)
