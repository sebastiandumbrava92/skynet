"""Responsive collapse behavior for the chat side rails."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget

from skynet.chat.subagent import ChatSubagentMixin
from skynet.platform.constants import SUBAGENT_RAIL_WIDTH
from skynet.ui.chat.subagent import SubagentOverlay


def _child(session_id="sub-1", status="running"):
    return {
        "id": session_id,
        "title": "Child session",
        "status": status,
    }


class _RoomRail(ChatSubagentMixin):
    def __init__(self, host):
        self.host = host
        self.settings = {"chat_show_turn_minimap": True}


def test_subagent_rail_leaves_room_for_the_turn_minimap():
    area = SimpleNamespace(width=lambda: 1556)
    scroll = SimpleNamespace(
        verticalScrollBar=lambda: SimpleNamespace(width=lambda: 7))
    host = SimpleNamespace(
        width=lambda: 1556,
        chat_page_feature=SimpleNamespace(
            chat_area=area,
            chat_scroll=scroll,
            turn_minimap=SimpleNamespace(
                surface_enabled=lambda: True,
                reserved_width=lambda: 34),
        ),
    )
    rail = _RoomRail(host)

    # The expanded rail and minimap both sit to the right of the centered
    # reading column; this width fits only one of them.
    assert not rail._rail_has_room(SUBAGENT_RAIL_WIDTH)

    area.width = lambda: 1600
    host.width = lambda: 1600
    assert rail._rail_has_room(SUBAGENT_RAIL_WIDTH)


def test_subagent_rail_collapses_and_returns_with_available_room(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(1600, 800)
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())
    assert not overlay._collapsed

    overlay.set_rail_room(False)
    assert overlay._collapsed
    assert overlay.stack_header.isHidden()
    # The collapsed lane keeps its count pill (and state) available.
    assert not overlay.pill.isHidden()

    overlay.set_rail_room(True)
    assert not overlay._collapsed


def test_subagent_rail_manual_choice_wins_over_resize(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(1600, 800)
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())

    overlay._user_hide_stack()
    overlay.set_rail_room(True)
    assert overlay._collapsed

    overlay._user_show_cards()
    overlay.set_rail_room(False)
    assert not overlay._collapsed


def test_subagent_rail_starts_collapsed_without_room(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    overlay.set_rail_room(False)
    overlay.upsert_child(_child())
    assert overlay._collapsed


def test_subagent_rail_scrolls_when_cards_outgrow_the_viewport(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(500, 320)
    host.show()
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    for index in range(12):
        overlay.upsert_child(_child(f"sub-{index}"))

    bar = overlay.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0)
    assert overlay.scroll.verticalScrollBarPolicy() == (
        Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    assert overlay.stack.height() > overlay.scroll.viewport().height()


def test_expanded_subagent_card_can_scroll_to_its_interrupt_button(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(500, 320)
    host.show()
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    for index in range(12):
        overlay.upsert_child(_child(f"sub-{index}"))
    overlay.show_child("sub-2")

    bar = overlay.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0)
    assert not overlay.panel.interrupt_button.isHidden()

    qtbot.wait(50)
    overlay.scroll.ensureWidgetVisible(overlay.panel.interrupt_button)
    qtbot.wait(20)
    top = overlay.panel.interrupt_button.mapTo(
        overlay.scroll.viewport(), QPoint(0, 0)).y()
    viewport_height = overlay.scroll.viewport().height()
    assert 0 <= top < viewport_height


@pytest.mark.slow
def test_turn_minimap_returns_when_a_subagent_started_while_chat_was_hidden(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1400, 900)
    window.show()
    qtbot.wait(50)
    window.shell_feature._navigate("Chat")
    qtbot.wait(50)
    overlay = window.chat_page_feature.subagent_overlay
    minimap = window.chat_page_feature.turn_minimap
    assert minimap.isVisible()

    window.shell_feature._navigate("Dashboard")
    qtbot.wait(20)
    overlay.upsert_child(_child())
    window.chat_runtime_feature._resize_subagent_overlay()
    minimap.reposition()
    qtbot.wait(100)

    window.shell_feature._navigate("Chat")
    qtbot.wait(100)

    # The rail yielded to the minimap instead of reopening over it, and the
    # collapsed count pill no longer hides the minimap.
    assert overlay._collapsed
    assert not overlay.pill.isHidden()
    assert minimap.isVisible()

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
