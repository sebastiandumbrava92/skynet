"""Project selector rows stay readable next to their clear controls."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QStyleOptionViewItem

from skynet.ui.shared.widgets.selectors import (
    PROJECT_HISTORY_CLEAR_GUTTER,
    PROJECT_HISTORY_COUNT_ROLE,
    DropdownDelegate,
    ProjectHistoryActions,
)
from skynet.ui.shared.widgets.workspace import ChatSelector


def test_project_popup_reserves_space_for_labels_and_clear_action(qtbot):
    combo = ChatSelector()
    combo.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumWidth(130)
    combo.setMaximumWidth(200)
    project = "my-super-long-project-folder-name-with-many-words"
    combo.addItem(project, f"/tmp/{project}")
    combo.setItemData(0, 2, PROJECT_HISTORY_COUNT_ROLE)
    ProjectHistoryActions(combo.view(), lambda root: None, combo=combo)
    qtbot.addWidget(combo)
    combo.show()
    combo.showPopup()
    qtbot.wait(20)
    try:
        view = combo.view()
        index = view.model().index(0, 0)
        option = QStyleOptionViewItem()
        view.initViewItemOption(option)
        option.rect = view.visualRect(index)
        labeled = view.itemDelegate().sizeHint(option, index)
        plain = DropdownDelegate(view).sizeHint(option, index)
        assert labeled.width() - plain.width() >= PROJECT_HISTORY_CLEAR_GUTTER

        margins = view.contentsMargins()
        assert view.width() >= (
            view.sizeHintForColumn(0) + margins.left() + margins.right())
    finally:
        combo.hidePopup()
