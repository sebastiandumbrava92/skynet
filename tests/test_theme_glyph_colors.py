"""Every palette must recolor the shared glyph widgets on theme switches."""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)


def test_registered_widget_glyphs_follow_every_theme(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.theme import THEMES
    from skynet.ui.shared.widgets.components import refresh_theme_icons

    original = theme.theme_name()
    root = QWidget()
    qtbot.addWidget(root)

    button = QPushButton(root)
    state_button = QPushButton(root)
    state_button.setCheckable(True)
    action = QAction(root)

    from skynet.ui.shared.widgets.components import theme_icon_label

    label = theme_icon_label("folder", 16, "warning", 1.5)
    label.setParent(root)

    tabs = QTabWidget(root)
    tabs.addTab(QWidget(), "Tab")

    combo = QComboBox(root)
    combo.addItem("Item")

    listing = QListWidget(root)
    item = QListWidgetItem("Item")
    listing.addItem(item)

    tree = QTreeWidget(root)
    tree.setColumnCount(1)
    tree_item = QTreeWidgetItem(["Node"])
    tree.addTopLevelItem(tree_item)

    theme.set_theme_name("rootkit")
    button.setIcon(theme.icon("home", theme.color("accent"), 16))
    state_button.setIcon(theme.state_icon(
        "home", 16, theme.color("text_muted"), theme.color("accent")))
    action.setIcon(theme.icon("trash", theme.color("danger"), 14))
    tabs.setTabIcon(0, theme.icon("settings", theme.color("text_muted"), 17))
    combo.setItemIcon(0, theme.icon("cpu", theme.color("text_faint"), 14))
    item.setIcon(theme.icon("chat", theme.color("text_muted"), 14))
    tree_item.setIcon(0, theme.icon("file", theme.color("text_faint"), 14))

    try:
        names = sorted(THEMES)
        for source in names:
            theme.set_theme_name(source)
            refresh_theme_icons(root)
            for target in names:
                theme.set_theme_name(target)
                refresh_theme_icons(root)

                expected = theme.icon(
                    "home", theme.color("accent"), 16)
                assert button.icon().cacheKey() == expected.cacheKey()
                assert state_button.icon().cacheKey() == theme.state_icon(
                    "home", 16, theme.color("text_muted"),
                    theme.color("accent")).cacheKey()
                assert action.icon().cacheKey() == theme.icon(
                    "trash", theme.color("danger"), 14).cacheKey()
                assert tabs.tabIcon(0).cacheKey() == theme.icon(
                    "settings", theme.color("text_muted"), 17).cacheKey()
                assert combo.itemIcon(0).cacheKey() == theme.icon(
                    "cpu", theme.color("text_faint"), 14).cacheKey()
                assert item.icon().cacheKey() == theme.icon(
                    "chat", theme.color("text_muted"), 14).cacheKey()
                assert tree_item.icon(0).cacheKey() == theme.icon(
                    "file", theme.color("text_faint"), 14).cacheKey()

                colors = _opaque_colors(label.pixmap())
                assert str(theme.color("warning")) in colors
                if source != target:
                    old_warning = str(THEMES[source]["warning"])
                    if old_warning != str(theme.color("warning")):
                        assert old_warning not in colors
    finally:
        theme.set_theme_name(original)


def test_motion_preview_glyph_colors_follow_theme_switch(qtbot):
    from skynet.ui.settings.motion_picker import MotionOptionCard
    from skynet.ui.shared import theme

    original = theme.theme_name()
    card = MotionOptionCard("fade", "Fade", "Soft reveal")
    qtbot.addWidget(card)
    card.show()
    qtbot.wait(10)
    try:
        theme.set_theme_name("rootkit")
        card.start_preview(
            "fade", loop=True, color="accent", glyph_color="accent")
        view = card._text_view
        assert view._highlight_color.name() == str(theme.color("accent"))
        assert view._glyph_color.name() == str(theme.color("accent"))

        theme.set_theme_name("graphite")
        card.refresh_theme()
        assert view._highlight_color.name() == str(theme.color("accent"))
        assert view._glyph_color.name() == str(theme.color("accent"))
    finally:
        card.stop_preview()
        theme.set_theme_name(original)


def test_brain_mark_glyph_stays_ambient_and_waves_use_signal_color(qtbot):
    from PySide6.QtGui import QColor

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.brain_mark import _MAX_ACTIVITY, BrainMark

    original = theme.theme_name()
    mark = BrainMark(settings={"motion_level": "full"})
    qtbot.addWidget(mark)
    try:
        for name in sorted(theme.THEMES):
            theme.set_theme_name(name)
            accent = mark._state_color()
            signal = mark._signal_color()
            assert accent == QColor(theme.color("accent"))
            assert signal == QColor(theme.color("accent_text"))
            assert signal != accent
            rest = mark._base_glyph_alpha(
                0.0, accent, 0.0, 0.0, True, False)
            active = mark._base_glyph_alpha(
                _MAX_ACTIVITY, accent, 0.0, 0.0, True, False)
            assert active == rest, name
    finally:
        theme.set_theme_name(original)


def test_clear_button_glyph_recolors_with_theme(qtbot):
    from PySide6.QtWidgets import QLineEdit, QToolButton

    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.components import refresh_theme_icons

    original = theme.theme_name()
    root = QWidget()
    qtbot.addWidget(root)
    line = QLineEdit(root)
    line.setClearButtonEnabled(True)
    line.setText("filter")
    root.show()
    qtbot.wait(10)
    try:
        theme.set_theme_name("rootkit")
        refresh_theme_icons(root)
        theme.set_theme_name("graphite")
        refresh_theme_icons(root)
        buttons = line.findChildren(QToolButton)
        assert buttons
        expected = theme.icon("x", theme.color("text_muted"), 14)
        assert any(button.icon().cacheKey() == expected.cacheKey()
                   for button in buttons)
    finally:
        theme.set_theme_name(original)


def _opaque_colors(pixmap):
    image = pixmap.toImage()
    colors = set()
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                colors.add(color.name())
    return colors


def test_new_chat_glyphs_recolor_after_dark_light_dark(qtbot, profile_home):
    """The New chat glyph must not keep the light theme's ink in dark mode."""
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        sidebar = window.shell_feature.sidebar_new_chat_button
        dashboard = window.dashboard_feature.dashboard_start_button
        for name in ("graphite", "fog", "graphite"):
            window.shell_feature.apply_theme(name)
            expected = str(theme.color("accent_text"))
            for button in (sidebar, dashboard):
                assert expected in _icon_colors(button.icon())
    finally:
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_icon_cache_keeps_roles_that_share_a_hex_separate(qtbot):
    from skynet.ui.shared import theme
    from skynet.ui.shared.widgets.components import refresh_theme_icons

    original = theme.theme_name()
    root = QWidget()
    qtbot.addWidget(root)
    accent_button = QPushButton(root)
    surface_button = QPushButton(root)
    try:
        theme.set_theme_name("fog")
        accent_button.setIcon(
            theme.icon("message", theme.color("accent_text"), 15))
        surface_button.setIcon(
            theme.icon("message", theme.color("surface_raised"), 15))
        # Fog gives both roles the same hex; graphite separates them.
        theme.set_theme_name("graphite")
        refresh_theme_icons(root)
        assert str(theme.color("accent_text")) in _icon_colors(
            accent_button.icon())
        assert str(theme.color("surface_raised")) in _icon_colors(
            surface_button.icon())
    finally:
        theme.set_theme_name(original)


def _icon_colors(icon, size=15):
    image = icon.pixmap(size, size).toImage()
    return {
        image.pixelColor(x, y).name()
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() >= 100
    }
