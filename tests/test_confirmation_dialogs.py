"""Themed confirmation prompts keep the old accept/reject contract."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from skynet.ui.shared.widgets import dialogs


def _click(box, object_name):
    for button in box.buttons():
        if button.objectName() == object_name:
            button.click()
            return
    raise AssertionError(f"missing {object_name!r} button")


def test_confirm_action_uses_themed_buttons(qapp, monkeypatch):
    seen = {}

    def fake_exec(box):
        seen["object_name"] = box.objectName()
        seen["has_icon"] = not box.iconPixmap().isNull()
        seen["buttons"] = {
            (button.objectName(), button.text()) for button in box.buttons()
        }
        _click(box, "danger")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    assert dialogs.confirm_action(
        None, "Delete?", "This cannot be undone.", tone="danger", icon_name="trash"
    )
    assert seen["object_name"] == "confirmDialog"
    assert seen["has_icon"]
    assert seen["buttons"] == {("danger", "Yes"), ("quiet", "No")}


def test_confirm_action_installs_the_shared_window_chrome(qapp, monkeypatch):
    from PySide6.QtCore import Qt

    seen = {}

    def fake_exec(box):
        chrome = getattr(box, "_window_chrome", None)
        seen["chrome"] = chrome
        seen["frameless"] = bool(
            box.windowFlags() & Qt.WindowType.FramelessWindowHint
        )
        seen["title"] = chrome.title_bar._title._full if chrome else None
        seen["top_margin"] = box.layout().contentsMargins().top()
        _click(box, "primary")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    assert dialogs.confirm_action(None, "Continue?", "Proceed with this action?")
    assert seen["chrome"] is not None
    assert seen["frameless"]
    assert seen["title"] == "Continue?"
    assert seen["top_margin"] >= 38


def test_confirm_action_rejects_on_cancel(qapp, monkeypatch):
    def fake_exec(box):
        _click(box, "quiet")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    assert not dialogs.confirm_action(None, "Cancel?", "Cancel this action?")


def test_confirm_secure_delete_honors_the_checkbox(qapp, monkeypatch):
    def fake_exec(box):
        box.checkBox().setChecked(True)
        _click(box, "danger")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    assert dialogs.confirm_secure_delete(None, "Delete?", "Delete everything?") == (
        True,
        True,
    )


def test_confirm_secure_delete_ignores_the_checkbox_when_cancelled(qapp, monkeypatch):
    def fake_exec(box):
        box.checkBox().setChecked(True)
        _click(box, "quiet")
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)

    assert dialogs.confirm_secure_delete(None, "Delete?", "Delete everything?") == (
        False,
        False,
    )
