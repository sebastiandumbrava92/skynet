"""Shared interactive graph canvas.

The canvas owns the parts of a network view that do not depend on the domain:
the scene, cards, curved edges, zoom, pan, drag, selection, hover, path
highlighting, link mode, layout animation, and export. Applications supply a
:class:`~graphcore.ui.presenter.CardPresenter` for card content and a small
theme object exposing colours.

Rendering rules that matter for large graphs:

* the dot grid is a tiled pixmap, not hundreds of thousands of ``QPointF``;
* below ``lod_scale`` cards paint as simple blocks with no text or shadow;
* fonts and text widths are cached and card content is computed once per build;
* state changes update only the items that changed (no whole-viewport update);
* visibility changes sync items incrementally instead of clearing the scene.

The base class deliberately does not know what a "detail level", "year", or
"organization filter" means. Subclasses compute ``visible_node_ids()`` and
override the small dimming hooks.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import shiboken6
from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsScene,
    QGraphicsView,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from ..model.protocol import (
    as_view,
    edge_identifier,
    edge_kind,
    edge_source,
    edge_target,
    node_kind,
    node_label,
)
from .presenter import CardContent, CardPresenter

_DEFAULT_FAMILIES = ("Inter", "Noto Sans", "Segoe UI", "Liberation Sans")

_FONT_CACHE: dict[tuple[tuple[str, ...], int, int], QFont] = {}
_METRICS_CACHE: dict[tuple[tuple[str, ...], int, int], QFontMetricsF] = {}


def _font(families: tuple[str, ...], size: int, weight: QFont.Weight) -> QFont:
    key = (families, int(size), int(weight))
    font = _FONT_CACHE.get(key)
    if font is None:
        font = QFont()
        font.setFamilies(list(families))
        font.setPixelSize(int(size))
        font.setWeight(weight)
        _FONT_CACHE[key] = font
    return font


def _metrics(families: tuple[str, ...], size: int, weight: QFont.Weight) -> QFontMetricsF:
    key = (families, int(size), int(weight))
    metrics = _METRICS_CACHE.get(key)
    if metrics is None:
        metrics = QFontMetricsF(_font(families, size, weight))
        _METRICS_CACHE[key] = metrics
    return metrics


def _edge_category(edge: Any) -> str:
    spec = getattr(edge, "spec", None)
    return str(getattr(spec, "category", None) or "other")


def _edge_directed(edge: Any) -> bool:
    spec = getattr(edge, "spec", None)
    return not bool(getattr(spec, "symmetric", False))


def _edge_period(edge: Any) -> str:
    period = getattr(edge, "period", "")
    return str(period or "")


@dataclass(frozen=True, slots=True)
class CanvasConfig:
    """Rendering and interaction constants shared by both applications."""

    node_radius: float = 10.0
    lod_scale: float = 0.35
    grid_step: float = 26.0
    grid_dot: float = 1.4
    grid_min_scale: float = 0.20
    label_min_scale: float = 0.70
    lane_spacing: float = 28.0
    scene_extent: float = 30000.0
    dim_node_opacity: float = 0.24
    dim_edge_opacity: float = 0.20
    edge_alpha: int = 190
    edge_width: float = 1.15
    edge_highlight_width: float = 1.6
    edge_hover_width: float = 2.2
    arrow_length: float = 7.0
    arrow_width: float = 3.1
    arrow_dot: float = 2.0
    font_families: tuple[str, ...] = _DEFAULT_FAMILIES
    confidence_alpha: Mapping[str, int] = field(default_factory=lambda: {
        "inferred": 145, "probable": 155, "unverified": 110,
    })
    dash_patterns: Mapping[str, tuple[float, float]] = field(default_factory=lambda: {
        "inferred": (5.0, 3.0), "probable": (5.0, 3.0),
    })
    dot_patterns: Mapping[str, tuple[float, float]] = field(default_factory=lambda: {
        "unverified": (1.5, 2.4),
    })
    category_patterns: Mapping[str, tuple[float, float]] = field(default_factory=lambda: {
        "identity": (3.0, 3.0), "route": (2.0, 3.0), "advisory": (3.0, 3.0),
    })


class CanvasTheme:
    """The subset of a theme module the canvas needs.

    An application's theme module already provides these functions, so it can be
    passed directly; this class is only a fallback for tests and previews.
    """

    def color(self, key: str) -> str:
        return {
            "map_bg": "#1b1b1b",
            "graph_dot": "#242424",
            "accent": "#d7d7d7",
            "accent_hover": "#e8e8e8",
            "accent_alt": "#a4a4a4",
            "accent_text": "#121212",
            "text": "#e8e8e8",
            "text_muted": "#adadad",
            "text_faint": "#909090",
            "text_disabled": "#8a8a8a",
            "surface": "#242424",
            "surface_alt": "#1f1f1f",
            "surface_hover": "#333333",
            "border": "#383838",
            "border_strong": "#484848",
            "selection": "#484848",
            "danger": "#e0a0a0",
            "success": "#a9c49a",
            "warning": "#d6bd8a",
            "node_bg": "#232323",
            "node_bg_hover": "#2a2a2a",
            "node_border": "#3d3d3d",
            "node_border_hover": "#5a5a5a",
            "graph_label_bg": "#1e1e1e",
            "graph_label_border": "#3f3f3f",
            "info": "#9fb6c9",
        }.get(key, "#808080")

    def is_dark(self) -> bool:
        return True

    def category_color(self, category: str) -> str:
        return {
            "structure": "#c4c4c4",
            "membership": "#9a9a9a",
            "identity": "#d4d4d4",
            "route": "#8f8f8f",
            "other": "#a6a6a6",
            "work": "#9fb0c2",
            "advisory": "#93b7ac",
            "family": "#c3a578",
            "political": "#a89bc6",
            "financial": "#a5bb87",
        }.get(category, "#a6a6a6")


class NodeItem(QGraphicsObject):
    """A rounded card backed by a presented node."""

    drag_finished = Signal()

    def __init__(
        self,
        node: Any,
        card: CardContent,
        degree: int,
        config: CanvasConfig,
        theme: Any,
    ) -> None:
        super().__init__()
        self.node = node
        self.degree = degree
        self.config = config
        self.theme = theme
        self.edges: list[EdgeItem] = []
        self._card = card
        self.width, self.height = (178.0, 68.0)
        self._dimmed = False
        self._selected = False
        self._hovered = False
        self._match = False
        self._link_source = False
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges, True)
        self.setAcceptHoverEvents(False)
        # Cards are expensive to paint (text, shadow, rounded rects) and do not
        # change while hovering or panning. Cache them at device resolution;
        # Qt invalidates the cache when the view is zoomed.
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(2)

    @property
    def asset(self) -> Any:
        """Compatibility alias for NetScope's existing page and tests."""
        return self.node

    @property
    def person(self) -> Any:
        """Compatibility alias for Mesh's existing page and tests."""
        return self.node

    def set_size(self, size: tuple[float, float]) -> None:
        width, height = float(size[0]), float(size[1])
        if abs(width - self.width) > 0.01 or abs(height - self.height) > 0.01:
            self.prepareGeometryChange()
            self.width, self.height = width, height
            self.update()

    def set_content(self, card: CardContent, degree: int) -> None:
        if card == self._card and degree == self.degree:
            return
        self._card = card
        self.degree = degree
        self.setCacheMode(QGraphicsItem.CacheMode.NoCache)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.update()

    # -- geometry -------------------------------------------------------
    def boundingRect(self) -> QRectF:
        return QRectF(
            -self.width / 2 - 5, -self.height / 2 - 5,
            self.width + 10, self.height + 10)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(-self.width / 2, -self.height / 2, self.width, self.height),
            self.config.node_radius, self.config.node_radius)
        return path

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for edge in self.edges:
                edge.update_geometry()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._selected = bool(value)
            self.setZValue(10 if value else 2)
            self.update()
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        if self.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.setZValue(9)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        if not self.isSelected():
            self.setZValue(2)
        super().mouseReleaseEvent(event)
        self.drag_finished.emit()

    # -- visual state ---------------------------------------------------
    def set_visual(
        self,
        *,
        dimmed: bool,
        selected: bool,
        hovered: bool,
        matching: bool,
        link_source: bool,
    ) -> None:
        opacity = self.config.dim_node_opacity if dimmed else 1.0
        changed = (
            self._dimmed != dimmed or self._hovered != hovered
            or self._match != matching or self._link_source != link_source
            or self.opacity() != opacity
        )
        self._dimmed = dimmed
        self._hovered = hovered
        self._match = matching
        self._link_source = link_source
        self.setOpacity(opacity)
        self._selected = selected
        if changed:
            self.update()

    # -- painting -------------------------------------------------------
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        lod = QStyleOptionGraphicsItem.levelOfDetailFromTransform(
            painter.worldTransform())
        if lod < self.config.lod_scale:
            self._paint_lod(painter)
            return
        self._paint_card(painter)

    def _accent(self) -> QColor:
        accent = self._card.accent
        if not accent:
            kind_color = getattr(self.theme, "kind_color", None)
            accent = (
                kind_color(node_kind(self.node))
                if callable(kind_color)
                else self.theme.color("text_muted")
            )
        return QColor(accent)

    def _paint_lod(self, painter: QPainter) -> None:
        rect = QRectF(-self.width / 2, -self.height / 2, self.width, self.height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.theme.color("node_bg")))
        painter.drawRoundedRect(rect, self.config.node_radius, self.config.node_radius)
        painter.setBrush(self._accent())
        painter.drawRoundedRect(
            QRectF(rect.left() + 5, rect.top() + 5, 4, rect.height() - 10), 2, 2)

    def _paint_card(self, painter: QPainter) -> None:
        config = self.config
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(-self.width / 2, -self.height / 2, self.width, self.height)
        shadow = QColor(0, 0, 0, 70 if self.theme.is_dark() else 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawRoundedRect(
            rect.translated(0, 2.5), config.node_radius, config.node_radius)

        if self._selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            halo = QColor(self.theme.color("accent"))
            halo.setAlpha(55)
            painter.setPen(QPen(halo, 3.0))
            painter.drawRoundedRect(
                rect.adjusted(-2.5, -2.5, 2.5, 2.5),
                config.node_radius + 2, config.node_radius + 2)

        fill = QColor(self.theme.color(
            "node_bg_hover" if self._hovered else "node_bg"))
        if self._link_source:
            fill = QColor(self.theme.color("accent_soft_hover"))
        painter.setBrush(fill)
        if self._selected:
            border, width = QColor(self.theme.color("accent")), 1.7
        elif self._link_source:
            border, width = QColor(self.theme.color("accent_alt")), 1.7
        elif self._card.status_color:
            border, width = QColor(self._card.status_color), 1.4
        elif self._match:
            border, width = QColor(self.theme.color("info")), 1.4
        elif self._hovered:
            border, width = QColor(self.theme.color("node_border_hover")), 1.1
        else:
            border, width = QColor(self.theme.color("node_border")), 1.0
        painter.setPen(QPen(border, width))
        painter.drawRoundedRect(rect, config.node_radius, config.node_radius)

        if self._card.layout == "avatar":
            self._paint_avatar(painter)
        else:
            self._paint_tile(painter)

    def _paint_tile(self, painter: QPainter) -> None:
        card = self._card
        config = self.config
        accent = self._accent()
        if card.tile:
            tile_size = 34.0 if node_kind(self.node) != "name" else 28.0
            tile = QRectF(
                -self.width / 2 + 13, -tile_size / 2, tile_size, tile_size)
            tile_fill = QColor(accent)
            tile_fill.setAlpha(42 if self.theme.is_dark() else 30)
            tile_edge = QColor(accent)
            tile_edge.setAlpha(120 if self.theme.is_dark() else 85)
            painter.setBrush(tile_fill)
            painter.setPen(QPen(tile_edge, 1.0))
            painter.drawRoundedRect(tile, 9, 9)
            painter.setFont(_font(
                config.font_families, card.initials_size, QFont.Weight.DemiBold))
            painter.setPen(accent)
            painter.drawText(
                tile, int(Qt.AlignmentFlag.AlignCenter), card.tile)
            text_left = tile.x() + tile.width() + 12
            text_width = self.width - (text_left + self.width / 2) - 14
        else:
            text_left = -self.width / 2 + 14
            text_width = self.width - 28

        compact = not card.tile
        title_y = -self.height / 2 + (8 if compact else 12)
        subtitle_y = -self.height / 2 + (24 if compact else 29)
        footer_y = self.height / 2 - (16 if compact else 23)
        dot_y = self.height / 2 - (11 if compact else 15)

        painter.setFont(_font(
            config.font_families, card.title_size, QFont.Weight.DemiBold))
        painter.setPen(QColor(self.theme.color("text")))
        title = _metrics(
            config.font_families, card.title_size, QFont.Weight.DemiBold,
        ).elidedText(
            card.title, Qt.TextElideMode.ElideRight, max(30.0, text_width))
        painter.drawText(
            QRectF(text_left, title_y, text_width, 17),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)

        painter.setFont(_font(
            config.font_families, card.subtitle_size, QFont.Weight.Normal))
        painter.setPen(QColor(self.theme.color("text_faint")))
        subtitle = _metrics(
            config.font_families, card.subtitle_size, QFont.Weight.Normal,
        ).elidedText(
            card.subtitle, Qt.TextElideMode.ElideRight, max(30.0, text_width))
        painter.drawText(
            QRectF(text_left, subtitle_y, text_width, 14),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), subtitle)

        if card.details:
            row_height = 15.0
            detail_top = subtitle_y + 18
            available = max(0.0, footer_y - detail_top - 4)
            rows = max(1, int(available / row_height))
            detail_font = _font(
                config.font_families, card.meta_size, QFont.Weight.Normal)
            painter.setFont(detail_font)
            metrics = _metrics(
                config.font_families, card.meta_size, QFont.Weight.Normal)
            for index, text in enumerate(card.details[:rows]):
                y = detail_top + index * row_height
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(
                    QPointF(text_left + 2.0, y + 7.0), 1.7, 1.7)
                painter.setPen(QColor(self.theme.color("text_muted")))
                line = metrics.elidedText(
                    str(text), Qt.TextElideMode.ElideRight,
                    max(20.0, text_width - 10))
                painter.drawText(
                    QRectF(text_left + 9, y, text_width - 9, 14),
                    int(Qt.AlignmentFlag.AlignLeft
                        | Qt.AlignmentFlag.AlignVCenter), line)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(
            QPointF(-self.width / 2 + 18, dot_y), 2.6, 2.6)
        painter.setFont(_font(
            config.font_families, card.meta_size, QFont.Weight.Normal))
        painter.setPen(QColor(self.theme.color("text_faint")))
        footer = _metrics(
            config.font_families, card.meta_size, QFont.Weight.Normal,
        ).elidedText(
            card.footer, Qt.TextElideMode.ElideRight, self.width - 52)
        painter.drawText(
            QRectF(-self.width / 2 + 26, footer_y, self.width - 34, 15),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), footer)

    def _paint_avatar(self, painter: QPainter) -> None:
        card = self._card
        config = self.config
        accent = self._accent()
        avatar = QRectF(-self.width / 2 + 12, -36, 40, 40)
        fill = QColor(accent)
        fill.setAlpha(46 if self.theme.is_dark() else 32)
        edge = QColor(accent)
        edge.setAlpha(125 if self.theme.is_dark() else 95)
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.0))
        painter.drawRoundedRect(avatar, 10, 10)
        painter.setFont(_font(
            config.font_families, card.initials_size + 3, QFont.Weight.DemiBold))
        painter.setPen(accent)
        painter.drawText(
            avatar, int(Qt.AlignmentFlag.AlignCenter), card.initials)

        text_left = -self.width / 2 + 62
        text_width = self.width - 76
        painter.setFont(_font(
            config.font_families, card.title_size + 1, QFont.Weight.DemiBold))
        painter.setPen(QColor(self.theme.color("text")))
        title = _metrics(
            config.font_families, card.title_size + 1, QFont.Weight.DemiBold,
        ).elidedText(
            card.title, Qt.TextElideMode.ElideRight, text_width)
        painter.drawText(
            QRectF(text_left, -36, text_width, 17),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)

        painter.setFont(_font(
            config.font_families, card.meta_size, QFont.Weight.Normal))
        painter.setPen(QColor(self.theme.color("text_faint")))
        meta = _metrics(
            config.font_families, card.meta_size, QFont.Weight.Normal,
        ).elidedText(card.meta or "No details", Qt.TextElideMode.ElideRight, text_width)
        painter.drawText(
            QRectF(text_left, -18, text_width, 13),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), meta)

        painter.setFont(_font(
            config.font_families, card.subtitle_size + 1, QFont.Weight.Normal))
        painter.setPen(QColor(self.theme.color("text_muted")))
        subtitle = _metrics(
            config.font_families, card.subtitle_size + 1, QFont.Weight.Normal,
        ).elidedText(
            card.subtitle or "No role", Qt.TextElideMode.ElideRight, self.width - 24)
        painter.drawText(
            QRectF(-self.width / 2 + 12, 8, self.width - 24, 14),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), subtitle)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(-self.width / 2 + 16, 32), 3.0, 3.0)
        painter.setFont(_font(
            config.font_families, card.meta_size, QFont.Weight.Normal))
        painter.setPen(QColor(self.theme.color("text_faint")))
        footer = _metrics(
            config.font_families, card.meta_size, QFont.Weight.Normal,
        ).elidedText(
            card.footer or "Unassigned", Qt.TextElideMode.ElideRight,
            self.width / 2 + 14)
        painter.drawText(
            QRectF(-self.width / 2 + 24, 25, self.width / 2 + 8, 14),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), footer)

        if card.badge:
            painter.setPen(QColor(self.theme.color("text_muted")))
            painter.drawText(
                QRectF(self.width / 2 - 54, 25, 42, 14),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                card.badge)


