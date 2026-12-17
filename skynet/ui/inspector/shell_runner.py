"""Inline local shell command runner widget and process lifecycle."""

from __future__ import annotations

import os

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
)

from skynet.ui.inspector.output import strip_ansi

MAX_SHELL_OUTPUT_CHARS = 200_000
_SHELL_OUTPUT_TRIM_SLACK = 32_000


class ShellCommandRunner:
    """Own the inline runner panel and one local QProcess at a time."""

    def __init__(self, parent):
        self.parent = parent
        self.process = None
        self.frame = None
        self.label = None
        self.status = None
        self.stop_button = None
        self.close_button = None
        self.output = None

    def build(self, layout):
        self.frame = QFrame(self.parent)
        self.frame.setObjectName("shellRunner")
        self.frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        runner_layout = QVBoxLayout(self.frame)
        runner_layout.setContentsMargins(10, 8, 10, 8)
        runner_layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.label = QLabel()
        self.label.setObjectName("shellCommandText")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = QLabel()
        self.status.setObjectName("shellExit")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("quiet")
        self.stop_button.setAccessibleName("Stop re-run command")
        self.stop_button.clicked.connect(self.stop)
        self.close_button = QPushButton("Close")
        self.close_button.setObjectName("quiet")
        self.close_button.setAccessibleName("Close command runner")
        self.close_button.clicked.connect(self.close)
        header.addWidget(self.label, 1)
        header.addWidget(self.status)
        header.addWidget(self.stop_button)
        header.addWidget(self.close_button)
        runner_layout.addLayout(header)

        self.output = QTextEdit()
        self.output.setObjectName("shellOutputBrowser")
        self.output.setReadOnly(True)
        self.output.setMaximumHeight(180)
        runner_layout.addWidget(self.output)

        self.frame.hide()
        layout.addWidget(self.frame)

    def run(self, command, cwd):
        self.stop()
        old = self.process
        if old is not None:
            try:
                old.readyReadStandardOutput.disconnect()
                old.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            old.deleteLater()
            self.process = None
        self.label.setText(f"$ {command}")
        self.label.setToolTip(cwd or "~")
        self.status.setText("running")
        self.output.clear()
        self.stop_button.setEnabled(True)
        self.frame.show()

        process = QProcess(self.parent)
        process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels)
        if cwd:
            process.setWorkingDirectory(cwd)
        process.readyReadStandardOutput.connect(
            lambda proc=process: self.read_output(proc))
        process.finished.connect(
            lambda code, status, proc=process: self.process_finished(
                code, status, proc))
        self.process = process
        if os.name == "nt":
            program = os.environ.get("COMSPEC", "cmd.exe")
            process.start(program, ["/d", "/s", "/c", command])
        else:
            process.start("/bin/sh", ["-c", command])

    def read_output(self, process=None):
        if process is not None and process is not self.process:
            return
        if self.process is None:
            return
        data = bytes(self.process.readAllStandardOutput()).decode(
            "utf-8", errors="replace")
        text = strip_ansi(data)
        if not text:
            return
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self._trim_output()

    def _trim_output(self, *, force=False):
        document = self.output.document()
        count = document.characterCount()
        limit = MAX_SHELL_OUTPUT_CHARS
        if count <= limit or (
                not force and count <= limit + _SHELL_OUTPUT_TRIM_SLACK):
            return
        remove = max(0, count - limit)
        if remove <= 0:
            return
        cursor = QTextCursor(document)
        cursor.setPosition(0)
        cursor.setPosition(remove, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.output.moveCursor(QTextCursor.MoveOperation.End)

    def process_finished(self, exit_code, _exit_status, process=None):
        if process is not None and process is not self.process:
            return
        self.read_output()
        self._trim_output(force=True)
        self.status.setText(f"exit {exit_code}")
        self.stop_button.setEnabled(False)

    def stop(self):
        if (self.process is not None
                and self.process.state() != QProcess.ProcessState.NotRunning):
            self.process.kill()
            self.process.waitForFinished(1000)
        self.stop_button.setEnabled(False)

    def close(self):
        self.stop()
        self.frame.hide()
