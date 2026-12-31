"""Search, match highlighting, and cross-tab focus helpers for GraphView."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt

try:  # graphcore is vendored in the repository root.
    import graphcore as _graphcore  # noqa: F401

    GRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover
    GRAPH_AVAILABLE = False


class GraphSearchMixin:
    """Search bar, query dimming, and Inspector focus navigation for GraphView."""

    def _apply_search(self, *, force=False):
        if self.canvas is None:
            return
        current = str(getattr(self.canvas, "_search", "") or "")
        if (self._search_query or current) and (
                force or current != self._search_query):
            self.canvas.set_search(self._search_query)
        self._update_search_status()

    def _apply_search_debounced(self):
        self._apply_search(force=True)

    def _remember_search_view(self):
        canvas = self.canvas
        self._search_selected_id = None
        self._search_moved_view = False
        if canvas is None:
            self._search_view_state = None
            return
        viewport = canvas.viewport().rect()
        self._search_view_state = {
            "selected": self._selected_id,
            "center": canvas.mapToScene(viewport.center()),
            "scale": float(canvas.transform().m11()),
        }

    def _restore_search_view(self):
        state = self._search_view_state
        focused = self._search_selected_id
        moved = self._search_moved_view
        self._search_view_state = None
        self._search_selected_id = None
        self._search_moved_view = False
        if self.canvas is None or state is None:
            return
        if focused and self._selected_id == focused:
            selected = state.get("selected")
            if (selected and self._graph is not None
                    and selected in self._graph.nodes):
                self._selected_id = selected
                self.canvas.select_node(selected, center=False)
            else:
                self._clear_selection()
        if moved:
            self.canvas.restore_view(
                state.get("center"), state.get("scale"))

    def _set_search_visible(self, visible):
        visible = bool(visible)
        if visible:
            if not self.search_box.isVisible():
                self._remember_search_view()
            self.search_box.setVisible(True)
            self.search_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.search_edit.selectAll()
            return
        self.search_box.setVisible(False)
        self._clear_search()
        self._restore_search_view()

    def _open_search(self):
        if not self.search_button.isChecked():
            self.search_button.setChecked(True)
            return
        if not self.search_box.isVisible():
            self._remember_search_view()
        self.search_box.show()
        self.search_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search_edit.selectAll()

    def _close_search(self):
        if self.search_button.isChecked():
            self.search_button.setChecked(False)
            return
        self.search_box.hide()
        self._clear_search()
        self._restore_search_view()

    def _clear_search(self):
        edit = getattr(self, "search_edit", None)
        if edit is not None:
            edit.blockSignals(True)
            edit.clear()
            edit.blockSignals(False)
        self._search_timer.stop()
        self._search_query = ""
        self._apply_search(force=True)

    def _search_changed(self, text):
        self._search_query = str(text or "").strip()
        self._search_timer.start()

    def _visible_search_matches(self):
        if self._graph is None or self.canvas is None or not self._search_query:
            return []
        visible = self._visible_node_ids()
        return [
            node for node in self._graph.nodes.values()
            if node.id in visible
            and self.canvas.presenter.matches(node, self._search_query)
        ]

    def _update_search_status(self):
        label = getattr(self, "search_status", None)
        if label is None:
            return
        if not self._search_query:
            if label.text():
                label.setText("")
            return
        count = len(self._visible_search_matches())
        if not count:
            label.setText("No visible match")
            return
        label.setText(f"{count} match" + ("" if count == 1 else "es"))

    def _focus_search_match(self):
        """Center the first match that is visible in the current view.

        Search is a filter, not a reveal gesture. Pressing Enter must never
        reveal a node hidden by semantic depth or turn isolation, and it must
        not expand stacks or change depth. Closing search restores the previous
        selection and viewport.
        """
        self._search_timer.stop()
        self._apply_search(force=True)
        matches = self._visible_search_matches()
        if not matches or self.canvas is None:
            return False
        node = matches[0]
        self._selected_id = node.id
        self._search_selected_id = node.id
        self._search_moved_view = True
        self.canvas.select_node(node.id, center=False)
        self.canvas.animate_center_on(node.id)
        return True


    def search_documents(self):
        if not GRAPH_AVAILABLE:
            return []
        if self._chat:
            self._build_now(force=True)
        return self._collect_search_documents()

    def search_documents_async(self, done):
        """Build the graph off-thread when needed, then collect search entries."""
        if not GRAPH_AVAILABLE:
            done([])
            return

        def finish():
            try:
                documents = self._collect_search_documents()
            except Exception:
                logging.getLogger(__name__).debug(
                    "Could not collect graph search documents", exc_info=True)
                documents = []
            done(documents)

        if self._chat:
            self._build_async(force=True, after=finish)
        else:
            finish()

    def _collect_search_documents(self):
        graph = self._graph
        if graph is None:
            return []
        documents = []
        for node in graph.nodes.values():
            meta = node.meta if isinstance(node.meta, dict) else {}
            parts = [
                str(node.display_name or ""),
                str(node.notes or ""),
                str(meta.get("content") or ""),
                str(meta.get("diff") or ""),
                str(meta.get("path") or ""),
                str(meta.get("target") or ""),
                str(meta.get("prompt") or ""),
                str(meta.get("state") or ""),
                str(meta.get("status") or ""),
            ]
            for member in meta.get("members") or []:
                if not isinstance(member, dict):
                    continue
                parts.extend((
                    str(member.get("name") or ""),
                    str(member.get("target") or ""),
                    str(member.get("output") or ""),
                ))
            detail = f"{node.kind.replace('_', ' ').title()} · Graph"
            if self._message_offset > 0:
                detail += " · recent window"
            turn = meta.get("turn_label") or meta.get("turn")
            if turn:
                detail += f" · {turn}"
            documents.append({
                "tab": "Graph",
                "key": node.id,
                "title": str(node.display_name or node.id),
                "detail": detail,
                "text": "\n".join(part for part in parts if part),
            })
        return documents

    def focus_chat_message(self, message_index):
        """Focus the graph node owned by an absolute chat message index.

        A paged chat may be scoped to recent history. An explicit deep link is
        allowed to expand the scope to all history so the requested turn can be
        shown rather than silently locating the wrong message.
        """
        if isinstance(message_index, bool):
            return False
        try:
            index = int(message_index)
        except (TypeError, ValueError):
            return False
        if self._chat:
            # A deep link arrives immediately after the chat update; make sure
            # the graph reflects the newly selected message before searching.
            self._build_now(force=True)
        if self._focus_message_in_graph(index):
            return True
        if self._message_offset <= 0:
            return False
        combo = getattr(self, "scope_combo", None)
        if combo is None:
            return False
        all_index = combo.findData(0)
        if all_index < 0:
            return False
        combo.blockSignals(True)
        combo.setCurrentIndex(all_index)
        combo.blockSignals(False)
        self._remember_scope(0)
        self._fit_scale = None
        self._signature = None
        self._build_now(force=True)
        return self._focus_message_in_graph(index)

    def _focus_message_in_graph(self, message_index):
        if self._graph is None:
            return False
        candidates = [
            node for node in self._graph.nodes.values()
            if isinstance((node.meta or {}).get("message_index"), int)
            and not isinstance((node.meta or {}).get("message_index"), bool)
            and (node.meta or {}).get("message_index") == message_index
        ]
        if not candidates:
            return False
        order = {
            "assistant": 0,
            "agent": 1,
            "prompt": 2,
            "action_group": 3,
            "diff": 4,
        }
        node = min(
            candidates,
            key=lambda item: (
                order.get(item.kind, 9),
                int((item.meta or {}).get("sequence") or 0),
            ),
        )
        return self.focus_key(node.id)

    def focus_key(self, key):
        key = str(key or "")
        if not key or not GRAPH_AVAILABLE:
            return False
        if self._graph is None:
            self._build_now(force=True)
        graph = self._graph
        if graph is None or key not in graph.nodes:
            return False
        node = graph.nodes[key]
        meta = node.meta if isinstance(node.meta, dict) else {}
        turn = int(meta.get("turn") or 0)
        if self._isolated_turn is not None and turn != self._isolated_turn:
            # Explicit navigation wins over the turn filter. Deep links and
            # Inspector search both come through here.
            self._set_isolated_turn(None)
        if node.kind == "action_group" and self._depth < 1:
            self._set_depth(1, animate=True)
        path = str(meta.get("path") or "")
        if node.kind == "diff" and path and path not in self._expanded_paths:
            self._expanded_paths.add(path)
            self._apply_expanded_state()
        if key not in self._visible_node_ids():
            return False
        self._selected_id = key
        if self.canvas is not None:
            self.canvas.select_node(key, center=False)
            self.canvas.animate_center_on(key)
        return True

