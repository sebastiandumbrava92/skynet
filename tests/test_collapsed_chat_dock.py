"""Collapsed sidebar conversation dock behavior."""

from __future__ import annotations

import time
from itertools import pairwise

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from skynet.ui.shared.theme import (
    presentation_style,
    set_presentation_style,
)
from skynet.ui.shared.widgets.chat_dock import (
    ORBIT_ARC_FRACTION,
    ORBIT_FOCUS_ARC_FRACTION,
    ChatDock,
    collapsed_tile_size,
    entry_tooltip,
    monogram_text,
)


def _entry(index, *, pinned=False, active=False, **extra):
    entry = {
        "id": f"chat-{index}",
        "title": f"Conversation {index}",
        "meta": "project · model",
        "time": "now",
        "status": "",
        "status_kind": "",
        "busy": False,
        "unread": False,
        "pinned": pinned,
        "active": active,
        "interacted": True,
        "mirror": False,
        "tooltip": "",
        "accessible": "",
    }
    entry.update(extra)
    return entry


def _entries(count, *, pinned=0):
    return [
        _entry(index, pinned=index < pinned, active=index == 0)
        for index in range(count)
    ]


@pytest.fixture
def restore_style():
    original = presentation_style()
    yield
    set_presentation_style(original)


def test_monogram_rules_and_tooltip():
    assert monogram_text("Fix login bug") == "FL"
    assert monogram_text("Auth") == "AU"
    assert monogram_text("New chat") == ""
    assert monogram_text("修复登录") == "修复"
    assert monogram_text("e\u0301clair test") == "ÉT"

    tooltip = entry_tooltip({
        "title": "Auth flow",
        "status": "Needs attention",
        "pinned": True,
        "meta": "skynet · model",
        "time": "2h",
    })
    assert tooltip.splitlines() == [
        "Auth flow",
        "Needs attention · Pinned",
        "skynet · model",
        "Last active 2h",
    ]


def test_dock_orders_pinned_first_caps_to_height_and_reports_overflow(
        qtbot, restore_style):
    set_presentation_style("classic")
    dock = ChatDock()
    qtbot.addWidget(dock)
    dock.resize(42, 180)
    dock.set_collapsed(True)
    entries = _entries(12, pinned=2)
    entries.insert(2, _entry(99, pinned=True))
    dock.set_entries(entries, len(entries))
    dock.show()
    qtbot.wait(20)

    visible = dock.visible_chat_ids()
    assert 0 < len(visible) < len(entries)
    assert visible == [entry["id"] for entry in entries[:len(visible)]]
    assert dock.overflow_count() == len(entries) - len(visible)
    assert {tile.width() for tile in dock.visible_tiles()} == {
        collapsed_tile_size()}
    for tile in dock.visible_tiles():
        assert tile.y() >= 0
        assert tile.y() + tile.height() <= dock.height()


def test_tile_click_keyboard_and_context_signals(qtbot, restore_style):
    set_presentation_style("classic")
    dock = ChatDock()
    qtbot.addWidget(dock)
    dock.resize(42, 260)
    dock.set_collapsed(True)
    entries = _entries(3, pinned=1)
    dock.set_entries(entries, len(entries))
    dock.show()
    qtbot.wait(20)
    tiles = dock.visible_tiles()
    assert len(tiles) == 3

    selected = QSignalSpy(dock.chat_selected)
    QTest.mouseClick(tiles[0], Qt.MouseButton.LeftButton)
    assert selected.count() == 1
    assert selected.at(0)[0] == "chat-0"

    tiles[0].setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(tiles[0], Qt.Key.Key_Down)
    assert QApplication.focusWidget() is tiles[1]
    QTest.keyClick(tiles[1], Qt.Key.Key_Return)
    assert selected.count() == 2
    assert selected.at(1)[0] == "chat-1"

    contexts = QSignalSpy(dock.context_requested)
    QTest.keyClick(tiles[1], Qt.Key.Key_Menu)
    assert contexts.count() == 1
    assert contexts.at(0)[0] == "chat-1"

    # Hiding the focused conversation moves focus to the next tile.
    dock.set_entries([entries[0], entries[2]], 2)
    qtbot.wait(10)
    assert QApplication.focusWidget() is dock.visible_tiles()[1]


def test_tile_status_and_visibility(qtbot, restore_style):
    set_presentation_style("classic")
    dock = ChatDock()
    qtbot.addWidget(dock)
    dock.resize(42, 200)
    dock.set_collapsed(True)
    dock.set_entries([
        _entry(0, busy=True, status="Running", status_kind="active"),
        _entry(1, status="Needs answer", status_kind="attention"),
        _entry(2, unread=True),
    ], 3)
    dock.show()
    qtbot.wait(20)
    tiles = dock.visible_tiles()
    assert tiles[0].busy_active
    assert tiles[0]._busy_timer.isActive()
    phase = tiles[0]._busy_phase
    qtbot.wait(110)
    assert tiles[0]._busy_phase != phase
    assert not tiles[1].busy_active
    assert not tiles[1]._busy_timer.isActive()
    assert tiles[1].status_kind == "attention"

    dock.set_entries([], 0)
    assert dock.isVisible()
    assert dock.visible_tiles() == []
    dock.set_entries([_entry(3)], 1)
    assert dock.isVisible()
    dock.set_collapsed(False)
    assert not dock.isVisible()


