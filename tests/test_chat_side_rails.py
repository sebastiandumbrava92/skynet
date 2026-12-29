"""Responsive collapse behavior for the chat side rails."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget

from skynet.chat.subagent import ChatSubagentMixin
from skynet.platform.constants import SIDE_RAIL_INSET, SUBAGENT_RAIL_WIDTH
from skynet.ui.chat.subagent import SubagentOverlay, SubagentPanel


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


def test_rail_has_room_ignores_hidden_scrollbar_width():
    area = SimpleNamespace(width=lambda: 1568)
    scroll = SimpleNamespace(
        verticalScrollBar=lambda: SimpleNamespace(
            isVisible=lambda: False,
            width=lambda: 100,
        ))
    host = SimpleNamespace(
        width=lambda: 1568,
        chat_page_feature=SimpleNamespace(
            chat_area=area,
            chat_scroll=scroll,
            turn_minimap=SimpleNamespace(
                surface_enabled=lambda: True,
                reserved_width=lambda: 34),
        ),
    )
    rail = _RoomRail(host)

    # The hidden scrollbar's stale 100px geometry must not consume rail room.
    assert rail._rail_has_room(SUBAGENT_RAIL_WIDTH)


def test_subagent_rail_stays_right_anchored_with_hidden_scrollbar(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(604, 650)
    scrollbar = SimpleNamespace(isVisible=lambda: False, width=lambda: 100)
    overlay = SubagentOverlay(host, scrollbar=scrollbar)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())
    overlay.show_cards()
    overlay.reposition()

    assert overlay.x() == host.width() - overlay.width() - SIDE_RAIL_INSET


def test_subagent_rail_reserves_visible_scrollbar(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(604, 650)
    scrollbar = SimpleNamespace(isVisible=lambda: True, width=lambda: 7)
    overlay = SubagentOverlay(host, scrollbar=scrollbar)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())
    overlay.show_cards()
    overlay.reposition()

    assert overlay.x() == host.width() - overlay.width() - 11 - SIDE_RAIL_INSET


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


def test_collapsed_subagent_rail_fits_permission_toast(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(1600, 800)
    host.show()
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    child = _child(status="running")
    overlay.upsert_child(child)
    overlay.hide_stack()
    assert overlay.toast.isHidden()

    waiting = dict(child, status="waiting_for_approval")
    overlay.upsert_child(waiting)
    overlay.notify_attention(waiting)
    qtbot.wait(20)

    assert overlay.toast.isVisible()
    assert overlay.toast.height() >= overlay.toast.heightForWidth(
        overlay.toast.width())
    assert overlay.height() >= (
        overlay.pill.height() + overlay.toast.height())
    overlay.toast.dismiss()


def test_subagent_permission_toast_shows_even_when_rail_is_hidden(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(1600, 800)
    host.show()
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)
    assert not overlay.isVisible()

    overlay.notify_attention({
        "id": "sub-1",
        "title": "Child session",
        "status": "waiting_for_approval",
    })
    qtbot.wait(20)

    assert overlay.isVisible()
    assert overlay.shell.isHidden()
    assert overlay.toast.isVisible()
    assert overlay.toast.height() >= overlay.toast.heightForWidth(
        overlay.toast.width())
    overlay.toast.dismiss()


def test_subagent_rail_repositions_when_shown_with_scrollbar(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(604, 650)
    visible = {"value": False}
    scrollbar = SimpleNamespace(
        isVisible=lambda: visible["value"],
        width=lambda: 7,
        installEventFilter=lambda _watched: None,
    )
    overlay = SubagentOverlay(host, scrollbar=scrollbar)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())
    overlay.show_cards()
    overlay.reposition()
    assert overlay.x() == host.width() - overlay.width() - SIDE_RAIL_INSET

    # The chat page was hidden when the overlay first positioned itself; its
    # scrollbar is only visible once the page is shown again.
    visible["value"] = True
    host.show()
    qtbot.wait(20)

    assert overlay.x() == host.width() - overlay.width() - 11 - SIDE_RAIL_INSET


def test_subagent_rail_repositions_when_scrollbar_appears(qtbot):
    from PySide6.QtWidgets import QScrollArea

    host = QWidget()
    qtbot.addWidget(host)
    host.resize(604, 650)
    host.show()
    scroll = QScrollArea(host)
    scroll.setGeometry(0, 0, 604, 650)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(QWidget())
    scroll.show()
    overlay = SubagentOverlay(host, scrollbar=scroll.verticalScrollBar())
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child())
    overlay.show_cards()
    overlay.reposition()
    assert overlay.x() == host.width() - overlay.width() - SIDE_RAIL_INSET

    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    bar_width = scroll.verticalScrollBar().width()
    qtbot.waitUntil(
        lambda: overlay.x() == host.width() - overlay.width() - bar_width - 4
        - SIDE_RAIL_INSET,
        timeout=1000,
    )


def test_dismissed_subagent_reappears_when_it_becomes_active(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(1600, 800)
    overlay = SubagentOverlay(host)
    qtbot.addWidget(overlay)

    overlay.upsert_child(_child("sub-1", "completed"))
    overlay.remove_child("sub-1")
    assert "sub-1" not in overlay._cards

    overlay.upsert_child(_child("sub-1", "running"))
    assert "sub-1" in overlay._cards
    assert "sub-1" in overlay._states


def _streaming_thinking_state(text, session_id="sub-1"):
    return {
        "id": session_id,
        "status": "running",
        "steps": [{
            "kind": "thinking",
            "text": text,
            "started": 0.0,
            "finished": None,
        }],
    }


def test_subagent_panel_scroll_up_wins_over_queued_stream_follow(qtbot):
    panel = SubagentPanel(settings={"chat_hide_thinking": False})
    panel.resize(400, 300)
    qtbot.addWidget(panel)
    panel.show()

    text = "\n".join(f"Reasoning line {index}" for index in range(80))
    panel.set_state(_streaming_thinking_state(text))
    bar = panel.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 4)
    qtbot.waitUntil(lambda: bar.value() == bar.maximum())
    assert panel._follow

    # Streaming queues a follow scroll for the next event-loop turn. A reader
    # scrolling up before that turn must keep their position and stop following.
    panel.set_state(_streaming_thinking_state(text + "\nmore reasoning"))
    bar.setValue(0)
    qtbot.wait(20)

    assert not panel._follow
    assert bar.value() == 0


def test_subagent_panel_stays_unfollowed_while_thinking_streams(qtbot):
    panel = SubagentPanel(settings={"chat_hide_thinking": False})
    panel.resize(400, 300)
    qtbot.addWidget(panel)
    panel.show()

    text = "\n".join(f"Reasoning line {index}" for index in range(80))
    panel.set_state(_streaming_thinking_state(text))
    bar = panel.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 4)
    qtbot.waitUntil(lambda: bar.value() == bar.maximum())

    bar.setValue(10)
    assert not panel._follow
    for index in range(3):
        panel.set_state(_streaming_thinking_state(
            text + f"\nstreamed chunk {index}"))
        qtbot.wait(20)
        assert bar.value() == 10


def test_subagent_panel_follows_new_child_transcript(qtbot):
    panel = SubagentPanel()
    qtbot.addWidget(panel)
    panel.set_state({
        "id": "sub-1",
        "status": "running",
        "content": "first child",
    })
    panel._follow = False
    panel.set_state({
        "id": "sub-1",
        "status": "running",
        "content": "first child more",
    })
    assert not panel._follow

    panel.set_state({
        "id": "sub-2",
        "status": "running",
        "content": "second child",
    })
    assert panel._follow
