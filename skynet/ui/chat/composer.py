"""Composer, attachments, and starter-prompt behavior."""


from copy import deepcopy
from math import ceil
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from skynet.platform.files import (
    MAX_CONTEXT_BYTES,
    MAX_CONTEXT_FILES,
    context_snapshot,
)
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon_button
from skynet.ui.shared.widgets.attachments import (
    attachment_icon_name,
    attachment_kind,
    attachment_size,
    format_size,
)
from skynet.ui.shared.widgets.components import (
    DismissButton,
    ElidedLabel,
    clear_dialog_button_icons,
    label,
    set_theme_icon,
)
from skynet.ui.shared.widgets.dialogs import ContextDialog

ATTACHMENT_CARD_WIDTH = 112
ATTACHMENT_COLUMNS = 3
DEFAULT_SAVED_PROMPTS = ("Continue",)


class AttachmentCard(QFrame):
    """A compact, fully clickable attachment chip with a hover highlight."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("attachmentCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(ATTACHMENT_CARD_WIDTH)
        self.setMinimumHeight(32)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ComposerFeature:
    """Own composer attachments and starter interactions.

    ``surface`` supplies the composer widgets and the cross-feature actions the
    composer invokes; see ``HostComposerSurface`` for the composed adapter.
    """

    def __init__(
        self, surface, *,
        settings=None,
        settings_service=None,
        context_drafts=None,
        request_for_chat=None,
        current_project_root=None,
        save=None,
        show_toast=None,
    ):
        self.surface = surface
        self.settings = settings if settings is not None else {}
        self.settings_service = settings_service
        self.context_drafts = context_drafts if context_drafts is not None else {}
        self.request_for_chat = request_for_chat if request_for_chat is not None else (
            lambda _chat_id: (None, None))
        self.current_project_root = current_project_root if current_project_root is not None else (
            lambda: "")
        self.save = save if save is not None else (lambda: None)
        self.show_toast = show_toast if show_toast is not None else (
            lambda *args, **kwargs: None)
        self._drop_placeholder = None
        self._initialize_saved_prompts()

    def _refresh_attachment_chips(self, active=False):
        surface = self.surface
        while surface.attachment_chips_layout.count():
            item = surface.attachment_chips_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        files = self.context_drafts.get(surface.active_chat_id, [])
        files = [file for file in files if isinstance(file, dict)
                 and isinstance(file.get('path'), str)
                 and isinstance(file.get('content'), str)]
        surface.attachment_chips.setVisible(bool(files))
        header = getattr(surface, "attachment_header", None)
        if header is not None:
            header.setVisible(bool(files))
        self._update_attachment_badge(len(files))
        if not files:
            return
        total = sum(attachment_size(file) for file in files)
        summary = getattr(surface, "attachment_summary_label", None)
        if summary is not None:
            count = len(files)
            summary.setText(
                f"{count} file{'s' if count != 1 else ''} · {format_size(total)}")
            summary.setToolTip(
                "Attached to the next message"
                + (" · queued while the response runs" if active else ""))
        header_icon = getattr(surface, "attachment_header_icon", None)
        if header_icon is not None:
            set_theme_icon(header_icon, "attach", 12, "accent_alt", 1.4)
        for column in range(3):
            surface.attachment_chips_layout.setColumnStretch(column, 0)
        spacing = surface.attachment_chips_layout.spacing()
        surface.attachment_chips.setMaximumWidth(
            ATTACHMENT_CARD_WIDTH * ATTACHMENT_COLUMNS + spacing * (ATTACHMENT_COLUMNS - 1))
        for index, file in enumerate(files):
            kind = attachment_kind(file["path"])
            size = format_size(attachment_size(file))
            chip = AttachmentCard()
            chip.setToolTip(
                f"{file['path']} · {kind} · {size}\nClick to preview the snapshot")
            chip.setAccessibleName("Preview " + file["path"])
            row = QHBoxLayout(chip)
            row.setContentsMargins(5, 4, 4, 4)
            row.setSpacing(4)
            tile = QLabel(chip)
            tile.setObjectName("attachmentIconTile")
            tile.setFixedSize(18, 18)
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            set_theme_icon(
                tile, attachment_icon_name(file["path"]), 10,
                "accent_alt", 1.5)
            name_label = ElidedLabel(
                Path(file["path"]).name, chip, Qt.TextElideMode.ElideMiddle)
            name_label.setObjectName("attachmentName")
            name_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            remove = DismissButton(glyph_size=8)
            remove.setObjectName("attachmentRemove")
            remove.setIconSize(QSize(8, 8))
            remove.setFixedSize(14, 14)
            remove.setToolTip("Remove " + file["path"])
            remove.setCursor(Qt.CursorShape.PointingHandCursor)
            remove.setAccessibleName("Remove " + file["path"])
            remove.setEnabled(True)
            remove.clicked.connect(
                lambda checked=False, path=file["path"]: self._remove_attachment(path))
            row.addWidget(tile)
            row.addWidget(name_label, 1)
            row.addWidget(remove)
            payload = deepcopy(file)
            chip.clicked.connect(
                lambda value=payload: self._view_attached_files([value]))
            chat_id = surface.active_chat_id
            factory = lambda pos, value=payload, cid=chat_id: surface.attachment_context_menu(value, cid)
            surface.install_context_menu(chip, factory)
            surface.attachment_chips_layout.addWidget(
                chip, index // ATTACHMENT_COLUMNS,
                index % ATTACHMENT_COLUMNS, Qt.AlignmentFlag.AlignLeft)

    def _update_attachment_badge(self, count):
        badge = getattr(self.surface, "attachment_badge", None)
        if badge is None:
            return
        badge.setText("9+" if count > 9 else str(count))
        badge.setVisible(count > 0)

    def _remove_attachment(self, path):
        surface = self.surface
        chat_id = surface.active_chat_id
        self.context_drafts[chat_id] = [
            file for file in self.context_drafts.get(chat_id, [])
            if file["path"] != path]
        surface.update_chat_status()
        self.save()

    def _update_composer_meta(self, *_args):
        surface = self.surface
        if not hasattr(surface, "composer_tokens"):
            return
        text = surface.composer.toPlainText()
        estimate = ceil(len(text) / 4) if text else 0
        surface.composer_tokens.setText(f"~{estimate:,} tokens" if estimate else "")
        if hasattr(surface, "send_button"):
            surface.send_button.setEnabled(bool(text.strip()))
        queue_button = getattr(surface, "queue_composer_button", None)
        if queue_button is not None:
            queue_button.setVisible(
                bool(surface.composer.queue_shortcut_enabled and text.strip()))

    def _composer_focus_changed(self, focused):
        surface = self.surface
        if not hasattr(surface, "composer_shell"):
            return
        surface.composer_shell.setProperty("focus", "true" if focused else "false")
        surface.composer_shell.style().unpolish(surface.composer_shell)
        surface.composer_shell.style().polish(surface.composer_shell)

    def _composer_drop_state_changed(self, active):
        surface = self.surface
        shell = getattr(surface, "composer_shell", None)
        if shell is not None:
            value = "true" if active else "false"
            if shell.property("dropActive") != value:
                shell.setProperty("dropActive", value)
                shell.style().unpolish(shell)
                shell.style().polish(shell)
        composer = getattr(surface, "composer", None)
        if composer is None:
            return
        if active:
            if self._drop_placeholder is None:
                self._drop_placeholder = composer.placeholderText()
            composer.setPlaceholderText("Drop files to attach…")
        elif self._drop_placeholder is not None:
            composer.setPlaceholderText(self._drop_placeholder)
            self._drop_placeholder = None

    def _stop_dictation(self):
        stop = getattr(self.surface, "stop_dictation", None)
        if callable(stop):
            stop()

    def _insert_prompt(self, text):
        """Place a prompt at the composer cursor without replacing the draft."""
        text = str(text).strip()
        if not text:
            return
        self._stop_dictation()
        composer = self.surface.composer
        existing = composer.toPlainText()
        if not existing:
            composer.setPlainText(text)
        else:
            cursor = composer.textCursor()
            before = existing[:cursor.position()]
            after = existing[cursor.position():]
            prefix = ""
            if before:
                prefix = ("" if before.endswith("\n\n") else
                          "\n" if before.endswith("\n") else "\n\n")
            suffix = ""
            if after:
                suffix = ("" if after.startswith("\n\n") else
                          "\n" if after.startswith("\n") else "\n\n")
            cursor.insertText(prefix + text + suffix)
            composer.setTextCursor(cursor)
        composer.setFocus()

    def _start_prompt(self, text):
        self.surface.new_chat()
        self._use_starter(text)

    def _use_starter(self, text):
        self._stop_dictation()
        self.surface.composer.setPlainText(text)
        self.surface.composer.setFocus()

    def _submit_prompt(self, text, delivery="steer", *,
                       failure_message="The prompt could not be submitted."):
        """Submit prompt text now, creating the first chat when needed."""
        surface = self.surface
        text = str(text).strip()
        if not text:
            return
        self._stop_dictation()
        if surface.active_chat_id:
            if not surface.dashboard_submit_prompt(
                    surface.active_chat_id, text, delivery):
                self.show_toast(failure_message, timeout=6000)
            return
        # No conversation exists yet, so use the normal composer path to
        # create one. There is nothing to steer or queue in that case.
        surface.composer.setPlainText(text)
        surface.send_message()

    def _composer_popup(self):
        """Create a popup window with an opaque rounded surface.

        The window itself must be translucent; otherwise its square corners
        show around the rounded pill drawn by ``savedPromptsPopup``.
        """
        popup = QFrame(self.surface.widget, Qt.WindowType.Popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        shell = QVBoxLayout(popup)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        surface = QFrame(popup)
        surface.setObjectName("savedPromptsPopup")
        surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell.addWidget(surface)
        return popup, surface

    def _choose_context_files(self):
        surface = self.surface
        button = getattr(surface, "context_button", None)
        popup, popup_surface = self._composer_popup()
        layout = QVBoxLayout(popup_surface)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        attach_btn = QPushButton("Attach files…", popup_surface)
        attach_btn.setObjectName("quiet")
        attach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        attach_btn.clicked.connect(lambda: (popup.close(), self._pick_context_files()))
        layout.addWidget(attach_btn)

        attached = self.context_drafts.get(surface.active_chat_id, [])
        if attached:
            clear_btn = QPushButton("Clear all attachments", popup_surface)
            clear_btn.setObjectName("quiet")
            clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            clear_btn.clicked.connect(lambda: (popup.close(), self._clear_context_files()))
            layout.addWidget(clear_btn)

        popup.ensurePolished()
        popup.resize(popup.sizeHint())
        if button is not None:
            anchor = button.mapToGlobal(QPoint(0, 0))
            screen = surface.screen().availableGeometry() if surface.screen() else None
            x = anchor.x()
            y = anchor.y() - popup.height() - 6
            if screen is not None:
                x = max(screen.left() + 8,
                        min(x, screen.right() - popup.width() - 8))
                if y < screen.top() + 8:
                    y = anchor.y() + button.height() + 6
                    y = min(y, screen.bottom() - popup.height() - 8)
            popup.move(x, max(0, y))
        else:
            popup.move(QCursor.pos())
        popup.show()

    def _pick_context_files(self):
        """Edit the pending attachments in the shared context dialog."""
        surface = self.surface
        chat_id = surface.active_chat_id
        current = [dict(file) for file in self.context_drafts.get(chat_id, [])]
        dialog = ContextDialog(self.current_project_root(), current, surface.widget)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            files = [dict(file) for file in dialog.files]
        finally:
            dialog.deleteLater()
        if files:
            self.context_drafts[chat_id] = files
            count = len(files)
            self.show_toast(
                f"Attached {count} file{'s' if count != 1 else ''} to the next message.")
        elif current:
            self.context_drafts.pop(chat_id, None)
            self.show_toast("Cleared attachments.")
        else:
            return
        surface.update_chat_status()
        self.save()

    def _clear_context_files(self):
        surface = self.surface
        if not self.context_drafts.get(surface.active_chat_id):
            return
        self.context_drafts.pop(surface.active_chat_id, None)
        surface.update_chat_status()
        self.save()

    def _attach_dropped_files(self, paths):
        self._attach_files(paths)

    def _attach_files(self, paths):
        surface = self.surface
        root = self.current_project_root()
        existing = list(self.context_drafts.get(surface.active_chat_id, []))
        known = {file.get("path") for file in existing}
        try:
            added = context_snapshot(root, paths, confined=False)
        except (ValueError, OSError, UnicodeError) as exc:
            self.show_toast(str(exc), timeout=6500)
            return
        merged = existing + [file for file in added if file.get("path") not in known]
        total = sum(len(file.get("content", "").encode("utf-8")) for file in merged)
        if len(merged) > MAX_CONTEXT_FILES or total > MAX_CONTEXT_BYTES:
            self.show_toast("Selected files would exceed 20 files or 256 KiB combined.", timeout=6500)
            return
        if len(merged) == len(existing):
            self.show_toast("Those files are already attached.")
            return
        self.context_drafts[surface.active_chat_id] = merged
        self.save()
        count = len(merged) - len(existing)
        surface.update_chat_status()
        self.show_toast(f"Attached {count} file{'s' if count != 1 else ''} to the next message.")

    # Composer prompts --------------------------------------------------

    def _saved_prompts(self):
        values = self.settings.get("saved_prompts", [])
        if not isinstance(values, list):
            return []
        return [value for value in values
                if isinstance(value, str) and value.strip()]

    def _set_saved_prompts(self, prompts):
        if self.settings_service is not None:
            self.settings_service.set(
                "saved_prompts", list(prompts), save="immediate")
            return
        self.settings["saved_prompts"] = list(prompts)
        self.save()

    def _initialize_saved_prompts(self):
        """Seed the composer with a useful first prompt, once per profile."""
        if self.settings.get("saved_prompts_seeded", False):
            return
        prompts = self._saved_prompts()
        if not prompts:
            prompts = list(DEFAULT_SAVED_PROMPTS)
        if self.settings_service is not None:
            # The product feature is not constructed yet; persist on the next
            # normal save rather than invoking the save callback during init.
            self.settings_service.set("saved_prompts", prompts, save="none")
            self.settings_service.set("saved_prompts_seeded", True, save="none")
            return
        self.settings["saved_prompts"] = prompts
        self.settings["saved_prompts_seeded"] = True

    def _toggle_saved_prompts(self):
        surface = self.surface
        popup = surface.saved_prompts_popup
        if popup is not None and popup.isVisible():
            popup.close()
            return
        if popup is not None:
            popup.deleteLater()
        popup, popup_surface = self._composer_popup()
        layout = QVBoxLayout(popup_surface)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        entry_row = QHBoxLayout()
        entry_row.setSpacing(6)
        entry = QLineEdit(popup_surface)
        entry.setObjectName("savedPromptEntry")
        entry.setPlaceholderText("Save a prompt")
        entry.setAccessibleName("New prompt")
        entry.returnPressed.connect(lambda: self._add_saved_prompt(entry))
        add = icon_button("plus", "Save prompt", theme_color("text"), 14)
        add.setObjectName("savedPromptAdd")
        add.setFixedSize(32, 32)
        add.clicked.connect(lambda: self._add_saved_prompt(entry))
        entry_row.addWidget(entry, 1)
        entry_row.addWidget(add)
        layout.addLayout(entry_row)

        scroll = QScrollArea(popup_surface)
        scroll.setObjectName("savedPromptsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setAutoFillBackground(False)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)
        scroll.setWidget(body)
        layout.addWidget(scroll)

        surface.saved_prompts_popup = popup
        surface.saved_prompts_scroll = scroll
        surface.saved_prompts_body = body_layout
        surface.saved_prompt_entry = entry

        def forget():
            if surface.saved_prompts_popup is popup:
                surface.saved_prompts_popup = None
            if surface.saved_prompts_scroll is scroll:
                surface.saved_prompts_scroll = None
            if surface.saved_prompts_body is body_layout:
                surface.saved_prompts_body = None
            if surface.saved_prompt_entry is entry:
                surface.saved_prompt_entry = None
        popup.destroyed.connect(lambda *_: forget())

        self._populate_saved_prompts()
        popup.setFixedWidth(380)
        popup.ensurePolished()
        popup.resize(popup.sizeHint())
        button = surface.saved_prompts_button
        anchor = button.mapToGlobal(QPoint(0, 0))
        screen = surface.screen().availableGeometry() if surface.screen() else None
        x = anchor.x()
        y = anchor.y() - popup.height() - 6
        if screen is not None:
            x = max(screen.left() + 8,
                    min(x, screen.right() - popup.width() - 8))
            if y < screen.top() + 8:
                y = anchor.y() + button.height() + 6
                y = min(y, screen.bottom() - popup.height() - 8)
        popup.move(x, max(0, y))
        popup.show()
        entry.setFocus()

    def _populate_saved_prompts(self):
        surface = self.surface
        layout = surface.saved_prompts_body
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        prompts = self._saved_prompts()
        if not prompts:
            empty = label("No prompts yet. Add one above.", "savedPromptEmpty")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        else:
            for text in prompts:
                layout.addWidget(self._saved_prompt_row(text))
        layout.addStretch(1)
        scroll = surface.saved_prompts_scroll
        if scroll is not None:
            rows = max(1, len(prompts))
            # Capsule rows reserve enough height for their 18px radius (plus
            # borders); using the older 34px row height clips their corners.
            height = rows * 38 + (rows - 1) * 6
            scroll.setFixedHeight(min(280, height))

    def _saved_prompt_row(self, text):
        row = QFrame()
        row.setObjectName("savedPromptRow")
        row.setAttribute(Qt.WidgetAttribute.WA_Hover)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 3, 4, 3)
        layout.setSpacing(2)
        prompt = ElidedLabel(text)
        prompt.setObjectName("savedPromptText")
        layout.addWidget(prompt, 1)
        actions = (
            ("send", "Submit prompt (steer while a response is running)",
             lambda: self._submit_saved_prompt(text, "steer")),
            ("clock", "Queue prompt",
             lambda: self._submit_saved_prompt(text, "queue")),
            ("copy", "Copy prompt",
             lambda: self._copy_saved_prompt(text)),
            ("trash", "Remove prompt",
             lambda: self._remove_saved_prompt(text)),
        )
        for icon_name, tooltip, callback in actions:
            button = icon_button(icon_name, tooltip, theme_color("text_muted"), 12)
            button.setObjectName("savedPromptAction")
            button.setFixedSize(26, 26)
            button.clicked.connect(callback)
            layout.addWidget(button)
        return row

    def _add_saved_prompt(self, entry):
        text = entry.text().strip()
        if not text:
            return
        prompts = self._saved_prompts()
        if text in prompts:
            entry.selectAll()
            return
        prompts.insert(0, text)
        self._set_saved_prompts(prompts)
        entry.clear()
        self._populate_saved_prompts()
        entry.setFocus()

    def _remove_saved_prompt(self, text):
        prompts = [prompt for prompt in self._saved_prompts() if prompt != text]
        self._set_saved_prompts(prompts)
        self._populate_saved_prompts()

    def _copy_saved_prompt(self, text):
        self.surface.copy_text(text, "Prompt copied.")

    def _submit_saved_prompt(self, text, delivery="steer"):
        self._close_saved_prompts()
        self._submit_prompt(
            text, delivery,
            failure_message="The prompt could not be submitted.")

    def _close_saved_prompts(self):
        popup = self.surface.saved_prompts_popup
        if popup is not None:
            popup.close()

    def _view_attached_files(self, files):
        dialog = QDialog(self.surface.widget)
        dialog.setWindowTitle('Attached file snapshots')
        dialog.resize(800, 580)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label('These are the file contents sent with this message.', muted=True))
        tabs = QTabWidget()
        for file in files:
            preview = QPlainTextEdit()
            preview.setObjectName('monoEditor')
            preview.setReadOnly(True)
            content = file.get('content')
            if not isinstance(content, str):
                content = (
                    "This file's contents were omitted from saved history.\n"
                    "The path and size metadata are still available."
                )
            preview.setPlainText(content)
            tabs.addTab(preview, file.get('path', 'Attachment'))
        layout.addWidget(tabs)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        clear_dialog_button_icons(close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()
        dialog.deleteLater()
