"""History export dialog and batch export action handlers."""

from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QVBoxLayout,
    QWidget,
)

from skynet.chat import (
    TrainingExportOptions,
    export_conversations,
    write_training_jsonl,
)
from skynet.platform.files import write_private_text
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon_pixmap
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.widgets.selectors import Dropdown
from skynet.ui.shared.window_chrome import install_window_chrome

_FORMATS = {
    "markdown": ("Markdown (.md)", ".md", "Markdown files (*.md);;All files (*)"),
    "json": ("JSON (.json)", ".json", "JSON files (*.json);;All files (*)"),
    "jsonl": ("Training JSONL (.jsonl)", ".jsonl", "JSONL files (*.jsonl);;All files (*)"),
}
_FORMAT_ORDER = ("markdown", "json", "jsonl")


def _format_note(format):
    if format == "jsonl":
        return (
            "One JSON object per complete conversation. Use a folder containing "
            "only this file; the trainer reads every .jsonl and .txt beneath it."
        )
    if format == "json":
        return "One JSON array containing every selected conversation."
    return "One Markdown document containing every selected conversation."


def _append_extension(path, extension):
    path = Path(path)
    if path.suffix.lower() == extension:
        return path
    return path.with_suffix(extension) if path.suffix else path.with_name(path.name + extension)


class TrainingExportSignals(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)


class TrainingExportJob(QRunnable):
    """Write one training JSONL export off the GUI thread."""

    def __init__(self, chats, path, options, secrets):
        super().__init__()
        self.chats = chats
        self.path = path
        self.options = options
        self.secrets = tuple(secrets or ())
        self.signals = TrainingExportSignals()
        self._cancel_event = threading.Event()

    def cancel(self):
        self._cancel_event.set()

    def cancelled(self):
        return self._cancel_event.is_set()

    def run(self):
        def report_progress(done, total):
            if not self.cancelled():
                self.signals.progress.emit(int(done), int(total))

        try:
            summary = write_training_jsonl(
                self.chats,
                self.path,
                self.options,
                secrets=self.secrets,
                on_progress=report_progress,
                is_cancelled=self.cancelled,
            )
        except Exception as exc:  # noqa: BLE001 - surface failure to the UI
            self.signals.failed.emit(str(exc))
            return
        self.signals.finished.emit(summary)


class _TrainingExportReceiver(QObject):
    """Marshal background export signals onto the GUI thread."""

    def __init__(self, owner, progress):
        super().__init__()
        self.owner = owner
        self.progress = progress

    @Slot(int, int)
    def progress_changed(self, done, total):
        progress = self.progress
        if progress is None:
            return
        try:
            progress.setMaximum(total)
            progress.setValue(done)
            progress.setLabelText(f"Exporting {done} of {total} conversations…")
        except RuntimeError:
            self.progress = None

    @Slot(object)
    def finished(self, summary):
        self.owner._training_export_finished(summary)

    @Slot(str)
    def failed(self, message):
        self.owner._training_export_failed(message)


