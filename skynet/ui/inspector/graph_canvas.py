"""Skynet-specific interaction layer for the shared graph canvas.

The graph is a derived, read-only view of a conversation. Editing, deleting, or
manually linking nodes would either do nothing (the source of truth is the chat
history) or create state the analyzer would immediately discard. This subclass
therefore replaces graphcore's generic editor menu with navigation and
diff-stack actions that map back to real Skynet views.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsObject,
    QMenu,
)

from graphcore.model.protocol import edge_identifier, node_label
from graphcore.ui.canvas import EdgeItem, GraphCanvas, NodeItem
from skynet.graph.expansion import group_expanded


class _NodePulse(QGraphicsObject):
    """A short-lived border pulse drawn around one active card."""

    def __init__(self, item, color):
        super().__init__()
        self._item = item
        self._color = QColor(color)
        self._progress = 0.0
        self.setPos(item.scenePos())
        self.setZValue(14)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(820)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_progress)
        self._animation.finished.connect(self.deleteLater)

    def boundingRect(self):
        width = float(getattr(self._item, "width", 210.0))
        height = float(getattr(self._item, "height", 90.0))
        return QRectF(
            -width / 2 - 18, -height / 2 - 18,
            width + 36, height + 36)

    def _set_progress(self, value):
        self._progress = float(value)
        self.update()

    def start(self):
        self._animation.start()

    def paint(self, painter, option, widget=None):
        width = float(getattr(self._item, "width", 210.0))
        height = float(getattr(self._item, "height", 90.0))
        rect = QRectF(-width / 2, -height / 2, width, height)
        progress = min(1.0, max(0.0, float(self._progress)))
        fade = (1.0 - progress) ** 1.35
        if fade <= 0.0:
            return
        spread = 2.5 + 11.0 * progress
        ring = rect.adjusted(-spread, -spread, spread, spread)
        radius = 12 + spread
        painter.setRenderHint(painter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        halo = QColor(self._color)
        halo.setAlpha(int(28 * fade))
        painter.setPen(QPen(
            halo, 7.5, Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawRoundedRect(ring, radius, radius)

        core = QColor(self._color)
        core.setAlpha(int(100 * fade))
        painter.setPen(QPen(
            core, 2.2, Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawRoundedRect(ring, radius, radius)


class _EdgePulse(QGraphicsObject):
    """A short-lived glow that spreads outward along one graph edge.

    This mirrors ``_NodePulse``: instead of sending a dot down the line, the
    whole relationship briefly brightens while a soft halo expands from it and
    fades away. The two pulses fire together for state changes, so they share
    the same duration and easing curve.
    """

    def __init__(self, edge_item, color):
        super().__init__()
        path = getattr(edge_item, "_path", None)
        self._path = QPainterPath(path) if isinstance(
            path, QPainterPath) else QPainterPath()
        self._color = QColor(color)
        self._progress = 0.0
        self.setZValue(13)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(820)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_progress)
        self._animation.finished.connect(self.deleteLater)

    def boundingRect(self):
        return self._path.boundingRect().adjusted(-24, -24, 24, 24)

    def _set_progress(self, value):
        self._progress = float(value)
        self.update()

    def start(self):
        if not self._path.isEmpty():
            self._animation.start()

    def paint(self, painter, option, widget=None):
        if self._path.isEmpty() or not 0.0 <= self._progress <= 1.0:
            return
        progress = min(1.0, max(0.0, float(self._progress)))
        fade = (1.0 - progress) ** 1.35
        if fade <= 0.0:
            return
        painter.setRenderHint(painter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # The halo widens as it fades, so the pulse reads as a ripple spreading
        # away from the relationship rather than a marker moving along it.
        spread = 2.5 + 11.0 * progress
        halo = QColor(self._color)
        halo.setAlpha(int(38 * fade))
        painter.setPen(QPen(
            halo, 2.0 + spread, Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(self._path)

        # A brighter core keeps the edge itself legible through the first half
        # of the pulse, matching the solid border ring on a pulsing card.
        core = QColor(self._color)
        core.setAlpha(int(168 * fade))
        painter.setPen(QPen(
            core, 2.2 + 0.8 * progress, Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(self._path)


class ChatGraphCanvas(GraphCanvas):
    """GraphCanvas with a conversation-specific, read-only context menu."""

    toggle_stack_requested = Signal(str)
    toggle_group_requested = Signal(str)
    show_in_chat_requested = Signal(int)
    focus_message_requested = Signal(int)
    show_event_requested = Signal(str)
    focus_file_requested = Signal(str)
    file_impact_requested = Signal(str)
    open_file_requested = Signal(str)
    view_file_requested = Signal(str, str)
    open_subagent_requested = Signal(str)
    tidy_requested = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Edge kinds such as "executes", "performs", and "next" repeat on almost
        # every edge and crowd the conversation layout without adding much:
        # the graph shape already conveys the flow. Keep labels available on
        # hover, where the canvas briefly focuses a single relationship, and
        # leave the full description in the edge tooltip.
        self.set_show_labels(False)
        self._footer_toggle_path = ""
        self._suppress_footer_toggle = False
        self._footer_toggle_timer = QTimer(self)
        self._footer_toggle_timer.setSingleShot(True)
        # A footer click is a single-click affordance, but a double-click
        # anywhere on the card already expands the stack. Wait out the platform
        # double-click interval so the two gestures never both fire.
        self._footer_toggle_timer.setInterval(max(
            220, QApplication.doubleClickInterval() + 20))
        self._footer_toggle_timer.timeout.connect(self._commit_footer_toggle)
        self._position_animation = None
        self._center_animation = None

    def rebuild(self, *, fit: bool = False, preserve_view: bool = True) -> None:
        super().rebuild(fit=fit, preserve_view=preserve_view)
        # The conversation graph is a derived, read-only view. graphcore cards
        # are draggable for editable workspaces; here a click with a tiny mouse
        # movement must never move a node or write a position into the model.
        for item in self.nodes.values():
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            item.setCursor(Qt.CursorShape.PointingHandCursor)

    def _sync_edges(self) -> None:
        """Reuse edge items across live rebuilds.

        The base canvas removes and recreates every edge on each rebuild. A
        streaming conversation rebuilds several times per second, so that churn
        dominates the live update cost even though node cards are reused.
        """
        grouped: dict[tuple[str, str], list[Any]] = {}
        for edge in self.view.edges:
            source = str(getattr(edge, "source", ""))
            target = str(getattr(edge, "target", ""))
            if source not in self.nodes or target not in self.nodes:
                continue
            if not self.edge_visible(edge):
                continue
            grouped.setdefault(tuple(sorted((source, target))), []).append(edge)

        obstacles = list(self.nodes.values()) if len(self.nodes) <= 260 else []
        # Label placement depends on every card position, so one token captures
        # all geometry inputs. Content-only rebuilds (streaming prose, status
        # text) keep the same token and skip the expensive path recomputation.
        layout_token = hash(tuple(
            (
                node_id,
                round(float(item.x()), 2),
                round(float(item.y()), 2),
                round(float(item.width), 2),
                round(float(item.height), 2),
            )
            for node_id, item in self.nodes.items()
        ))
        desired: dict[
            str,
            tuple[
                Any, NodeItem, NodeItem, float, list[NodeItem], tuple, str,
            ],
        ] = {}
        for group in grouped.values():
            count = len(group)
            for index, edge in enumerate(group):
                source = self.nodes[str(getattr(edge, "source", ""))]
                target = self.nodes[str(getattr(edge, "target", ""))]
                lane = index - (count - 1) / 2 if count > 1 else 0.0
                key = edge_identifier(edge) or (
                    f"{edge.source}:{getattr(edge, 'kind', '')}:"
                    f"{edge.target}:{index}")
                meta = edge.meta if isinstance(
                    getattr(edge, "meta", None), dict) else {}
                label = self.edge_label(edge)
                sync_key = (
                    layout_token,
                    round(lane, 4),
                    str(meta.get("route") or ""),
                    meta.get("gutter_y"),
                    label,
                )
                desired[key] = (
                    edge, source, target, lane, obstacles, sync_key, label)

        for key, item in list(self.edge_items.items()):
            spec = desired.get(key)
            if (spec is None
                    or item.source_item is not spec[1]
                    or item.target_item is not spec[2]):
                self._remove_edge_item(item)

        ordered = []
        for key, (edge, source, target, lane, obstacles, sync_key,
                  label) in desired.items():
            item = self.edge_items.get(key)
            if item is None:
                item = EdgeItem(
                    edge,
                    source,
                    target,
                    label,
                    self.edge_category(edge),
                    self.edge_directed(edge),
                    self.config,
                    self.theme,
                    lane,
                    obstacles,
                )
                source.edges.append(item)
                target.edges.append(item)
                self._scene.addItem(item)
                self.edge_items[key] = item
            else:
                item.edge = edge
                item._category = self.edge_category(edge)
                item._directed = self.edge_directed(edge)
                item._label_text = label
                item._confidence = str(
                    getattr(edge, "confidence", "") or "")
                item.lane = lane
                item.obstacles = obstacles
                item.theme = self.theme
            item.setToolTip(self.edge_tooltip(edge))
            if getattr(item, "_sync_key", None) != sync_key:
                item.update_geometry()
                item._sync_key = sync_key
            ordered.append(item)
        self.edges = ordered

    def _persist_positions(self) -> None:
        """Derived graph positions are owned by layout, never by mouse drags."""
        return

    def selection_dims_graph(self) -> bool:
        """Clicking a node opens its details without dimming the whole graph."""
        return False

    def empty_message(self) -> tuple[str, str]:
        return ("No turns yet", "Send a message to see its action graph.")

    def pulse_node(self, node_id) -> bool:
        """Flash a border around one card without changing its model state."""
        item = self.nodes.get(str(node_id or ""))
        if item is None:
            return False
        node = item.node
        meta = node.meta if isinstance(node.meta, dict) else {}
        node_color = getattr(self.theme, "node_color", None)
        color = (
            str(node_color(node)) if callable(node_color)
            else str(meta.get("accent") or self.theme.color("accent"))
        )
        pulse = _NodePulse(item, color)
        self._scene.addItem(pulse)
        pulse.start()
        return True

    def pulse_edge(self, edge_id) -> bool:
        """Glow one visible edge briefly without rerouting or restyling it."""
        key = str(edge_id or "")
        item = self.edge_items.get(key)
        if item is None:
            item = next(
                (edge for edge in self.edges
                 if str(getattr(edge.edge, "id", "")) == key),
                None,
            )
        if item is None or not item.isVisible():
            return False
        color = self.theme.category_color(item._category)
        pulse = _EdgePulse(item, color)
        self._scene.addItem(pulse)
        pulse.start()
        return True

    def _commit_footer_toggle(self):
        path = self._footer_toggle_path
        self._footer_toggle_path = ""
        if path:
            self.toggle_stack_requested.emit(path)

    # -- drawing -----------------------------------------------------------

    def _turn_spans(self) -> dict[int, list[object]]:
        """Return the painted bounds and label for each visible turn."""
        spans: dict[int, list[object]] = {}
        for node in self.view.nodes.values():
            meta = node.meta if isinstance(node.meta, dict) else {}
            turn = int(meta.get("turn") or 0)
            if not turn:
                continue
            item = self.nodes.get(str(node.id))
            if item is not None and not item.isVisible():
                # Turn isolation hides whole columns; do not paint empty bands.
                continue
            if item is not None:
                left = float(item.x()) - float(item.width) / 2.0
                right = float(item.x()) + float(item.width) / 2.0
                top = float(item.y()) - float(item.height) / 2.0
                bottom = float(item.y()) + float(item.height) / 2.0
            else:
                left = right = float(node.x)
                top = bottom = float(node.y)
            label = str(meta.get("turn_label") or f"Turn {turn}")
            span = spans.get(turn)
            if span is None:
                spans[turn] = [left, right, top, bottom, label]
            else:
                span[0] = min(float(span[0]), left)
                span[1] = max(float(span[1]), right)
                span[2] = min(float(span[2]), top)
                span[3] = max(float(span[3]), bottom)
        return spans

    def drawBackground(self, painter, rect) -> None:
        super().drawBackground(painter, rect)
        spans = self._turn_spans()
        turns = sorted(spans)
        top_nodes = [
            node for node in self.view.nodes.values()
            if node.kind in ("prompt", "assistant")
        ]
        border = QColor(self.theme.color("border"))
        if turns:
            band_top = min(float(span[2]) for span in spans.values()) - 30.0
            band_bottom = max(float(span[3]) for span in spans.values()) + 30.0
            # Alternate a whisper of the border colour behind each turn. The
            # bands give wide conversations a scannable rhythm without adding
            # another solid surface behind the cards.
            band = QColor(self.theme.color("border"))
            band.setAlpha(16 if self.theme.is_dark() else 24)
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(band)
            for index, turn in enumerate(turns):
                if index % 2:
                    continue
                span = spans[turn]
                left = float(span[0]) - 26.0
                right = float(span[1]) + 26.0
                painter.drawRoundedRect(
                    QRectF(left, band_top, max(1.0, right - left),
                           max(1.0, band_bottom - band_top)),
                    18, 18)
            painter.restore()

        border.setAlpha(70 if self.theme.is_dark() else 55)
        painter.save()
        painter.setPen(QPen(border, 1, Qt.PenStyle.DashLine))
        for previous, current in pairwise(turns):
            left = spans[previous]
            right = spans[current]
            x = (float(left[1]) + float(right[0])) / 2.0
            top = min(float(left[2]), float(right[2])) - 120.0
            bottom = max(float(left[3]), float(right[3])) + 160.0
            painter.drawLine(QPointF(x, top), QPointF(x, bottom))
        if len(top_nodes) >= 2:
            rail_y = min(node.y for node in top_nodes) + 62.0
            rail_left = min(node.x for node in top_nodes) - 115.0
            rail_right = max(node.x for node in top_nodes) + 115.0
            painter.setPen(QPen(border, 1, Qt.PenStyle.SolidLine))
            painter.drawLine(
                QPointF(rail_left, rail_y), QPointF(rail_right, rail_y))
        painter.restore()

        if turns:
            # Keep the label inside the export padding so PNG/SVG/PDF exports
            # retain the same orientation cue as the live canvas.
            font = QFont()
            font.setFamilies(list(self.config.font_families))
            font.setPixelSize(10)
            font.setWeight(QFont.Weight.DemiBold)
            painter.save()
            painter.setFont(font)
            label_color = QColor(self.theme.color("text_faint"))
            label_color.setAlpha(220)
            painter.setPen(label_color)
            for turn in turns:
                span = spans[turn]
                center = (float(span[0]) + float(span[1])) / 2.0
                painter.drawText(
                    QRectF(center - 90.0, band_top - 15.0, 180.0, 14.0),
                    int(Qt.AlignmentFlag.AlignCenter),
                    str(span[4]))
            painter.restore()

    def cancel_motion(self, *, center=True) -> None:
        names = ("_position_animation",)
        if center:
            names += ("_center_animation",)
        for name in names:
            animation = getattr(self, name, None)
            setattr(self, name, None)
            if animation is not None:
                try:
                    animation.stop()
                    animation.deleteLater()
                except RuntimeError:
                    pass

    def animate_positions(self, targets, *, duration_ms=220) -> None:
        if not self.nodes:
            return
        starts = {
            node_id: QPointF(item.pos())
            for node_id, item in self.nodes.items()
        }
        ends = {
            node_id: QPointF(x, y)
            for node_id, (x, y) in targets.items()
            if node_id in self.nodes
        }
        if not ends:
            return
        reduced = bool(QApplication.instance().property(
            "skynet_reduced_motion"))
        self.cancel_motion(center=False)
        if reduced:
            for node_id, point in ends.items():
                self.nodes[node_id].setPos(point)
            return
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration_ms)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def apply(value, starts=starts, ends=ends):
            for node_id, end in ends.items():
                item = self.nodes.get(node_id)
                start = starts.get(node_id)
                if item is None or start is None:
                    continue
                item.setPos(
                    start.x() + (end.x() - start.x()) * value,
                    start.y() + (end.y() - start.y()) * value)

        def finish():
            for node_id, end in ends.items():
                item = self.nodes.get(node_id)
                if item is not None:
                    item.setPos(end)
            self._position_animation = None
            animation.deleteLater()

        animation.valueChanged.connect(apply)
        animation.finished.connect(finish)
        self._position_animation = animation
        animation.start()

    def animate_center_on(self, node_id, *, duration_ms=220) -> bool:
        item = self.nodes.get(str(node_id))
        if item is None:
            return False
        target = item.scenePos()
        reduced = bool(QApplication.instance().property(
            "skynet_reduced_motion"))
        self.cancel_motion()
        if reduced:
            self.centerOn(target)
            return True
        start = self.mapToScene(self.viewport().rect().center())
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration_ms)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def apply(value):
            self.centerOn(
                start.x() + (target.x() - start.x()) * value,
                start.y() + (target.y() - start.y()) * value)

        def finish():
            self.centerOn(target)
            self._center_animation = None
            animation.deleteLater()

        animation.valueChanged.connect(apply)
        animation.finished.connect(finish)
        self._center_animation = animation
        animation.start()
        return True

    def restore_view(self, center, scale) -> bool:
        """Restore a previously captured viewport without changing depth."""
        if center is None:
            return False
        try:
            value = float(scale)
        except (TypeError, ValueError):
            return False
        self.cancel_motion()
        self.resetTransform()
        self.scale(max(0.05, value), max(0.05, value))
        self.centerOn(center)
        self.viewport().update()
        return True

    def _node_bounds(self, node_ids) -> QRectF | None:
        wanted = {str(node_id) for node_id in node_ids}
        items = [
            self.nodes[node_id] for node_id in wanted
            if node_id in self.nodes and self.nodes[node_id].isVisible()
        ]
        if not items:
            return None
        bounds = QRectF()
        for item in items:
            item_bounds = item.sceneBoundingRect()
            bounds = item_bounds if bounds.isNull() else bounds.united(item_bounds)
        # Cross-turn file-evolution edges are routed through a gutter below the
        # turn bands. They are not children of any node bounds, so fitting only
        # the cards clipped the most important file story off-screen.
        for edge in self.view.edges:
            meta = edge.meta if isinstance(getattr(edge, "meta", None), dict) else {}
            if meta.get("route") != "gutter":
                continue
            gutter = meta.get("gutter_y")
            if not isinstance(gutter, (int, float)) or isinstance(gutter, bool):
                continue
            source = str(getattr(edge, "source", ""))
            target = str(getattr(edge, "target", ""))
            if source not in wanted or target not in wanted:
                continue
            source_node = self.view.nodes.get(source)
            target_node = self.view.nodes.get(target)
            if source_node is None or target_node is None:
                continue
            left = min(float(source_node.x), float(target_node.x))
            right = max(float(source_node.x), float(target_node.x))
            gutter_bounds = QRectF(
                left, float(gutter) - 18.0,
                max(1.0, right - left), 36.0)
            bounds = (
                gutter_bounds if bounds.isNull()
                else bounds.united(gutter_bounds))
        if bounds.isNull() or bounds.isEmpty():
            return None
        return bounds.adjusted(-70, -70, 70, 70)

    def fit_nodes(self, node_ids) -> bool:
        """Fit the viewport to a set of node ids."""
        bounds = self._node_bounds(node_ids)
        if bounds is None:
            return False
        self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11() > 1.25:
            self.resetTransform()
            self.centerOn(bounds.center())
        self._fitted = True
        self._update_states()
        self.zoom_changed.emit(self.transform().m11())
        return True

    def fit_to_content(self) -> None:
        """Fit the currently visible depth level, not hidden cards."""
        visible = [
            node_id for node_id, item in self.nodes.items()
            if item.isVisible()
        ]
        if visible and self.fit_nodes(visible):
            return
        super().fit_to_content()

    def animate_fit_nodes(self, node_ids, *, duration_ms=260) -> bool:
        bounds = self._node_bounds(node_ids)
        if bounds is None:
            return False
        viewport = self.viewport().rect()
        if viewport.width() <= 0 or viewport.height() <= 0:
            return self.fit_nodes(node_ids)
        target_scale = min(
            viewport.width() / max(1.0, bounds.width()),
            viewport.height() / max(1.0, bounds.height()))
        target_scale = max(0.05, min(1.25, target_scale))
        target = bounds.center()
        reduced = bool(QApplication.instance().property(
            "skynet_reduced_motion"))
        if reduced:
            return self.fit_nodes(node_ids)
        start_scale = self.transform().m11()
        start = self.mapToScene(viewport.center())
        self.cancel_motion(center=False)
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(duration_ms)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        def apply(value):
            scale = start_scale + (target_scale - start_scale) * value
            self.resetTransform()
            self.scale(scale, scale)
            self.centerOn(
                start.x() + (target.x() - start.x()) * value,
                start.y() + (target.y() - start.y()) * value)

        def finish():
            self.resetTransform()
            self.scale(target_scale, target_scale)
            self.centerOn(target)
            self._position_animation = None
            self._fitted = True
            self._update_states()
            self.zoom_changed.emit(self.transform().m11())
            animation.deleteLater()

        animation.valueChanged.connect(apply)
        animation.finished.connect(finish)
        self._position_animation = animation
        animation.start()
        return True

    # -- footer expansion --------------------------------------------------

    def mouseReleaseEvent(self, event) -> None:
        suppress = self._suppress_footer_toggle
        self._suppress_footer_toggle = False
        item = self.itemAt(event.position().toPoint())
        pressed = self._pressed_id
        path = ""
        if (not suppress
                and event.button() == Qt.MouseButton.LeftButton
                and isinstance(item, NodeItem)
                and pressed == str(item.node.id)):
            node = item.node
            meta = node.meta if isinstance(node.meta, dict) else {}
            count = int(meta.get("version_count") or 1)
            local = item.mapFromScene(
                self.mapToScene(event.position().toPoint()))
            moved = any(
                node_id in self.nodes
                and (abs(self.nodes[node_id].x() - point.x()) > 0.5
                     or abs(self.nodes[node_id].y() - point.y()) > 0.5)
                for node_id, point in self._press_positions.items()
                if node_id == pressed
            )
            if (node.kind == "diff" and count > 1 and not moved
                    and local.y() > item.boundingRect().bottom() - 28):
                path = str(meta.get("path") or "")
        super().mouseReleaseEvent(event)
        if path:
            self._footer_toggle_path = path
            self._footer_toggle_timer.start()

    def mouseDoubleClickEvent(self, event) -> None:
        self._footer_toggle_timer.stop()
        self._footer_toggle_path = ""
        self._suppress_footer_toggle = True
        super().mouseDoubleClickEvent(event)

    # -- menu construction -------------------------------------------------

    def node_menu(self, node: Any) -> QMenu:
        """Build the right-click menu for one conversation node.

        Actions carry a ``(kind, value)`` tuple in ``QAction.data()`` so the
        menu itself stays inspectable in tests without opening a modal menu.
        """
        menu = QMenu(self)
        title = menu.addAction(str(node.display_name or node_label(node)))
        title.setEnabled(False)
        menu.addSeparator()

        meta = node.meta if isinstance(node.meta, dict) else {}
        message_index = meta.get("message_index")
        message_index = (
            message_index if isinstance(message_index, int)
            and not isinstance(message_index, bool) else None)

        if node.kind == "diff":
            path = str(meta.get("path") or "")
            count = int(meta.get("version_count") or 1)
            if path and count > 1:
                expanded = bool(meta.get("stack_expanded"))
                label = (
                    "Collapse file stack" if expanded
                    else f"Expand file stack ({count} versions)")
                self._add_action(menu, label, ("toggle_stack", path))
            event_id = str(meta.get("event_id") or "")
            if event_id:
                self._add_action(
                    menu, "Show in Activity", ("show_event", event_id))
            self._add_file_actions(menu, [path] if path else [])
        elif node.kind in ("prompt", "assistant", "agent"):
            if message_index is not None:
                self._add_action(
                    menu, "Show in Activity", ("focus_message", message_index))
            if node.kind in ("prompt", "assistant") and message_index is not None:
                self._add_action(
                    menu, "Reveal in chat", ("show_in_chat", message_index))
        elif node.kind == "action_group":
            expanded = group_expanded(meta)
            self._add_action(
                menu,
                "Collapse details" if expanded else "Expand details",
                ("toggle_group", str(node.id)))
            members = meta.get("members") or []
            first = members[0] if members and isinstance(members[0], dict) else {}
            if meta.get("group_kind") == "subagent":
                session_id = str(first.get("call_id") or "")
                if session_id:
                    self._add_action(
                        menu, "Open subagent", ("open_subagent", session_id))
            event_id = str(first.get("event_id") or meta.get("event_id") or "")
            member_index = first.get("message_index")
            if not isinstance(member_index, int) or isinstance(member_index, bool):
                member_index = message_index
            if event_id:
                self._add_action(
                    menu, "Show in Activity", ("show_event", event_id))
            elif member_index is not None:
                self._add_action(
                    menu, "Show in Activity", ("focus_message", member_index))
            self._add_file_actions(
                menu, self._unique_files(meta), str(meta.get("event_id") or ""))
            self._add_member_actions(menu, meta, members)

        menu.addSeparator()
        self._add_action(menu, "Center on map", ("center", str(node.id)))
        return menu

    def canvas_menu(self) -> QMenu:
        """Build the right-click menu for empty canvas space."""
        menu = QMenu(self)
        self._add_action(menu, "Fit graph", ("canvas", "fit"))
        self._add_action(menu, "Tidy layout", ("canvas", "tidy"))
        return menu

    @staticmethod
    def _add_action(menu: QMenu, text: str, data: tuple):
        action = menu.addAction(text)
        action.setData(data)
        return action

    @staticmethod
    def _unique_files(meta) -> list[str]:
        result = []
        for value in meta.get("files") or []:
            path = str(value or "").strip()
            if path and path not in result:
                result.append(path)
        return result

    def _add_file_actions(self, menu: QMenu, files, event_id='') -> None:
        if not files:
            return
        if len(files) == 1:
            self._add_action(menu, "Highlight file impact", ("file_impact", files[0]))
            self._add_action(menu, "Show in Files", ("focus_file", files[0]))
            self._add_action(
                menu, "View file", ("view_file", files[0], event_id))
            self._add_action(menu, "Open externally", ("open_file", files[0]))
            return
        self._add_action(menu, "Highlight first file impact", ("file_impact", files[0]))
        files_menu = menu.addMenu(f"Files ({len(files)})")
        for path in files[:10]:
            action = files_menu.addAction(path)
            action.setData(("focus_file", path))
        self._add_action(
            menu, "View first file", ("view_file", files[0], event_id))
        self._add_action(menu, "Open first file externally", ("open_file", files[0]))

    def _add_member_actions(self, menu: QMenu, meta, members) -> None:
        if not members:
            return
        if len(members) < 2:
            return
        group_kind = str(meta.get("group_kind") or "")
        entries = []
        for member in members[:12]:
            if not isinstance(member, dict):
                continue
            label = " · ".join(part for part in (
                str(member.get("name") or ""),
                str(member.get("target") or ""),
                str(member.get("state") or ""),
            ) if part)
            if not label:
                continue
            data = None
            if group_kind == "subagent" and member.get("call_id"):
                data = ("open_subagent", str(member["call_id"]))
            elif member.get("event_id"):
                data = ("show_event", str(member["event_id"]))
            elif isinstance(member.get("message_index"), int):
                data = ("focus_message", int(member["message_index"]))
            if data is not None:
                entries.append((label, data))
        if not entries:
            return
        submenu = menu.addMenu(f"Open action ({len(members)})")
        for label, data in entries:
            action = submenu.addAction(label[:72])
            action.setData(data)
        if len(members) > 12:
            more = submenu.addAction(f"+{len(members) - 12} more")
            more.setEnabled(False)

    # -- activation --------------------------------------------------------

    def _open_node_menu(self, node, global_pos) -> None:
        menu = self.node_menu(node)
        chosen = menu.exec(global_pos)
        if chosen is not None:
            self._activate_node_action(node, chosen.data())

    def contextMenuEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        if isinstance(item, NodeItem):
            node = item.node
            # Right-click is also the selection gesture: this updates the
            # detail panel immediately, so a separate "Open inspector" action
            # is unnecessary.
            self.select_node(str(node.id))
            self._open_node_menu(node, event.globalPos())
            event.accept()
            return
        if isinstance(item, EdgeItem):
            # Edges describe derived relationships. They are not editable, so a
            # menu would only offer actions that cannot honestly be honored.
            event.accept()
            return

        menu = self.canvas_menu()
        chosen = menu.exec(event.globalPos())
        if chosen is None:
            return
        kind, value = chosen.data()
        if kind != "canvas":
            return
        if value == "fit":
            self.fit_to_content()
        elif value == "tidy":
            self.tidy_requested.emit()
        event.accept()

    def _activate_node_action(self, node: Any, data) -> None:
        if not isinstance(data, tuple) or len(data) not in (2, 3):
            return
        kind, value = data[0], data[1]
        if kind == "toggle_stack":
            self.toggle_stack_requested.emit(str(value))
        elif kind == "toggle_group":
            self.toggle_group_requested.emit(str(value))
        elif kind == "show_in_chat":
            self.show_in_chat_requested.emit(int(value))
        elif kind == "focus_message":
            self.focus_message_requested.emit(int(value))
        elif kind == "show_event":
            self.show_event_requested.emit(str(value))
        elif kind == "focus_file":
            self.focus_file_requested.emit(str(value))
        elif kind == "file_impact":
            self.file_impact_requested.emit(str(value))
        elif kind == "view_file":
            event_id = str(data[2]) if len(data) > 2 else ''
            self.view_file_requested.emit(str(value), event_id)
        elif kind == "open_file":
            self.open_file_requested.emit(str(value))
        elif kind == "open_subagent":
            self.open_subagent_requested.emit(str(value))
        elif kind == "center":
            self.animate_center_on(str(value))
