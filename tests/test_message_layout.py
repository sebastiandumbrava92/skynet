"""User message cards size wrapped prompts to their actual card width."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.ui.shared.widgets.components import WrappingLabel


def _long_mixed_prompt():
    # Long unbroken runs plus ordinary words used to make QLabel report a
    # shorter size-hint height than it actually needed once wrapped.
    return ' '.join(
        ['y' * 120 for _ in range(50)]
        + ['\n']
        + [f'w{index}' for index in range(200)])


def test_wrapping_label_keeps_footer_attached_to_long_prompt(qtbot):
    text = _long_mixed_prompt()

    card = QFrame()
    card.setObjectName("userMessage")
    card.setMaximumWidth(520)
    card.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 10, 18, 9)
    layout.setSpacing(6)
    content = WrappingLabel(text)
    content.setObjectName("userText")
    layout.addWidget(content)
    footer = QWidget(card)
    footer.setFixedHeight(30)
    layout.addWidget(footer)
    layout.addStretch(1)

    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(0, 0, 0, 0)
    row_layout.setSpacing(0)
    row_layout.addStretch(1)
    row_layout.addWidget(card)
    row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    root = QWidget()
    root_layout = QVBoxLayout(root)
    root_layout.setContentsMargins(0, 0, 0, 0)
    root_layout.addStretch(1)
    root_layout.addWidget(row)

    qtbot.addWidget(root)
    root.resize(1200, 2000)
    root.show()
    qtbot.wait(50)

    reference = QLabel(text, card)
    reference.setWordWrap(True)
    reference.setObjectName("userText")
    reference.setFont(content.font())
    expected = reference.heightForWidth(content.width())
    assert content.height() == expected
    footer_bottom = footer.mapTo(card, footer.rect().bottomLeft()).y()
    assert card.height() - footer_bottom <= layout.contentsMargins().bottom() + 2