class HistoryExportDialog(QDialog):
    """One compact screen of scope, format, and content options."""

    def __init__(self, parent=None, *, scopes, default_scope=None, default_format="markdown"):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setMinimumWidth(520)
        self._scope_ids = {key: ids for _title, key, ids in scopes}
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 24)
        root.setSpacing(14)
        heading = QHBoxLayout()
        heading.setSpacing(11)
        mark = QLabel()
        mark.setObjectName("statIcon")
        mark.setFixedSize(42, 42)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setPixmap(icon_pixmap("database", 21, theme_color("accent"), 1.5))
        heading.addWidget(mark)
        heading_copy = QVBoxLayout()
        heading_copy.setSpacing(1)
        heading_copy.addWidget(label("Export", "dialogTitle"))
        heading_copy.addWidget(label("History as Markdown, JSON, or training JSONL", "eventMeta"))
        heading.addLayout(heading_copy, 1)
        root.addLayout(heading)
        root.addWidget(
            label(
                "Choose conversations and a format. Training JSONL skips "
                "incomplete or empty turns.",
                muted=True,
            )
        )

        card = QFrame()
        card.setObjectName("settingsCard")
        card_shell = QVBoxLayout(card)
        card_shell.setContentsMargins(16, 14, 16, 14)
        card_shell.setSpacing(12)
        form = QFormLayout()
        form.setVerticalSpacing(14)
        form.setHorizontalSpacing(16)

        self.scope = Dropdown()
        self.scope.setAccessibleName("Conversations to export")
        for title, key, _ids in scopes:
            self.scope.addItem(title, key)
        default_index = self.scope.findData(default_scope)
        self.scope.setCurrentIndex(max(default_index, 0))
        form.addRow("Conversations", self.scope)

        self.format = Dropdown()
        self.format.setAccessibleName("Export format")
        for key in _FORMAT_ORDER:
            self.format.addItem(_FORMATS[key][0], key)
        format_index = self.format.findData(default_format)
        self.format.setCurrentIndex(max(format_index, 0))
        form.addRow("Format", self.format)

        include = QWidget()
        include_layout = QVBoxLayout(include)
        include_layout.setContentsMargins(0, 0, 0, 0)
        include_layout.setSpacing(6)
        self.reasoning_check = QCheckBox("Reasoning")
        self.reasoning_check.setChecked(True)
        self.reasoning_check.setToolTip(
            "Write assistant reasoning as the target model's reasoning field."
        )
        self.tools_check = QCheckBox("Tool calls and results")
        self.tools_check.setChecked(True)
        self.tools_check.setToolTip(
            "Write assistant tool calls and their results. Tool output can be "
            "large and may contain project data."
        )
        self.system_check = QCheckBox("System prompt")
        self.system_check.setChecked(True)
        self.system_check.setToolTip(
            "Include the system prompt captured with the conversation's first request."
        )
        self.attachments_check = QCheckBox("Attached file contents")
        self.attachments_check.setChecked(False)
        self.attachments_check.setToolTip(
            "Append user-selected attachment snapshots to user messages. Snapshots can be large."
        )
        for check in (
            self.reasoning_check,
            self.tools_check,
            self.system_check,
            self.attachments_check,
        ):
            include_layout.addWidget(check)
        form.addRow("Include", include)
        self.include_row = include
        self.include_label = form.labelForField(include)
        card_shell.addLayout(form)
        root.addWidget(card)

        self.format_note = label("", muted=True)
        root.addWidget(self.format_note)
        root.addWidget(
            label(
                "Known credentials are redacted. Review exported files before sharing them.",
                muted=True,
            )
        )

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        export_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        export_button.setText("Export…")
        export_button.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        install_window_chrome(self, auto_size=True)

        self.format.currentIndexChanged.connect(self._format_changed)
        self._format_changed()

    def selected_scope(self):
        return str(self.scope.currentData() or "")

    def selected_ids(self):
        return list(self._scope_ids.get(self.selected_scope(), []))

    def selected_format(self):
        return str(self.format.currentData() or "markdown")

    def options(self):
        return TrainingExportOptions(
            include_reasoning=self.reasoning_check.isChecked(),
            include_tools=self.tools_check.isChecked(),
            include_system=self.system_check.isChecked(),
            include_attachments=self.attachments_check.isChecked(),
        )

    def _format_changed(self, _index=None):
        training = self.selected_format() == "jsonl"
        self.include_row.setVisible(training)
        if self.include_label is not None:
            self.include_label.setVisible(training)
        self.format_note.setText(_format_note(self.selected_format()))
        self.adjustSize()


