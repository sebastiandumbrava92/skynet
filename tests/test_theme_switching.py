"""Selecting a non-default theme applies every theme surface."""

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication


@pytest.mark.slow
def test_selecting_a_signature_theme_updates_stylesheet_and_palette(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared import theme

    original = theme.theme_name()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        window.shell_feature.apply_theme("matcha")

        assert theme.theme_name() == "matcha"
        assert window.settings.get("appearance") == "matcha"
        assert theme.color("accent") == "#4a7c3a"
        assert "#4a7c3a" in QApplication.instance().styleSheet()
        assert window.palette().color(QPalette.ColorRole.Window).name() \
            == "#d1d5c2"
    finally:
        window.shell_feature.apply_theme(original)
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
