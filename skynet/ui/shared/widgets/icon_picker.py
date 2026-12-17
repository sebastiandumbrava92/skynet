"""Icon-only card grid for choosing the shell brand mark."""

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from skynet.platform.brand import (
    BRAND_ICON_CHOICES,
    BRAND_ICON_LABELS,
    normalize_brand_icon,
)
from skynet.ui.shared.theme import brand_icon_pixmap, color

PICKER_COLUMNS = 4
PICKER_CARD_SIZE = 52
PICKER_ICON_SIZE = 24


class BrandMark(QLabel):
    """Sidebar brand glyph that behaves like a button."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Change icon")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
                event.position().toPoint()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _IconPickerSurface(QFrame):
    """Opaque painted body inside the transparent popup window."""

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        painter.fillPath(path, QColor(color("overlay")))
        painter.setPen(QPen(QColor(color("border_strong")), 1))
        painter.drawPath(path)
        painter.end()


class IconPickerPopup(QFrame):
    """A dropdown of icon-only cards for the brand mark."""

    icon_selected = Signal(str)

    def __init__(self, host, *, current=None, parent=None):
        super().__init__(parent or host, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAccessibleName("Choose brand icon")

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.surface = _IconPickerSurface(self)
        self.surface.setObjectName("iconPickerPopup")
        shell.addWidget(self.surface)

        self.grid = QGridLayout(self.surface)
        self.grid.setContentsMargins(10, 10, 10, 10)
        self.grid.setSpacing(8)

        current = normalize_brand_icon(current)
        columns = max(1, min(PICKER_COLUMNS, len(BRAND_ICON_CHOICES)))
        self.buttons = {}
        for index, name in enumerate(BRAND_ICON_CHOICES):
            button = QPushButton()
            button.setObjectName("iconChoice")
            button.setCheckable(True)
            button.setChecked(name == current)
            button.setIcon(self._choice_icon(name))
            button.setIconSize(QSize(PICKER_ICON_SIZE, PICKER_ICON_SIZE))
            button.setFixedSize(PICKER_CARD_SIZE, PICKER_CARD_SIZE)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setAccessibleName(BRAND_ICON_LABELS.get(name, name))
            button.clicked.connect(
                lambda checked=False, value=name: self._choose(value))
            self.grid.addWidget(button, index // columns,
                                index % columns)
            self.buttons[name] = button

        rows = (len(BRAND_ICON_CHOICES) + columns - 1) // columns
        margins = self.grid.contentsMargins()
        spacing = self.grid.spacing()
        self.setFixedSize(
            columns * PICKER_CARD_SIZE
            + (columns - 1) * spacing
            + margins.left() + margins.right(),
            rows * PICKER_CARD_SIZE + (rows - 1) * spacing
            + margins.top() + margins.bottom(),
        )

    @staticmethod
    def _choice_icon(name):
        choice = QIcon()
        choice.addPixmap(brand_icon_pixmap(name, PICKER_ICON_SIZE, color("text_muted")),
                         QIcon.Mode.Normal, QIcon.State.Off)
        choice.addPixmap(brand_icon_pixmap(name, PICKER_ICON_SIZE, color("accent")),
                         QIcon.Mode.Normal, QIcon.State.On)
        return choice

    def _choose(self, name):
        if name in self.buttons:
            self.icon_selected.emit(name)
        self.close()


def place_icon_picker(popup, anchor, margin=8):
    """Anchor the picker below the brand mark, clamped to the screen."""
    popup.adjustSize()
    point = anchor.mapToGlobal(QPoint(0, anchor.height() + margin))
    x, y = point.x(), point.y()
    screen = anchor.screen().availableGeometry() if anchor.screen() else None
    if screen is not None:
        x = max(screen.left() + 8, min(x, screen.right() - popup.width() - 8))
        y = min(y, screen.bottom() - popup.height() - 8)
        y = max(screen.top() + 8, y)
    popup.move(x, y)
