"""Streaming text accumulation must stay linear for dicts and turn records."""

import time
from types import SimpleNamespace

from skynet.chat.lifecycle import TurnPhase, TurnRecord
from skynet.chat.runtime import ChatRuntimeFeature
from skynet.chat.stream import ChatStreamMixin


class _FakeTimer:
    def stop(self):
        pass


class _FakeViews:
    def get(self, request_id, key):
        return None


class _FakeStream(ChatStreamMixin):
    def __init__(self):
        self.host = SimpleNamespace(
            dirty_stream_ids={"r1"},
            stream_render_timer=_FakeTimer(),
            active_chat_id="c1",
            live_views=_FakeViews(),
        )
        self.requests = {
            "r1": {"chat_id": "c1", "content": "live", "execution_steps": []},
        }
        self.actions = SimpleNamespace(schedule_scroll_to_bottom=lambda: None)
        self.notified = 0

    def _timeline_view(self, request):
        return "live", []

    def inspector_changed(self):
        self.notified += 1


class _ContentStream(ChatStreamMixin):
    """Minimal content callback so unread marking can be observed in isolation."""

    def __init__(self, request_chat_id, active_chat_id, following=False):
        self.unread_marks = 0
        self.host = SimpleNamespace(
            active_chat_id=active_chat_id,
            chat_page_feature=SimpleNamespace(
                scroll_following=lambda: following,
                mark_scroll_unread=self._mark_unread,
            ),
        )
        self.requests = {
            "r1": {
                "chat_id": request_chat_id,
                "content": "",
                "execution_steps": [],
            },
        }

    def _mark_unread(self):
        self.unread_marks += 1

    def _turn_event(self, *_args):
        return None

    def _mark_first_output(self, _request):
        return False

    def _record_observed_stream(self, _request, _text):
        pass

    def _append_request_text(self, request, key, text):
        request[key] = self._request_text(request, key) + text

    def _request_text(self, request, key="content"):
        value = request.get(key)
        return value if isinstance(value, str) else ""

    def _request_text_length(self, request, key="content"):
        return len(self._request_text(request, key))

    def _queue_stream_render(self, _request_id):
        pass


def test_coalesced_stream_render_notifies_the_inspector():
    stream = _FakeStream()

    stream._flush_stream_updates()

    assert stream.notified == 1
    assert not stream.host.dirty_stream_ids


def test_background_stream_does_not_mark_active_chat_unread():
    stream = _ContentStream(request_chat_id="c2", active_chat_id="c1")

    stream._on_content("r1", "background output")

    assert stream.unread_marks == 0


def test_active_stream_marks_unread_only_while_reader_is_paused():
    paused = _ContentStream(
        request_chat_id="c1", active_chat_id="c1", following=False)
    paused._on_content("r1", "new output")
    assert paused.unread_marks == 1

    following = _ContentStream(
        request_chat_id="c1", active_chat_id="c1", following=True)
    following._on_content("r1", "new output")
    assert following.unread_marks == 0


def test_content_visibility_timestamp_is_set_once_for_non_whitespace():
    stream = _ContentStream(request_chat_id="c1", active_chat_id="c1",
                            following=True)
    request = stream.requests["r1"]

    stream._on_content("r1", "  \n")
    assert "text_visible_at" not in request

    stream._on_content("r1", "hello")
    first = request["text_visible_at"]
    assert isinstance(first, float)

    stream._on_content("r1", " world")
    assert request["text_visible_at"] == first


def test_approval_wait_is_recorded_when_the_prompt_resolves():
    waiting = ChatStreamMixin._track_approval_wait(
        {"state": "awaiting_approval", "id": "t1"}, None)
    assert isinstance(
        waiting["metadata"]["approval_requested_at"], float)

    resolved = ChatStreamMixin._track_approval_wait(
        {"state": "running", "id": "t1"}, waiting)

    assert 0 <= resolved["metadata"]["approval_wait_seconds"] < 5


def test_approval_wait_falls_back_to_the_event_start_time():
    previous = {"state": "awaiting_approval", "started": time.time() - 2}
    resolved = ChatStreamMixin._track_approval_wait(
        {"state": "denied", "id": "t1"}, previous)

    assert 1.5 <= resolved["metadata"]["approval_wait_seconds"] < 5


def test_approval_wait_is_preserved_after_subsequent_events():
    waiting = ChatStreamMixin._track_approval_wait(
        {"state": "awaiting_approval", "id": "t1",
         "metadata": {"approval_requested_at": time.time() - 2.0}}, None)
    running = ChatStreamMixin._track_approval_wait(
        {"state": "running", "id": "t1"}, waiting)
    wait = running["metadata"]["approval_wait_seconds"]
    assert wait >= 1.5

    completed = ChatStreamMixin._track_approval_wait(
        {"state": "completed", "id": "t1"}, running)
    assert completed["metadata"]["approval_wait_seconds"] == wait


def test_turn_record_accumulates_content_without_joining_per_chunk():
    record = TurnRecord(request_id="r1", chat_id="c1", phase=TurnPhase.STREAMING)

    ChatRuntimeFeature._append_request_text(record, "content", "hel")
    ChatRuntimeFeature._append_request_text(record, "content", "lo")

    assert ChatRuntimeFeature._request_text_length(record) == 5
    assert ChatRuntimeFeature._request_text(record) == "hello"
    assert record.text("content") == "hello"

    ChatRuntimeFeature._clear_request_text(record, "content")
    assert ChatRuntimeFeature._request_text(record) == ""


def test_plain_request_dict_uses_buffered_parts_and_length():
    request = {"content": "a"}

    ChatRuntimeFeature._append_request_text(request, "content", "b")
    ChatRuntimeFeature._append_request_text(request, "content", "c")

    assert ChatRuntimeFeature._request_text_length(request) == 3
    assert ChatRuntimeFeature._request_text(request) == "abc"
    assert request["content_parts"] == ["a", "b", "c"]

    ChatRuntimeFeature._clear_request_text(request, "content")
    assert request["content"] == ""
    assert "content_parts" not in request
    assert "content_length" not in request


def test_live_context_estimate_avoids_materializing_paged_history():
    from skynet.storage.paged_messages import PagedMessages

    loaded = []
    paged = PagedMessages(
        "c1",
        total=120,
        load_recent=lambda count: [],
        load_before=lambda before, count: [],
        load_all=lambda: loaded.append(True) or [],
    )
    chat = {
        "id": "c1",
        "connection_id": "p1",
        "model": "llama",
        "messages": paged,
        "content_chars": 12000,
        "message_count": 120,
    }
    calls = []

    class _ContextStream(ChatStreamMixin):
        def __init__(self):
            self.chats = [chat]
            self.connections = [{
                "id": "p1", "provider": "Ollama", "location": "local",
                "context_length": 32768,
            }]

        def estimate_context(self, value):
            calls.append(len(value.get("messages") or []))
            return 12

        @staticmethod
        def _request_text_length(request, key="content"):
            value = request.get(key)
            return len(value) if isinstance(value, str) else 0

    stream = _ContextStream()
    request = {
        "chat_id": "c1",
        "connection_id": "p1",
        "model": "llama",
        "content": "hello",
        "thinking": "",
        "metrics": {},
    }

    first = stream._context_usage_values(request)
    request["content"] += " world"
    second = stream._context_usage_values(request)

    assert first is not None and second is not None
    assert loaded == []
    assert calls == [0]
    assert request["live_context_estimate_chars"] == len("hello world")
    assert second[0] != first[0]
