"""Opening a chat must not scroll against a transiently over-tall transcript."""

import time

import pytest


def _long_reply(index):
    return '\n\n'.join(
        f'Turn {index} paragraph {part}. ' + ('word ' * 60)
        for part in range(10))


@pytest.mark.slow
def test_opening_recent_chat_does_not_collapse_the_scroll_range(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.wait(50)

    messages = []
    now = time.time()
    for index in range(10):
        messages.append({
            'role': 'user', 'content': f'turn {index} question',
            'created': now + index,
        })
        messages.append({
            'role': 'assistant', 'content': _long_reply(index),
            'created': now + index,
        })
    window.chats.append({
        'id': 'open-scroll-chat',
        'title': 'Open scroll test',
        'messages': messages,
        'updated': now,
        'model': 'test-model',
        'connection_id': 'p1',
        'connection_name': 'Local',
    })
    window.session_chat_ids.add('open-scroll-chat')

    page = window.chat_page_feature
    bar = page.chat_scroll.verticalScrollBar()

    page._open_recent_chat('open-scroll-chat')
    # The synchronous build leaves the first measured maximum in place. Later
    # layout and deferred-format passes must not collapse it.
    largest = bar.maximum()
    maxima = []
    bar.rangeChanged.connect(
        lambda _minimum, maximum: maxima.append(maximum))
    qtbot.waitUntil(lambda: not page._deferred_render_queue, timeout=5000)
    qtbot.wait(100)

    assert largest > 0
    # A newly built Markdown card used to be measured at Qt's default viewport
    # width, producing a huge temporary document. When the real layout arrived,
    # the maximum collapsed and the viewport was clamped well above the bottom
    # before deferred cards grew it back. The range should only grow here.
    for maximum in maxima:
        assert maximum >= largest - 24, (largest, maxima)
        largest = max(largest, maximum)
    assert bar.maximum() - bar.value() <= 24

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


@pytest.mark.slow
def test_notification_click_loads_a_previously_scrolled_chat_at_bottom(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow
    from skynet.notifications.policy import needs_input_event

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.wait(50)

    messages = []
    now = time.time()
    for index in range(10):
        messages.append({
            'role': 'user', 'content': f'turn {index} question',
            'created': now + index,
        })
        messages.append({
            'role': 'assistant', 'content': _long_reply(index),
            'created': now + index, 'request_id': f'req-{index}',
        })
    window.chats.append({
        'id': 'notified-chat',
        'title': 'Notified chat',
        'messages': messages,
        'updated': now,
        'model': 'test-model',
        'connection_id': 'p1',
        'connection_name': 'Local',
    })
    window.session_chat_ids.add('notified-chat')
    page = window.chat_page_feature
    bar = page.chat_scroll.verticalScrollBar()

    page._load_chat('notified-chat')
    qtbot.waitUntil(lambda: not page._deferred_render_queue, timeout=5000)
    qtbot.wait(50)
    bar.setValue(200)
    page._pause_chat_follow()
    qtbot.wait(50)
    page._new_chat()
    qtbot.wait(50)

    event = needs_input_event({
        'id': 'live-request', 'chat_id': 'notified-chat', 'model': 'test-model'})
    window.product_feature._open_notified_chat(event)
    qtbot.waitUntil(lambda: not page._deferred_render_queue, timeout=5000)
    qtbot.wait(100)

    assert bar.maximum() > 0
    assert bar.maximum() - bar.value() <= 24

    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
