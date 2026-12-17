"""Local message-queue ownership.

The controller owns order, membership, and paused eligibility. It initially
wraps the window's existing dictionary so callers and persistence can move
incrementally.
"""


class QueueController:
    """Own the per-conversation local queue dictionaries."""

    def __init__(self, queues=None):
        self.queues = queues if queues is not None else {}

    def items(self, chat_id):
        return tuple(self.queues.get(chat_id, ()))

    def has(self, chat_id):
        return bool(self.queues.get(chat_id))

    def enqueue(self, chat_id, item):
        self.queues.setdefault(chat_id, []).append(item)
        return item

    def prepend(self, chat_id, item):
        self.queues.setdefault(chat_id, []).insert(0, item)
        return item

    def peek(self, chat_id):
        queue = self.queues.get(chat_id, ())
        return queue[0] if queue else None

    def pop_next(self, chat_id):
        queue = self.queues.get(chat_id, ())
        return queue.pop(0) if queue else None

    def remove_at(self, chat_id, index):
        queue = self.queues.get(chat_id, ())
        if 0 <= index < len(queue):
            return queue.pop(index)
        return None

    def move(self, chat_id, index, direction):
        """Move one item by ``direction`` and return its new index."""
        queue = self.queues.get(chat_id, ())
        target = index + direction
        if 0 <= index < len(queue) and 0 <= target < len(queue):
            queue[index], queue[target] = queue[target], queue[index]
            return target
        return index

    def move_to(self, chat_id, source, target):
        """Move one item to an absolute position and return its new index."""
        queue = self.queues.get(chat_id, ())
        if not (0 <= source < len(queue) and 0 <= target < len(queue)):
            return source
        if source == target:
            return source
        item = queue.pop(source)
        queue.insert(target, item)
        return target

    def replace(self, chat_id, items):
        self.queues[chat_id] = list(items)

    def clear(self, chat_id=None):
        if chat_id is None:
            self.queues.clear()
        else:
            self.queues.pop(chat_id, None)
