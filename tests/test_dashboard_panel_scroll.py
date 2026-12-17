"""The conversation panel keeps its scroll position visible on the Dashboard."""

import time

from PySide6.QtCore import Qt


def test_dashboard_conversations_scroll_inside_the_panel(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    now = time.time()
    for index in range(8):
        chat_id = f'chat-{index}'
        window.chats.append({
            'id': chat_id,
            'title': f'Conversation {index + 1}',
            'messages': [],
            'updated': now - index * 60,
            'model': 'test-model',
            'connection_id': 'p1',
            'connection_name': 'Local',
        })
        window.session_chat_ids.add(chat_id)
    window.product_feature.render_dashboard_chats(force=True)
    window.show()
    qtbot.wait(20)

    rows = window.dashboard_feature.dashboard_chat_list
    assert rows.count() == 8
    assert rows.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert rows.verticalScrollBar().maximum() > 0
    assert rows.verticalScrollBar().isVisible()

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
