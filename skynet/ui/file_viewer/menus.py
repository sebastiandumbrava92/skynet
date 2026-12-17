"""Context menus for the read-only File Viewer."""

from __future__ import annotations

from PySide6.QtWidgets import QMenu


def build_file_context_menu(tab, pos):
    """Build the full-file context menu at viewport position ``pos``."""
    menu = QMenu(tab)
    cursor = tab.text.cursorForPosition(pos)
    line = cursor.blockNumber() + 1
    selected = tab.text.textCursor().selectedText()
    copy_selection = menu.addAction("Copy selection")
    copy_selection.setEnabled(bool(selected))
    copy_selection.triggered.connect(
        lambda *_: tab._copy_text(selected))
    copy_line = menu.addAction("Copy line")
    copy_line.triggered.connect(
        lambda *_: tab._copy_text(cursor.block().text()))
    copy_reference = menu.addAction("Copy path:line")
    copy_reference.setEnabled(bool(tab._reference_path()))
    copy_reference.triggered.connect(
        lambda *_: tab._copy_reference(line))
    menu.addSeparator()
    find_selection = menu.addAction("Find selection")
    find_selection.setEnabled(bool(selected))
    find_selection.triggered.connect(
        lambda *_: tab._find_selection(selected))
    open_external = menu.addAction("Open externally at line")
    open_external.setEnabled(bool(tab.absolute_path or tab.path))
    open_external.triggered.connect(lambda *_: tab._open_at(line))
    menu.addSeparator()
    line_text = cursor.block().text()
    markdown = selected or line_text
    copy_markdown = menu.addAction("Copy as Markdown")
    copy_markdown.setEnabled(bool(markdown))
    copy_markdown.triggered.connect(
        lambda *_: tab._copy_text(
            tab._markdown_reference(line, markdown)))
    send_reference = menu.addAction("Send path:line to chat")
    send_reference.setEnabled(bool(tab._reference_path()))
    send_reference.triggered.connect(
        lambda *_: tab._send_chat_text(
            tab._markdown_reference(line, "")))
    send_selection = menu.addAction("Send selection to chat")
    send_selection.setEnabled(bool(selected))
    send_selection.triggered.connect(
        lambda *_: tab._send_chat_text(
            tab._markdown_reference(line, selected)))
    reveal = menu.addAction("Show revision in chat")
    reveal.setEnabled(tab._selected_message_index() is not None)
    reveal.triggered.connect(
        lambda *_: tab._reveal_selected_revision())
    return menu


def build_diff_context_menu(tab, pos):
    """Build the Changes-pane context menu at viewport position ``pos``."""
    menu = QMenu(tab)
    cursor = tab.diff.cursorForPosition(pos)
    line = tab._anchor_line(tab.diff.anchorAt(pos))
    selected = tab.diff.textCursor().selectedText()
    copy_selection = menu.addAction("Copy selection")
    copy_selection.setEnabled(bool(selected))
    copy_selection.triggered.connect(
        lambda *_: tab._copy_text(selected))
    copy_line = menu.addAction("Copy line")
    copy_line.triggered.connect(
        lambda *_: tab._copy_text(cursor.block().text()))
    copy_reference = menu.addAction("Copy path:line")
    copy_reference.setEnabled(line is not None)
    copy_reference.triggered.connect(
        lambda *_: tab._copy_reference(line))
    copy_patch = menu.addAction("Copy patch")
    copy_patch.setEnabled(bool(tab.active_patch))
    copy_patch.triggered.connect(lambda *_: tab._copy_patch())
    save_patch = menu.addAction("Save patch…")
    save_patch.setEnabled(bool(tab.active_patch))
    save_patch.triggered.connect(lambda *_: tab._save_patch())
    menu.addSeparator()
    find_selection = menu.addAction("Find selection")
    find_selection.setEnabled(bool(selected))
    find_selection.triggered.connect(
        lambda *_: tab._find_selection(selected))
    open_external = menu.addAction("Open externally at line")
    open_external.setEnabled(line is not None)
    open_external.triggered.connect(lambda *_: tab._open_at(line))
    menu.addSeparator()
    line_text = cursor.block().text()
    markdown = selected or line_text
    copy_markdown = menu.addAction("Copy as Markdown")
    copy_markdown.setEnabled(bool(markdown))
    copy_markdown.triggered.connect(
        lambda *_: tab._copy_text(
            tab._markdown_reference(line, markdown)))
    send_reference = menu.addAction("Send path:line to chat")
    send_reference.setEnabled(line is not None)
    send_reference.triggered.connect(
        lambda *_: tab._send_chat_text(
            tab._markdown_reference(line, "")))
    send_selection = menu.addAction("Send selection to chat")
    send_selection.setEnabled(bool(selected))
    send_selection.triggered.connect(
        lambda *_: tab._send_chat_text(
            tab._markdown_reference(line, selected)))
    reveal = menu.addAction("Show revision in chat")
    reveal.setEnabled(tab._selected_message_index() is not None)
    reveal.triggered.connect(
        lambda *_: tab._reveal_selected_revision())
    return menu
