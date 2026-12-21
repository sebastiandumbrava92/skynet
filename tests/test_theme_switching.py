"""Selecting a non-default theme applies every theme surface."""

import re

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication


def test_context_meters_follow_the_theme_accent_color():
    from skynet.ui.shared.theme import build_stylesheet, theme_colors

    selectors = (
        "liveContextMeter",
        "activeConversationContextMeter",
        "inspectorContextMeter",
        "contextMeter",
        "dashboardContextMeter",
    )
    for name in ("graphite", "matcha", "imperial"):
        colors = theme_colors(name)
        assert colors["accent"] != colors["accent_alt"]
        sheet = build_stylesheet(name)
        for selector in selectors:
            match = re.search(
                rf"QProgressBar#{selector}::chunk\s*\{{[^}}]*?"
                r"background:\s*([^;]+);",
                sheet,
            )
            assert match is not None, (name, selector)
            assert match.group(1).strip() == colors["accent"], (name, selector)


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


def test_dashboard_accent_states_follow_the_theme_accent_color():
    from skynet.ui.shared.theme import THEMES, build_stylesheet, theme_colors

    selectors = (
        ("dashboardFeatureOverline", r"QLabel#dashboardFeatureOverline"),
        ("dashboardStatus", r'QLabel#dashboardStatus\[state="active"\]'),
        ("activeConversationState",
         r'QLabel#activeConversationState\[state="running"\]'),
        ("activeConversation",
         r'QFrame#activeConversation\[state="running"\]'),
    )
    for name in sorted(THEMES):
        colors = theme_colors(name)
        sheet = build_stylesheet(name)
        for selector, pattern in selectors:
            matches = re.findall(
                rf"{pattern}\s*\{{([^}}]*)\}}",
                sheet,
            )
            assert matches, (name, selector)
            body = matches[-1]
            if selector.startswith("activeConversation") and "QLabel" not in pattern:
                token = re.search(r"border-color:\s*([^;]+);", body)
            else:
                token = re.search(r"color:\s*([^;]+);", body)
            assert token is not None, (name, selector)
            assert token.group(1).strip() == colors["accent"], (name, selector)
