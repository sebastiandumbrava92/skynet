"""Static presentation-style profiles and their stylesheet signatures."""

from __future__ import annotations

import re
from dataclasses import fields

import pytest

from skynet.ui.shared.theme import (
    PRESENTATION_STYLES,
    PresentationStyle,
    build_stylesheet,
    normalize_presentation_style,
    presentation_style,
    presentation_style_label,
    presentation_style_spec,
    set_presentation_style,
    theme_colors,
)
from skynet.ui.shared.theme.qss import _THEME_TEMPLATE, presentation_stylesheet


def test_presentation_styles_are_static_profiles_in_lineage_order():
    assert [style.id for style in PRESENTATION_STYLES] == [
        "classic", "layered", "capsule"]
    assert [style.based_on for style in PRESENTATION_STYLES] == [
        None, "classic", "layered"]

    names = {field.name for field in fields(PresentationStyle)}
    assert "font" not in names
    assert "typography" not in names
    assert "motion" not in names
    assert "animation" not in names


def test_presentation_style_normalization_and_labels():
    assert normalize_presentation_style("capsule") == "capsule"
    assert normalize_presentation_style("compact") == "capsule"
    assert normalize_presentation_style("unknown") == "capsule"
    assert presentation_style_spec("layered").label == "Layered"
    assert presentation_style_spec("unknown").id == "capsule"
    assert presentation_style_label("capsule") == "Capsule"
    assert presentation_style_label("compact") == "Capsule"
    assert {style.label for style in PRESENTATION_STYLES} == {
        "Classic", "Layered", "Capsule"}


def test_collapsed_new_chat_keeps_each_style_shape():
    colors = theme_colors("graphite")
    classic = presentation_stylesheet("classic", colors)
    layered = presentation_stylesheet("layered", colors)
    capsule = presentation_stylesheet("capsule", colors)

    assert (
        'QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {\n'
        '    border-radius: 21px;\n'
        '}'
    ) in classic
    assert (
        'QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {\n'
        '    border-radius: 20px;\n'
        '}'
    ) in layered
    assert (
        'QPushButton#sidebarNewChat {\n'
        '    border-radius: 20px;\n'
        '}'
    ) in capsule
    assert (
        'QWidget#sidebar[collapsed="true"] QPushButton#sidebarNewChat {\n'
        '    border-radius: 24px;\n'
        '}'
    ) in capsule


def test_profiles_define_distinct_structure_not_just_color():
    classic = presentation_style_spec("classic")
    layered = presentation_style_spec("layered")
    compact = presentation_style_spec("compact")

    assert classic.shell.row_margins != layered.shell.row_margins
    assert layered.shell.workspace_margins != compact.shell.workspace_margins
    assert compact.shell.row_margins[0] > layered.shell.row_margins[0]
    assert compact.shell.workspace_margins[0] > layered.shell.workspace_margins[0]
    assert compact.shell.sidebar_spacing < classic.shell.sidebar_spacing
    assert compact.transcript.max_width < layered.transcript.max_width
    assert compact.composer.max_width < layered.composer.max_width
    assert compact.composer.min_height < classic.composer.min_height
    assert compact.composer.action_size < classic.composer.action_size
    assert compact.transcript.user_max_width < classic.transcript.user_max_width


def test_each_style_has_a_materially_different_stylesheet():
    colors = theme_colors("graphite")
    classic = presentation_stylesheet("classic", colors)
    layered = presentation_stylesheet("layered", colors)
    compact = presentation_stylesheet("compact", colors)

    assert "refined baseline" in classic
    assert "floating planes" in layered
    assert "pill composer" in compact
    assert "Capsule geometry" in compact
    assert "QFrame#writtenFileCard, QFrame#subagentCard" in compact
    assert "border-radius: 24px" in layered
    assert "border-radius: 32px" in compact
    assert "$" not in classic + layered + compact


def _last_border_radius(stylesheet: str, selector: str) -> str:
    """Return the winning numeric border-radius for one exact selector."""
    matches = re.findall(
        rf"{re.escape(selector)}\s*\{{[^}}]*border-radius:\s*(\d+)px",
        stylesheet,
    )
    assert matches, f"no border-radius for {selector}"
    return matches[-1]


def test_stop_control_matches_composer_submit_corner_radius_in_each_style():
    colors = theme_colors("graphite")
    submit = "QFrame#composerShell QPushButton#primary"
    stop = "QPushButton#stopControl"
    for style_id in ("classic", "layered", "capsule"):
        stylesheet = _THEME_TEMPLATE.template + presentation_stylesheet(
            style_id, colors)
        assert (
            _last_border_radius(stylesheet, stop)
            == _last_border_radius(stylesheet, submit)
        ), style_id


