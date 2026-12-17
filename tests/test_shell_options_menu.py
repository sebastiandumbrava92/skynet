"""Header options menu: placement, full screen, and quick actions."""

from __future__ import annotations


def _open_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_header_options_button_sits_after_usage_and_notifications(
    qtbot, profile_home,
):
    from skynet.ui.shared import theme

    window = _open_window(qtbot, profile_home)
    try:
        shell = window.shell_feature
        layout = shell.topbar.layout()
        assert layout.indexOf(shell.options_button) > layout.indexOf(shell.activity_button)
        assert layout.indexOf(shell.activity_button) > layout.indexOf(shell.usage_button)
        assert shell.options_button.menu() is shell.options_menu
        assert shell.options_button.accessibleName() == "Options menu"
        assert shell.options_button.toolTip() == "Options menu"
        expected = theme.icon("more", theme.color("text_muted"), 17)
        assert shell.options_button.icon().cacheKey() == expected.cacheKey()

        labels = [
            action.text()
            for action in shell.options_menu.actions()
            if not action.isSeparator()
        ]
        assert labels == [
            "Full screen",
            "Show sidebar",
            "Appearance…",
            "Settings…",
            "About Skynet",
        ]
    finally:
        _close_window(qtbot, window)


def test_full_screen_action_toggles_window_state(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        action = window.shell_feature.fullscreen_action
        assert not action.isChecked()
        assert action.shortcut().toString() == "F11"

        action.trigger()
        qtbot.wait(20)
        assert window.isFullScreen()
        assert action.isChecked()

        action.trigger()
        qtbot.wait(20)
        assert not window.isFullScreen()
        assert not action.isChecked()
    finally:
        _close_window(qtbot, window)


def test_exiting_full_screen_restores_a_maximized_window(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        window.showMaximized()
        qtbot.wait(20)
        assert window.isMaximized()
        action = window.shell_feature.fullscreen_action

        action.trigger()
        qtbot.wait(20)
        assert window.isFullScreen()

        action.trigger()
        qtbot.wait(20)
        assert not window.isFullScreen()
        assert window.isMaximized()
    finally:
        _close_window(qtbot, window)


def test_full_screen_action_tracks_external_state_changes(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        action = window.shell_feature.fullscreen_action
        window.showFullScreen()
        qtbot.wait(20)
        assert action.isChecked()

        window.showNormal()
        qtbot.wait(20)
        assert not action.isChecked()
    finally:
        _close_window(qtbot, window)


def test_options_menu_sidebar_and_settings_actions(qtbot, profile_home):
    window = _open_window(qtbot, profile_home)
    try:
        shell = window.shell_feature
        sidebar = shell.sidebar_action
        assert sidebar.shortcut().toString() == "Ctrl+B"
        assert sidebar.isChecked()
        assert shell._sidebar_collapsed is False

        sidebar.trigger()
        qtbot.wait(20)
        assert shell._sidebar_collapsed is True
        assert not sidebar.isChecked()

        sidebar.trigger()
        qtbot.wait(20)
        assert shell._sidebar_collapsed is False
        assert sidebar.isChecked()

        actions = {
            action.text(): action
            for action in shell.options_menu.actions()
            if not action.isSeparator()
        }
        actions["Settings…"].trigger()
        assert shell.current_page == "Settings"
        tabs = window.settings_feature.settings_tabs
        assert tabs.tabText(tabs.currentIndex()) == "General"

        actions["Appearance…"].trigger()
        assert shell.current_page == "Settings"
        assert tabs.tabText(tabs.currentIndex()) == "Themes"
    finally:
        _close_window(qtbot, window)
