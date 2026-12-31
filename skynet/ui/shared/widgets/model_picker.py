"""Searchable model picker grouped by connection, with recent choices first."""

from PySide6.QtCore import QEvent, QObject, QPoint, QSize, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
    QVBoxLayout,
)

from skynet.ui.shared.theme import color, icon_pixmap
from skynet.ui.shared.widgets.workspace import ChatSelector

MODEL_HEADING_ROLE = Qt.ItemDataRole.UserRole + 30
MODEL_ROW_INDENT = 18


class _ModelPopupDelegate(QStyledItemDelegate):
    """Indent model rows under their connection heading."""

    def paint(self, painter, option, index):
        if index.data(MODEL_HEADING_ROLE):
            super().paint(painter, option, index)
            return
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(
            QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(MODEL_ROW_INDENT, 0, 0, 0)
        super().paint(painter, text_option, index)


class _SearchKeys(QObject):
    def __init__(self, search, results):
        super().__init__(search)
        self.results = results
        search.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Down:
            self.results.setFocus()
            return True
        return False


class ModelPicker(ChatSelector):
    """Keep model identifiers intact while showing their connection to users."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._compact = False
        self.currentIndexChanged.connect(self._selection_description)

    def set_compact(self, compact):
        """Show only the model name, preserving the source in the tooltip."""
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        self.updateGeometry()
        self.update()

    def _display_text(self):
        text = self.currentText()
        entry = self.currentData()
        source = entry.get('source', '') if isinstance(entry, dict) else ''
        if self._compact or not source or not text:
            return text
        return f"{text} · {source}"

    def sizeHint(self):
        hint = super().sizeHint()
        if not self._compact:
            return hint
        text = self._display_text() or self.placeholderText()
        width = self.fontMetrics().horizontalAdvance(text)
        if self.currentIndex() >= 0 and not self.itemIcon(self.currentIndex()).isNull():
            width += self.iconSize().width() + 4
        width += 60 if self._show_chevron else 42
        return QSize(max(150, min(300, width)), hint.height())

    def _selection_description(self, _index):
        entry = self.currentData()
        source = entry.get('source', '') if isinstance(entry, dict) else ''
        self.setToolTip(f"{self.currentText()} · {source}" if source
                        else 'Search models across all connections')
        self.setAccessibleDescription(self.toolTip())
        self.updateGeometry()

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        text = self._display_text()
        if text:
            edit_rect = self.style().subControlRect(
                QStyle.ComplexControl.CC_ComboBox, option,
                QStyle.SubControl.SC_ComboBoxEditField, self)
            available = edit_rect.width()
            if not option.currentIcon.isNull():
                available -= option.iconSize.width() + 4
            option.currentText = self.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, max(0, available))
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        if self._show_chevron:
            chevron = icon_pixmap(
                'chevron-down', 12,
                color('text_muted' if self.isEnabled() else 'text_disabled'), 1.5)
            painter.drawPixmap(
                max(0, self.width() - 21),
                max(0, (self.height() - 12) // 2), chevron)
        painter.end()

    def popup_entries(self):
        """Return stable source/model identities, including only available recents."""
        available = []
        for index in range(self.count()):
            entry = self.itemData(index)
            if isinstance(entry, dict):
                available.append((entry.get('connection_id'), self.itemText(index), entry.get('source', '')))
        recent = []
        for choice in getattr(self, 'recent_choices', []):
            found = next((entry for entry in available
                          if (entry[0], entry[1]) == (choice.get('connection_id'), choice.get('model'))), None)
            if found and found not in recent:
                recent.append(found)
        rows = [('Recent', *entry) for entry in recent]
        rows.extend((entry[2], *entry) for entry in available)
        return rows

    def showPopup(self):
        popup = QDialog(self, Qt.WindowType.Popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        popup.setMinimumWidth(max(420, self.width()))
        shell = QVBoxLayout(popup)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        surface = QFrame(popup)
        surface.setObjectName('modelPopup')
        surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shell.addWidget(surface)
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(10, 10, 10, 10)
        search = QLineEdit(surface)
        search.setObjectName('modelPopupSearch')
        search.setPlaceholderText('Search models or connections')
        search.setClearButtonEnabled(True)
        search.setAccessibleName('Search models or connections')
        layout.addWidget(search)
        results = QListWidget(surface)
        results.setObjectName('modelPopupResults')
        results.setAccessibleName('Available models')
        results.setMinimumHeight(280)
        results.setItemDelegate(_ModelPopupDelegate(results))
        layout.addWidget(results)
        _SearchKeys(search, results)
        empty = QLabel('No models found. Refresh models in Settings → Providers.', surface)
        empty.setWordWrap(True)
        layout.addWidget(empty)
        rows = self.popup_entries()

        def populate(text=''):
            results.clear()
            group = None
            first = None
            selected = None
            current = self.currentData() or {}
            for section, connection_id, model, source in rows:
                if text.casefold() not in f'{model} {source}'.casefold():
                    continue
                if group != section:
                    heading = QListWidgetItem(section)
                    heading.setFlags(Qt.ItemFlag.NoItemFlags)
                    heading.setData(MODEL_HEADING_ROLE, True)
                    heading_font = results.font()
                    heading_font.setBold(True)
                    heading.setFont(heading_font)
                    results.addItem(heading)
                    group = section
                item = QListWidgetItem(f'{model} · {source}')
                item.setData(Qt.ItemDataRole.UserRole, (connection_id, model))
                results.addItem(item)
                first = first or item
                if connection_id == current.get('connection_id') and model == self.currentText():
                    selected = selected or item
            results.setCurrentItem(first if text else selected or first)
            empty.setVisible(first is None)

        def choose(item):
            if item is None or item.isHidden():
                return
            identity = item.data(Qt.ItemDataRole.UserRole)
            if not identity:
                return
            connection_id, model = identity
            index = next((i for i in range(self.count())
                          if self.itemText(i) == model and isinstance(self.itemData(i), dict)
                          and self.itemData(i).get('connection_id') == connection_id), -1)
            if index < 0:
                empty.setText('This model is no longer available. Reopen model search.')
                empty.show()
                return
            self.setCurrentIndex(index)
            popup.accept()

        search.textChanged.connect(populate)
        search.returnPressed.connect(lambda: choose(results.currentItem()))
        results.itemActivated.connect(choose)
        results.itemClicked.connect(choose)
        populate()
        popup.adjustSize()
        position = self.mapToGlobal(self.rect().bottomLeft())
        available = self.screen().availableGeometry()
        x = max(available.left(), min(position.x(), available.right() - popup.width() + 1))
        y = position.y()
        if y + popup.height() > available.bottom():
            y = self.mapToGlobal(self.rect().topLeft()).y() - popup.height()
        popup.move(QPoint(x, max(available.top(), y)))
        search.setFocus()
        popup.exec()
        self.hidePopup()
        popup.deleteLater()