def test_dictate_button_matches_composer_action_corner_radius_in_each_style():
    colors = theme_colors("graphite")
    submit = "QFrame#composerShell QPushButton#primary"
    dictate = "QPushButton#dictateButton"
    for style_id in ("classic", "layered", "capsule"):
        stylesheet = _THEME_TEMPLATE.template + presentation_stylesheet(
            style_id, colors)
        assert (
            _last_border_radius(stylesheet, dictate)
            == _last_border_radius(stylesheet, submit)
        ), style_id


def test_capsule_thinking_containers_use_capsule_corner_radius():
    colors = theme_colors("graphite")
    capsule = presentation_stylesheet("capsule", colors)

    assert "QPlainTextEdit#thinkingEditor {\n    border-radius: 22px;\n}" in capsule
    assert "QFrame#eventCard, QFrame#thinkingPanel {\n    border-radius: 22px;\n}" in capsule


def test_capsule_recent_rows_use_capsule_corner_radius():
    colors = theme_colors("graphite")
    capsule = presentation_stylesheet("capsule", colors)

    assert (
        "QWidget#recentChatRow,\n"
        "QWidget#recentChatRow:hover,\n"
        'QWidget#recentChatRow[active="true"],\n'
        'QWidget#recentChatRow[active="true"]:hover {\n'
        "    border-radius: 22px;\n"
        "}"
    ) in capsule


def test_event_cards_reserve_twice_their_radius_in_height():
    colors = theme_colors("graphite")
    layered = presentation_stylesheet("layered", colors)
    capsule = presentation_stylesheet("capsule", colors)

    # Qt renders a styled surface as a square when the corner radius is
    # more than half of its height.
    assert "QFrame#eventCard {\n    min-height: 34px;\n}" in layered
    assert (
        "QFrame#eventCard, QFrame#thinkingPanel {\n"
        "    min-height: 44px;\n"
        "}"
    ) in capsule


def test_capsule_user_messages_reserve_twice_their_radius_in_height():
    colors = theme_colors("graphite")
    capsule = presentation_stylesheet("capsule", colors)

    # A one-line prompt fits in less than 2 x 22px, and Qt then falls back to
    # square corners for the capsule.
    assert "QFrame#userMessage {\n    min-height: 44px;\n}" in capsule


def test_capsule_saved_prompt_popup_follows_capsule_geometry():
    colors = theme_colors("graphite")
    capsule = presentation_stylesheet("capsule", colors)

    assert (
        "QLineEdit#savedPromptEntry, QPushButton#savedPromptAdd {\n"
        "    border-radius: 14px;\n"
        "}"
    ) in capsule
    # Qt squares off a row whose radius is more than half its height.
    assert "QFrame#savedPromptRow {\n    min-height: 36px;\n}" in capsule


def test_capsule_attachment_previews_follow_capsule_geometry():
    colors = theme_colors("graphite")
    capsule = presentation_stylesheet("capsule", colors)

    assert "QPlainTextEdit#monoEditor {\n    border-radius: 14px;\n}" in capsule
    assert "QLabel#contextSummary {\n    border-radius: 9px;\n}" in capsule


def test_layered_and_capsule_align_popup_and_settings_card_geometry():
    colors = theme_colors("graphite")
    layered = presentation_stylesheet("layered", colors)
    capsule = presentation_stylesheet("capsule", colors)

    assert "QMenu {\n    border-radius: 12px;\n}" in layered
    assert (
        "QFrame#recentsPopup, QFrame#savedPromptsPopup, QFrame#activityPopup,\n"
        "QFrame#modelPopup {\n    border-radius: 14px;\n}"
    ) in layered
    assert "QLineEdit#modelPopupSearch {\n    border-radius: 10px;\n}" in layered

    assert "QMenu {\n    border-radius: 14px;\n}" in capsule
    assert "QFrame#savedPromptsPopup, QFrame#activityPopup, QFrame#modelPopup," in capsule
    assert (
        "QComboBox#chatSelector, QLineEdit#historySearch, QLineEdit#modelPopupSearch {\n"
        "    border-radius: 12px;\n}"
    ) in capsule
    assert "QFrame#settingsSection, QFrame#settingsCard" not in capsule
    assert "QFrame#card, QFrame#panel, QFrame#settingsCard," in capsule


