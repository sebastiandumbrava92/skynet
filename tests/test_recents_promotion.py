"""Recents ordering changes on prompts, not on selection."""

import time

from skynet.storage import RecentChats


def _chat(chat_id, created):
    return {
        'id': chat_id,
        'title': chat_id,
        'messages': [{
            'role': 'user', 'content': f'{chat_id} prompt', 'created': created,
        }],
        'updated': created,
        'model': 'test-model',
        'connection_id': 'p1',
        'connection_name': 'Local',
    }


def test_opening_a_recent_chat_keeps_its_position(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.wait(50)

    now = time.time()
    window.chats.extend([
        _chat('newer-chat', now),
        _chat('older-chat', now - 60),
    ])
    window.recents = RecentChats(['newer-chat', 'older-chat'])

    window.chat_page_feature.open_recent_chat('older-chat')

    assert window.active_chat_id == 'older-chat'
    assert window.recents.recent_ids() == ['newer-chat', 'older-chat']

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
