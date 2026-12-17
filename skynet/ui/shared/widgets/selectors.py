"""Consistent list popups for application dropdowns."""
from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QListView,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
)

from skynet.ui.shared.theme import color, icon_pixmap

PROJECT_HISTORY_COUNT_ROLE = Qt.ItemDataRole.UserRole + 50
PROJECT_HISTORY_CLEAR_SIZE = 24
PROJECT_HISTORY_CLEAR_INSET = 5
PROJECT_HISTORY_CLEAR_GUTTER = (
    PROJECT_HISTORY_CLEAR_SIZE + PROJECT_HISTORY_CLEAR_INSET * 2)


def project_history_clear_rect(rect):
    target = QRect(0, 0, PROJECT_HISTORY_CLEAR_SIZE, PROJECT_HISTORY_CLEAR_SIZE)
    target.moveCenter(rect.center())
    target.moveRight(rect.right() - PROJECT_HISTORY_CLEAR_INSET)
    return target


class DropdownDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        if index.data(Qt.ItemDataRole.AccessibleDescriptionRole) == 'separator':
            return QSize(0, 9)
        return super().sizeHint(option, index)

    def paint(self, painter, option, index):
        if index.data(Qt.ItemDataRole.AccessibleDescriptionRole) == 'separator':
            painter.save()
            painter.setPen(QColor(color('border')))
            rect = option.rect.adjusted(10, 0, -10, 0)
            painter.drawLine(rect.left(), rect.center().y(), rect.right(), rect.center().y())
            painter.restore()
            return
        super().paint(painter, option, index)


class ProjectHistoryDelegate(DropdownDelegate):
    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        if index.data(PROJECT_HISTORY_COUNT_ROLE) is not None:
            # The clear action overlays the row, so reserve its gutter instead
            # of letting the popup size itself only to the label text.
            hint.setWidth(hint.width() + PROJECT_HISTORY_CLEAR_GUTTER)
        return hint

    def paint(self, painter, option, index):
        count = index.data(PROJECT_HISTORY_COUNT_ROLE)
        if count is None:
            super().paint(painter, option, index)
            return
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        text_option = QStyleOptionViewItem(option)
        text_option.rect.setRight(
            project_history_clear_rect(option.rect).left() - PROJECT_HISTORY_CLEAR_INSET)
        super().paint(painter, text_option, index)
        target = project_history_clear_rect(option.rect)
        hovered = self.parent().property('projectClearHovered') == index.data(Qt.ItemDataRole.UserRole)
        painter.save()
        painter.drawPixmap(target.center().x() - 6, target.center().y() - 6,
                           icon_pixmap('x', 12, color('text') if hovered else color('text_muted'), 1.5))
        painter.restore()


class ProjectHistoryActions(QObject):
    """Keep a history-clear click from selecting or opening its project row."""

    def __init__(self, view, callback, combo=None):
        super().__init__(view)
        self.view, self.callback, self.combo = view, callback, combo
        self.pressed_root = None
        view.setItemDelegate(ProjectHistoryDelegate(view))
        view.setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def _set_hover(self, root):
        if self.view.property('projectClearHovered') != root:
            self.view.setProperty('projectClearHovered', root)
            self.view.viewport().update()
        if root:
            self.view.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.view.viewport().unsetCursor()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Leave:
            self._set_hover('')
            return False
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                        QEvent.Type.MouseMove, QEvent.Type.ToolTip):
            return False
        position = event.pos() if kind == QEvent.Type.ToolTip else event.position().toPoint()
        index = self.view.indexAt(position)
        root = index.data(Qt.ItemDataRole.UserRole)
        count = index.data(PROJECT_HISTORY_COUNT_ROLE)
        hit = bool(count is not None and root and project_history_clear_rect(
            self.view.visualRect(index)).contains(position))
        if kind == QEvent.Type.MouseMove:
            self._set_hover(root if hit else '')
            return False
        if kind == QEvent.Type.ToolTip:
            if hit:
                label = f'{count} conversation{"s" if count != 1 else ""} kept'
                QToolTip.showText(event.globalPos(), f'Remove project from list ({label})', self.view)
                return True
            return False
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == QEvent.Type.MouseButtonPress:
            self.pressed_root = root if hit else None
            return hit
        pressed_root, self.pressed_root = self.pressed_root, None
        if pressed_root is not None:
            if hit and root == pressed_root:
                popup_open = self.combo is not None and self.view.isVisible()
                scroll = self.view.verticalScrollBar().value()
                self._set_hover('')
                self.callback(root)
                if popup_open:
                    if not self.view.isVisible():
                        self.combo.showPopup()
                    self.view.verticalScrollBar().setValue(scroll)
            return True
        return False


def compact_dropdown(combo):
    """Size a dropdown to its option text instead of filling its row."""
    combo.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    combo.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToContents)
    return combo


class Dropdown(QComboBox):
    """Use themed list rows and a matching outer popup frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._show_chevron = True
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMaxVisibleItems(12)
        popup = QListView(self)
        popup.setObjectName('dropdownMenu')
        popup.setFrameShape(QFrame.Shape.NoFrame)
        popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        popup.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        popup.setMouseTracking(True)
        self.setView(popup)
        popup.setItemDelegate(DropdownDelegate(popup))
        container = popup.parentWidget()
        container.setObjectName('dropdownPopup')
        container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if isinstance(container, QFrame):
            container.setFrameShape(QFrame.Shape.NoFrame)

    def set_show_chevron(self, show):
        """Toggle the trailing dropdown arrow for a more minimal presentation."""
        show = bool(show)
        if show == self._show_chevron:
            return
        self._show_chevron = show
        self.updateGeometry()
        self.update()

    def showPopup(self):
        self._fit_popup_to_contents()
        super().showPopup()

    def _fit_popup_to_contents(self):
        """Keep long rows readable instead of clipping them to the combo width."""
        view = self.view()
        width = view.sizeHintForColumn(0)
        if width <= 0:
            return
        margins = view.contentsMargins()
        width += margins.left() + margins.right()
        scrollbar = view.verticalScrollBar()
        if scrollbar is not None:
            width += scrollbar.sizeHint().width()
        screen = self.screen()
        if screen is not None:
            width = min(width, screen.availableGeometry().width() - 24)
        view.setMinimumWidth(max(self.width(), width))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._show_chevron:
            return
        painter = QPainter(self)
        chevron = icon_pixmap('chevron-down', 12,
                              color('text_muted' if self.isEnabled() else 'text_disabled'), 1.5)
        painter.drawPixmap(max(0, self.width() - 21), max(0, (self.height() - 12) // 2), chevron)
        painter.end()
