"""Focused history delegate widgets."""

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from skynet.ui.shared.theme import (
    color,
    icon_pixmap,
)
from skynet.ui.shared.widgets.code_block import CodeBlock as CodeBlock
from skynet.ui.shared.widgets.conversation_list import (
    HISTORY_SEARCH_PREVIEW_ROLE,
    HISTORY_STATUS_ROLE,
)


class HistoryItemDelegate(QStyledItemDelegate):
    """Paint a conversation title, preview, and compact metadata."""

    def __init__(self, parent=None, compact=False, cards=False, flat=False):
        super().__init__(parent)
        self.compact = compact
        self.cards = cards
        self.flat = flat
        self.search_query = ''
        self._search_query_folded = ''
        self._font_cache = {}
        self._spinner_phase = 0
        self._active_status = None
        self._bound_model = None
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(80)
        self._spinner_timer.timeout.connect(self._advance_spinner)

    def _bind_model(self):
        parent = self.parent()
        model = parent.model() if parent is not None and hasattr(parent, "model") else None
        if model is self._bound_model:
            return model
        old = self._bound_model
        self._bound_model = model
        self._active_status = None
        if old is not None:
            for signal in ("dataChanged", "modelReset", "rowsInserted",
                           "rowsRemoved", "layoutChanged"):
                try:
                    getattr(old, signal).disconnect(self._model_changed)
                except (AttributeError, RuntimeError, TypeError):
                    pass
        if model is not None:
            for signal in ("dataChanged", "modelReset", "rowsInserted",
                           "rowsRemoved", "layoutChanged"):
                try:
                    getattr(model, signal).connect(self._model_changed)
                except (AttributeError, RuntimeError, TypeError):
                    pass
        return model

    def _model_changed(self, *_args):
        self._active_status = None

    def set_search_query(self, query):
        self.search_query = str(query or '').strip()
        self._search_query_folded = self.search_query.casefold()
        if self.parent():
            self.parent().viewport().update()

    def _styled_font(self, base_font, pixel_size, weight=None,
                     letter_spacing=0.0):
        """Return cached font and metrics for one painted text role.

        History rows repaint on scroll and while any conversation is running.
        Constructing a QFont and QFontMetrics inside paint() for every title,
        preview, metadata, and group line is measurable in that loop, so key
        the derived styles by the widget font and reuse them.
        """
        key = (
            base_font.key(),
            int(pixel_size),
            weight,
            round(float(letter_spacing), 2),
        )
        cached = self._font_cache.get(key)
        if cached is None:
            font = QFont(base_font)
            font.setPixelSize(int(pixel_size))
            if weight is not None:
                font.setWeight(weight)
            if letter_spacing:
                font.setLetterSpacing(
                    QFont.SpacingType.AbsoluteSpacing, float(letter_spacing))
            cached = (font, QFontMetrics(font))
            if len(self._font_cache) >= 64:
                self._font_cache.clear()
            self._font_cache[key] = cached
        return cached

    def _has_active_status(self):
        model = self._bind_model()
        if model is None:
            return False
        if self._active_status is None:
            self._active_status = any(
                bool(model.index(row, 0).data(HISTORY_STATUS_ROLE))
                for row in range(model.rowCount()))
        return self._active_status

    def _advance_spinner(self):
        if not self._has_active_status():
            self._spinner_timer.stop()
            self._spinner_phase = 0
            return
        self._spinner_phase = (self._spinner_phase + 30) % 360
        if self.parent():
            self.parent().viewport().update()

    def _paint_text(self, painter, rect, text, font, text_color, query='',
                    metrics=None):
        painter.setFont(font)
        if metrics is None:
            metrics = QFontMetrics(font)
        elided = metrics.elidedText(str(text), Qt.TextElideMode.ElideRight, rect.width())
        if query:
            index = elided.casefold().find(self._search_query_folded or query.casefold())
            if index >= 0:
                prefix = metrics.horizontalAdvance(elided[:index])
                width = metrics.horizontalAdvance(elided[index:index + len(query)])
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color('accent_soft_hover')))
                painter.drawRoundedRect(
                    QRect(rect.left() + prefix - 1, rect.center().y() - 8,
                          max(2, width + 2), 16), 3, 3)
        painter.setPen(text_color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

    def sizeHint(self, option, index):
        base = super().sizeHint(option, index)
        group = index.data(Qt.ItemDataRole.UserRole + 3) if not self.compact else ""
        height = 48 if self.compact else 88
        if self.cards:
            height = 100
        elif self.flat:
            height = 86
        if group:
            height += 32 if (self.cards or self.flat) else 24
        # Rows follow the viewport; long titles must elide instead of creating
        # a horizontal scrollbar and pushing their trailing controls offscreen.
        return QSize(0, max(base.height(), height))

    def paint(self, painter, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        title = index.data(Qt.ItemDataRole.DisplayRole) or ""
        metadata = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        preview = (index.data(HISTORY_SEARCH_PREVIEW_ROLE)
                   or index.data(Qt.ItemDataRole.UserRole + 2) or "")
        group = index.data(Qt.ItemDataRole.UserRole + 3) if not self.compact else ""
        status = str(index.data(HISTORY_STATUS_ROLE) or "")
        active = bool(status)
        if QApplication.instance().property("skynet_reduced_motion"):
            self._spinner_timer.stop()
            self._spinner_phase = 0
        elif active and not self._spinner_timer.isActive():
            self._spinner_timer.start()
        selected = bool(styled.state & QStyle.StateFlag.State_Selected)
        hover = bool(styled.state & QStyle.StateFlag.State_MouseOver)
        favorite = bool(index.data(Qt.ItemDataRole.UserRole + 5))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        content = styled.rect.adjusted(12 if not self.compact else 8, 7 if not self.compact else 5,
                                       -11, -6 if not self.compact else -4)
        if self.cards:
            content = styled.rect.adjusted(16, 16, -16, -14)
        elif self.flat:
            content = styled.rect.adjusted(14, 14, -14, -12)
        content = self._paint_surface(
            painter, styled, content, group, selected, hover)
        self._paint_content(
            painter, styled, content, title, preview, metadata, favorite, active)
        painter.restore()

    def _paint_surface(self, painter, styled, content, group, selected, hover):
        if not self.compact:
            expanded = self.cards or self.flat
            if group:
                group_font, group_metrics = self._styled_font(
                    styled.font, 12 if expanded else 10,
                    QFont.Weight.DemiBold, 0 if expanded else 0.8)
                painter.setFont(group_font)
                painter.setPen(QColor(color("text_muted" if expanded else "text_faint")))
                painter.drawText(QRect(content.left() + 5, content.top(), content.width(), 18),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                 str(group) if expanded else str(group).upper())
                if expanded:
                    line_start = content.left() + group_metrics.horizontalAdvance(str(group)) + 18
                    painter.setPen(QColor(color('border')))
                    painter.drawLine(line_start, content.top() + 9, content.right(), content.top() + 9)
                content.setTop(content.top() + (32 if expanded else 24))

            if self.flat:
                row = QRect(styled.rect.left(), content.top() - 8,
                            styled.rect.width(),
                            max(0, styled.rect.bottom() - content.top() + 9))
                if selected:
                    painter.fillRect(row, QColor(color("selection")))
                elif hover:
                    painter.fillRect(row, QColor(color("surface_hover")))
                painter.setPen(QPen(QColor(color("border")), 1))
                painter.drawLine(styled.rect.left(), styled.rect.bottom(),
                                 styled.rect.right(), styled.rect.bottom())
                return content

            card = QRect(styled.rect.left() + 3, content.top() - 5,
                         styled.rect.width() - 6, content.height() + 10)
            if self.cards:
                card = styled.rect.adjusted(0, 4 + (32 if group else 0), 0, -4)
                painter.setPen(QPen(QColor(color('text_faint' if selected else 'border_strong'
                                                 if hover else 'border')), 1))
                painter.setBrush(QColor(color('surface_hover' if selected or hover else 'surface')))
                painter.drawRoundedRect(card, 10, 10)
            elif selected or hover:
                painter.setPen(QPen(QColor(color("border_strong" if selected else "border")), 1))
                painter.setBrush(QColor(color("surface_raised" if selected else "surface_alt")))
                painter.drawRoundedRect(card, 8, 8)
            else:
                painter.setPen(QPen(QColor(color("border")), 1))
                painter.drawLine(card.left() + 8, card.bottom(), card.right() - 8, card.bottom())
        return content

    def _paint_content(self, painter, styled, content, title, preview, metadata,
                       favorite, active):
        title_height = 20 if not self.compact else 17
        title_rect = QRect(content.left() + (0 if self.compact or self.cards else 6), content.top(),
                           max(10, content.width() - (0 if self.compact or self.cards else 12)), title_height)
        if self.compact:
            # Center the visible text block, including status only when present.
            text_height = title_height + (13 if metadata else 0)
            title_rect.moveTop(styled.rect.top() + (styled.rect.height() - text_height) // 2)
            metadata_rect = QRect(title_rect.left(), title_rect.bottom() + 1,
                                  title_rect.width(), 13 if metadata else 0)
        else:
            preview_rect = QRect(title_rect.left(), title_rect.bottom() + 1,
                                 title_rect.width(), 17 if preview else 0)
            metadata_rect = QRect(title_rect.left(),
                                  title_rect.bottom() + (18 if preview else 2),
                                  title_rect.width(),
                                  max(13, content.height() - title_height - (18 if preview else 2)))

        title_font, title_metrics = self._styled_font(
            styled.font, 12 if self.compact else 14, QFont.Weight.DemiBold)
        if favorite:
            star_size = 11 if self.compact else 13
            star_rect = QRect(title_rect.right() - star_size,
                              title_rect.top() + max(0, (title_rect.height() - star_size) // 2),
                              star_size, star_size)
            painter.drawPixmap(star_rect, icon_pixmap("star", star_size, color("warning")))
            title_rect.setRight(star_rect.left() - 7)
        self._paint_text(painter, title_rect, title, title_font,
                         QColor(color("text")), self.search_query,
                         metrics=title_metrics)
        if not self.compact and preview:
            preview_font, preview_metrics = self._styled_font(styled.font, 12)
            self._paint_text(painter, preview_rect, preview, preview_font,
                             QColor(color("text_muted")), self.search_query,
                             metrics=preview_metrics)

        metadata_font, metadata_metrics = self._styled_font(styled.font, 11)
        painter.setFont(metadata_font)
        if active:
            diameter = 11
            spinner_rect = QRect(metadata_rect.left(),
                                 metadata_rect.center().y() - diameter // 2,
                                 diameter, diameter)
            painter.setPen(QPen(QColor(color("accent")), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(spinner_rect, self._spinner_phase * 16, 255 * 16)
            metadata_rect.setLeft(spinner_rect.right() + 7)
            metadata_color = QColor(color("accent"))
        else:
            metadata_color = QColor(color("text_faint"))
        painter.setPen(metadata_color)
        painter.drawText(metadata_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         metadata_metrics.elidedText(
                             metadata, Qt.TextElideMode.ElideRight, metadata_rect.width()))

