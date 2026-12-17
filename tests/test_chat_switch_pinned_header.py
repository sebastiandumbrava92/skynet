"""The pinned ghost survives switching away from and back to a conversation."""

from __future__ import annotations

import time

import pytest
from PySide6.QtCore import QPoint


def _execution_steps(count=24):
    now = time.time()
    steps = []
    for index in range(count):
        steps.append({
            "kind": "thinking",
            "text": f"reasoning step {index}",
            "started": now - 120 + index,
            "finished": now - 119 + index,
        })
        steps.append({
            "kind": "tools",
            "events": [{
                "id": f"read-{index}",
                "kind": "read",
                "name": "read_file",
                "state": "completed",
                "started": now - 120 + index,
                "finished": now - 119 + index,
                "arguments": {"path": f"file{index}.py"},
                "metadata": {"path": f"file{index}.py"},
            }],
            "started": now - 120 + index,
            "finished": now - 119 + index,
        })
    return steps


def _add_chat(window, chat_id, title):
    now = time.time()
    window.chats.append({
        "id": chat_id,
        "title": title,
        "messages": [
            {"role": "user", "content": f"work for {title}", "created": now},
            {
                "role": "assistant",
                "content": "done\n\n" + ("tail paragraph. " * 200),
                "created": now + 1,
                "execution_steps": _execution_steps(),
            },
        ],
        "updated": now + 1,
        "model": "test-model",
        "connection_id": "p1",
        "connection_name": "Local",
    })
    window.session_chat_ids.add(chat_id)


def _settle(page, qtbot):
    qtbot.waitUntil(lambda: not page._deferred_render_queue, timeout=5000)
    qtbot.wait(100)


def _scroll_into_ghost(page, group, *, past_body):
    bar = page.chat_scroll.verticalScrollBar()
    viewport = page.chat_scroll.viewport()
    top = group.mapTo(viewport, QPoint(0, 0)).y()
    offset = group.height() + 40 if past_body else 60
    bar.setValue(min(bar.maximum(), max(0, bar.value() + top + offset)))


@pytest.mark.parametrize("past_body", [False, True])
@pytest.mark.parametrize("cache_size", [0, 3])
@pytest.mark.slow
def test_pinned_ghost_survives_a_chat_round_trip(qtbot, profile_home,
                                                 past_body, cache_size):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.wait(50)
    try:
        window.settings["chat_view_cache_size"] = cache_size
        window.settings["chat_collapse_work"] = False
        window.settings["chat_summarize_actions"] = True
        window.settings["chat_summarize_include_thinking"] = True
        window.settings["chat_hide_thinking"] = False
        window.settings["chat_hide_tool_calls"] = False
        _add_chat(window, "chat-a", "Chat A")
        _add_chat(window, "chat-b", "Chat B")

        page = window.chat_page_feature
        page._open_recent_chat("chat-a")
        _settle(page, qtbot)

        group = page._message_frames[1]._live_trace.rows[0][1]
        group.toggle.setChecked(True)
        qtbot.wait(100)
        _scroll_into_ghost(page, group, past_body=past_body)
        qtbot.wait(50)
        page._update_pinned_header()
        assert page.pinned_header.isVisible()

        page._open_recent_chat("chat-b")
        _settle(page, qtbot)
        # Stay long enough for the old row to miss several times; another
        # chat's transcript must not retire the expansion anchor.
        for _ in range(12):
            page._update_pinned_header()
        qtbot.waitUntil(
            lambda: not page.pinned_header.isVisible(), timeout=1000)
        assert page._pinned_anchor_key[0] == "chat-a"

        page._open_recent_chat("chat-a")
        _settle(page, qtbot)

        group = page._message_frames[1]._live_trace.rows[0][1]
        assert group.toggle.isChecked()
        page._update_pinned_header()
        assert page.pinned_header.isVisible()
        assert page.pinned_header.row is group
    finally:
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
