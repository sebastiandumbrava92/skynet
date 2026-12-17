"""Spatial overview minimap overlaid on the Inspect action graph canvas."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from skynet.ui.shared.theme import color

_FAILED_STATES = frozenset({"failed", "denied", "disconnected"})


class GraphMinimap(QWidget):
    """Compact floating spatial navigator with click-and-drag panning."""

    pan_requested = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("graphMinimap")
        self.setFixedSize(196, 118)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Click or drag to pan the action graph")
        self.setAccessibleName("Graph spatial minimap")
        self._nodes: list[tuple[float, float, str, bool, bool]] = []
        self._edges: list[tuple[float, float, float, float, bool]] = []
        self._bounds = QRectF()
        self._viewport = QRectF()
        self._dragging = False

    def set_state(
        self,
        graph,
        *,
        visible_ids=None,
        selected_id: str = "",
        impact_ids=None,
        viewport_rect: QRectF | None = None,
    ) -> None:
        self._nodes = []
        self._edges = []
        self._bounds = QRectF()
        self._viewport = QRectF(viewport_rect) if viewport_rect is not None else QRectF()
        if graph is None or not graph.nodes:
            self.update()
            return
        visible = set(visible_ids) if visible_ids is not None else set(graph.nodes)
        impact = set(impact_ids) if impact_ids else None
        xs: list[float] = []
        ys: list[float] = []
        coords: dict[str, tuple[float, float]] = {}
        for node_id, node in graph.nodes.items():
            if node_id not in visible:
                continue
            x = float(getattr(node, "x", 0.0))
            y = float(getattr(node, "y", 0.0))
            coords[node_id] = (x, y)
            xs.append(x)
            ys.append(y)
            meta = node.meta if isinstance(node.meta, dict) else {}
            state = str(meta.get("state") or meta.get("status") or node.status or "").lower()
            is_error = state in _FAILED_STATES
            is_focus = (node_id == selected_id) or (impact is not None and node_id in impact)
            self._nodes.append((x, y, str(node.kind), is_error, is_focus))
        for edge in getattr(graph, "edges", ()):
            src = coords.get(edge.source)
            dst = coords.get(edge.target)
            if src is not None and dst is not None:
                is_causal = edge.kind in ("informed", "retries", "evolves")
                self._edges.append((src[0], src[1], dst[0], dst[1], is_causal))
        if xs and ys:
            pad = 160.0
            self._bounds = QRectF(
                min(xs) - pad,
                min(ys) - pad,
                max(1.0, (max(xs) - min(xs)) + pad * 2.0),
                max(1.0, (max(ys) - min(ys)) + pad * 2.0),
            )
        self.update()

    def set_viewport(self, viewport_rect: QRectF | None) -> None:
        """Update only the live camera rectangle without rebuilding node geometry."""
        self._viewport = QRectF(viewport_rect) if viewport_rect is not None else QRectF()
        self.update()

    def _transform(self) -> tuple[float, float, float]:
        if self._bounds.isEmpty():
            return 1.0, 0.0, 0.0
        inner_w = max(1.0, self.width() - 16.0)
        inner_h = max(1.0, self.height() - 16.0)
        scale = min(inner_w / self._bounds.width(), inner_h / self._bounds.height())
        ox = (self.width() - self._bounds.width() * scale) / 2.0
        oy = (self.height() - self._bounds.height() * scale) / 2.0
        return scale, ox, oy

    def _to_mini(self, x: float, y: float, scale: float, ox: float, oy: float) -> QPointF:
        return QPointF(
            ox + (x - self._bounds.left()) * scale,
            oy + (y - self._bounds.top()) * scale,
        )

    def _emit_pan(self, pos: QPointF) -> None:
        if self._bounds.isEmpty():
            return
        scale, ox, oy = self._transform()
        if scale <= 0:
            return
        scene_x = self._bounds.left() + (pos.x() - ox) / scale
        scene_y = self._bounds.top() + (pos.y() - oy) / scale
        self.pan_requested.emit(scene_x, scene_y)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._emit_pan(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self._emit_pan(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            bg = QColor(color("surface"))
            bg.setAlpha(225)
            border = QColor(color("border_strong"))
            painter.setPen(QPen(border, 1.0))
            painter.setBrush(bg)
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 8, 8)
            if not self._nodes or self._bounds.isEmpty():
                return
            scale, ox, oy = self._transform()
            accent = QColor(color("accent"))
            danger = QColor(color("danger"))
            muted = QColor(color("text_faint"))
            muted.setAlpha(180)
            if self._edges:
                line_color = QColor(color("border_strong"))
                line_color.setAlpha(130)
                causal_color = QColor(accent)
                causal_color.setAlpha(110)
                for x1, y1, x2, y2, is_causal in self._edges:
                    p1 = self._to_mini(x1, y1, scale, ox, oy)
                    p2 = self._to_mini(x2, y2, scale, ox, oy)
                    painter.setPen(QPen(causal_color if is_causal else line_color, 0.9))
                    painter.drawLine(p1, p2)
            for x, y, kind, is_error, is_focus in self._nodes:
                pt = self._to_mini(x, y, scale, ox, oy)
                w = 6.0 if kind in ("prompt", "assistant", "agent") else 4.5
                h = 3.5 if kind in ("prompt", "assistant", "agent") else 3.0
                if is_error:
                    fill = danger
                elif is_focus:
                    fill = accent
                else:
                    fill = muted
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(QRectF(pt.x() - w / 2, pt.y() - h / 2, w, h), 1.2, 1.2)
            if not self._viewport.isEmpty():
                tl = self._to_mini(self._viewport.left(), self._viewport.top(), scale, ox, oy)
                br = self._to_mini(self._viewport.right(), self._viewport.bottom(), scale, ox, oy)
                inner = QRectF(4.0, 4.0, self.width() - 8.0, self.height() - 8.0)
                raw = QRectF(tl, br).normalized()
                # Keep the camera indicator visible even at very high zoom levels.
                if raw.width() < 8.0:
                    cx = raw.center().x()
                    raw.setLeft(cx - 4.0)
                    raw.setRight(cx + 4.0)
                if raw.height() < 6.0:
                    cy = raw.center().y()
                    raw.setTop(cy - 3.0)
                    raw.setBottom(cy + 3.0)
                vp_rect = raw.intersected(inner)
                if not vp_rect.isEmpty():
                    vp_fill = QColor(accent)
                    vp_fill.setAlpha(36)
                    painter.setPen(QPen(accent, 1.3))
                    painter.setBrush(vp_fill)
                    painter.drawRoundedRect(vp_rect, 3, 3)
        finally:
            painter.end()
