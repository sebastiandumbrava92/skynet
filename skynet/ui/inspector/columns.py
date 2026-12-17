"""User-resizable columns shared by Inspect-window tables."""

from __future__ import annotations

from PySide6.QtWidgets import QHeaderView

MIN_SECTION_WIDTH = 56


def enable_column_resize(table, widths=None, stretch_index=None):
    """Make header sections draggable, seeding widths and filling spare space.

    ``stretch_index`` picks the section that absorbs unused width. Every other
    section stays user-resizable, so the table has no dead space to the right
    while wide text columns still adapt to the window.
    """
    header = table.header()
    header.setStretchLastSection(False)
    header.setMinimumSectionSize(MIN_SECTION_WIDTH)
    for index in range(table.columnCount()):
        header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive)
    if isinstance(widths, (list, tuple)):
        for index, width in enumerate(widths[:table.columnCount()]):
            try:
                width = int(width)
            except (TypeError, ValueError):
                continue
            if width > 0:
                table.setColumnWidth(index, width)
    if (stretch_index is not None
            and 0 <= int(stretch_index) < table.columnCount()):
        header.setSectionResizeMode(
            int(stretch_index), QHeaderView.ResizeMode.Stretch)
