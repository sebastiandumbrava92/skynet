"""Theme-colored glyph labels and attachment dialog button glyphs."""

from __future__ import annotations

import pytest


def _opaque_colors(pixmap):
    image = pixmap.toImage()
    colors = set()
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                colors.add(color.name())
    return colors


def _opaque_pixels(pixmap):
    image = pixmap.toImage()
    return frozenset(
        (x, y, image.pixelColor(x, y).rgba())
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() >= 200
    )


PICKER_ORDER = (
    "brain",
    "neuron",
    "chip",
    "robot",
    "helix",
    "atom",
    "terminal",
    "shield",
    "database",
    "container",
    "network",
    "browser",
    "layers",
    "chart",
    "pyramid",
    "benzene",
)


def test_brand_marks_are_isolated_from_functional_icons():
    """The brand picker must not register or replace app-wide icon glyphs."""
    from skynet.platform.brand import BRAND_ICON_CHOICES
    from skynet.ui.shared import theme
    from skynet.ui.shared.theme.brand_marks import BRAND_MARK_PATHS

    assert set(BRAND_ICON_CHOICES) <= set(BRAND_MARK_PATHS)
    # The picker keeps its original ids, including ids that also name a
    # functional icon. Each table still owns its own drawing, and selecting a
    # brand mark cannot replace a button, card, or navigation glyph.
    assert theme._ICON_PATHS["chart"] == (
        '<path d="M4 20V11"/><path d="M10 20V5"/>'
        '<path d="M16 20v-6"/><path d="M2.5 20h19"/>'
    )
    assert theme._ICON_PATHS["chart"] != BRAND_MARK_PATHS["chart"]
    assert theme._ICON_PATHS["terminal"] == (
        '<path d="m5 7 5 5-5 5"/><path d="M13 17h6"/>'
    )
    # Brand-only marks never leak into the functional namespace.
    assert "brain" not in theme._ICON_PATHS


def test_brand_picker_keeps_its_original_grid_order():
    from skynet.platform.brand import BRAND_ICON_CHOICES

    assert BRAND_ICON_CHOICES == PICKER_ORDER


def test_brand_picker_lays_out_the_restored_symbols(qtbot):
    from skynet.ui.shared.widgets.icon_picker import IconPickerPopup

    popup = IconPickerPopup(None, current="brain")
    qtbot.addWidget(popup)
    try:
        assert popup.grid.columnCount() == 4
        assert popup.grid.rowCount() == 4
        for index, name in enumerate(PICKER_ORDER):
            item = popup.grid.itemAtPosition(index // 4, index % 4)
            assert item is not None
            assert item.widget() is popup.buttons[name]
    finally:
        popup.close()


def test_brand_picker_choices_render_from_the_brand_table(qtbot):
    from skynet.platform.brand import BRAND_ICON_CHOICES, BRAND_ICON_EXTRAS
    from skynet.ui.shared import theme

    for name in (*BRAND_ICON_CHOICES, *BRAND_ICON_EXTRAS):
        pixmap = theme.brand_icon_pixmap(name, 24, "#ffffff")
        assert not pixmap.isNull()
        assert _opaque_pixels(pixmap)
    # Overlapping ids resolve to different drawings in each namespace.
    assert (
        theme.brand_icon_pixmap("chart", 24, "#ffffff").toImage()
        != theme.icon_pixmap("chart", 24, "#ffffff").toImage()
    )


def test_brand_picker_marks_are_distinct(qtbot):
    from skynet.platform.brand import BRAND_ICON_CHOICES
    from skynet.ui.shared import theme

    marks = {
        name: _opaque_pixels(theme.brand_icon_pixmap(name, 24, "#ffffff"))
        for name in BRAND_ICON_CHOICES
    }
    assert len(set(marks.values())) == len(marks)


def test_legacy_brand_ids_map_onto_dedicated_marks():
    from skynet.platform.brand import (
        BRAND_ICON_EXTRAS,
        LEGACY_BRAND_ICON_ALIASES,
        normalize_brand_icon,
    )
    from skynet.ui.shared.theme.brand_marks import BRAND_MARK_PATHS

    for legacy, replacement in LEGACY_BRAND_ICON_ALIASES.items():
        assert replacement in BRAND_ICON_EXTRAS
        assert replacement in BRAND_MARK_PATHS
        assert normalize_brand_icon(legacy) == replacement


def test_usage_button_uses_the_statistics_window_glyph(qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        button = window.shell_feature.usage_button
        expected = theme.icon("chart", theme.color("text_muted"), 17)
        assert button.icon().cacheKey() == expected.cacheKey()
        assert "statistics" not in theme._ICON_PATHS
    finally:
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_theme_icon_labels_recolor_when_the_theme_changes(qtbot):
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.components import (
        refresh_theme_icons,
        theme_icon_label,
    )

    original = theme.theme_name()
    root = QWidget()
    qtbot.addWidget(root)
    try:
        theme.set_theme_name("imperial")
        label = theme_icon_label("folder", 16, "accent", 1.5)
        label.setParent(root)
        old_accent = theme.color("accent")
        assert old_accent in _opaque_colors(label.pixmap())

        theme.set_theme_name("graphite")
        refresh_theme_icons(root)

        new_accent = theme.color("accent")
        assert old_accent != new_accent
        colors = _opaque_colors(label.pixmap())
        assert new_accent in colors
        assert old_accent not in colors
    finally:
        theme.set_theme_name(original)


@pytest.mark.slow
def test_settings_glyphs_follow_the_theme_after_a_switch(qtbot, profile_home):
    from PySide6.QtWidgets import QLabel

    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    original = theme.theme_name()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        window.shell_feature.navigate("Settings")
        qtbot.wait(20)
        window.shell_feature.apply_theme("imperial")

        old_accent = theme.color("accent")
        labels = [
            widget for widget in window.findChildren(QLabel)
            if widget.property("skynetIconName")
        ]
        assert labels
        assert any(
            old_accent in _opaque_colors(widget.pixmap())
            for widget in labels
        )

        window.shell_feature.apply_theme("graphite")

        assert theme.color("accent") != old_accent
        assert all(
            old_accent not in _opaque_colors(widget.pixmap())
            for widget in labels
        )
    finally:
        window.shell_feature.apply_theme(original)
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_attach_dialog_buttons_have_no_icons(qtbot, tmp_path):
    from PySide6.QtWidgets import QDialogButtonBox

    from skynet.ui.shared.widgets.context_dialog import ContextDialog

    dialog = ContextDialog(str(tmp_path), [])
    qtbot.addWidget(dialog)
    boxes = dialog.findChildren(QDialogButtonBox)

    assert boxes
    assert dialog.ok_button.text() == "Clear attachments"
    assert all(
        button.icon().isNull()
        for box in boxes
        for button in box.buttons()
    )
