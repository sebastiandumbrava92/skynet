"""Visibility transitions, reflow, and live status animations for GraphView."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QVariantAnimation
from PySide6.QtWidgets import QApplication

try:  # graphcore is vendored in the repository root.
    from skynet.graph.layout import layout_conversation, stabilize_layout
except ImportError:  # pragma: no cover
    layout_conversation = None
    stabilize_layout = None

_ISSUE_STATES = frozenset({
    "failed",
    "denied",
    "disconnected",
    "waiting",
    "awaiting_approval",
    "waiting_for_approval",
})


class GraphMotionMixin:
    """Visibility, reflow, and entry/status animation helpers for GraphView."""

    @staticmethod
    def _discard_animations(animations):
        for animation in animations:
            animation.stop()
            animation.deleteLater()


    def _apply_visibility(self, animate=False):
        if self._graph is None or self.canvas is None:
            return
        visible = self._visible_node_ids()
        frozen = frozenset(visible)
        if not animate and frozen == self._visible_cache:
            self._apply_search(force=True)
            return
        self._visible_cache = None if animate else frozen
        self._apply_item_visibility(visible, animate=animate)
        if self._selected_id is not None and self._selected_id not in visible:
            self._clear_selection()
        # Visibility passes set opacity directly; restore search dimming so a
        # depth change does not silently clear the active query.
        self._apply_search(force=True)

    def _apply_item_visibility(self, visible, animate=False):
        """Apply semantic-depth and diff-stack visibility without rebuilding.

        The layout is already fixed, so toggling item opacity keeps the live
        tab responsive while making level changes legible.
        """
        visible = set(visible)
        reduced = bool(QApplication.instance().property(
            "skynet_reduced_motion"))
        animate = bool(animate) and not reduced
        if not animate:
            for node_id, item in self.canvas.nodes.items():
                item.setVisible(node_id in visible)
                item.setOpacity(1.0)
                item.setScale(1.0)
            for edge in self.canvas.edges:
                source_id = str(getattr(edge.source_item.node, "id", ""))
                target_id = str(getattr(edge.target_item.node, "id", ""))
                edge.setVisible(source_id in visible and target_id in visible)
                edge.setOpacity(1.0)
                edge.set_draw_progress(1.0)
            self.canvas.viewport().update()
            return

        for animation in self._depth_animations:
            animation.stop()
            animation.deleteLater()
        self._depth_animations = []

        show_nodes = []
        hide_nodes = []
        for node_id, item in self.canvas.nodes.items():
            target = node_id in visible
            if target:
                if not item.isVisible():
                    item.setVisible(True)
                    item.setOpacity(0.0)
                    show_nodes.append(item)
                else:
                    item.setOpacity(1.0)
            elif item.isVisible():
                hide_nodes.append(item)

        show_edges = []
        hide_edges = []
        for edge in self.canvas.edges:
            source_id = str(getattr(edge.source_item.node, "id", ""))
            target_id = str(getattr(edge.target_item.node, "id", ""))
            target = source_id in visible and target_id in visible
            if target:
                if not edge.isVisible():
                    edge.setVisible(True)
                    edge.setOpacity(0.0)
                    edge.set_draw_progress(0.0)
                    show_edges.append(edge)
                else:
                    edge.setOpacity(1.0)
                    edge.set_draw_progress(1.0)
            elif edge.isVisible():
                hide_edges.append(edge)

        if not (show_nodes or hide_nodes or show_edges or hide_edges):
            self.canvas.viewport().update()
            return

        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(260)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def apply(value):
            eased = float(value)
            for item in show_nodes:
                item.setOpacity(eased)
            for item in hide_nodes:
                item.setOpacity(1.0 - eased)
            for edge in show_edges:
                edge.setOpacity(eased)
                edge.set_draw_progress(eased)
            for edge in hide_edges:
                edge.setOpacity(1.0 - eased)

        def finish():
            for item in show_nodes:
                item.setOpacity(1.0)
            for item in hide_nodes:
                item.setVisible(False)
                item.setOpacity(1.0)
            for edge in show_edges:
                edge.setOpacity(1.0)
                edge.set_draw_progress(1.0)
            for edge in hide_edges:
                edge.setVisible(False)
                edge.setOpacity(1.0)
            if animation in self._depth_animations:
                self._depth_animations.remove(animation)
            self._apply_search(force=True)
            animation.deleteLater()

        animation.valueChanged.connect(apply)
        animation.finished.connect(finish)
        self._depth_animations.append(animation)
        animation.start()
        self.canvas.viewport().update()

    def _apply_expanded_state(self):
        if self._graph is None or self.canvas is None:
            self._apply_visibility()
            return
        for node in self._graph.nodes.values():
            if node.kind != "diff" or not node.meta.get("path"):
                continue
            node.meta["stack_expanded"] = (
                str(node.meta["path"]) in self._expanded_paths)
        self._reflow()
        self._apply_visibility(animate=True)

    def _refresh_cards(self):
        if self._graph is None or self.canvas is None:
            return
        for node in self._graph.nodes.values():
            item = self.canvas.nodes.get(node.id)
            if item is None:
                continue
            degree = len(item.edges)
            item.set_size(self.canvas.presenter.size(node))
            item.set_content(
                self.canvas.presenter.card(
                    node, degree=degree, graph=self.canvas.graph),
                degree)
        for edge in self.canvas.edges:
            edge.update_geometry()

    def _reflow(self):
        """Re-run the layout and move existing items without rebuilding them."""
        if self._graph is None or self.canvas is None:
            return
        anchor = next(
            (node for node in self._graph.nodes.values()
             if node.kind == "agent"),
            next(iter(self._graph.nodes.values()), None),
        )
        old_anchor = (
            (anchor.x, anchor.y) if anchor is not None else None)
        layout_conversation(
            self._graph, self._expanded_paths, center=False)
        if anchor is not None and old_anchor is not None:
            dx = old_anchor[0] - anchor.x
            dy = old_anchor[1] - anchor.y
            for node in self._graph.nodes.values():
                node.x += dx
                node.y += dy
        self._refresh_cards()
        self.canvas.animate_positions({
            node_id: (node.x, node.y)
            for node_id, node in self._graph.nodes.items()
        })

    def _animate_new_nodes(self, node_ids):
        if (not node_ids or self.canvas is None
                or bool(QApplication.instance().property(
                    "skynet_reduced_motion"))):
            return
        self._discard_animations(self._enter_animations)
        self._enter_animations = []
        for node_id in list(node_ids)[:12]:
            item = self.canvas.nodes.get(node_id)
            if item is None or not item.isVisible():
                continue
            item.setOpacity(0.0)
            animation = QPropertyAnimation(item, b"opacity", self)
            animation.setDuration(170)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)

            def finish(animation=animation):
                if animation in self._enter_animations:
                    self._enter_animations.remove(animation)
                animation.deleteLater()

            animation.finished.connect(finish)
            self._enter_animations.append(animation)
            animation.start()

    def _animate_new_edges(self, edge_ids):
        if (not edge_ids or self.canvas is None
                or bool(QApplication.instance().property(
                    "skynet_reduced_motion"))):
            return
        for edge_id in list(edge_ids)[:12]:
            item = self.canvas.edge_items.get(edge_id)
            if item is None or not item.isVisible():
                continue
            item.set_draw_progress(0.0)
            animation = QVariantAnimation(self)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setDuration(220)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.valueChanged.connect(
                lambda value, item=item: item.set_draw_progress(
                    float(value)))

            def finish(item=item, animation=animation):
                item.set_draw_progress(1.0)
                if animation in self._edge_animations:
                    self._edge_animations.remove(animation)
                animation.deleteLater()

            animation.finished.connect(finish)
            self._edge_animations.append(animation)
            animation.start()

    @staticmethod
    def _node_state(node):
        meta = node.meta if isinstance(node.meta, dict) else {}
        return str(meta.get("status") or meta.get("state") or "").lower()

    def _animate_status_changes(self, previous_states):
        if not previous_states or self._graph is None or self.canvas is None:
            return
        active = {
            "live", "running", "streaming", "starting",
            "waiting", "awaiting_approval", "waiting_for_approval",
        }
        # A transition into a failed/denied state is at least as important as
        # one into a running state; pulse both groups.
        pulse_states = active | _ISSUE_STATES
        changed = [
            node for node in self._graph.nodes.values()
            if node.kind in ("agent", "action_group")
            and previous_states.get(node.id)
            and previous_states.get(node.id) != self._node_state(node)
            and self._node_state(node) in pulse_states
        ]
        if not changed:
            return
        if bool(QApplication.instance().property("skynet_reduced_motion")):
            return
        changed_node = changed[0]
        item = self.canvas.nodes.get(changed_node.id)
        if item is None or not item.isVisible():
            return
        # The card keeps its exact geometry while the soft border glow and,
        # for action groups, the matching edge glow carry the change.
        # Scaling the card blurred its text and made edges lag behind it.
        self.canvas.pulse_node(changed_node.id)
        if changed_node.kind == "action_group":
            edge = next(
                (edge for edge in self._graph.edges
                 if edge.target == changed_node.id
                 and edge.source in self._graph.nodes
                 and self._graph.nodes[edge.source].kind == "agent"),
                None,
            )
            if edge is not None:
                self.canvas.pulse_edge(edge.id)

    def _settle_positions(self):
        """Snap any in-flight layout animation before changing the viewport."""
        if self._graph is None or self.canvas is None:
            return
        self.canvas.cancel_motion(center=False)
        for node_id, node in self._graph.nodes.items():
            item = self.canvas.nodes.get(node_id)
            if item is not None:
                item.setPos(node.x, node.y)

