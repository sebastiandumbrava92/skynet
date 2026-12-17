"""Focused workspace widgets."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QSplitter,
    QSplitterHandle,
)

from skynet.ui.shared.widgets.code_block import CodeBlock as CodeBlock
from skynet.ui.shared.widgets.selectors import Dropdown


class SidebarHandle(QSplitterHandle):

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.splitter().reset_requested.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)



class WorkspaceSplitter(QSplitter):
    reset_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(6)

    def createHandle(self):
        handle = SidebarHandle(self.orientation(), self)
        handle.setToolTip('Drag to resize the sidebar · Double-click to reset')
        return handle



class ChatSelector(Dropdown):
    """A selection-only menu styled as a chat toolbar button."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("chatSelector")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