def test_focus_on_working_tile_keeps_the_orbit_running(
        qtbot, restore_style):
    set_presentation_style("classic")
    dock = ChatDock()
    qtbot.addWidget(dock)
    dock.resize(42, 200)
    dock.set_collapsed(True)
    dock.set_entries([
        _entry(0, active=False, busy=True, status="Running",
               status_kind="active"),
    ], 1)
    dock.show()
    qtbot.wait(20)
    tile = dock.visible_tiles()[0]
    phase = tile._busy_phase
    assert tile._orbit_arc_fraction() == ORBIT_ARC_FRACTION
    tile.setFocus(Qt.FocusReason.TabFocusReason)
    assert tile.hasFocus()
    assert tile._focus_visible
    assert tile.busy_active
    assert tile._busy_timer.isActive()
    qtbot.wait(110)
    assert tile._busy_phase != phase
    # The orbit grows toward the glyph spinner's 255-degree sweep instead of
    # jumping, then settles at that exact arc length.
    assert ORBIT_ARC_FRACTION < tile._orbit_arc_fraction() < ORBIT_FOCUS_ARC_FRACTION
    qtbot.wait(140)
    assert tile._orbit_arc_fraction() == pytest.approx(ORBIT_FOCUS_ARC_FRACTION)
    assert ORBIT_FOCUS_ARC_FRACTION == 255 / 360
    assert not tile.grab().isNull()


def test_dock_ignores_recents_without_session_interaction(qtbot, restore_style):
    set_presentation_style("classic")
    dock = ChatDock()
    qtbot.addWidget(dock)
    dock.resize(42, 260)
    dock.set_collapsed(True)
    entries = [
        _entry(0, pinned=True, interacted=False),
        _entry(1, interacted=True),
        _entry(2, interacted=False),
        _entry(3, interacted=True),
    ]
    dock.set_entries(entries, len(entries))
    dock.show()
    qtbot.wait(20)
    assert dock.visible_chat_ids() == ["chat-1", "chat-3"]
    assert dock.overflow_count() == 0

    selected = QSignalSpy(dock.chat_selected)
    QTest.mouseClick(dock.visible_tiles()[0], Qt.MouseButton.LeftButton)
    assert selected.at(0)[0] == "chat-1"


@pytest.mark.slow
def test_empty_collapsed_sidebar_keeps_controls_packed_and_aligned(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1100, 640)
    window.show()
    qtbot.wait(30)
    try:
        shell = window.shell_feature
        shell._set_sidebar_collapsed(True, animate=False, save=False)
        qtbot.wait(20)
        dock = shell.sidebar_chat_dock
        assert dock.isVisible()
        assert dock.visible_tiles() == []

        nav_buttons = [shell.nav_buttons[name] for name in
                       ("Dashboard", "Prompts", "History", "Settings")]
        for first, second in pairwise(nav_buttons):
            gap = second.geometry().top() - first.geometry().bottom() - 1
            assert gap <= 8

        recents = shell.sidebar_recents_rail
        new_chat = shell.sidebar_new_chat_button
        assert recents.width() == new_chat.width()
        assert recents.geometry().left() == new_chat.geometry().left()
        assert abs(recents.geometry().center().x()
                   - shell.sidebar.rect().center().x()) <= 1
    finally:
        window._quit_requested = True
        window.close()


@pytest.mark.slow
def test_collapsed_sidebar_shows_dock_and_overflow_badge(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1100, 620)
    window.show()
    qtbot.wait(30)
    try:
        now = time.time()
        window.recents.clear()
        for index in range(10):
            chat_id = f"dock-chat-{index}"
            window.chats.append({
                "id": chat_id,
                "title": f"Dock conversation {index}",
                "messages": [],
                "updated": now - index,
                "last_user_submission": now - index,
                "model": "test-model",
            })
            window.recents.mark_active(chat_id)
        window.recents.pin("dock-chat-9")
        window.recents.pin("dock-chat-1")
        window.active_chat_id = "dock-chat-0"
        # Only these conversations have been opened or messaged this session.
        interacted = {f"dock-chat-{index}" for index in range(5)}
        window.session_chat_ids.update(interacted)
        shell = window.shell_feature
        shell.actions.render_sidebar_recent()

        shell._set_sidebar_collapsed(True, animate=False, save=False)
        qtbot.wait(30)
        dock = shell.sidebar_chat_dock
        assert dock.isVisible()
        visible = dock.visible_chat_ids()
        assert visible
        assert visible[0] == "dock-chat-1"
        assert set(visible) <= interacted
        assert "dock-chat-9" not in visible
        assert dock.overflow_count() == len(interacted) - len(visible)
        # The expanded Recents panel still owns the full list.
        panel_ids = [entry["id"] for entry in shell.sidebar_recent_panel.entries()]
        assert "dock-chat-9" in panel_ids

        badge = shell.sidebar_recents_badge
        if dock.overflow_count():
            assert badge.isVisible()
            assert badge.text() == f"+{dock.overflow_count()}"
            assert "more in the full list" in shell.sidebar_recents_rail.toolTip()

        selected = QSignalSpy(dock.chat_selected)
        QTest.mouseClick(dock.visible_tiles()[0], Qt.MouseButton.LeftButton)
        assert selected.count() == 1
        assert selected.at(0)[0] == "dock-chat-1"

        shell._set_sidebar_collapsed(False, animate=False, save=False)
        qtbot.wait(20)
        assert not dock.isVisible()
        assert shell.sidebar_recent_panel.isVisible()
        assert not shell.sidebar_recents_rail.isVisible()
    finally:
        window._quit_requested = True
        window.close()