class HistoryBatchExportMixin:
    """Export one or more History conversations in the selected format."""

    def _visible_history_chat_ids(self):
        widget = getattr(self._host, "history_list", None)
        ids = []
        if widget is not None:
            for index in range(widget.count()):
                item = widget.item(index)
                if item is None or item.isHidden():
                    continue
                chat_id = item.data(Qt.ItemDataRole.UserRole)
                if chat_id:
                    ids.append(chat_id)
        if widget is not None:
            return ids
        return [
            chat["id"]
            for chat in self.chats
            if isinstance(chat, dict) and chat.get("id") and not chat.get("archived")
        ]

    @staticmethod
    def _scope_choices(selected_ids, current_ids, all_ids):
        choices = []
        signatures = set()

        def add(title, key, ids):
            signature = tuple(sorted(ids))
            if not signature or signature in signatures:
                return
            signatures.add(signature)
            choices.append((f"{title} ({len(ids)})", key, list(ids)))

        if selected_ids:
            add("Selected conversations", "selected", selected_ids)
        if current_ids and set(current_ids) != set(all_ids):
            add("Current results", "current", current_ids)
            add("All conversations", "all", all_ids)
        else:
            add("All conversations", "all", all_ids)
            add("Current results", "current", current_ids)
        return choices

    def _selected_history_chat_ids(self):
        """Return the conversation IDs highlighted in the History list."""
        widget = getattr(self._host, "history_list", None)
        if widget is None:
            return []
        ids = []
        for item in widget.selectedItems():
            chat_id = item.data(Qt.ItemDataRole.UserRole)
            if chat_id:
                ids.append(chat_id)
        return ids

    def _remember_export_selection(self):
        """Capture the selection before the manage menu can disturb it."""
        self._export_selection_ids = self._selected_history_chat_ids()

    def _export_selected_history(self):
        selected_ids = getattr(self, "_export_selection_ids", None)
        if selected_ids is None:
            selected_ids = self._selected_history_chat_ids()
        self._export_selection_ids = None
        self._export_history(selected_ids, scope="selected" if selected_ids else "current")

    def _export_history(self, chat_ids=None, scope=None, parent=None, default_format="markdown"):
        parent = parent if parent is not None else self.parent
        all_chats = [
            chat
            for chat in self.chats
            if isinstance(chat, dict) and chat.get("id") and not chat.get("archived")
        ]
        all_ids = [chat["id"] for chat in all_chats]
        known_ids = set(all_ids)
        selected_ids = [chat_id for chat_id in (chat_ids or []) if chat_id in known_ids]
        current_ids = [
            chat_id for chat_id in self._visible_history_chat_ids() if chat_id in known_ids
        ]
        choices = self._scope_choices(selected_ids, current_ids, all_ids)
        if not choices:
            QMessageBox.information(parent, "Export", "There are no saved conversations to export.")
            return
        if scope not in {key for _title, key, _ids in choices}:
            scope = choices[0][1]
        if default_format not in _FORMATS:
            default_format = "markdown"
        dialog = HistoryExportDialog(
            parent, scopes=choices, default_scope=scope, default_format=default_format
        )
        if not dialog.exec():
            return

        chosen_ids = dialog.selected_ids()
        export_format = dialog.selected_format()
        options = dialog.options()
        _title, extension, file_filter = _FORMATS[export_format]
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        default_path = Path.home() / f"skynet-history-{stamp}{extension}"
        path, _selected = QFileDialog.getSaveFileName(
            parent, "Export", str(default_path), file_filter
        )
        if not path:
            return
        path = _append_extension(path, extension)

        chosen = set(chosen_ids)
        chats = [chat for chat in all_chats if chat.get("id") in chosen]
        if not chats:
            QMessageBox.information(parent, "Export", "There are no conversations to export.")
            return
        if export_format == "jsonl":
            self._write_training_export(chats, path, options, parent)
            return

        try:
            write_private_text(
                path, export_conversations(chats, export_format, secrets=self._export_secrets())
            )
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(parent, "Export failed", str(exc))
            return
        count = len(chats)
        message = f"Exported {count} conversation{'s' if count != 1 else ''} to {path.name}"
        self.status.show(f"Exported history to {path}", 6000)
        self.toast.show(
            message,
            action_text="Show folder",
            timeout=8000,
            callback=lambda: self._open_export_folder(path),
        )

    def _close_training_export_progress(self):
        progress = getattr(self, "_training_export_progress", None)
        self._training_export_progress = None
        if progress is None:
            return
        try:
            progress.close()
            progress.deleteLater()
        except RuntimeError:
            pass

    def _finish_training_export_state(self):
        self._close_training_export_progress()
        self._training_export_job = None
        self._training_export_receiver = None
        self._training_export_path = None
        self._training_export_parent = None

    def _training_export_finished(self, summary):
        path = getattr(self, "_training_export_path", None)
        parent = getattr(self, "_training_export_parent", None)
        self._finish_training_export_state()
        self._report_training_export(summary, path, parent)

    def _training_export_failed(self, message):
        parent = getattr(self, "_training_export_parent", None)
        self._finish_training_export_state()
        QMessageBox.warning(parent, "Export failed", message)

    def _write_training_export(self, chats, path, options, parent):
        if getattr(self, "_training_export_job", None) is not None:
            QMessageBox.information(parent, "Export", "A training export is already running.")
            return None
        try:
            snapshot = [deepcopy(chat) for chat in chats]
            secrets = tuple(self._export_secrets())
        except Exception as exc:  # noqa: BLE001 - boundary: unreadable conversation
            QMessageBox.warning(parent, "Export failed", str(exc))
            return None

        host = getattr(self, "_host", None)
        pool = getattr(host, "pool", None)
        if pool is None or not callable(getattr(pool, "start", None)):
            try:
                summary = write_training_jsonl(
                    snapshot, path, options, secrets=secrets)
            except (OSError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(parent, "Export failed", str(exc))
                return None
            self._report_training_export(summary, path, parent)
            return summary

        progress = None
        if len(snapshot) > 20:
            progress = QProgressDialog(
                "Preparing training data…", "Cancel", 0, len(snapshot), parent)
            progress.setWindowTitle("Export")
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(400)
            progress.setAutoClose(False)
            progress.setAutoReset(False)
            progress.setValue(0)
            progress.show()

        job = TrainingExportJob(snapshot, path, options, secrets)
        receiver = _TrainingExportReceiver(self, progress)
        job.signals.progress.connect(receiver.progress_changed)
        job.signals.finished.connect(receiver.finished)
        job.signals.failed.connect(receiver.failed)
        if progress is not None:
            progress.canceled.connect(job.cancel)
        self._training_export_job = job
        self._training_export_receiver = receiver
        self._training_export_progress = progress
        self._training_export_path = path
        self._training_export_parent = parent
        try:
            pool.start(job)
        except Exception as exc:  # noqa: BLE001 - boundary: pool may be shutting down
            self._finish_training_export_state()
            QMessageBox.warning(parent, "Export failed", str(exc))
            return None
        return None

    def _report_training_export(self, summary, path, parent):
        if summary.cancelled:
            self.status.show("Export cancelled.", 4000)
            return
        if summary.written == 0:
            details = self._export_skip_text(summary)
            QMessageBox.information(
                parent,
                "Export",
                "No complete conversations were available to export."
                + (f"\n\n{details}" if details else ""),
            )
            return

        count = summary.written
        message = f"Exported {count} conversation{'s' if count != 1 else ''} to {path.name}"
        if summary.skipped:
            message += f" · {summary.skipped} skipped"
        self.status.show(f"Exported history to {path}", 6000)
        if summary.skipped:
            self.toast.show(
                message,
                action_text="Details",
                timeout=8000,
                callback=lambda: self._show_export_details(summary, parent=parent),
            )
        else:
            self.toast.show(
                message,
                action_text="Show folder",
                timeout=8000,
                callback=lambda: self._open_export_folder(path),
            )

    @staticmethod
    def _export_skip_text(summary):
        return "\n".join(
            f"{reason}: {count}" for reason, count in summary.skip_reasons.most_common()
        )

    def _show_export_details(self, summary, parent=None):
        box = QMessageBox(parent if parent is not None else self.parent)
        box.setWindowTitle("Export")
        box.setIcon(QMessageBox.Icon.Information)
        count = summary.written
        box.setText(f"Exported {count} conversation{'s' if count != 1 else ''} to {summary.path}.")
        box.setInformativeText(
            f"{summary.skipped} conversation{'s' if summary.skipped != 1 else ''} skipped."
        )
        details = self._export_skip_text(summary)
        if details:
            box.setDetailedText(details)
        open_button = box.addButton("Show folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is open_button:
            self._open_export_folder(summary.path)

    @staticmethod
    def _open_export_folder(path):
        if path is None:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
