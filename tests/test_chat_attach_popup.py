"""Composer popups anchor above their buttons and use rounded windows."""

from typing import ClassVar

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QFrame, QPushButton, QWidget

from skynet.ui.chat import composer as composer_module
from skynet.ui.chat.adapters import HostComposerSurface
from skynet.ui.chat.composer import ComposerFeature


class _ChatPage(QWidget):
    def __init__(self):
        super().__init__()
        self.resize(800, 600)
        self.context_button = QPushButton(self)
        self.context_button.setGeometry(120, 400, 32, 32)
        self.context_button.show()


class _PromptsSurface:
    def __init__(self, host):
        self.widget = host
        self.saved_prompts_popup = None
        self.saved_prompts_scroll = None
        self.saved_prompts_body = None
        self.saved_prompt_entry = None
        self.saved_prompts_button = QPushButton(host)
        self.saved_prompts_button.setGeometry(200, 400, 32, 32)
        self.saved_prompts_button.show()

    def screen(self):
        return self.widget.screen()


def test_attach_popup_opens_above_the_attach_button(qtbot):
    host = _ChatPage()
    qtbot.addWidget(host)
    host.chat_page_feature = host
    host.active_chat_id = "chat-1"
    host.show()
    qtbot.wait(10)

    feature = ComposerFeature(
        HostComposerSurface(host),
        settings={"saved_prompts": [], "saved_prompts_seeded": True})
    feature._choose_context_files()

    surfaces = [
        widget for widget in host.findChildren(QFrame)
        if widget.objectName() == "savedPromptsPopup"
    ]
    assert surfaces
    popup = surfaces[-1].window()
    qtbot.addWidget(popup)
    assert popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    anchor = host.context_button.mapToGlobal(QPoint(0, 0))
    assert popup.y() + popup.height() <= anchor.y()


def test_prompts_popup_uses_the_same_rounded_window(qtbot):
    host = _ChatPage()
    qtbot.addWidget(host)
    host.show()
    qtbot.wait(10)

    surface = _PromptsSurface(host)
    feature = ComposerFeature(
        surface, settings={"saved_prompts": ["Continue"],
                           "saved_prompts_seeded": True})
    feature._toggle_saved_prompts()

    popup = surface.saved_prompts_popup
    qtbot.addWidget(popup)
    assert popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert popup.findChild(QFrame, "savedPromptsPopup") is not None
    anchor = surface.saved_prompts_button.mapToGlobal(QPoint(0, 0))
    assert popup.y() + popup.height() <= anchor.y()


class _DialogSurface:
    def __init__(self):
        self.widget = QWidget()
        self.active_chat_id = "chat-1"
        self.updated = 0

    def update_chat_status(self):
        self.updated += 1


def test_attach_action_uses_the_context_dialog(qtbot, monkeypatch):
    created = []

    class FakeContextDialog:
        accepted: ClassVar[bool] = True
        next_files: ClassVar[list[dict]] = []

        def __init__(self, root, files, parent=None):
            self.root = root
            self.initial_files = [dict(file) for file in files]
            self.files = [dict(file) for file in self.next_files]
            self.parent = parent
            self.deleted = False
            created.append(self)

        def exec(self):
            return (
                QDialog.DialogCode.Accepted
                if self.accepted else QDialog.DialogCode.Rejected
            )

        def deleteLater(self):
            self.deleted = True

    monkeypatch.setattr(composer_module, "ContextDialog", FakeContextDialog)
    surface = _DialogSurface()
    qtbot.addWidget(surface.widget)
    drafts = {"chat-1": [{"path": "old.py", "content": "old"}]}
    saved = []
    toasts = []
    feature = ComposerFeature(
        surface,
        settings={"saved_prompts_seeded": True},
        context_drafts=drafts,
        current_project_root=lambda: "/project",
        save=lambda: saved.append(True),
        show_toast=toasts.append,
    )

    FakeContextDialog.next_files = [{"path": "new.py", "content": "new"}]
    feature._pick_context_files()

    dialog = created[0]
    assert dialog.root == "/project"
    assert dialog.initial_files == [{"path": "old.py", "content": "old"}]
    assert dialog.parent is surface.widget
    assert dialog.deleted is True
    assert feature.context_drafts["chat-1"] == [{"path": "new.py", "content": "new"}]
    assert saved == [True]
    assert toasts[-1] == "Attached 1 file to the next message."
    assert surface.updated == 1

    FakeContextDialog.accepted = False
    FakeContextDialog.next_files = []
    feature.context_drafts["chat-1"] = [{"path": "unchanged.py", "content": "x"}]
    feature._pick_context_files()
    assert feature.context_drafts["chat-1"] == [{"path": "unchanged.py", "content": "x"}]
