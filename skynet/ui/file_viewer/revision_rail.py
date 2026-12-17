"""Revision-rail rendering for one File Viewer tab."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidgetItem


def revision_text(revision) -> str:
    text = revision.label
    stats = []
    if revision.additions is not None:
        stats.append(f"+{revision.additions}")
    if revision.deletions is not None:
        stats.append(f"−{revision.deletions}")
    if stats:
        text += " · " + " ".join(stats)
    if revision.truncated:
        text += " · partial"
    if revision.source == "server":
        text += " · server"
    elif revision.source == "stored" or revision.after_text is not None:
        text += " · exact"
    return text


def revision_tooltip(revision) -> str:
    parts = [revision.label]
    if revision.path:
        parts.append(revision.path)
    if revision.summary:
        parts.append(revision.summary)
    if revision.truncated:
        parts.append("Patch was truncated.")
    if revision.source == "server":
        parts.append("Reported by the OpenCode server.")
    elif revision.source == "stored":
        parts.append("Exact snapshot from the local revision store.")
    return "\n".join(parts)


def populate_revisions(tab, focus_event_id) -> None:
    selected = -1
    if focus_event_id:
        for index, revision in enumerate(tab.history):
            if revision.event_id == focus_event_id or revision.key == focus_event_id:
                selected = index
                break
    if selected < 0:
        selected = len(tab.history) - 1
        if tab.error and len(tab.history) > 1:
            selected = len(tab.history) - 2
    tab.revisions.blockSignals(True)
    tab.revisions.clear()
    for index in range(len(tab.history) - 1, -1, -1):
        revision = tab.history[index]
        item = QListWidgetItem(revision_text(revision))
        item.setData(Qt.ItemDataRole.UserRole, index)
        item.setToolTip(revision_tooltip(revision))
        tab.revisions.addItem(item)
    for row in range(tab.revisions.count()):
        item = tab.revisions.item(row)
        if item is not None and item.data(Qt.ItemDataRole.UserRole) == selected:
            tab.revisions.setCurrentRow(row)
            break
    tab.revisions.blockSignals(False)
    if selected < 0:
        tab._selected_index = -1
    # Render once, after the rail row is in place, so the focused revision
    # keeps the scroll jump instead of being reset by a second render.
    tab._show_index(selected)


def append_revisions(tab, old_length, selected) -> None:
    """Insert newly appended revisions without clearing the existing rail."""
    tab.revisions.blockSignals(True)
    for row in range(tab.revisions.count()):
        item = tab.revisions.item(row)
        if item is not None and item.data(
                Qt.ItemDataRole.UserRole) == old_length - 1:
            item.setData(Qt.ItemDataRole.UserRole, len(tab.history) - 1)
            break
    for index in range(old_length - 1, len(tab.history) - 1):
        revision = tab.history[index]
        item = QListWidgetItem(revision_text(revision))
        item.setData(Qt.ItemDataRole.UserRole, index)
        item.setToolTip(revision_tooltip(revision))
        tab.revisions.insertItem(1, item)
    for row in range(tab.revisions.count()):
        item = tab.revisions.item(row)
        if item is not None and item.data(Qt.ItemDataRole.UserRole) == selected:
            tab.revisions.setCurrentRow(row)
            break
    tab.revisions.blockSignals(False)

