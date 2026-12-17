"""Characterization: a live turn becomes one persisted assistant message."""

from skynet.chat.lifecycle import TurnKind, TurnPhase, TurnRecord, TurnRegistry, TurnStore
from skynet.chat.requests import GenerationController, TerminalOutcome


class FakeSurface:
    def __init__(self, active_chat_id="c1"):
        self._active_chat_id = active_chat_id
        self.finalized = []
        self.released = []
        self.rendered = 0

    def active_chat_id(self):
        return self._active_chat_id

    def closing(self):
        return False

    def dismiss_prompts(self, request_id):
        pass

    def dismiss_notifications(self, request_id):
        pass

    def discard_stream(self, request_id):
        pass

    def release_request(self, request_id):
        self.released.append(request_id)

    def sync_written_files(self):
        pass

    def finalize_card(self, request_id, chat, message):
        self.finalized.append((request_id, chat["id"], message))
        return True

    def replace_card(self, request_id, chat, message):
        return False

    def render_chat(self):
        self.rendered += 1

    def inspector_changed(self):
        pass


class FakeConversations:
    def __init__(self):
        self.appended = []
        self.updates = []

    def append_message(self, chat_id, message):
        self.appended.append((chat_id, message))
        return message

    def update(self, chat_id, **fields):
        self.updates.append((chat_id, fields))


def _controller(record, chat_id="c1"):
    chats = [{"id": chat_id, "messages": [], "connection_id": "p1", "model": "llama"}]
    connections = [{"id": "p1", "provider": "Ollama", "location": "local"}]
    conversations = FakeConversations()
    surface = FakeSurface(chat_id)
    saved = []
    marked = []
    notified = []
    rendered = []
    dispatched = []
    turns = TurnStore({record.request_id: record})

    controller = GenerationController(
        turns,
        {},
        chats=chats,
        connections=connections,
        conversations=conversations,
        surface=surface,
        request_text=lambda request, key="content": (
            request.text(key) if isinstance(request, TurnRecord) else request.get(key, "")),
        finalize_subagents=lambda request, status: None,
        finalize_execution_steps=lambda request: None,
        estimate_context=lambda chat: 42,
        save=lambda: saved.append(True),
        mark_recent_unread=lambda chat_id: marked.append(chat_id),
        notify_completion=lambda request, outcome: notified.append((request["chat_id"], outcome)),
        render_chat_list=lambda: rendered.append("list"),
        render_dashboard=lambda: rendered.append("dashboard"),
        refresh_queue=lambda: None,
        dispatch_queued=lambda chat_id: dispatched.append(chat_id),
        defer=lambda callback: callback(),
        turn_registry=TurnRegistry(turns),
    )
    return controller, conversations, surface, saved, marked, notified, rendered, dispatched, turns


def _live_turn(kind=TurnKind.CHAT, chat_id="c1"):
    record = TurnRecord(
        request_id="r1",
        chat_id=chat_id,
        kind=kind,
        phase=TurnPhase.STREAMING,
        connection_id="p1",
        connection_name="Local",
        model="llama",
        started_at=1.0,
    )
    record.append_text("content", "hello")
    record.append_text("thinking", "why")
    record.metrics = {"context_tokens": 12}
    return record


def test_completed_turn_is_appended_and_saved():
    record = _live_turn()
    controller, conversations, surface, saved, marked, notified, rendered, dispatched, turns = (
        _controller(record)
    )

    controller.finish("r1")

    chat_id, message = conversations.appended[0]
    assert chat_id == "c1"
    assert message["role"] == "assistant"
    assert message["content"] == "hello"
    assert message["thinking"] == "why"
    assert message["metrics"]["context_tokens"] == 12
    assert message["context_estimate_tokens"] == 42
    assert conversations.updates[0][0] == "c1"
    assert surface.finalized[0][0] == "r1"
    assert saved
    assert marked == ["c1"]
    assert notified
    assert rendered == ["list", "dashboard"]
    assert dispatched == ["c1"]
    assert "r1" not in turns


def test_disconnected_turn_is_persisted_with_status_and_error():
    record = _live_turn()
    controller, conversations, _, _, _, _, _, _, turns = _controller(record)

    controller.finish("r1", TerminalOutcome(kind="disconnected", error="server gone"))

    message = conversations.appended[0][1]
    assert message["status"] == "disconnected"
    assert message["error"] == "server gone"
    assert "r1" not in turns


def test_watch_finalization_keeps_the_seed_server_identity():
    record = _live_turn(kind=TurnKind.WATCH)
    record.extra["seed_server_message_id"] = "m2"
    controller, conversations, _, _, _, _, _, _, _ = _controller(record)

    controller.finish("r1")

    message = conversations.appended[0][1]
    assert message["resume_server_message_id"] == "m2"


def test_stopped_watch_finalization_keeps_resume_identity_and_status():
    record = _live_turn(kind=TurnKind.WATCH)
    record.extra["seed_server_message_id"] = "m2"
    controller, conversations, _, _, _, _, _, _, _ = _controller(record)

    controller.finish("r1", TerminalOutcome(kind="stopped"))

    message = conversations.appended[0][1]
    assert message["status"] == "stopped"
    assert message["resume_server_message_id"] == "m2"


def test_silent_watch_turn_is_discarded_without_a_message():
    record = TurnRecord(
        request_id="r1",
        chat_id="c1",
        kind=TurnKind.WATCH,
        phase=TurnPhase.STREAMING,
        connection_id="p1",
        model="llama",
    )
    controller, conversations, _, saved, _, _, _, _, turns = _controller(record)

    controller.finish("r1")

    assert conversations.appended == []
    assert saved
    assert "r1" not in turns
