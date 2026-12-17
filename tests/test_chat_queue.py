"""QueueController owns order, membership, and paused eligibility."""

from skynet.chat import is_cancelled_queue_message
from skynet.chat.queue import QueueController


def _item(text):
    return {"text": text}


def test_enqueue_preserves_order_and_reports_presence():
    queue = QueueController()

    queue.enqueue("c1", _item("one"))
    queue.enqueue("c1", _item("two"))

    assert queue.has("c1")
    assert [item["text"] for item in queue.items("c1")] == ["one", "two"]
    assert queue.peek("c1")["text"] == "one"


def test_prepend_pop_and_remove_at():
    queue = QueueController()
    queue.replace("c1", [_item("one"), _item("two")])

    queue.prepend("c1", _item("zero"))
    assert [item["text"] for item in queue.items("c1")] == ["zero", "one", "two"]
    assert queue.pop_next("c1")["text"] == "zero"
    assert queue.remove_at("c1", 1)["text"] == "two"
    assert [item["text"] for item in queue.items("c1")] == ["one"]
    assert queue.remove_at("c1", 99) is None


def test_move_swaps_neighbors_without_leaving_the_queue():
    queue = QueueController()
    queue.replace("c1", [_item("one"), _item("two"), _item("three")])

    assert queue.move("c1", 0, 1) == 1
    assert [item["text"] for item in queue.items("c1")] == ["two", "one", "three"]
    assert queue.move("c1", 0, -1) == 0
    assert queue.move("c1", 99, 1) == 99


def test_move_to_reorders_absolutely_and_clamps_missing_positions():
    queue = QueueController()
    queue.replace("c1", [_item("one"), _item("two"), _item("three")])

    assert queue.move_to("c1", 0, 2) == 2
    assert [item["text"] for item in queue.items("c1")] == ["two", "three", "one"]
    assert queue.move_to("c1", 2, 0) == 0
    assert [item["text"] for item in queue.items("c1")] == ["one", "two", "three"]
    assert queue.move_to("c1", 99, 0) == 99
    assert queue.move_to("c1", 0, 99) == 0


def test_cancelled_queue_prompt_is_neither_pending_nor_a_normal_message():
    message = {
        "role": "user",
        "content": "cancelled",
        "inbox_delivery": "queue",
        "inbox_status": "cancelled",
    }

    assert is_cancelled_queue_message(message)
    assert not is_cancelled_queue_message({**message, "inbox_status": "waiting"})


def test_clear_one_or_all_queues():
    queue = QueueController()
    queue.replace("c1", [_item("one")])
    queue.replace("c2", [_item("two")])

    queue.clear("c1")
    assert not queue.has("c1")
    assert queue.has("c2")

    queue.clear()
    assert not queue.has("c2")
