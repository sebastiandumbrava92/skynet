"""Keyboard traversal between turns in the chat navigator."""

import time

import pytest


def _long_reply(index):
    return '\n\n'.join(
        f'Turn {index} paragraph {part}. ' + ('word ' * 40)
        for part in range(8))


def _open_navigation_chat(qtbot, profile_home, turn_count=8):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.wait(50)

    messages = []
    now = time.time()
    for index in range(turn_count):
        messages.append({
            'role': 'user', 'content': f'turn {index} question',
            'created': now + index,
        })
        messages.append({
            'role': 'assistant', 'content': _long_reply(index),
            'created': now + index,
        })
    window.chats.append({
        'id': 'navigation-chat',
        'title': 'Navigation test',
        'messages': messages,
        'updated': now,
        'model': 'test-model',
        'connection_id': 'p1',
        'connection_name': 'Local',
    })
    window.session_chat_ids.add('navigation-chat')
    window.chat_page_feature._load_chat('navigation-chat')
    window.shell_feature._navigate('Chat')
    qtbot.wait(150)
    return window, window.chat_page_feature.turn_minimap


def _close(window, qtbot):
    window._quit_requested = True
    assert window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


@pytest.mark.slow
def test_alt_navigation_passes_every_turn_and_reaches_both_ends(
        qtbot, profile_home):
    window, minimap = _open_navigation_chat(qtbot, profile_home)
    page = window.chat_page_feature
    turns = minimap.turn_indices()
    assert turns == [0, 2, 4, 6, 8, 10, 12, 14]

    # Starting at latest reply, the first step up is the final prompt, and the
    # next step down returns to the bottom terminal.
    page._jump_turn_relative(-1)
    qtbot.wait(80)
    assert minimap.focused_turn() == 14

    page._jump_turn_relative(1)
    qtbot.wait(80)
    assert minimap.focused_turn() is None
    assert minimap.latest_focused()

    page._jump_turn_relative(-1)
    qtbot.wait(80)
    # The viewport can still report an earlier turn as active when the reply
    # above is tall. The focused turn is the traversal cursor.
    assert minimap.focused_turn() == 14

    page._jump_turn_relative(-1)
    qtbot.wait(80)
    assert minimap.focused_turn() == 12

    for _ in range(len(turns)):
        page._jump_turn_relative(-1)
        qtbot.wait(80)

    assert minimap.focused_turn() == turns[0]
    assert turns[0] in page._message_frames
    bar = page.chat_scroll.verticalScrollBar()
    assert bar.value() <= 16

    _close(window, qtbot)


def test_vertex_tooltip_keeps_content_and_shortcut_hint(qtbot, profile_home):
    window, minimap = _open_navigation_chat(qtbot, profile_home)
    turns = minimap.turn_indices()

    # No delayed widget tooltip remains to replace the content preview.
    assert minimap.toolTip() == ''

    text = minimap._tooltip_text(turns[0])
    assert 'turn 0 question' in text
    assert 'Alt+↑ / Alt+↓' in text
    # The useful content stays first; the shortcut is a trailing hint.
    assert text.index('turn 0 question') < text.index('Alt+↑ / Alt+↓')

    _close(window, qtbot)


@pytest.mark.slow
def test_alt_down_returns_to_the_latest_reply(qtbot, profile_home):
    window, minimap = _open_navigation_chat(qtbot, profile_home)
    page = window.chat_page_feature
    turns = minimap.turn_indices()
    bar = page.chat_scroll.verticalScrollBar()

    page._scroll_to_bottom()
    qtbot.wait(80)
    assert minimap.focused_turn() is None
    assert not minimap.latest_focused()
    assert bar.value() == bar.maximum()

    # Moving up from latest reply should land on the final prompt, and moving
    # back down should return to the bottom rather than stopping at the end of
    # the turn list.
    page._jump_turn_relative(-1)
    qtbot.wait(120)
    assert minimap.focused_turn() == turns[-1]
    assert not minimap.latest_focused()

    page._jump_turn_relative(1)
    qtbot.wait(120)
    assert minimap.focused_turn() is None
    assert minimap.latest_focused()
    assert bar.maximum() - bar.value() <= 24

    # Already at the bottom: Alt+Down is a no-op, not a stray turn jump.
    page._jump_turn_relative(1)
    qtbot.wait(80)
    assert minimap.latest_focused()

    # The traversal remains reversible.
    page._jump_turn_relative(-1)
    qtbot.wait(120)
    assert minimap.focused_turn() == turns[-1]
    assert not minimap.latest_focused()

    _close(window, qtbot)