class EdgeItem(QGraphicsItem):
    """A curved, labeled edge between two cards."""

    def __init__(
        self,
        edge: Any,
        source: NodeItem,
        target: NodeItem,
        label: str,
        category: str,
        directed: bool,
        config: CanvasConfig,
        theme: Any,
        lane: float = 0.0,
        obstacles: list[NodeItem] | None = None,
    ) -> None:
        super().__init__()
        self.edge = edge
        self.source_item = source
        self.target_item = target
        self.lane = lane
        self.obstacles = obstacles or []
        self.config = config
        self.theme = theme
        self._category = category
        self._directed = directed
        self._path = QPainterPath()
        self._shape = QPainterPath()
        self._label_rect = QRectF()
        self._label_text = label
        self._anchor_a = QPointF()
        self._anchor_b = QPointF()
        self._control = QPointF()
        self._dimmed = False
        self._highlight = False
        self._show_label = True
        self._hovered = False
        self._confidence = str(getattr(edge, "confidence", "") or "")
        self._draw_progress = 1.0
        self.setZValue(1)
        self.setAcceptHoverEvents(False)

    @property
    def link(self) -> Any:
        """Compatibility alias for NetScope's existing callers."""
        return self.edge

    @property
    def relationship(self) -> Any:
        """Compatibility alias for Mesh's existing callers."""
        return self.edge

    # -- geometry -------------------------------------------------------
    def boundingRect(self) -> QRectF:
        return self._path.boundingRect().united(
            self._label_rect).adjusted(-12, -12, 12, 12)

    def shape(self) -> QPainterPath:
        return self._shape

    def update_geometry(self) -> None:
        self.prepareGeometryChange()
        source_center = self.source_item.scenePos()
        target_center = self.target_item.scenePos()
        dx = target_center.x() - source_center.x()
        dy = target_center.y() - source_center.y()
        distance = math.hypot(dx, dy)
        if distance < 1.0:
            dx, dy, distance = 1.0, 0.0, 1.0
        anchor_a = _edge_anchor(
            source_center, dx / distance, dy / distance,
            self.source_item.width, self.source_item.height)
        anchor_b = _edge_anchor(
            target_center, -dx / distance, -dy / distance,
            self.target_item.width, self.target_item.height)
        midpoint = QPointF(
            (anchor_a.x() + anchor_b.x()) / 2,
            (anchor_a.y() + anchor_b.y()) / 2)
        normal_x, normal_y = -dy / distance, dx / distance
        offset = self.lane * self.config.lane_spacing
        control = QPointF(
            midpoint.x() + normal_x * offset,
            midpoint.y() + normal_y * offset)

        meta = self.edge.meta if isinstance(getattr(self.edge, "meta", None), dict) else {}
        gutter = meta.get("gutter_y")
        gutter_mode = meta.get("route") == "gutter" and isinstance(
            gutter, (int, float))
        if gutter_mode:
            start = QPointF(
                source_center.x(),
                source_center.y() + self.source_item.height / 2 + 3)
            end = QPointF(
                target_center.x(),
                target_center.y() - self.target_item.height / 2 - 3)
            path = QPainterPath(start)
            path.lineTo(start.x(), float(gutter))
            path.lineTo(end.x(), float(gutter))
            path.lineTo(end)
            anchor_a, anchor_b = start, end
            control = QPointF(end.x(), float(gutter))
            midpoint = QPointF((start.x() + end.x()) / 2, float(gutter))
        else:
            path = QPainterPath(anchor_a)
            path.quadTo(control, anchor_b)
        self._path = path
        self._anchor_a = anchor_a
        self._anchor_b = anchor_b
        self._control = control

        metrics = _metrics(
            self.config.font_families, 9, QFont.Weight.Normal)
        width = metrics.horizontalAdvance(self._label_text) + 14
        obstacles = [
            node.sceneBoundingRect().adjusted(-5, -5, 5, 5)
            for node in self.obstacles
            if node is not self.source_item and node is not self.target_item
        ]
        if gutter_mode:
            label_rect = QRectF(
                midpoint.x() - width / 2, midpoint.y() - 8.5, width, 17)
        else:
            label_rect = None
            for ratio in (0.5, 0.4, 0.6, 0.31, 0.69, 0.23, 0.77, 0.16, 0.84):
                point = _quadratic_point(anchor_a, control, anchor_b, ratio)
                candidate = QRectF(
                    point.x() - width / 2, point.y() - 8.5, width, 17)
                if not any(candidate.intersects(rect) for rect in obstacles):
                    label_rect = candidate
                    break
            if label_rect is None:
                point = _quadratic_point(anchor_a, control, anchor_b, 0.5)
                label_rect = QRectF(
                    point.x() - width / 2, point.y() - 8.5, width, 17)
        self._label_rect = label_rect

        stroker = QPainterPathStroker()
        stroker.setWidth(14)
        self._shape = stroker.createStroke(self._path)
        if not self._label_rect.isNull():
            self._shape.addRect(self._label_rect)
        self.update()

    # -- state ----------------------------------------------------------
    def set_state(
        self, *, dimmed: bool, highlight: bool, show_label: bool
    ) -> None:
        changed = (
            self._dimmed != dimmed or self._highlight != highlight
            or self._show_label != show_label
        )
        self._dimmed = dimmed
        self._highlight = highlight
        self._show_label = show_label
        self.setOpacity(self.config.dim_edge_opacity if dimmed else 1.0)
        if changed:
            self.update()

    def set_hovered(self, hovered: bool) -> None:
        if self._hovered != hovered:
            self._hovered = hovered
            self.update()

    def set_draw_progress(self, progress: float) -> None:
        """Reveal the edge from source to target for entrance animation."""
        progress = max(0.0, min(1.0, float(progress)))
        if self._draw_progress == progress:
            return
        self._draw_progress = progress
        self.update()

    def _partial_path(self, progress: float) -> QPainterPath:
        if self._path.isEmpty() or progress <= 0.0:
            return QPainterPath()
        steps = max(2, int(48 * progress))
        partial = QPainterPath(self._path.pointAtPercent(0.0))
        for index in range(1, steps + 1):
            partial.lineTo(
                self._path.pointAtPercent(progress * index / steps))
        return partial

    # -- painting -------------------------------------------------------
    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        config = self.config
        base = QColor(self.theme.category_color(self._category))
        meta = self.edge.meta if isinstance(getattr(self.edge, "meta", None), dict) else {}
        faded = bool(meta.get("fade"))
        if self._highlight or self._hovered:
            line_color = base
            width = config.edge_highlight_width
        else:
            line_color = QColor(base)
            line_color.setAlpha(config.edge_alpha)
            width = config.edge_width
        alpha = config.confidence_alpha.get(self._confidence)
        if alpha is not None:
            line_color.setAlpha(min(line_color.alpha(), alpha))
        if faded and not (self._highlight or self._hovered):
            line_color.setAlpha(min(line_color.alpha(), 82))
            width = min(width, 1.0)
        if self._hovered:
            width = config.edge_hover_width
        pen = QPen(line_color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if faded and not (self._highlight or self._hovered):
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([4.0, 5.0])
        elif self._confidence in config.dot_patterns:
            pen.setStyle(Qt.PenStyle.DotLine)
            pen.setDashPattern(list(config.dot_patterns[self._confidence]))
        elif self._confidence in config.dash_patterns:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern(list(config.dash_patterns[self._confidence]))
        elif self._category in config.category_patterns:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern(list(config.category_patterns[self._category]))
        else:
            pen.setStyle(Qt.PenStyle.SolidLine)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        scale = painter.worldTransform().m11()
        if scale < config.lod_scale:
            # At overview scales the curve and arrowhead are sub-pixel noise.
            painter.drawLine(self._anchor_a, self._anchor_b)
            return
        if self._draw_progress < 0.999:
            painter.drawPath(self._partial_path(self._draw_progress))
            return
        painter.drawPath(self._path)

        # Arrowheads and endpoint dots are only worth their cost when the view
        # is close enough to read the relationship labels.
        if scale < config.label_min_scale - 0.08:
            if not self._show_label:
                return
        elif self._directed:
            direction = self._anchor_b - self._control
            length = math.hypot(direction.x(), direction.y()) or 1.0
            unit = QPointF(direction.x() / length, direction.y() / length)
            tip = self._anchor_b
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(line_color if faded else base)
            base_point = tip - unit * config.arrow_length
            normal = QPointF(-unit.y(), unit.x()) * config.arrow_width
            painter.drawPolygon(QPolygonF([
                tip, base_point + normal, base_point - normal,
            ]))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(line_color if faded else base)
            painter.drawEllipse(self._anchor_a, config.arrow_dot, config.arrow_dot)
            painter.drawEllipse(self._anchor_b, config.arrow_dot, config.arrow_dot)

        if not self._show_label or not self._label_text.strip():
            return
        painter.setFont(_font(config.font_families, 9, QFont.Weight.Normal))
        background = QColor(self.theme.color("graph_label_bg"))
        border = QColor(self.theme.color("graph_label_border"))
        if self._highlight:
            border = base
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(background)
        painter.drawRoundedRect(self._label_rect, 7, 7)
        text_color = QColor(base)
        if self._dimmed:
            text_color.setAlpha(180)
        painter.setPen(text_color)
        painter.drawText(
            self._label_rect, int(Qt.AlignmentFlag.AlignCenter), self._label_text)


class GraphCanvas(QGraphicsView):
    """Zoomable, pannable graph canvas with a domain presenter."""

    node_selected = Signal(str)
    node_activated = Signal(str)
    node_released = Signal(str)
    edit_requested = Signal(str)
    delete_requested = Signal(str)
    link_requested = Signal(str, str)
    edge_delete_requested = Signal(str)
    edge_edit_requested = Signal(str)
    positions_changed = Signal()
    zoom_changed = Signal(float)
    status_message = Signal(str)
    link_mode_changed = Signal(bool)

    def __init__(
        self,
        graph: Any,
        presenter: CardPresenter,
        theme: Any,
        parent: QWidget | None = None,
        *,
        config: CanvasConfig | None = None,
    ) -> None:
        super().__init__(parent)
        self.graph = graph
        self.view = as_view(graph)
        self.presenter = presenter
        self.theme = theme
        self.config = config or CanvasConfig()
        self.nodes: dict[str, NodeItem] = {}
        self.edges: list[EdgeItem] = []
        self.edge_items: dict[str, EdgeItem] = {}
        self._visible_override: set[str] | None = None
        self._node_dim_filter: Callable[[Any], bool] | None = None
        self._edge_dim_filter: Callable[[Any], bool] | None = None
        self._category_filter: str | None = None
        self._search = ""
        self._path_nodes: set[str] = set()
        self._path_edges: set[str] = set()
        self._selected_id: str | None = None
        self._pressed_id: str | None = None
        self._hovered_id: str | None = None
        self._hovered_edge: str | None = None
        self._link_mode = False
        self._link_source: str | None = None
        self._cursor_scene = QPointF()
        self._panning = False
        self._pan_origin = QPoint()
        self._pan_start = (0, 0)
        self._press_positions: dict[str, QPointF] = {}
        self._show_labels = True
        self._fitted = False
        self._fit_pending = False
        self._move_timer: QTimer | None = None
        self._move_started = 0.0
        self._move_from: dict[str, QPointF] = {}
        self._move_to: dict[str, QPointF] = {}
        self._move_fit = True
        self._degrees: dict[str, int] = {}
        self._edges_by_node: dict[str, set[str]] = {}
        self._grid: QPixmap | None = None
        self._grid_key: tuple[str, float, float] | None = None

        self._scene = QGraphicsScene(self)
        extent = self.config.scene_extent
        self._scene.setSceneRect(-extent, -extent, extent * 2, extent * 2)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform)
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._scene.selectionChanged.connect(self._scene_selection_changed)
        self.rebuild(fit=False, preserve_view=False)

    # ------------------------------------------------------------------
    # Hooks for applications
    # ------------------------------------------------------------------
    def visible_node_ids(self) -> set[str]:
        if self._visible_override is None:
            return set(self.view.nodes)
        return set(self._visible_override)

    def selection_dims_graph(self) -> bool:
        """Return whether selecting a node dims unrelated nodes.

        Editable graph workspaces use a sticky selection focus. Read-only
        viewers may prefer selection only to update their details while the
        transient hover focus still previews a node's neighborhood.
        """
        return True

    def edge_visible(self, edge: Any) -> bool:
        return True

    def node_dimmed(self, node: Any) -> bool:
        return bool(self._node_dim_filter and self._node_dim_filter(node))

    def edge_dimmed(self, edge: Any) -> bool:
        return bool(self._edge_dim_filter and self._edge_dim_filter(edge))

    def edge_category(self, edge: Any) -> str:
        return _edge_category(edge)

    def edge_directed(self, edge: Any) -> bool:
        return _edge_directed(edge)

    def edge_label(self, edge: Any) -> str:
        return edge_kind(edge)

    def node_tooltip(self, node: Any) -> str:
        return self.presenter.tooltip(node)

    def edge_tooltip(self, edge: Any) -> str:
        source = self.view.nodes.get(edge_source(edge))
        target = self.view.nodes.get(edge_target(edge))
        details = [
            f"{node_label(source)} {edge_kind(edge)} {node_label(target)}",
            f"Confidence: {getattr(edge, 'confidence', 'unknown')}",
        ]
        period = _edge_period(edge)
        if period:
            details.append(f"Observed: {period}")
        note = str(getattr(edge, "note", "") or "")
        if note:
            details.append(note)
        source_note = str(getattr(edge, "source_note", "") or "")
        if source_note:
            details.append(f"Source: {source_note}")
        return "\n".join(details)

    def empty_message(self) -> tuple[str, str]:
        return ("No nodes in this view",
                "Import data or change the filter to see the graph.")

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------
    def set_graph(
        self,
        graph: Any,
        *,
        preserve_view: bool = True,
        fit: bool = False,
    ) -> None:
        self.graph = graph
        self._visible_override = None
        self._category_filter = None
        self._search = ""
        self._path_nodes = set()
        self._path_edges = set()
        self._selected_id = None
        self.rebuild(fit=fit, preserve_view=preserve_view)

    def set_visible_ids(self, ids: Iterable[str] | None) -> None:
        self._visible_override = None if ids is None else set(ids)
        self.rebuild(preserve_view=True)

    def set_node_dim_filter(self, predicate: Callable[[Any], bool] | None) -> None:
        self._node_dim_filter = predicate
        self._update_states()

    def set_edge_dim_filter(self, predicate: Callable[[Any], bool] | None) -> None:
        self._edge_dim_filter = predicate
        self._update_states()

    def rebuild(self, *, fit: bool = False, preserve_view: bool = True) -> None:
        transform = self.transform()
        # Scrollbar values are exact integers. Restoring a scene center through
        # mapToScene()/centerOn() can round down by a pixel on every rebuild,
        # which accumulates into visible viewport drift during live updates.
        horizontal = self.horizontalScrollBar().value()
        vertical = self.verticalScrollBar().value()
        selected = self._selected_id if self._selected_id in self.view.nodes else None

        self.view = as_view(self.graph)
        self._build_indexes()
        desired = self.visible_node_ids()
        self._sync_nodes(desired)
        self._sync_edges()

        if selected is not None and selected in self.nodes:
            self.nodes[selected].setSelected(True)
            self._selected_id = selected
        else:
            self._selected_id = None

        if preserve_view:
            self.setTransform(transform)
            self.horizontalScrollBar().setValue(horizontal)
            self.verticalScrollBar().setValue(vertical)
        else:
            self._fitted = False
        self._update_states()
        if fit:
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_if_pending)
        elif not self._fitted:
            QTimer.singleShot(0, self.initial_view)
        self.viewport().update()

    def _build_indexes(self) -> None:
        self._degrees = {node_id: 0 for node_id in self.view.nodes}
        self._edges_by_node = defaultdict(set)
        for edge in self.view.edges:
            source, target = edge_source(edge), edge_target(edge)
            if source in self._degrees:
                self._degrees[source] += 1
            if target in self._degrees:
                self._degrees[target] += 1
            if source in self._degrees and target in self._degrees:
                self._edges_by_node[source].add(target)
                self._edges_by_node[target].add(source)

    def _sync_nodes(self, desired: set[str]) -> None:
        for node_id in list(self.nodes):
            if node_id not in desired:
                item = self.nodes.pop(node_id)
                for edge in list(item.edges):
                    self._remove_edge_item(edge)
                self._scene.removeItem(item)
                item.deleteLater()

        for node_id in sorted(desired):
            node = self.view.nodes.get(node_id)
            if node is None:
                continue
            item = self.nodes.get(node_id)
            if item is None:
                degree = self._degrees.get(node_id, 0)
                card = self.presenter.card(node, degree=degree, graph=self.graph)
                item = NodeItem(node, card, degree, self.config, self.theme)
                item.set_size(self.presenter.size(node))
                item.setPos(float(getattr(node, "x", 0.0)), float(getattr(node, "y", 0.0)))
                item.setToolTip(self.node_tooltip(node))
                item.drag_finished.connect(self._persist_positions)
                self._scene.addItem(item)
                self.nodes[node_id] = item
            else:
                item.node = node
                item.set_size(self.presenter.size(node))
                degree = self._degrees.get(node_id, 0)
                item.set_content(
                    self.presenter.card(node, degree=degree, graph=self.graph),
                    degree)
                item.setToolTip(self.node_tooltip(node))

    def _remove_edge_item(self, edge: EdgeItem) -> None:
        if edge.source_item.edges.count(edge):
            edge.source_item.edges.remove(edge)
        if edge.target_item.edges.count(edge):
            edge.target_item.edges.remove(edge)
        if self.edge_items.get(edge_identifier(edge.edge)) is edge:
            self.edge_items.pop(edge_identifier(edge.edge), None)
        if edge in self.edges:
            self.edges.remove(edge)
        self._scene.removeItem(edge)

    def _sync_edges(self) -> None:
        for edge in list(self.edges):
            self._remove_edge_item(edge)
        self.edge_items.clear()
        grouped: dict[tuple[str, str], list[Any]] = {}
        for edge in self.view.edges:
            source, target = edge_source(edge), edge_target(edge)
            if source not in self.nodes or target not in self.nodes:
                continue
            if not self.edge_visible(edge):
                continue
            grouped.setdefault(tuple(sorted((source, target))), []).append(edge)

        obstacles = list(self.nodes.values()) if len(self.nodes) <= 260 else []
        for group in grouped.values():
            count = len(group)
            for index, edge in enumerate(group):
                source = self.nodes[edge_source(edge)]
                target = self.nodes[edge_target(edge)]
                lane = index - (count - 1) / 2 if count > 1 else 0.0
                item = EdgeItem(
                    edge,
                    source,
                    target,
                    self.edge_label(edge),
                    self.edge_category(edge),
                    self.edge_directed(edge),
                    self.config,
                    self.theme,
                    lane,
                    obstacles,
                )
                item.setToolTip(self.edge_tooltip(edge))
                source.edges.append(item)
                target.edges.append(item)
                item.update_geometry()
                self._scene.addItem(item)
                self.edges.append(item)
                self.edge_items[edge_identifier(edge)] = item

    # ------------------------------------------------------------------
    # Filters and states
    # ------------------------------------------------------------------
    def set_search(self, query: str) -> None:
        self._search = query.strip()
        self._update_states()

    def set_category_filter(self, category: str | None) -> None:
        self._category_filter = category or None
        self._update_states()

    def set_show_labels(self, enabled: bool) -> None:
        self._show_labels = bool(enabled)
        self._update_states()

    def set_path_highlight(
        self, nodes: list[str] | None, edges: list[str] | None = None
    ) -> None:
        self._path_nodes = set(nodes or ())
        self._path_edges = set(edges or ())
        if self._path_nodes:
            self._selected_id = None
            self._scene.blockSignals(True)
            self._scene.clearSelection()
            self._scene.blockSignals(False)
        self._update_states()

    def _neighbors(self, node_id: str | None) -> set[str]:
        if not node_id:
            return set()
        return {node_id} | set(self._edges_by_node.get(node_id, ()))

    def _update_states(self) -> None:
        path_active = bool(self._path_nodes)
        if path_active:
            focus_id = None
        elif self._selected_id and self.selection_dims_graph():
            focus_id = self._selected_id
        else:
            focus_id = self._hovered_id
        focus = self._neighbors(focus_id) if focus_id else set()
        query = self._search.strip().lower()
        matches: set[str] = set()
        if query:
            matches = {
                node_id for node_id, node in self.view.nodes.items()
                if self.presenter.matches(node, self._search)
            }
        category_nodes: set[str] = set()
        if self._category_filter:
            for edge in self.edges:
                if self.edge_category(edge.edge) == self._category_filter:
                    category_nodes.add(edge_source(edge.edge))
                    category_nodes.add(edge_target(edge.edge))

        for node_id, item in self.nodes.items():
            node = self.view.nodes.get(node_id)
            dimmed = False
            if query and node_id not in matches:
                dimmed = True
            if self._category_filter and node_id not in category_nodes:
                dimmed = True
            if focus_id and node_id not in focus:
                dimmed = True
            if path_active and node_id not in self._path_nodes:
                dimmed = True
            if node is not None and self.node_dimmed(node):
                dimmed = True
            item.set_visual(
                dimmed=dimmed,
                selected=node_id == self._selected_id,
                hovered=node_id == self._hovered_id,
                matching=bool(query) and node_id in matches,
                link_source=node_id == self._link_source,
            )

        label_scale = self.transform().m11()
        label_threshold = (
            self.config.label_min_scale - 0.08
            if self._category_filter else self.config.label_min_scale
        )
        labels_ok = (
            self._show_labels and not focus_id and label_scale >= label_threshold)
        for item in self.edges:
            edge = item.edge
            source, target = edge_source(edge), edge_target(edge)
            dimmed = False
            if self._category_filter and item._category != self._category_filter:
                dimmed = True
            if query and source not in matches and target not in matches:
                dimmed = True
            if self.edge_dimmed(edge):
                dimmed = True
            source_node = self.view.nodes.get(source)
            target_node = self.view.nodes.get(target)
            if (source_node is not None and self.node_dimmed(source_node)) or (
                    target_node is not None and self.node_dimmed(target_node)):
                dimmed = True
            highlight = False
            if path_active:
                if edge_identifier(edge) in self._path_edges:
                    highlight = True
                    dimmed = False
                else:
                    dimmed = True
            elif self._hovered_edge == edge_identifier(edge):
                highlight = True
                dimmed = False
            elif focus_id and focus_id in (source, target):
                highlight = True
            if focus_id and focus_id not in (source, target):
                dimmed = True
            item.set_state(
                dimmed=dimmed,
                highlight=highlight,
                show_label=(
                    labels_ok and not dimmed
                ) or self._hovered_edge == edge_identifier(edge),
            )

    # ------------------------------------------------------------------
    # Selection and navigation
    # ------------------------------------------------------------------
    def _scene_selection_changed(self) -> None:
        selected = [
            item for item in self._scene.selectedItems() if isinstance(item, NodeItem)
        ]
        node_id = selected[0].node.id if selected else None
        node_id = str(node_id) if node_id else None
        if node_id == self._selected_id:
            return
        self._selected_id = node_id
        self._update_states()
        self.node_selected.emit(node_id or "")

    def select_node(self, node_id: str | None, *, center: bool = False) -> None:
        if not node_id or node_id not in self.nodes:
            self._selected_id = None
            self._scene.clearSelection()
            self._update_states()
            self.node_selected.emit("")
            return
        self._selected_id = node_id
        self._scene.blockSignals(True)
        self._scene.clearSelection()
        self.nodes[node_id].setSelected(True)
        self._scene.blockSignals(False)
        if center:
            self.centerOn(self.nodes[node_id])
        self._update_states()
        self.node_selected.emit(node_id)

    def selected_node(self) -> str | None:
        return self._selected_id

    def anchor_for_node(self, node_id: str) -> tuple[QPointF, QPoint] | None:
        item = self.nodes.get(node_id)
        if item is None:
            return None
        scene_point = QPointF(item.scenePos())
        return scene_point, self.mapFromScene(scene_point)

    def cursor_anchor(self) -> tuple[QPointF, QPoint] | None:
        screen_point = self.viewport().mapFromGlobal(QCursor.pos())
        if not self.viewport().rect().contains(screen_point):
            return None
        return self.mapToScene(screen_point), screen_point

    def restore_anchor(self, scene_point: QPointF, screen_point: QPoint) -> None:
        current = self.mapFromScene(scene_point)
        dx = current.x() - screen_point.x()
        dy = current.y() - screen_point.y()
        if dx:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() + dx)
        if dy:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + dy)

    def free_position(self, desired: QPointF) -> QPointF:
        if not self.nodes:
            return desired
        positions = [QPointF(item.pos()) for item in self.nodes.values()]
        for index in range(72):
            if index == 0:
                x, y = desired.x(), desired.y()
            else:
                angle = index * 2.399963229728653
                radius = 150.0 * math.sqrt(index)
                x = desired.x() + math.cos(angle) * radius * 1.55
                y = desired.y() + math.sin(angle) * radius * 0.95
            if all(abs(x - point.x()) >= 204 or abs(y - point.y()) >= 94
                   for point in positions):
                return QPointF(x, y)
        return QPointF(desired)

    def center_on(self, node_id: str) -> None:
        item = self.nodes.get(node_id)
        if item is not None:
            self.centerOn(item)
            self.select_node(node_id)

    def pan_to(self, node_id: str) -> None:
        item = self.nodes.get(node_id)
        if item is not None:
            self.centerOn(item)

    def focus_first_match(self) -> None:
        if not self._search:
            return
        for node_id, node in self.view.nodes.items():
            if node_id in self.nodes and self.presenter.matches(node, self._search):
                self.select_node(node_id, center=True)
                return

    # ------------------------------------------------------------------
    # Zoom, fit, pan
    # ------------------------------------------------------------------
    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.angleDelta().x()
        if delta == 0:
            return
        self.zoom_by(1.0015 ** delta)
        event.accept()

    def zoom_by(self, factor: float) -> None:
        current = self.transform().m11()
        target = max(0.08, min(2.4, current * factor))
        if abs(target - current) < 1e-4:
            return
        self.scale(target / current, target / current)
        self._update_states()
        self.zoom_changed.emit(self.transform().m11())

    def zoom_in(self) -> None:
        self.zoom_by(1.18)

    def zoom_out(self) -> None:
        self.zoom_by(1 / 1.18)

    def initial_view(self) -> None:
        if not shiboken6.isValid(self):
            return
        if self._fitted or not self.nodes:
            self._fitted = True
            return
        self._fitted = True
        if len(self.nodes) <= 240:
            self.fit_to_content()
            if self.transform().m11() >= 0.52:
                return
        self.resetTransform()
        self.scale(0.55, 0.55)
        hub = max(self.nodes.values(), key=lambda item: item.degree)
        self.centerOn(hub.scenePos().x(), hub.scenePos().y())
        self._update_states()
        self.zoom_changed.emit(self.transform().m11())

    def fit_to_content(self) -> None:
        if not self.nodes:
            return
        rect = self._scene.itemsBoundingRect().adjusted(-70, -70, 70, 70)
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11() > 1.25:
            # The zoom cap deliberately avoids over-magnifying small graphs,
            # but the reset must still center the content or the viewport sits
            # at the top-left of the scene.
            self.resetTransform()
            self.centerOn(rect.center())
        self._fitted = True
        self._update_states()
        self.zoom_changed.emit(self.transform().m11())

    def _fit_if_pending(self) -> None:
        if not shiboken6.isValid(self):
            return
        if self._fit_pending:
            self._fit_pending = False
            self.fit_to_content()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_viewport_mask()
        if not self._fitted:
            QTimer.singleShot(0, self.initial_view)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_viewport_mask()
        if not self._fitted:
            QTimer.singleShot(0, self.initial_view)

    def _apply_viewport_mask(self) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.viewport().rect()), 11, 11)
        self.viewport().setMask(QRegion(path.toFillPolygon().toPolygon()))

    # ------------------------------------------------------------------
    # Mouse interaction
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        position = event.position().toPoint()
        item = self.itemAt(position)
        self._pressed_id = None
        self._press_positions = {
            node_id: QPointF(node.pos()) for node_id, node in self.nodes.items()
        }

        if event.button() == Qt.MouseButton.LeftButton and self._link_mode:
            if isinstance(item, NodeItem):
                node_id = str(item.node.id)
                if self._link_source is None:
                    self._link_source = node_id
                    self.status_message.emit(
                        f"Now choose the second node to link with "
                        f"{node_label(item.node)}.")
                    self._update_states()
                elif node_id == self._link_source:
                    self._link_source = None
                    self.status_message.emit("Link cancelled.")
                    self._update_states()
                else:
                    source = self._link_source
                    self._link_source = None
                    self._update_states()
                    self.link_requested.emit(source, node_id)
                event.accept()
                return
            self.status_message.emit("Choose a node to link.")
            event.accept()
            return

        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            if item is None:
                if event.button() == Qt.MouseButton.LeftButton:
                    self._scene.clearSelection()
                self._start_pan(position)
                event.accept()
                return
            if isinstance(item, EdgeItem):
                # Clear through the scene first so the selection-changed
                # signal reaches listeners before the id is reset.
                self._scene.clearSelection()
                self._selected_id = None
                self._select_edge(edge_identifier(item.edge))
                event.accept()
                return
            if isinstance(item, NodeItem) and event.button() == Qt.MouseButton.MiddleButton:
                self._start_pan(position)
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton and isinstance(item, NodeItem):
            self._pressed_id = str(item.node.id)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        position = event.position().toPoint()
        self._cursor_scene = self.mapToScene(position)
        if self._panning:
            delta = position - self._pan_origin
            self.horizontalScrollBar().setValue(self._pan_start[0] - delta.x())
            self.verticalScrollBar().setValue(self._pan_start[1] - delta.y())
            event.accept()
            return
        item = self.itemAt(position)
        hovered_id = str(item.node.id) if isinstance(item, NodeItem) else None
        hovered_edge = (
            edge_identifier(item.edge) if isinstance(item, EdgeItem) else None)
        changed = False
        if hovered_id != self._hovered_id:
            self._hovered_id = hovered_id
            changed = True
        if hovered_edge != self._hovered_edge:
            self._hovered_edge = hovered_edge
            changed = True
        if changed:
            if self._hovered_id or hovered_edge:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self._update_states()
        if self._link_source is not None:
            self.viewport().update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning and event.button() in (
                Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self._panning = False
            self._pressed_id = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        pressed = self._pressed_id
        self._pressed_id = None
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self._press_positions:
            moved = any(
                node_id in self.nodes
                and (abs(self.nodes[node_id].x() - point.x()) > 0.5
                     or abs(self.nodes[node_id].y() - point.y()) > 0.5)
                for node_id, point in self._press_positions.items()
            )
            if moved:
                self._persist_positions()
            self._press_positions = {}
        if event.button() == Qt.MouseButton.LeftButton and pressed:
            self.node_released.emit(pressed)

    def leaveEvent(self, event) -> None:
        if self._hovered_id is not None or self._hovered_edge is not None:
            self._hovered_id = None
            self._hovered_edge = None
            self._update_states()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        item = self.itemAt(event.position().toPoint())
        if isinstance(item, NodeItem):
            self.node_activated.emit(str(item.node.id))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _start_pan(self, position: QPoint) -> None:
        self._panning = True
        self._pan_origin = position
        self._pan_start = (
            self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _select_edge(self, edge_id: str) -> None:
        for item_id, edge in self.edge_items.items():
            edge.set_hovered(item_id == edge_id)
        self._hovered_edge = edge_id
        edge = next(
            (item.edge for item in self.edges if edge_identifier(item.edge) == edge_id),
            None,
        )
        if edge is not None:
            source = self.view.nodes.get(edge_source(edge))
            target = self.view.nodes.get(edge_target(edge))
            self.status_message.emit(
                f"{node_label(source)} {edge_kind(edge)} {node_label(target)}. "
                "Right-click the line to edit or remove it.")
        self._update_states()

    # ------------------------------------------------------------------
    # Context menu and actions
    # ------------------------------------------------------------------
    def contextMenuEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        menu = QMenu(self)
        if isinstance(item, NodeItem):
            node = item.node
            open_action = menu.addAction("Open inspector")
            edit_action = menu.addAction("Edit node")
            link_action = menu.addAction("Link to another node")
            center_action = menu.addAction("Center on map")
            menu.addSeparator()
            delete_action = menu.addAction("Remove node")
            self.decorate_node_menu(menu, node)
            chosen = menu.exec(event.globalPos())
            if chosen is open_action:
                self.select_node(str(node.id))
            elif chosen is edit_action:
                self.edit_requested.emit(str(node.id))
            elif chosen is link_action:
                self.set_link_mode(True)
                self._link_source = str(node.id)
                self._update_states()
                self.status_message.emit(
                    f"Now choose the second node to link with {node_label(node)}.")
            elif chosen is center_action:
                self.center_on(str(node.id))
            elif chosen is delete_action:
                self.delete_requested.emit(str(node.id))
            return
        if isinstance(item, EdgeItem):
            edge = item.edge
            source = self.view.nodes.get(edge_source(edge))
            target = self.view.nodes.get(edge_target(edge))
            title = menu.addAction(
                f"{node_label(source)} → {node_label(target)} · {edge_kind(edge)}")
            title.setEnabled(False)
            menu.addSeparator()
            edit = menu.addAction("Edit link")
            remove = menu.addAction("Remove link")
            chosen = menu.exec(event.globalPos())
            if chosen is edit:
                self.edge_edit_requested.emit(edge_identifier(edge))
            elif chosen is remove:
                self.edge_delete_requested.emit(edge_identifier(edge))
            return

        arrange_action = menu.addAction("Auto-arrange")
        fit_action = menu.addAction("Fit map")
        self.decorate_canvas_menu(menu, self.mapToScene(event.pos()))
        chosen = menu.exec(event.globalPos())
        if chosen is arrange_action:
            self.auto_layout()
        elif chosen is fit_action:
            self.fit_to_content()

    def decorate_node_menu(self, menu: QMenu, node: Any) -> None:
        """Hook for application-specific node actions."""

    def decorate_canvas_menu(self, menu: QMenu, scene_position: QPointF) -> None:
        """Hook for application-specific background actions."""

    def auto_layout(self) -> None:
        """Override to run a layout strategy for the current graph."""

    def set_link_mode(self, enabled: bool) -> None:
        self._link_mode = bool(enabled)
        self._link_source = None
        if enabled:
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.status_message.emit("Choose a node, then another, to create a link.")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self._update_states()
        self.link_mode_changed.emit(self._link_mode)

    # ------------------------------------------------------------------
    # Layout animation
    # ------------------------------------------------------------------
    def animate_to(
        self,
        targets: Mapping[str, tuple[float, float]],
        *,
        fit: bool = True,
        message: str = "Arranging the map…",
    ) -> None:
        if len(self.nodes) < 2:
            return
        self._move_from = {
            node_id: QPointF(item.pos()) for node_id, item in self.nodes.items()
        }
        self._move_to = {
            node_id: QPointF(x, y) for node_id, (x, y) in targets.items()
        }
        self._move_fit = fit
        self._move_started = time.monotonic()
        if self._move_timer is None:
            self._move_timer = QTimer(self)
            self._move_timer.setInterval(16)
            self._move_timer.timeout.connect(self._advance_layout)
        self._move_timer.start()
        self.status_message.emit(message)

    def _advance_layout(self) -> None:
        duration = 0.65
        elapsed = time.monotonic() - self._move_started
        progress = min(1.0, elapsed / duration)
        eased = progress * progress * (3 - 2 * progress)
        for node_id, target in self._move_to.items():
            item = self.nodes.get(node_id)
            start = self._move_from.get(node_id)
            if item is None or start is None:
                continue
            item.setPos(
                start.x() + (target.x() - start.x()) * eased,
                start.y() + (target.y() - start.y()) * eased,
            )
        if progress >= 1.0:
            if self._move_timer is not None:
                self._move_timer.stop()
            self._persist_positions()
            if self._move_fit:
                self.fit_to_content()
            self.status_message.emit("Map arranged.")

    def _persist_positions(self) -> None:
        changed = False
        for node_id, item in self.nodes.items():
            node = self.view.nodes.get(node_id)
            if node is None:
                continue
            if abs(float(getattr(node, "x", 0.0)) - item.x()) > 0.01 or (
                    abs(float(getattr(node, "y", 0.0)) - item.y()) > 0.01):
                self._move_model_node(node_id, item.x(), item.y())
                changed = True
        if changed:
            self.positions_changed.emit()

    def _move_model_node(self, node_id: str, x: float, y: float) -> None:
        for name in ("move_node", "move_asset", "move_person"):
            move = getattr(self.graph, name, None)
            if callable(move):
                move(node_id, x, y)
                return

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, QColor(self.theme.color("map_bg")))
        if self.transform().m11() < self.config.grid_min_scale:
            return
        grid = self._grid_pixmap()
        if grid is not None:
            painter.fillRect(rect, QBrush(grid))

    def _grid_pixmap(self) -> QPixmap | None:
        step = self.config.grid_step
        color = self.theme.color("graph_dot")
        key = (color, step, self.config.grid_dot)
        if self._grid is not None and self._grid_key == key:
            return self._grid
        size = max(4, round(step))
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        radius = self.config.grid_dot
        painter.drawEllipse(
            QPointF(size / 2, size / 2), radius, radius)
        painter.end()
        self._grid = pixmap
        self._grid_key = key
        return pixmap

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if self._link_source is not None:
            item = self.nodes.get(self._link_source)
            if item is not None:
                painter.save()
                pen = QPen(
                    QColor(self.theme.color("accent_alt")), 1.5,
                    Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawLine(item.scenePos(), self._cursor_scene)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(self.theme.color("accent_alt")))
                painter.drawEllipse(self._cursor_scene, 3, 3)
                painter.restore()
        if not self.nodes:
            title, text = self.empty_message()
            painter.save()
            center = self.mapToScene(self.viewport().rect().center())
            painter.setFont(_font(
                self.config.font_families, 14, QFont.Weight.DemiBold))
            painter.setPen(QColor(self.theme.color("text_muted")))
            painter.drawText(
                QRectF(center.x() - 240, center.y() - 34, 480, 24),
                int(Qt.AlignmentFlag.AlignCenter), title)
            painter.setFont(_font(
                self.config.font_families, 10, QFont.Weight.Normal))
            painter.setPen(QColor(self.theme.color("text_faint")))
            painter.drawText(
                QRectF(center.x() - 240, center.y() - 6, 480, 20),
                int(Qt.AlignmentFlag.AlignCenter), text)
            painter.restore()

    def refresh_theme(self) -> None:
        self._grid = None
        for item in self.nodes.values():
            item.set_content(
                self.presenter.card(
                    item.node, degree=item.degree, graph=self.graph),
                item.degree)
            # Card colours are read from the theme during paint, not only from
            # the presented content, so drop the device cache unconditionally.
            item.setCacheMode(QGraphicsItem.CacheMode.NoCache)
            item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
            item.update()
        for edge in self.edges:
            edge.update()
        self.viewport().update()

    def export_image(self, path, *, scale: float = 2.0) -> None:
        """Render the whole graph to PNG, SVG, or PDF."""
        if not self.nodes:
            raise ValueError("There is nothing on the map to export yet.")
        rect = self._scene.itemsBoundingRect().adjusted(-48, -48, 48, 48)
        destination = str(path)
        lower = destination.lower()
        background = QColor(self.theme.color("map_bg"))
        if lower.endswith(".pdf"):
            from PySide6.QtPrintSupport import QPrinter

            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(destination)
            page = printer.pageLayout().paintRectPixels(printer.resolution())
            painter = QPainter(printer)
            painter.fillRect(page, background)
            self._scene.render(
                painter, QRectF(page), rect, Qt.AspectRatioMode.KeepAspectRatio)
            painter.end()
            return
        if lower.endswith(".svg"):
            from PySide6.QtSvg import QSvgGenerator

            generator = QSvgGenerator()
            generator.setFileName(destination)
            generator.setSize(QSize(int(rect.width()), int(rect.height())))
            generator.setViewBox(QRectF(0, 0, rect.width(), rect.height()))
            generator.setTitle("Graph map")
            painter = QPainter(generator)
            painter.fillRect(
                QRectF(0, 0, rect.width(), rect.height()), background)
            self._scene.render(
                painter, QRectF(0, 0, rect.width(), rect.height()), rect,
                Qt.AspectRatioMode.KeepAspectRatio)
            painter.end()
            return
        width = max(1, int(rect.width() * scale))
        height = max(1, int(rect.height() * scale))
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(background)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._scene.render(
            painter, QRectF(0, 0, width, height), rect,
            Qt.AspectRatioMode.KeepAspectRatio)
        painter.end()
        if not image.save(destination):
            raise OSError(f"Could not write image: {destination}")


def _edge_anchor(
    center: QPointF,
    unit_x: float,
    unit_y: float,
    width: float,
    height: float,
) -> QPointF:
    half_w = width / 2 + 2
    half_h = height / 2 + 2
    scale_x = abs(half_w / unit_x) if abs(unit_x) > 1e-6 else float("inf")
    scale_y = abs(half_h / unit_y) if abs(unit_y) > 1e-6 else float("inf")
    scale = min(scale_x, scale_y)
    return QPointF(center.x() + unit_x * scale, center.y() + unit_y * scale)


def _quadratic_point(
    a: QPointF, control: QPointF, b: QPointF, t: float
) -> QPointF:
    inverse = 1.0 - t
    return QPointF(
        inverse * inverse * a.x() + 2 * inverse * t * control.x() + t * t * b.x(),
        inverse * inverse * a.y() + 2 * inverse * t * control.y() + t * t * b.y(),
    )


def clear_font_caches() -> None:
    """Drop cached fonts after a theme or application-font change."""
    _FONT_CACHE.clear()
    _METRICS_CACHE.clear()
