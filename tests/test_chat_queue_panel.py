"""QueueRunway is a composer-attached, progressively disclosed queue."""

from skynet.ui.chat.queue_panel import QueueRunway
from skynet.ui.shared.theme.presentation import CAPSULE, CLASSIC


def _local(text, meta=""):
    return {"text": text, "meta": meta}


def _inbox(text, meta="queue"):
    return {"text": text, "meta": meta, "message": {"content": text}}


def test_runway_expands_when_paused_and_collapses_while_running(qtbot):
    panel = QueueRunway()
    qtbot.addWidget(panel)
    panel.show()

    panel.set_items("chat-1", [_local("one"), _local("two")], [], running=False)
    assert panel.isVisible()
    assert panel.count() == 2
    assert panel.is_expanded()

    panel.set_items("chat-1", [_local("one"), _local("two")], [], running=True)
    assert panel.count() == 2
    assert not panel.is_expanded()

    panel.set_items("chat-1", [], [], running=False)
    assert panel.count() == 0
    assert not panel.isVisible()


def test_runway_keeps_local_and_inbox_items_together(qtbot):
    panel = QueueRunway()
    qtbot.addWidget(panel)
    panel.show()

    panel.set_items(
        "chat-1", [_local("local prompt", "model · project")],
        [_inbox("server prompt", "steer")], running=False)

    assert panel.count() == 2
    assert panel.is_expanded()
    assert not panel._local_entries[0].get("message")
    assert panel._inbox_entries[0]["message"]["content"] == "server prompt"


def test_runway_matches_composer_width_per_presentation_style(qtbot):
    panel = QueueRunway()
    qtbot.addWidget(panel)

    panel.apply_presentation_metrics(CAPSULE.composer)
    assert panel.maximumWidth() == CAPSULE.composer.max_width

    panel.apply_presentation_metrics(CLASSIC.composer)
    assert panel.maximumWidth() == CLASSIC.composer.max_width


def test_queue_actions_reorder_edit_and_remove(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)
    chat = window.conversations.create(
        id="queue-actions", title="Queue actions", messages=[])
    window.active_chat_id = chat["id"]
    window.shell_feature.navigate("Chat")
    page = window.chat_page_feature
    page._load_chat(chat["id"])
    for text in ("one", "two", "three"):
        window.queue.enqueue(chat["id"], {"text": text})
    page._refresh_queue()

    page._move_queued_item(0, 2)
    assert [item["text"] for item in window.queue.items(chat["id"])] == [
        "two", "three", "one"]

    page._edit_queued_item(0)
    assert page.composer.toPlainText() == "two"
    assert [item["text"] for item in window.queue.items(chat["id"])] == [
        "three", "one"]

    page._remove_queued_item(0)
    assert [item["text"] for item in window.queue.items(chat["id"])] == ["one"]

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
