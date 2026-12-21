"""Composer context placement kept in sync with Settings -> Chat."""

from __future__ import annotations

from PySide6.QtCore import QRect


def _open_chat_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    window.shell_feature.navigate("Chat")
    qtbot.wait(20)
    return window


def _close_window(qtbot, window):
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def _set_combo_value(combo, text, data):
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(text, data)
    combo.setCurrentIndex(0)
    combo.blockSignals(False)


def test_composer_compact_control_sits_with_the_left_actions(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        layout = page.composer_controls_layout
        assert layout.indexOf(page.context_button) < layout.indexOf(
            page.saved_prompts_button)
        assert layout.indexOf(page.saved_prompts_button) < layout.indexOf(
            page.compact_button)
        assert layout.indexOf(page.compact_button) < layout.indexOf(
            page.composer_tokens)
    finally:
        _close_window(qtbot, window)


def test_composer_context_placement_moves_selectors_and_inspect(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    model = window.shell_feature.model_combo
    project = window.shell_feature.project_combo
    try:
        assert page._composer_context_placement == "composer"
        assert model.parentWidget() is page.composer_context_row
        assert project.parentWidget() is page.composer_context_row
        assert page.inspect_button.parentWidget() is page.composer_context_row
        assert page.selection_frame.isHidden()
        assert not page.composer_context_row.isHidden()
        assert model._compact is True
        assert model._show_chevron is False
        assert project._show_chevron is False
        assert page.combo_divider.isHidden()

        _set_combo_value(model, "model-a", {"connection_id": "c1", "source": "Local"})
        _set_combo_value(project, "project-a", "/tmp/project-a")
        assert model._display_text() == "model-a"
        assert model.sizeHint().width() <= 300

        window.settings_service.set(
            "composer_context_placement", "toolbar", save="none")

        assert page._composer_context_placement == "toolbar"
        assert model.parentWidget() is page.selection_frame
        assert project.parentWidget() is page.selection_frame
        assert page.inspect_button.parentWidget() is page.selection_frame
        assert not page.selection_frame.isHidden()
        assert page.composer_context_row.isHidden()
        assert model._compact is False
        assert model._show_chevron is True
        assert project._show_chevron is True
        assert page.combo_divider.parentWidget() is page.selection_frame
        assert not page.combo_divider.isHidden()
        assert model._display_text() == "model-a · Local"
        assert model.currentText() == "model-a"
        assert project.currentText() == "project-a"
        assert model.count() == 1
        assert project.count() == 1

        window.settings_service.set(
            "composer_context_placement", "composer", save="none")

        assert page._composer_context_placement == "composer"
        assert model.parentWidget() is page.composer_context_row
        assert project.parentWidget() is page.composer_context_row
        assert page.inspect_button.parentWidget() is page.composer_context_row
        assert page.selection_frame.isHidden()
        assert not page.composer_context_row.isHidden()
        assert model._compact is True
        assert model._display_text() == "model-a"
        assert model.currentText() == "model-a"
        assert project.currentText() == "project-a"
        assert model.count() == 1
        assert project.count() == 1
    finally:
        _close_window(qtbot, window)


def test_mirror_glyph_reserves_side_lane_when_window_contracts(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        page.mirror_glyph.set_state(visible=True, has_mirror=False)
        page_widget = page.mirror_glyph_overlay.parentWidget()

        def page_rect(widget):
            origin = widget.mapTo(page_widget, widget.rect().topLeft())
            return QRect(origin, widget.size())

        window.resize(900, 700)
        qtbot.wait(30)
        glyph = page_rect(page.mirror_glyph)
        shell = page_rect(page.composer_shell)
        send = page_rect(page.send_button)
        assert not glyph.intersects(shell)
        assert not glyph.intersects(send)
        assert page_widget.rect().contains(glyph)
        assert glyph.left() > shell.right()

        # While a turn is running, the activity footer shows its elapsed timer
        # above the composer; the reserved side lane keeps them clear too.
        page.chat_activity.show()
        qtbot.wait(30)
        glyph = page_rect(page.mirror_glyph)
        activity = page_rect(page.chat_activity)
        assert not glyph.intersects(activity)
        assert glyph.left() > activity.right()

        window.resize(1400, 700)
        qtbot.wait(30)
        glyph = page_rect(page.mirror_glyph)
        shell = page_rect(page.composer_shell)
        assert glyph.left() > shell.right()
    finally:
        _close_window(qtbot, window)


def test_contracted_chat_lane_keeps_minimap_and_mirror_button(
        qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        window.conversations.create(
            "lane-chat", title="Lane", updated=0, messages=[],
            favorite=False, archived=False, project_root="")
        window.conversations.append_message(
            "lane-chat", {"role": "user", "content": "Hello", "created": 0})
        window.conversations.append_message(
            "lane-chat", {"role": "assistant", "content": "Done", "created": 0})
        window.active_chat_id = "lane-chat"
        window.shell_feature.navigate("Chat")
        page.render_chat(force_bottom=True)
        page.refresh_mirror_glyph()
        window.resize(900, 700)
        qtbot.wait(30)

        page_widget = page.mirror_glyph_overlay.parentWidget()

        def page_rect(widget):
            origin = widget.mapTo(page_widget, widget.rect().topLeft())
            return QRect(origin, widget.size())

        assert page.turn_minimap.isVisible()
        minimap = page_rect(page.turn_minimap)
        glyph = page_rect(page.mirror_glyph)
        assert page_widget.rect().contains(minimap)
        assert page_widget.rect().contains(glyph)
        assert not minimap.intersects(glyph)
    finally:
        _close_window(qtbot, window)


def test_composer_setting_chips_apply_the_placement_live(qtbot, profile_home):
    window = _open_chat_window(qtbot, profile_home)
    page = window.chat_page_feature
    try:
        window.shell_feature.navigate("Settings")
        qtbot.wait(20)
        tabs = window.settings_feature.settings_tabs
        chat_index = next(
            index for index in range(tabs.count())
            if tabs.tabText(index) == "Chat")
        tabs.setCurrentIndex(chat_index)
        qtbot.wait(20)
        chips = window.settings_feature.composer_placement_chips
        assert chips.current() == "composer"

        chips.buttons()["toolbar"].click()

        assert window.settings.get("composer_context_placement") == "toolbar"
        assert page._composer_context_placement == "toolbar"
        assert window.shell_feature.model_combo.parentWidget() is page.selection_frame
        assert not page.selection_frame.isHidden()
        assert page.composer_context_row.isHidden()
    finally:
        _close_window(qtbot, window)
