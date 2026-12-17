"""Prompts page: a user-managed library of reusable prompts."""

import uuid

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from skynet.settings import MAX_PROMPT_LIBRARY
from skynet.ui.ports.host_actions import HostPageActions
from skynet.ui.prompts.catalog import STARTER_CATEGORIES, STARTER_PROMPTS
from skynet.ui.shared.theme import color as theme_color
from skynet.ui.shared.theme import icon
from skynet.ui.shared.widgets.components import (
    CopyGlyphButton,
    MenuGlyphButton,
    badge,
    label,
)
from skynet.ui.shared.widgets.conversation_list import ConversationPage

STARTER_CATEGORY_BY_ID = {
    str(starter["id"]): str(starter["category"]) for starter in STARTER_PROMPTS
}
USER_CATEGORY = "Your prompts"


class PromptCard(QFrame):
    """A clickable prompt card that sends its prompt to the chat composer."""

    activated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("promptCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.activated.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class PromptsFeature:
    """Own the Prompts page and its per-profile prompt library."""

    def __init__(self, host=None, *, settings=None, settings_service=None,
                 actions=None, parent=None):
        self._host = host
        self.settings = settings if settings is not None else getattr(host, "settings", {})
        self.settings_service = (
            settings_service if settings_service is not None
            else getattr(host, "settings_service", None))
        self.actions = actions or HostPageActions(host)
        self.parent = parent or host
        self._editing_id = None
        self._prompt_sections_layout = None
        self._page = None
        self.prompt_form = None
        self.prompt_new_button = None
        self.prompt_library_count = None
        self.prompt_library_menu_button = None
        self.prompt_restore_action = None
        self.prompt_search = None

    def _make_prompts_page(self):
        self._seed_starter_prompts()
        page = ConversationPage(scrollable=True)
        self._page = page
        # Keep the library from stretching across an ultrawide window.
        page.content.setMaximumWidth(980)
        area = page.findChild(QScrollArea)
        if area is not None:
            area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        _, layout = self.actions.page_container(page.content)
        layout.setSpacing(16)
        self._make_library(layout)
        layout.addStretch(1)
        self._render_prompts()
        page.default_focus = self.prompt_search
        return page

    def _make_library(self, layout):
        header = QWidget()
        header_row = QHBoxLayout(header)
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        title_row.addWidget(label("Prompt library", "sectionTitle"))
        self.prompt_library_count = badge("0")
        title_row.addWidget(
            self.prompt_library_count, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        title_col.addLayout(title_row)

        description = label(
            "Click a prompt to insert it into chat, copy it, or add your own.",
            muted=True)
        description.setWordWrap(True)
        title_col.addWidget(description)
        header_row.addLayout(title_col, 1)
        self.prompt_new_button = QPushButton("New prompt")
        self.prompt_new_button.setObjectName("primary")
        self.prompt_new_button.setIcon(
            icon("plus", theme_color("accent_text"), 14))
        self.prompt_new_button.setIconSize(QSize(14, 14))
        self.prompt_new_button.setToolTip("Add a new prompt")
        self.prompt_new_button.clicked.connect(self._show_add_form)
        header_row.addWidget(self.prompt_new_button)

        self.prompt_library_menu_button = MenuGlyphButton(
            tooltip="Library actions", glyph_size=14)
        menu = QMenu(self.prompt_library_menu_button)
        restore_action = menu.addAction(
            icon("refresh", theme_color("text_muted"), 14),
            "Restore starter prompts")
        restore_action.triggered.connect(
            lambda checked=False: self._restore_starter_prompts())
        self.prompt_restore_action = restore_action
        reset_action = menu.addAction(
            icon("refresh", theme_color("text_muted"), 14),
            "Reset to starter prompts")
        reset_action.triggered.connect(
            lambda checked=False: self._reset_to_starter_prompts())
        self.prompt_reset_action = reset_action
        self.prompt_library_menu_button.setMenu(menu)
        header_row.addWidget(self.prompt_library_menu_button)
        layout.addWidget(header)

        self.prompt_search = QLineEdit()
        self.prompt_search.setObjectName("promptSearch")
        self.prompt_search.setPlaceholderText("Search prompts…")
        self.prompt_search.setClearButtonEnabled(True)
        self.prompt_search.setAccessibleName("Search prompts")
        self.prompt_search.textChanged.connect(lambda _text: self._render_prompts())
        layout.addWidget(self.prompt_search)

        self._make_add_form(layout)

        self._prompt_sections_layout = QVBoxLayout()
        self._prompt_sections_layout.setContentsMargins(0, 0, 0, 0)
        self._prompt_sections_layout.setSpacing(22)
        body = QWidget()
        body.setObjectName("promptLibraryBody")
        body.setLayout(self._prompt_sections_layout)
        layout.addWidget(body)

    def _make_add_form(self, layout):
        form = QFrame()
        self.prompt_form = form
        form.setObjectName("promptForm")
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(16, 14, 16, 14)
        form_layout.setSpacing(10)
        self.prompt_form_title = label("Add a prompt", "sectionTitle")
        form_layout.addWidget(self.prompt_form_title)

        self.prompt_name = QLineEdit()
        self.prompt_name.setPlaceholderText("Prompt name (optional)")
        self.prompt_name.setClearButtonEnabled(True)
        self.prompt_name.setAccessibleName("Prompt name")
        self.prompt_name.returnPressed.connect(self._save_prompt)
        form_layout.addWidget(self.prompt_name)

        self.prompt_editor = QPlainTextEdit()
        self.prompt_editor.setObjectName("promptEditor")
        self.prompt_editor.setPlaceholderText("Write the prompt you want to reuse…")
        self.prompt_editor.setAccessibleName("Prompt text")
        self.prompt_editor.setFixedHeight(96)
        form_layout.addWidget(self.prompt_editor)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.prompt_cancel_button = QPushButton("Cancel")
        self.prompt_cancel_button.setObjectName("quiet")
        self.prompt_cancel_button.clicked.connect(self._cancel_edit)
        buttons.addWidget(self.prompt_cancel_button)

        self.prompt_save_button = QPushButton("Add prompt")
        self.prompt_save_button.setObjectName("primary")
        self.prompt_save_button.setIcon(icon("plus", theme_color("accent_text"), 14))
        self.prompt_save_button.setIconSize(QSize(14, 14))
        self.prompt_save_button.clicked.connect(self._save_prompt)
        buttons.addWidget(self.prompt_save_button)
        form_layout.addLayout(buttons)
        form.hide()
        layout.addWidget(form)

    def _show_add_form(self):
        if self.prompt_form is None:
            return
        self._reset_form(focus=False)
        self.prompt_form.show()
        if self.prompt_new_button is not None:
            self.prompt_new_button.hide()
        QTimer.singleShot(0, self._focus_form)

    def _focus_form(self):
        if self.prompt_form is None or self.prompt_form.isHidden():
            return
        if self._page is not None:
            if not self._page.isVisible():
                return
            area = self._page.scroll_area
            if area is not None:
                area.ensureWidgetVisible(self.prompt_form, 0, 24)
        self.prompt_name.setFocus()

    def _render_prompts(self):
        layout = self._prompt_sections_layout
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        prompts = self._user_prompts()
        query = self.prompt_search.text().strip() if self.prompt_search is not None else ""
        if query:
            haystack = query.casefold()
            visible = [
                prompt for prompt in prompts
                if haystack in prompt["name"].casefold()
                or haystack in prompt["content"].casefold()
            ]
        else:
            visible = prompts
        total = len(prompts)
        if query and len(visible) != total:
            count = f"{len(visible)} of {total}"
        else:
            count = str(len(visible))
        if self.prompt_library_count is not None:
            self.prompt_library_count.setText(count)
            if total >= MAX_PROMPT_LIBRARY:
                self.prompt_library_count.setToolTip(
                    f"Prompt library full ({total}/{MAX_PROMPT_LIBRARY})")
            else:
                self.prompt_library_count.setToolTip(
                    f"{total} of {MAX_PROMPT_LIBRARY} prompt slots used")
        if self.prompt_new_button is not None:
            if total >= MAX_PROMPT_LIBRARY:
                self.prompt_new_button.setToolTip(
                    f"Prompt library full ({MAX_PROMPT_LIBRARY}). "
                    "Delete a prompt to add another.")
            else:
                self.prompt_new_button.setToolTip("Add a new prompt")

        if not visible:
            if query:
                empty = label(f"No prompts match “{query}”.", "promptLibraryEmpty")
            else:
                empty = label(
                    "No prompts yet. Use New prompt to add one.",
                    "promptLibraryEmpty")
            empty.setWordWrap(True)
            layout.addWidget(empty)
            return

        grouped = {}
        for prompt in visible:
            grouped.setdefault(prompt["category"], []).append(prompt)
        for category in (USER_CATEGORY, *STARTER_CATEGORIES):
            items = grouped.get(category)
            if items:
                self._add_prompt_section(layout, category, items)

    def _add_prompt_section(self, layout, title, prompts):
        section = QWidget()
        section.setObjectName("promptCategorySection")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(12)
        section_layout.addWidget(
            self._section_heading(title.upper(), len(prompts),
                                  "promptCategoryHeading"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        for index, prompt in enumerate(prompts):
            grid.addWidget(self._prompt_card(prompt), index // 2, index % 2)
        section_layout.addLayout(grid)
        layout.addWidget(section)

    def _section_heading(self, title, count, style="promptCategoryHeading"):
        head = QWidget()
        row = QHBoxLayout(head)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(label(title, style))
        row.addWidget(badge(str(count)), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        return head

    def _prompt_card(self, prompt):
        name = str(prompt.get("name") or "Untitled prompt")
        content_text = str(prompt.get("content") or "")
        card = PromptCard()
        card.setAccessibleName(f"Use prompt: {name}")
        card.setAccessibleDescription(content_text)
        card.setToolTip("Insert this prompt into chat")
        card.activated.connect(
            lambda text=content_text: self._use_prompt(text, "insert"))

        outer = QVBoxLayout(card)
        outer.setContentsMargins(16, 14, 12, 14)
        outer.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = label(name, "promptCardName")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(title, 1)

        copy = CopyGlyphButton(card, tooltip="Copy prompt", glyph_size=14)
        copy.clicked.connect(
            lambda checked=False, text=content_text, button=copy:
            self._copy_prompt(text, button))
        head.addWidget(copy)

        more = MenuGlyphButton(card, tooltip="Prompt actions", glyph_size=14)
        menu = QMenu(more)
        send_action = menu.addAction(
            icon("send", theme_color("text_muted"), 14), "Send now")
        send_action.triggered.connect(
            lambda checked=False, text=content_text:
            self._use_prompt(text, "send"))
        new_action = menu.addAction(
            icon("chat", theme_color("text_muted"), 14), "Use in new chat")
        new_action.triggered.connect(
            lambda checked=False, text=content_text:
            self._use_prompt(text, "new"))
        menu.addSeparator()
        edit_action = menu.addAction(
            icon("edit", theme_color("text_muted"), 14), "Edit prompt")
        edit_action.triggered.connect(
            lambda checked=False, item=dict(prompt): self._begin_edit(item))
        delete_action = menu.addAction(
            icon("trash", theme_color("danger"), 14), "Delete prompt")
        prompt_id = prompt.get("id")
        delete_action.triggered.connect(
            lambda checked=False, prompt_id=prompt_id:
            self._delete_prompt(prompt_id))
        more.setMenu(menu)
        head.addWidget(more)
        outer.addLayout(head)

        content = label(content_text, "promptCardContent")
        content.setWordWrap(True)
        content.setTextFormat(Qt.TextFormat.PlainText)
        content.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        outer.addWidget(content)
        return card

    def _user_prompts(self):
        values = self.settings.get("prompt_library", [])
        if not isinstance(values, list):
            return []
        prompts = []
        for item in values:
            if not isinstance(item, dict):
                continue
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            prompt_id = str(item.get("id") or "")
            category = str(item.get("category") or "").strip()
            if category not in STARTER_CATEGORIES:
                category = STARTER_CATEGORY_BY_ID.get(prompt_id, USER_CATEGORY)
            prompts.append({
                "id": prompt_id,
                "name": str(item.get("name") or "").strip() or "Untitled prompt",
                "category": category,
                "content": content,
            })
        return prompts

    def _set_user_prompts(self, prompts):
        prompts = list(prompts)
        if self.settings_service is not None:
            self.settings_service.set("prompt_library", prompts, save="immediate")
            return
        self.settings["prompt_library"] = prompts
        self.actions.save_data()

    def _seed_starter_prompts(self):
        """Move starter prompts into the library once, as ordinary entries."""
        if self.settings.get("prompt_library_seeded", False):
            return
        prompts = self._user_prompts()
        known_ids = {prompt["id"] for prompt in prompts}
        known_content = {prompt["content"] for prompt in prompts}
        starters = []
        for starter in STARTER_PROMPTS:
            if starter["id"] in known_ids or starter["content"] in known_content:
                continue
            starters.append({
                "id": str(starter["id"]),
                "name": str(starter["name"]),
                "category": str(starter["category"]),
                "content": str(starter["content"]),
            })
        if starters:
            if self.settings_service is not None:
                # Keep the marker and library in the same immediate save.
                self.settings_service.set("prompt_library_seeded", True, save="none")
            else:
                self.settings["prompt_library_seeded"] = True
            self._set_user_prompts(starters + prompts)
            return
        if self.settings_service is not None:
            self.settings_service.set("prompt_library_seeded", True, save="immediate")
            return
        self.settings["prompt_library_seeded"] = True
        self.actions.save_data()

    def _save_prompt(self):
        content = self.prompt_editor.toPlainText().strip()
        if not content:
            self.actions.show_toast("Write a prompt before saving it.")
            self.prompt_editor.setFocus()
            return
        name = self.prompt_name.text().strip() or "Untitled prompt"
        prompts = self._user_prompts()
        duplicate = any(
            prompt["content"] == content and prompt["id"] != self._editing_id
            for prompt in prompts)
        if duplicate:
            self.actions.show_toast("That prompt is already saved.")
            return
        if self._editing_id is None and len(prompts) >= MAX_PROMPT_LIBRARY:
            self.actions.show_toast(
                f"Prompt library is full ({MAX_PROMPT_LIBRARY}). "
                "Delete a prompt first.")
            return
        if self._editing_id is None:
            prompts.insert(0, {
                "id": str(uuid.uuid4()),
                "name": name,
                "category": USER_CATEGORY,
                "content": content,
            })
            message = "Prompt saved."
        else:
            editing, self._editing_id = self._editing_id, None
            for prompt in prompts:
                if prompt["id"] == editing:
                    prompt["name"] = name
                    prompt["content"] = content
                    break
            else:
                prompts.insert(0, {
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "category": USER_CATEGORY,
                    "content": content,
                })
            message = "Prompt updated."
        self._set_user_prompts(prompts)
        self._reset_form()
        self._render_prompts()
        self.actions.show_toast(message)

    def _begin_edit(self, prompt):
        self._show_add_form()
        self._editing_id = prompt.get("id")
        self.prompt_form_title.setText("Edit prompt")
        self.prompt_name.setText(str(prompt.get("name") or ""))
        self.prompt_editor.setPlainText(str(prompt.get("content") or ""))
        self.prompt_save_button.setText("Save changes")
        self.prompt_save_button.setIcon(icon("check", theme_color("accent_text"), 14))
        self.prompt_name.setFocus()
        self.prompt_name.selectAll()

    def _cancel_edit(self):
        self._reset_form()

    def _reset_form(self, *, focus=True):
        self._editing_id = None
        self.prompt_form_title.setText("Add a prompt")
        self.prompt_name.clear()
        self.prompt_editor.clear()
        self.prompt_save_button.setText("Add prompt")
        self.prompt_save_button.setIcon(icon("plus", theme_color("accent_text"), 14))
        if self.prompt_form is not None:
            self.prompt_form.hide()
        if self.prompt_new_button is not None:
            self.prompt_new_button.show()
        if focus and self.prompt_search is not None:
            self.prompt_search.setFocus()

    def _delete_prompt(self, prompt_id):
        if not prompt_id:
            return
        prompts = self._user_prompts()
        index = next(
            (position for position, prompt in enumerate(prompts)
             if prompt.get("id") == prompt_id),
            None)
        if index is None:
            return
        removed = dict(prompts[index])
        del prompts[index]
        self._set_user_prompts(prompts)
        if self._editing_id == prompt_id:
            self._reset_form()
        self._render_prompts()
        self.actions.show_toast(
            "Prompt deleted.", "Undo",
            lambda: self._restore_deleted_prompt(removed, index))

    def _restore_deleted_prompt(self, prompt, index):
        prompts = self._user_prompts()
        prompt_id = prompt.get("id")
        if any(item.get("id") == prompt_id for item in prompts):
            return
        position = min(max(0, int(index)), len(prompts))
        prompts.insert(position, dict(prompt))
        self._set_user_prompts(prompts)
        self._render_prompts()
        self.actions.show_toast("Prompt restored.")

    def _restore_starter_prompts(self):
        prompts = self._user_prompts()
        known_ids = {prompt.get("id") for prompt in prompts}
        known_content = {prompt.get("content") for prompt in prompts}
        missing = [
            starter for starter in STARTER_PROMPTS
            if starter["id"] not in known_ids
            and starter["content"] not in known_content
        ]
        if not missing:
            self.actions.show_toast("All starter prompts are already in your library.")
            return
        restored = [
            {
                "id": str(starter["id"]),
                "name": str(starter["name"]),
                "category": str(starter["category"]),
                "content": str(starter["content"]),
            }
            for starter in missing
        ]
        self._set_user_prompts(restored + prompts)
        self._render_prompts()
        count = len(restored)
        self.actions.show_toast(
            f"Restored {count} starter prompt{'s' if count != 1 else ''}.")

    def _reset_to_starter_prompts(self):
        previous = [dict(prompt) for prompt in self._user_prompts()]
        starters = [
            {
                "id": str(starter["id"]),
                "name": str(starter["name"]),
                "category": str(starter["category"]),
                "content": str(starter["content"]),
            }
            for starter in STARTER_PROMPTS
        ]
        self._set_user_prompts(starters)
        if self._editing_id is not None:
            self._reset_form()
        self._render_prompts()
        self.actions.show_toast(
            "Prompts reset to starters.", "Undo",
            lambda: self._restore_library(previous))

    def _restore_library(self, prompts):
        self._set_user_prompts([dict(prompt) for prompt in prompts])
        self._render_prompts()
        self.actions.show_toast("Prompt library restored.")

    def _use_prompt(self, text, mode="insert"):
        text = str(text).strip()
        if not text:
            return
        use = getattr(self.actions, "use_prompt", None)
        if callable(use):
            use(text, mode)
        else:
            self._copy_prompt(text)

    def _copy_prompt(self, text, button=None):
        text = str(text).strip()
        if not text:
            return
        self.actions.copy_text(text, "Prompt copied.")
        if isinstance(button, CopyGlyphButton):
            button.flash()

    def _apply_theme(self):
        if self._prompt_sections_layout is None:
            return
        if self.prompt_new_button is not None:
            self.prompt_new_button.setIcon(
                icon("plus", theme_color("accent_text"), 14))
        if self.prompt_library_menu_button is not None:
            self.prompt_library_menu_button.refresh_theme()
        if self.prompt_restore_action is not None:
            self.prompt_restore_action.setIcon(
                icon("refresh", theme_color("text_muted"), 14))
        self.prompt_save_button.setIcon(
            icon("check" if self._editing_id else "plus",
                 theme_color("accent_text"), 14))
        self._render_prompts()

    def make_prompts_page(self, *args, **kwargs):
        """Public feature API for make prompts page."""
        return self._make_prompts_page(*args, **kwargs)