def test_dropdown_stays_opaque_and_context_menu_uses_translucent_window(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMenu

    from skynet.ui.shared.widgets.context_menu import standardize_context_menu
    from skynet.ui.shared.widgets.selectors import Dropdown

    dropdown = Dropdown()
    qtbot.addWidget(dropdown)
    container = dropdown.view().parentWidget()
    assert container.objectName() == "dropdownPopup"
    assert not container.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    menu = QMenu()
    qtbot.addWidget(menu)
    menu.addAction("Copy")
    standardize_context_menu(menu)
    assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


def test_model_picker_popup_uses_translucent_rounded_surface(qtbot, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QFrame

    from skynet.ui.shared.widgets.model_picker import ModelPicker

    picker = ModelPicker()
    qtbot.addWidget(picker)
    picker.addItem("gpt-4.1", {"connection_id": "c1", "source": "OpenAI"})
    picker.show()

    captured = {}

    def fake_exec(dialog):
        captured["translucent"] = dialog.testAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground)
        captured["surface"] = dialog.findChild(QFrame, "modelPopup")
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    picker.showPopup()

    assert captured["translucent"] is True
    assert captured["surface"] is not None


def test_hover_states_use_visible_surface_changes():
    from skynet.ui.shared.theme.qss import _THEME_TEMPLATE

    template = _THEME_TEMPLATE.template
    assert "QFrame#dashboardHistoryRow:hover { background: $surface_hover; }" \
        in template
    assert (
        "QListWidget#providerList::item:hover, "
        "QListWidget#settingsList::item:hover { background: $surface_alt; }"
    ) in template


def test_copy_and_menu_glyphs_stay_frameless_in_every_presentation_style():
    original = presentation_style()
    try:
        for style_id in ("classic", "layered", "compact"):
            set_presentation_style(style_id)
            sheet = build_stylesheet("graphite")
            assert (
                "QPushButton#copyGlyph { background: transparent; "
                "border: none;"
            ) in sheet
            assert "QPushButton#copyGlyph:hover" in sheet
            assert (
                "QPushButton#menuGlyph { background: transparent; "
                "border: none;"
            ) in sheet
            assert "QPushButton#menuGlyph:hover" in sheet
    finally:
        set_presentation_style(original)


def test_build_stylesheet_reacts_to_the_active_presentation_style():
    original = presentation_style()
    try:
        sheets = {}
        for style_id in ("classic", "layered", "compact"):
            set_presentation_style(style_id)
            sheets[style_id] = build_stylesheet("graphite")
        assert len(set(sheets.values())) == 3
        assert "Capsule: Layered's floating form" in sheets["compact"]
    finally:
        set_presentation_style(original)


def test_presentation_style_cards_paint_each_identity(qtbot):
    from skynet.ui.shared.widgets.components import PresentationStyleCard

    for style in PRESENTATION_STYLES:
        card = PresentationStyleCard(
            style.id, style.label, style.description)
        qtbot.addWidget(card)
        card.resize(280, 130)
        card.setChecked(style.id == "layered")
        card.show()
        qtbot.wait(5)
        assert not card.grab().isNull()


def test_capsule_card_snapshot_keeps_transparent_corners(qtbot):
    from PySide6.QtWidgets import QFrame

    from skynet.ui.shared.motion.runtime import MotionDirector

    card = QFrame()
    card.setObjectName("eventCard")
    card.setStyleSheet(
        "QFrame#eventCard { background: #2e2e2e; border: 1px solid #444;"
        " border-radius: 22px; }")
    card.resize(240, 120)
    qtbot.addWidget(card)
    card.show()
    qtbot.wait(5)

    pixmap, _rect, _region = MotionDirector._capture("enter", card, card, None)
    image = pixmap.toImage()

    assert image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(11, 11).alpha() == 255


@pytest.mark.slow
def test_short_live_capsule_command_card_stays_rounded(qtbot):
    from PySide6.QtWidgets import QApplication

    from skynet.ui.shared.motion.runtime import MotionDirector
    from skynet.ui.shared.widgets.output_widgets import ShellEventCard

    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    try:
        set_presentation_style("capsule")
        app.setStyleSheet(build_stylesheet("graphite"))
        card = ShellEventCard({
            "id": "shell-1",
            "kind": "shell",
            "name": "run_command",
            "state": "running",
            "arguments": {"command": "sleep 10"},
            "metadata": {"command": "sleep 10"},
        })
        qtbot.addWidget(card)
        card.resize(360, 35)
        card.show()
        qtbot.wait(5)

        # A header-only running card is shorter than the capsule radius. The
        # stylesheet must reserve enough height so Qt does not square it off.
        assert card.height() >= 44

        pixmap, _rect, _region = MotionDirector._capture(
            "enter", card, card, None)
        image = pixmap.toImage()
        assert image.pixelColor(0, 0).alpha() == 0
        assert image.pixelColor(1, 1).alpha() == 0
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)


