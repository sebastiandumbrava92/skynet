"""Shared chat control picker population and selection helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from skynet.ui.shared.project_roots import project_selector_roots
from skynet.ui.shared.theme import color, icon, provider_icon
from skynet.ui.shared.widgets.selectors import PROJECT_HISTORY_COUNT_ROLE


def connection_choices_signature(connections, current):
    return (
        tuple(
            (profile.get("id"), profile.get("name"), profile.get("provider"))
            for profile in connections
        ),
        current,
    )


def populate_connection_combo(combo, connections, selected_id) -> None:
    combo.clear()
    for item in connections:
        combo.addItem(
            provider_icon(item.get("provider", ""), color("text_muted"), 15),
            item.get("name", ""),
            item.get("id"),
        )
    index = combo.findData(selected_id)
    combo.setCurrentIndex(max(index, 0))


def model_choices(connections):
    return [
        (item, list(dict.fromkeys([
            *item.get("models", []),
            *filter(None, [
                item.get("default_model"),
                item.get("selected_model"),
                item.get("chat_default_model"),
            ]),
        ])))
        for item in connections
    ]


def model_choices_signature(profile, available, desired):
    return (
        profile.get("id") if profile else None,
        tuple(
            (item.get("id"), item.get("name"), tuple(names))
            for item, names in available
        ),
        desired,
    )


def populate_model_combo(combo, available, entry_builder) -> None:
    combo.clear()
    for source, names in available:
        for model in names:
            combo.addItem(
                icon("cpu", color("text_muted"), 15),
                model,
                entry_builder(source, model),
            )
            combo.setItemData(
                combo.count() - 1,
                source.get("name", ""),
                Qt.ItemDataRole.ToolTipRole,
            )


def find_model_index(combo, profile_id, model) -> int:
    return next(
        (
            position
            for position in range(combo.count())
            if isinstance(combo.itemData(position), dict)
            and combo.itemData(position).get("connection_id") == profile_id
            and combo.itemText(position) == model
        ),
        -1,
    )


def describe_model_selection(combo, index) -> None:
    describe = getattr(combo, "_selection_description", None)
    if callable(describe):
        describe(index)


def project_choices(settings, chats, selected):
    roots = project_selector_roots(
        settings,
        [
            *settings.get("recent_project_roots", []),
            *(chat.get("project_root") for chat in chats
              if chat.get("project_root")),
        ],
        selected=selected,
    )
    counts = {}
    for chat in chats:
        root = chat.get("project_root")
        if root:
            counts[root] = counts.get(root, 0) + 1
    signature = (tuple(roots), tuple(sorted(counts.items())), selected)
    return roots, counts, signature


def _project_entries(roots, counts):
    entries = [
        ("No project", "", icon("folder", color("text_faint"), 15), None, ""),
    ]
    folder_icon = icon("folder", color("text_muted"), 15)
    for root in roots:
        root_text = str(root)
        entries.append((
            Path(root_text).name or root_text,
            root_text,
            folder_icon,
            counts.get(root_text, 0),
            root_text,
        ))
    entries.extend([
        ("", None, None, None, ""),
        ("Choose folder…", "__choose_project__",
         icon("plus", color("text_muted"), 15), None, ""),
    ])
    return entries


def sync_project_combo(
    combo,
    *,
    settings,
    chats,
    selected,
    current_signature,
    block_sync_signals: bool,
):
    """Populate or sync the project picker and return its new signature."""
    popup_open = combo.view().isVisible()
    scroll = combo.view().verticalScrollBar().value()
    roots, counts, signature = project_choices(settings, chats, selected)
    if signature == current_signature:
        index = combo.findData(selected)
        if index >= 0:
            if block_sync_signals:
                combo.blockSignals(True)
                try:
                    combo.setCurrentIndex(index)
                    combo.setToolTip(
                        selected or "Choose a local project root for this conversation")
                finally:
                    combo.blockSignals(False)
            else:
                if combo.currentIndex() != index:
                    combo.setCurrentIndex(index)
                combo.setToolTip(
                    selected or "Choose a local project root for this conversation")
        return signature

    was_blocked = combo.blockSignals(True)
    try:
        entries = _project_entries(roots, counts)
        if popup_open:
            # Reconcile rows without resetting the model or dismissing its popup.
            keys = {entry[1] for entry in entries}
            for row in range(combo.count() - 1, -1, -1):
                if combo.itemData(row) not in keys:
                    combo.removeItem(row)
        else:
            combo.clear()
        for row, (text, key, mark, count, tooltip) in enumerate(entries):
            if row >= combo.count() or combo.itemData(row) != key:
                existing = combo.findData(key)
                if existing >= 0:
                    combo.removeItem(existing)
                if key is None:
                    combo.insertSeparator(row)
                else:
                    combo.insertItem(row, mark, text, key)
            if key is not None:
                combo.setItemText(row, text)
                combo.setItemIcon(row, mark)
                combo.setItemData(row, count, PROJECT_HISTORY_COUNT_ROLE)
                combo.setItemData(row, tooltip, Qt.ItemDataRole.ToolTipRole)
        index = combo.findData(selected)
        combo.setCurrentIndex(max(index, 0))
        combo.setToolTip(
            selected or "Choose a local project root for this conversation")
        if popup_open:
            combo.view().verticalScrollBar().setValue(scroll)
    finally:
        combo.blockSignals(was_blocked)
    return signature
