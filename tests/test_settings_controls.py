"""Settings control layout contracts."""

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStyle,
    QWidget,
)

from skynet.ui.settings.controls import FeatureToggleRow
from skynet.ui.shared.widgets.selectors import Dropdown, compact_dropdown


def test_nested_toggle_indents_past_the_parent_checkbox(qtbot):
    parent = FeatureToggleRow("file", "Parent", "Parent description")
    child = FeatureToggleRow(
        "file", "Child", "Child description", nested=True)
    qtbot.addWidget(parent)
    qtbot.addWidget(child)
    child.ensurePolished()

    style = child.style()
    expected = (
        32
        + style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)
        + style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing)
    )

    assert child.layout().contentsMargins().left() == expected
    assert parent.layout().contentsMargins().left() == 0


def test_compact_dropdown_fits_its_text_instead_of_stretching(qtbot):
    container = QWidget()
    row = QHBoxLayout(container)
    row.addWidget(QLabel("Option"))
    combo = compact_dropdown(Dropdown())
    combo.addItems(["Short", "A noticeably longer option"])
    row.addWidget(combo)
    row.addStretch(1)
    row.setContentsMargins(0, 0, 0, 0)
    container.resize(800, 60)
    container.show()
    qtbot.addWidget(container)
    qtbot.waitUntil(lambda: combo.width() > 0, timeout=1000)

    assert combo.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Maximum
    assert combo.width() == combo.sizeHint().width()
    assert combo.geometry().right() < container.width() // 2