@pytest.mark.slow
def test_live_command_card_matches_completed_height(qtbot):
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from skynet.ui.shared.widgets.output_widgets import ShellEventCard

    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    try:
        set_presentation_style("capsule")
        app.setStyleSheet(build_stylesheet("graphite"))
        base = {
            "id": "shell-1",
            "kind": "shell",
            "name": "run_command",
            "arguments": {"command": "printf done"},
        }
        running = ShellEventCard(dict(
            base, state="running", metadata={"command": "printf done"}))
        completed = ShellEventCard(dict(
            base,
            state="completed",
            metadata={
                "command": "printf done",
                "exit_code": 0,
                "output": "done\n",
            },
        ))
        container = QWidget()
        qtbot.addWidget(container)
        column = QVBoxLayout(container)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(running)
        column.addWidget(completed)
        column.addStretch(1)
        container.resize(360, 400)
        container.show()
        qtbot.wait(5)

        # The hidden "Show output" toggle must still reserve its slot, so a
        # running header-only card is exactly as tall as its completed form.
        assert running.height() == completed.height()
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)


@pytest.mark.slow
def test_running_command_state_stays_flush_right_in_every_style(qtbot):
    from PySide6.QtWidgets import QApplication

    from skynet.ui.shared.widgets.output_widgets import ShellEventCard

    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    insets = []
    try:
        for style_id in ("classic", "layered", "capsule"):
            set_presentation_style(style_id)
            app.setStyleSheet(build_stylesheet("graphite"))
            card = ShellEventCard({
                "id": "shell-1",
                "kind": "shell",
                "name": "run_command",
                "state": "running",
                "arguments": {"command": "sleep 10"},
                "metadata": {"command": "sleep 10"},
            })
            qtbot.addWidget(card)
            card.resize(360, 35)
            card.show()
            qtbot.wait(5)

            # The hidden "Show output" control reserves its height but not its
            # width, so the state label stays flush with the card's right edge
            # instead of drifting left while the command runs.
            insets.append(card.width() - card.state.geometry().right() - 1)
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)

    assert len(set(insets)) == 1, insets
    assert insets[0] <= 40, insets


@pytest.mark.slow
def test_window_applies_presentation_metrics_to_shell_and_chat(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared.theme import theme_name

    original = presentation_style()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        for style_id in ("classic", "layered", "compact"):
            spec = presentation_style_spec(style_id)
            window.settings["presentation_style"] = style_id
            set_presentation_style(style_id)
            window.shell_feature.apply_theme(theme_name())

            margins = window.chat_page_feature.chat_scroll_layout.contentsMargins()
            assert (margins.left(), margins.top(), margins.right(), margins.bottom()) \
                == spec.transcript.margins
            assert window.chat_page_feature.chat_scroll_content.maximumWidth() \
                == spec.transcript.max_width
            assert window.chat_page_feature.composer_shell.maximumWidth() \
                == spec.composer.max_width
            assert window.chat_page_feature.activity_shell.maximumWidth() \
                == spec.composer.max_width
            activity_margins = (
                window.chat_page_feature.activity_layout.contentsMargins())
            assert (activity_margins.left(), activity_margins.right()) == (
                spec.composer.margins[0], spec.composer.margins[2])
            assert window.chat_page_feature.send_button.width() \
                == spec.composer.action_size
            assert window.chat_page_feature.stop_button.iconSize().width() \
                == spec.composer.stop_icon_size
    finally:
        window._quit_requested = True
        window.close()
        set_presentation_style(original)


@pytest.mark.slow
def test_jump_pill_has_no_arrow_in_any_presentation_style(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared.theme import theme_name

    original = presentation_style()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        page = window.chat_page_feature
        button = page.jump_bottom_button
        for style_id in ("classic", "layered", "compact"):
            window.settings["presentation_style"] = style_id
            set_presentation_style(style_id)
            window.shell_feature.apply_theme(theme_name())

            page.update_jump_bottom_button()
            assert button.text() == "Latest reply"
            assert button.icon().isNull()

            page._set_scroll_follow(False)
            page.mark_scroll_unread()
            page.update_jump_bottom_button()
            assert button.text() == "New reply"
            assert button.icon().isNull()

            page._set_scroll_follow(True)
    finally:
        window._quit_requested = True
        window.close()
        set_presentation_style(original)


@pytest.mark.slow
def test_collapsing_sidebar_keeps_new_chat_button_shape(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.ui.shared.theme import theme_name

    original = presentation_style()
    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    try:
        shell = window.shell_feature
        button = shell.sidebar_new_chat_button
        for style_id in ("classic", "layered", "compact"):
            window.settings["presentation_style"] = style_id
            set_presentation_style(style_id)
            shell.apply_theme(theme_name())
            qtbot.wait(10)

            expanded_height = button.height()
            shell._set_sidebar_collapsed(True, animate=False, save=False)
            qtbot.wait(10)
            shell._set_sidebar_collapsed(False, animate=False, save=False)
            qtbot.wait(10)

            # Collapsing and expanding must restore the launch geometry rather
            # than squaring off Capsule's 20px pill radius.
            assert button.height() == expanded_height
            if style_id == "compact":
                assert button.height() >= 40
    finally:
        window._quit_requested = True
        window.close()
        set_presentation_style(original)
