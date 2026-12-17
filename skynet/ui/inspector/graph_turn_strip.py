"""Turn strip summary and selection controller for the graph view."""

from __future__ import annotations

from PySide6.QtWidgets import QPushButton

_FAILED_STATES = frozenset({"failed", "denied", "disconnected"})


class GraphTurnStrip:
    """Own turn chip summaries, creation, and isolated-turn selection."""

    def __init__(self, view):
        self._view = view
        self._turn_buttons: dict[int, QPushButton] = {}

    def _turn_summaries(self):
        view = self._view
        summaries: dict[int, dict] = {}
        if view._graph is None:
            return summaries
        for node in view._graph.nodes.values():
            meta = node.meta if isinstance(node.meta, dict) else {}
            turn = int(meta.get("turn") or 0)
            if not turn:
                continue
            summary = summaries.setdefault(
                turn, {"actions": 0, "files": set(), "errors": 0})
            if node.kind == "action_group":
                summary["actions"] += int(meta.get("count") or 0)
                if str(meta.get("state") or "").strip().lower() in _FAILED_STATES:
                    summary["errors"] += 1
            elif node.kind == "diff":
                path = str(meta.get("path") or "")
                if path:
                    summary["files"].add(path)
            elif (
                node.kind == "agent"
                and str(meta.get("status") or "").strip().lower()
                in _FAILED_STATES
            ):
                summary["errors"] += 1
        return summaries

    def _sync_turn_selection(self):
        view = self._view
        group = getattr(view, "turn_group", None)
        if group is None:
            return
        group.blockSignals(True)
        view.turn_all_button.setChecked(view._isolated_turn is None)
        for turn, button in view._turn_buttons.items():
            button.setChecked(turn == view._isolated_turn)
        group.blockSignals(False)
        if view._isolated_turn is not None:
            button = view._turn_buttons.get(view._isolated_turn)
            if button is not None:
                # Deep links can select a chip that is scrolled out of the
                # strip.
                view.turn_strip.ensureWidgetVisible(button, 28, 0)

    def _sync_turn_strip(self):
        view = self._view
        if getattr(view, "turn_strip_layout", None) is None:
            return
        summaries = view._turn_summaries()
        if (view._isolated_turn is not None
                and view._isolated_turn not in summaries):
            view._isolated_turn = None
        for turn in set(view._turn_buttons) - set(summaries):
            button = view._turn_buttons.pop(turn)
            view.turn_group.removeButton(button)
            view.turn_strip_layout.removeWidget(button)
            button.deleteLater()
        for turn in sorted(summaries):
            summary = summaries[turn]
            actions = int(summary["actions"])
            files = len(summary["files"])
            errors = int(summary["errors"])
            scope = "Recent" if view._message_offset > 0 else "Turn"
            label = f"{scope} {turn}"
            if actions:
                label += f" · {actions}"
            if errors:
                label += " ⚠"
            tooltip = f"{scope} {turn}: {actions} actions · {files} files"
            if errors:
                tooltip += f" · {errors} failed"
            if view._message_offset > 0:
                tooltip += " · recent window"
            button = view._turn_buttons.get(turn)
            if button is None:
                button = QPushButton(view.turn_strip_body)
                button.setObjectName("graphTurnChip")
                button.setCheckable(True)
                view.turn_group.addButton(button, turn)
                view._turn_buttons[turn] = button
                view.turn_strip_layout.insertWidget(
                    view.turn_strip_layout.count() - 1, button)
            if button.text() != label:
                button.setText(label)
            if button.toolTip() != tooltip:
                button.setToolTip(tooltip)
                button.setAccessibleName(tooltip)
        view._sync_turn_selection()

    def _turn_chip_clicked(self, button_id):
        view = self._view
        try:
            turn = int(button_id)
        except (TypeError, ValueError):
            turn = 0
        view._set_isolated_turn(turn or None)

    def _set_isolated_turn(self, turn):
        view = self._view
        turn = int(turn) if turn not in (None, 0) else None
        if turn is not None and view._follow_live:
            # Turn isolation and Follow live are mutually exclusive. Disabling
            # follow here also clears the checked state on the toolbar.
            view._stop_follow_live()
        if turn == view._isolated_turn:
            view._sync_turn_selection()
            return
        view._isolated_turn = turn
        view._sync_turn_selection()
        view._apply_visibility(animate=True)
        if (view._selected_id is not None
                and view._selected_id not in view._visible_node_ids()):
            view._clear_selection()
        view._fit()

    # -- public contract ----------------------------------------------------
