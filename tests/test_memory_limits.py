"""Regression coverage for bounded chat transcript and streaming memory."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.chat.runtime import ChatRuntimeFeature
from skynet.chat.stream import ChatStreamMixin
from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker
from skynet.settings import MAX_EXECUTION_THINKING_CHARS
from skynet.storage.paged_messages import PagedMessages
from skynet.ui.chat.feature import ChatPageFeature
from skynet.ui.chat.memory import ChatMemoryMixin
from skynet.ui.chat.turn import MINIMAP_PAGED_MESSAGES, ChatTurnMixin


def _paged_chat(chat_id, count=4):
    disk = [
        {"role": "user" if index % 2 == 0 else "assistant",
         "content": f"{chat_id}-{index}", "created": float(index)}
        for index in range(count)
    ]
    messages = PagedMessages(
        chat_id,
        total=len(disk),
        load_recent=lambda amount, disk=disk: list(disk[-amount:]),
        load_before=lambda before, amount, disk=disk: list(
            disk[max(0, before - amount):before]),
        load_all=lambda disk=disk: list(disk),
    )
    return {"id": chat_id, "messages": messages, "updated": count}


class _MemoryPage(ChatMemoryMixin):
    def __init__(self, chats, *, limit):
        self.chats = chats
        self.settings = {"chat_transcript_cache_size": limit}
        self._transcript_order = []
        self._view_cache = {}

    def _busy_chat_ids(self):
        return set()


def test_transcript_cache_is_bounded_even_for_legacy_unlimited_value():
    chats = [_paged_chat(f"chat-{index}") for index in range(4)]
    for chat in chats:
        assert len(chat["messages"]) == 4
        chat["messages"][0]

    page = _MemoryPage(chats, limit=-1)
    result = page.release_inactive_transcripts()

    assert result.kept_transcripts == 1
    assert len(page.loaded_transcript_ids()) == 1
    assert result.released_transcripts == 3


def test_minimap_only_loads_the_newest_page_of_a_paged_transcript():
    calls = []
    disk = [
        {"role": "user" if index % 2 == 0 else "assistant",
         "content": f"message {index}", "created": float(index)}
        for index in range(80)
    ]
    messages = PagedMessages(
        "chat-paged",
        total=len(disk),
        load_recent=lambda amount: calls.append(("recent", amount)) or list(disk[-amount:]),
        load_before=lambda before, amount: calls.append(
            ("before", before, amount)) or list(disk[max(0, before - amount):before]),
        load_all=lambda: list(disk),
    )

    class _Minimap:
        def __init__(self):
            self.turns = []

        def set_chat_id(self, _chat_id):
            pass

        def set_draft_active(self, _active):
            pass

        def set_turns(self, turns):
            self.turns = turns

    class _TurnPage(ChatTurnMixin):
        def __init__(self):
            self._minimap_turns_cache = None
            self._chat = {"id": "chat-paged", "messages": messages}
            self.turn_minimap = _Minimap()
            self.composer = SimpleNamespace(toPlainText=lambda: "")
            self.queue = SimpleNamespace(items=lambda _chat_id: [])
            self.request_for_chat = lambda _chat_id: (None, None)
            self.parent = None

        def active_chat(self):
            return self._chat

        def _refresh_turn_minimap_geometry(self):
            pass

        def _chat_view_signature(self, _chat):
            return ("paged",)

        @staticmethod
        def _message_time_text(_created):
            return ""

    import skynet.ui.chat.turn as turn_module

    original = turn_module.QTimer.singleShot
    turn_module.QTimer.singleShot = lambda *_args, **_kwargs: None
    try:
        page = _TurnPage()
        page._sync_turn_minimap()
    finally:
        turn_module.QTimer.singleShot = original

    assert MINIMAP_PAGED_MESSAGES == 32
    assert calls == [("recent", 32)]
    assert len(messages._window) == 32
    assert len(page.turn_minimap.turns) == 16
    # Window rows keep their transcript ordinals so activating a vertex jumps
    # to the matching message rather than a position within the local page.
    assert [turn['index'] for turn in page.turn_minimap.turns] == list(
        range(48, 80, 2))


def test_resetting_conversation_search_keeps_detached_chat_views():
    class _Search:
        def _reset_conversation_search(self):
            return "reset"

    class _Page:
        search = _Search()

        def __init__(self):
            self.drops = 0

        def _drop_all_chat_views(self):
            self.drops += 1

    page = _Page()
    assert ChatPageFeature._reset_conversation_search(page) == "reset"
    assert page.drops == 0


class _ThinkingStream(ChatStreamMixin):
    def __init__(self):
        self.requests = {
            "r1": {
                "chat_id": "c1",
                "kind": "chat",
                "thinking": "",
                "thinking_parts": [],
                "execution_steps": [],
            },
        }
        self.host = SimpleNamespace(active_chat_id="c1")
        self.actions = SimpleNamespace(
            mark_connection_available=lambda *_args: None)

    def _turn_event(self, *_args):
        return None

    def _mark_first_output(self, _request):
        return False

    def _record_observed_stream(self, _request, _text):
        pass

    def _append_request_text(self, request, key, text):
        ChatRuntimeFeature._append_request_text(request, key, text)

    def _request_text(self, request, key="content"):
        return ChatRuntimeFeature._request_text(request, key)

    def _request_text_length(self, request, key="content"):
        return ChatRuntimeFeature._request_text_length(request, key)

    def _queue_stream_render(self, _request_id):
        pass


def test_live_thinking_step_is_capped_without_dropping_stream_buffer():
    stream = _ThinkingStream()
    first = "a" * (MAX_EXECUTION_THINKING_CHARS + 100)
    stream._on_thinking("r1", first)
    stream._on_thinking("r1", "tail")

    request = stream.requests["r1"]
    step = request["execution_steps"][-1]
    assert len(step["text"]) == MAX_EXECUTION_THINKING_CHARS
    assert step["truncated"] is True
    assert stream._request_text(request, "thinking") == first + "tail"


def test_opencode_streamed_parts_use_linear_chunks_and_release_on_end():
    worker = OpenCodeAgentWorker({}, "r1", "model", "prompt")
    worker._ended_parts = set()
    worker._streamed_parts = {}
    emitted = []
    worker._emit_thinking = emitted.append
    worker._emit_content = emitted.append

    event = {"assistantMessageID": "m1", "ordinal": 0, "delta": "a"}
    assert worker._stream_delta("thinking", event)
    event["delta"] = "b"
    assert worker._stream_delta("thinking", event)
    key = worker._stream_key("thinking", event)
    assert worker._streamed_parts[key] == ["a", "b"]

    assert worker._stream_ended(
        "thinking", {"assistantMessageID": "m1", "ordinal": 0, "text": "abc"})
    assert emitted == ["a", "b", "c"]
    assert key not in worker._streamed_parts
    assert not worker._stream_ended(
        "thinking", {"assistantMessageID": "m1", "ordinal": 0, "text": "abc"})
