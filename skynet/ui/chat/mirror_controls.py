"""Mirror chat-control picker synchronization."""

from __future__ import annotations

from PySide6.QtCore import Qt

from skynet.ui.shared.chat_controls import (
    describe_model_selection,
    find_model_index,
    model_choices,
    model_choices_signature,
    populate_connection_combo,
    populate_model_combo,
    sync_project_combo,
)
from skynet.ui.shared.theme import color, icon


def refresh_mirror_controls(host) -> None:
    """Populate the mirror's connection, model, and project pickers."""
    chat = host.active_chat() or {}
    shell = host.shell_feature
    connections = host.connections
    connection_id = str(chat.get("connection_id") or "")
    profile = next(
        (item for item in connections
         if item.get("id") == connection_id), None)
    if profile is None:
        profile = host.selected_profile()

    connection_combo = shell.connection_combo
    connection_combo.blockSignals(True)
    try:
        populate_connection_combo(connection_combo, connections, connection_id)
    finally:
        connection_combo.blockSignals(False)

    combo = shell.model_combo
    desired = str(chat.get("model") or "")
    if not desired and profile is not None:
        desired = str(
            profile.get("selected_model")
            or profile.get("default_model") or "")
    available = model_choices(connections)
    signature = model_choices_signature(profile, available, desired)
    shifted = (signature != host.model_combo_signature
               or combo.currentText() != desired
               or (connection_combo.currentData() or "") != connection_id)
    if shifted:
        combo.blockSignals(True)
        try:
            populate_model_combo(
                combo, available,
                lambda source, model: {
                    "connection_id": source.get("id"),
                    "model": model,
                    "source": source.get("name", ""),
                })
            index = -1
            if profile is not None and desired:
                index = find_model_index(combo, profile.get("id"), desired)
                if index < 0:
                    combo.addItem(
                        icon("cpu", color("text_muted"), 15), desired,
                        {"connection_id": profile.get("id"),
                         "model": desired,
                         "source": profile.get("name", "")})
                    combo.setItemData(
                        combo.count() - 1, profile.get("name", ""),
                        Qt.ItemDataRole.ToolTipRole)
                    index = combo.count() - 1
            elif desired:
                source_name = chat.get("connection_name", "")
                combo.addItem(
                    icon("cpu", color("text_muted"), 15), desired,
                    {"connection_id": connection_id,
                     "model": desired,
                     "source": source_name})
                index = combo.count() - 1
            combo.setCurrentIndex(index)
            combo.recent_choices = host.settings.get(
                "recent_model_choices", [])
        finally:
            combo.blockSignals(False)
        describe_model_selection(combo, combo.currentIndex())
        host.model_combo_signature = signature

    selected = str(chat.get("project_root") or "")
    host.project_choices_signature = sync_project_combo(
        shell.project_combo,
        settings=host.settings,
        chats=host.chats,
        selected=selected,
        current_signature=host.project_choices_signature,
        block_sync_signals=True,
    )
