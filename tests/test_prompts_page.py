"""The Prompts page presents the library as grouped, actionable cards."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QVBoxLayout

from skynet.settings import MAX_PROMPT_LIBRARY
from skynet.ui.prompts import PromptsFeature
from skynet.ui.prompts.catalog import STARTER_PROMPTS
from skynet.ui.prompts.feature import PromptCard
from skynet.ui.shared.widgets.components import (
    CopyGlyphButton,
    MenuGlyphButton,
)


class _SettingsService:
    def __init__(self, settings):
        self.settings = settings

    def set(self, key, value, *, save="debounced", delay_ms=None):
        self.settings[key] = value
        return value


class _Actions:
    def __init__(self):
        self.copied = []
        self.toasts = []
        self.toast_actions = []
        self.used = []
        self.used_modes = []
        self.saved = 0

    def page_container(self, widget=None):
        from PySide6.QtWidgets import QWidget

        widget = QWidget() if widget is None else widget
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        return widget, layout

    def save_data(self):
        self.saved += 1

    def show_toast(self, message, action_text="", callback=None, timeout=5000):
        self.toasts.append(message)
        self.toast_actions.append((action_text, callback))

    def run_last_toast_action(self):
        _text, callback = self.toast_actions[-1]
        assert callback is not None
        callback()

    def use_prompt(self, text, mode="insert"):
        self.used.append(text)
        self.used_modes.append(mode)

    def copy_text(self, text, message):
        self.copied.append((text, message))


def _make_page(qtbot, settings=None):
    if settings is None:
        settings = {"prompt_library": [], "prompt_library_seeded": False}
    actions = _Actions()
    feature = PromptsFeature(
        settings=settings,
        settings_service=_SettingsService(settings),
        actions=actions)
    page = feature.make_prompts_page()
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(10)
    return feature, page, settings, actions


def test_add_form_is_collapsed_until_requested(qtbot):
    feature, _page, _settings, _actions = _make_page(qtbot)

    assert feature.prompt_form.isHidden()
    assert not feature.prompt_new_button.isHidden()
    assert id(feature._page.default_focus) == id(feature.prompt_search)

    qtbot.mouseClick(feature.prompt_new_button, Qt.MouseButton.LeftButton)

    assert not feature.prompt_form.isHidden()
    assert feature.prompt_new_button.isHidden()


def test_library_groups_prompts_into_a_two_column_card_grid(qtbot):
    feature, page, settings, actions = _make_page(qtbot)

    headings = [
        label.text() for label in page.findChildren(QLabel)
        if label.objectName() == "promptCategoryHeading"
    ]
    assert headings == [
        "MOMENTUM", "SHAPE AND REPAIR", "QUALITY", "UNDERSTANDING", "WRAP-UP"]

    cards = page.findChildren(PromptCard)
    assert len(cards) == len(STARTER_PROMPTS)
    grids = page.findChildren(QGridLayout)
    assert grids
    assert grids[0].itemAtPosition(0, 0).widget() is not None
    assert grids[0].itemAtPosition(0, 1).widget() is not None

    headers = [
        label.text() for label in page.findChildren(QLabel)
        if label.objectName() == "sectionTitle"
    ]
    assert "Prompt library" in headers
    assert "Saved prompts" not in headers
    assert [
        label.text() for label in page.findChildren(QLabel)
        if label.text().casefold() == "prompt library"
    ] == ["Prompt library"]

    qtbot.mouseClick(cards[0], Qt.MouseButton.LeftButton)
    assert actions.used == [STARTER_PROMPTS[0]["content"]]
    assert actions.used_modes == ["insert"]

    more_buttons = [
        button for button in page.findChildren(QPushButton)
        if button.toolTip() == "Prompt actions"
    ]
    assert len(more_buttons) == len(STARTER_PROMPTS)
    menu = more_buttons[0].menu()
    assert [
        action.text() for action in menu.actions()
        if not action.isSeparator()
    ] == [
        "Send now", "Use in new chat", "Edit prompt", "Delete prompt"]

    feature.prompt_name.setText("Mine")
    feature.prompt_editor.setPlainText("Do the thing.")
    qtbot.mouseClick(feature.prompt_save_button, Qt.MouseButton.LeftButton)

    assert settings["prompt_library"][0]["category"] == "Your prompts"
    headings = [
        label.text() for label in page.findChildren(QLabel)
        if label.objectName() == "promptCategoryHeading"
    ]
    assert headings[0] == "YOUR PROMPTS"
    assert feature.prompt_form.isHidden()
    assert not feature.prompt_new_button.isHidden()


def test_prompt_card_actions_use_frameless_glyphs(qtbot):
    _feature, page, _settings, actions = _make_page(qtbot)
    card = page.findChildren(PromptCard)[0]

    copy = card.findChild(CopyGlyphButton)
    more = card.findChild(MenuGlyphButton)
    assert copy is not None
    assert more is not None
    assert copy.objectName() == "copyGlyph"
    assert more.objectName() == "menuGlyph"

    qtbot.mouseClick(copy, Qt.MouseButton.LeftButton)

    assert copy.is_confirmed()
    assert actions.copied == [
        (card.accessibleDescription(), "Prompt copied.")]


@pytest.mark.slow
def test_prompt_menus_keep_transparent_corners_in_every_presentation_style(qtbot):
    from PySide6.QtWidgets import QApplication

    from skynet.ui.shared.theme import (
        build_stylesheet,
        presentation_style,
        set_presentation_style,
    )

    app = QApplication.instance()
    original_sheet = app.styleSheet()
    original_style = presentation_style()
    try:
        for style_id in ("classic", "layered", "capsule"):
            set_presentation_style(style_id)
            app.setStyleSheet(build_stylesheet("graphite"))
            _feature, page, _settings, _actions = _make_page(qtbot)

            menus = {
                id(menu): menu
                for menu in (
                    button.menu() for button in page.findChildren(MenuGlyphButton))
                if menu is not None
            }
            assert menus
            for menu in menus.values():
                # A popup window is square unless it is translucent, so a
                # themed rounded menu would otherwise show opaque corners.
                assert menu.testAttribute(
                    Qt.WidgetAttribute.WA_TranslucentBackground)
                menu.ensurePolished()
                menu.adjustSize()
                menu.show()
                qtbot.wait(5)
                image = menu.grab().toImage()
                if style_id in ("layered", "capsule"):
                    assert image.pixelColor(0, 0).alpha() == 0
                menu.hide()
    finally:
        app.setStyleSheet(original_sheet)
        set_presentation_style(original_style)


def test_card_menu_routes_send_and_new_chat_modes(qtbot):
    _feature, page, _settings, actions = _make_page(qtbot)
    more = next(
        button for button in page.findChildren(QPushButton)
        if button.toolTip() == "Prompt actions")
    actions_menu = more.menu()
    actions_menu.actions()[0].trigger()
    actions_menu.actions()[1].trigger()

    assert actions.used_modes == ["send", "new"]
    assert actions.used == [
        STARTER_PROMPTS[0]["content"],
        STARTER_PROMPTS[0]["content"],
    ]


def test_delete_can_be_undone_from_the_toast_action(qtbot):
    feature, _page, settings, actions = _make_page(qtbot)
    removed = dict(settings["prompt_library"][0])

    feature._delete_prompt(removed["id"])

    assert removed["id"] not in {
        prompt["id"] for prompt in settings["prompt_library"]}
    assert actions.toasts[-1] == "Prompt deleted."
    assert actions.toast_actions[-1][0] == "Undo"

    actions.run_last_toast_action()

    assert settings["prompt_library"][0]["id"] == removed["id"]
    assert settings["prompt_library"][0]["content"] == removed["content"]
    assert actions.toasts[-1] == "Prompt restored."


def test_restore_starter_prompts_replenishes_only_missing_entries(qtbot):
    feature, _page, settings, actions = _make_page(qtbot)
    edited = settings["prompt_library"][0]
    edited["name"] = "My renamed starter"
    deleted_ids = {
        prompt["id"] for prompt in settings["prompt_library"][1:4]}
    for prompt_id in deleted_ids:
        feature._delete_prompt(prompt_id)

    feature._restore_starter_prompts()

    restored = {prompt["id"]: prompt for prompt in settings["prompt_library"]}
    assert set(restored) == {prompt["id"] for prompt in STARTER_PROMPTS}
    assert restored[edited["id"]]["name"] == "My renamed starter"
    assert "Restored 3 starter prompts." in actions.toasts

    count = len(settings["prompt_library"])
    feature._restore_starter_prompts()
    assert len(settings["prompt_library"]) == count
    assert actions.toasts[-1] == "All starter prompts are already in your library."


@pytest.mark.slow
def test_new_prompts_are_blocked_at_the_soft_limit_but_edits_work(qtbot):
    prompts = [
        {
            "id": f"prompt-{index}",
            "name": f"Prompt {index}",
            "category": "Your prompts",
            "content": f"Content {index}.",
        }
        for index in range(MAX_PROMPT_LIBRARY)
    ]
    feature, _page, settings, actions = _make_page(
        qtbot,
        {"prompt_library": prompts, "prompt_library_seeded": True})

    feature.prompt_name.setText("Overflow")
    feature.prompt_editor.setPlainText("This one should not save.")
    feature._save_prompt()

    assert len(settings["prompt_library"]) == MAX_PROMPT_LIBRARY
    assert "Prompt library is full" in actions.toasts[-1]

    feature._begin_edit(settings["prompt_library"][0])
    feature.prompt_editor.setPlainText("Updated content.")
    feature._save_prompt()

    assert len(settings["prompt_library"]) == MAX_PROMPT_LIBRARY
    assert settings["prompt_library"][0]["content"] == "Updated content."


def test_edit_form_is_focused_and_cancel_returns_focus_to_search(qtbot):
    feature, _page, settings, _actions = _make_page(qtbot)

    feature._begin_edit(settings["prompt_library"][-1])
    qtbot.wait(10)

    assert feature.prompt_form_title.text() == "Edit prompt"
    assert not feature.prompt_form.isHidden()
    assert feature.prompt_name.hasFocus()

    qtbot.mouseClick(feature.prompt_cancel_button, Qt.MouseButton.LeftButton)
    qtbot.wait(10)

    assert feature.prompt_form.isHidden()
    assert not feature.prompt_new_button.isHidden()
    assert feature.prompt_search.hasFocus()
