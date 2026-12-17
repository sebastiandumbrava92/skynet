"""Context file attachment dialog."""

from math import ceil
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
)

from skynet.platform.files import (
    MAX_CONTEXT_BYTES,
    MAX_CONTEXT_FILES,
    context_snapshot,
)
from skynet.ui.shared.theme import color, icon, icon_pixmap
from skynet.ui.shared.widgets.attachments import (
    attachment_icon_name,
    attachment_kind,
    attachment_size,
    format_size,
)
from skynet.ui.shared.widgets.components import label
from skynet.ui.shared.window_chrome import install_window_chrome


class ContextDialog(QDialog):
    def __init__(self, root, files, parent=None):
        super().__init__(parent)
        self.root = root
        self.files = [dict(file) for file in files]
        self.setObjectName("contextDialog")
        self.setWindowTitle("Attach files")
        self.resize(900, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        install_window_chrome(self)
        heading = QHBoxLayout()
        heading.setSpacing(11)
        mark = QLabel()
        mark.setObjectName("statIcon")
        mark.setFixedSize(42, 42)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setPixmap(icon_pixmap("attach", 21, color("accent"), 1.5))
        heading.addWidget(mark)
        heading_copy = QVBoxLayout()
        heading_copy.setSpacing(1)
        heading_copy.addWidget(label("Attach files", "dialogTitle"))
        heading_copy.addWidget(label("Add text snapshots to your next message.", "eventMeta"))
        heading.addLayout(heading_copy, 1)
        layout.addLayout(heading)
        note = QLabel(
            f"Up to {MAX_CONTEXT_FILES} text files, 256 KiB combined. Files are "
            "read locally and sent with the message."
        )
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setObjectName("muted")
        layout.addWidget(note)
        actions = QHBoxLayout()
        actions.setSpacing(7)
        add = QPushButton("Add files…")
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        self.remove = QPushButton("Remove selected")
        self.remove.setObjectName("quiet")
        self.remove.clicked.connect(self._remove)
        actions.addWidget(add)
        actions.addWidget(self.remove)
        actions.addStretch(1)
        layout.addLayout(actions)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        self.list = QListWidget()
        self.list.setObjectName("contextFileList")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setIconSize(QSize(17, 17))
        self.list.setSpacing(1)
        self.list.currentRowChanged.connect(self._preview)
        split.addWidget(self.list)
        preview_pane = QFrame()
        preview_pane.setObjectName("contextPreviewPane")
        preview_shell = QVBoxLayout(preview_pane)
        preview_shell.setContentsMargins(10, 9, 10, 10)
        preview_shell.setSpacing(6)
        preview_head = QHBoxLayout()
        preview_head.setSpacing(8)
        self.preview_name = label("No file selected", "contextPreviewName")
        self.preview_meta = label("", "contextPreviewMeta")
        preview_head.addWidget(self.preview_name, 1)
        preview_head.addWidget(self.preview_meta)
        preview_shell.addLayout(preview_head)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setObjectName("monoEditor")
        self.preview.setPlaceholderText(
            "Add or select a file to preview its snapshot before sending."
        )
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        preview_shell.addWidget(self.preview, 1)
        split.addWidget(preview_pane)
        split.setSizes([300, 550])
        layout.addWidget(split, 1)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.summary = label("", "contextSummary")
        footer.addWidget(self.summary)
        footer.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setObjectName("primary")
        for button in buttons.buttons():
            button.setIcon(QIcon())
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        layout.addLayout(footer)
        self._refresh()

    def _refresh(self):
        self.list.clear()
        for file in self.files:
            item = QListWidgetItem(
                icon(attachment_icon_name(file["path"]), color("text_faint"), 16), file["path"]
            )
            item.setToolTip(file["path"])
            self.list.addItem(item)
        self.list.setCurrentRow(0 if self.files else -1)
        size = sum(attachment_size(file) for file in self.files)
        tokens = ceil(sum(len(file.get("content", "")) for file in self.files) / 4)
        count = len(self.files)
        self.summary.setText(
            f"{count} file{'s' if count != 1 else ''} · {format_size(size)} · ~{tokens:,} tokens"
        )
        self.ok_button.setText(
            f"Use {count} file{'s' if count != 1 else ''}" if count else "Clear attachments"
        )
        self.remove.setEnabled(bool(self.files))
        if not self.files:
            self.preview.clear()
            self.preview_name.setText("No file selected")
            self.preview_meta.setText("")
        else:
            self._preview(self.list.currentRow())

    def _preview(self, row):
        if 0 <= row < len(self.files):
            file = self.files[row]
            path = Path(file["path"])
            self.preview.setPlainText(file["content"])
            self.preview_name.setText(path.name)
            parent = path.parent.as_posix()
            self.preview_meta.setText(
                f"{attachment_kind(file['path'])} · "
                f"{format_size(attachment_size(file))}"
                + (f" · {parent}" if parent not in ("", ".") else "")
            )
        elif not self.files:
            self.preview.clear()
            self.preview_name.setText("No file selected")
            self.preview_meta.setText("")

    def _add(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select text files", self.root or str(Path.home())
        )
        if not paths:
            return
        try:
            added = context_snapshot(self.root, paths, confined=False)
            combined = {file["path"]: file for file in self.files}
            combined.update({file["path"]: file for file in added})
            files = list(combined.values())
            if (
                len(files) > MAX_CONTEXT_FILES
                or sum(len(f["content"].encode("utf-8")) for f in files) > MAX_CONTEXT_BYTES
            ):
                raise ValueError(
                    "Selection exceeds 20 files or 256 KiB combined. Remove files first."
                )
            self.files = files
        except (OSError, UnicodeError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot attach files", str(exc))
        self._refresh()

    def _remove(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.files):
            self.files.pop(row)
        self._refresh()
