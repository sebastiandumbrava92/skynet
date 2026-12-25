"""OpenCode compaction events become durable, visible transcript notices."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.chat.generation import ChatGenerationMixin
from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker
from skynet.providers.opencode.events import dispatch_event
from skynet.providers.opencode.sessions import import_session
from skynet.storage.conversations import ConversationRepository


def _worker():
    return OpenCodeAgentWorker(
        {
            "id": "p1",
            "name": "OpenCode Local",
            "provider": "OpenCode Local",
            "url": "http://127.0.0.1:4096",
            "api_key": "",
        },
        "request-1",
        "openai/gpt",
        "",
        "/project",
        "session-1",
        observe_only=True,
    )


def _session_event(event_type, **data):
    return {
        "id": "evt_compaction",
        "type": event_type,
        "data": {"sessionID": "session-1", **data},
    }


def test_opencode_compaction_events_emit_running_and_terminal_notices():
    worker = _worker()
    phases = []
    compactions = []
    worker.signals.phase.connect(lambda _request_id, text: phases.append(text))
    worker.signals.compaction_event.connect(
        lambda _request_id, event: compactions.append(event))

    dispatch_event(worker, _session_event(
        "session.compaction.started", inputID="msg_c1", reason="auto"))
    dispatch_event(worker, _session_event(
        "session.compaction.delta", text="Partial summary"))
    dispatch_event(worker, _session_event(
        "session.compaction.ended", text="Final summary"))

    assert [event["state"] for event in compactions] == [
        "running", "running", "completed"]
    assert compactions[0]["id"] == "msg_c1"
    assert compactions[0]["reason"] == "auto"
    assert compactions[1]["summary"] == "Partial summary"
    assert compactions[2]["summary"] == "Final summary"
    assert compactions[2]["finished"] is not None
    assert phases == ["Compacting context", "Working"]
    assert worker._compaction_state is None


def test_opencode_compaction_derives_message_id_and_reports_failure():
    worker = _worker()
    compactions = []
    phases = []
    worker.signals.compaction_event.connect(
        lambda _request_id, event: compactions.append(event))
    worker.signals.phase.connect(lambda _request_id, text: phases.append(text))

    dispatch_event(worker, {
        "id": "evt_c2",
        "type": "session.compaction.started",
        "data": {"sessionID": "session-1"},
    })
    dispatch_event(worker, _session_event(
        "session.compaction.failed",
        error={"type": "aborted", "message": "Stopped by user"}))

    assert compactions[0]["id"] == "msg_c2"
    assert compactions[1]["state"] == "failed"
    assert compactions[1]["aborted"] is True
    assert compactions[1]["error"] == "Stopped by user"
    assert phases[-1] == "Compaction failed: Stopped by user"


class _CompactionHarness(ChatGenerationMixin):
    def __init__(self):
        chats = [{
            "id": "c1",
            "messages": [],
            "model": "openai/gpt",
            "connection_id": "p1",
            "connection_name": "OpenCode Local",
        }]
        self.host = SimpleNamespace(active_chat_id="c1")
        self.chats = chats
        self.requests = {
            "r1": {
                "chat_id": "c1",
                "model": "openai/gpt",
                "connection_id": "p1",
                "connection_name": "OpenCode Local",
            },
        }
        self.conversations = ConversationRepository(chats)
        self.statuses = []
        self.toasts = []
        self.renders = 0
        self.saves = 0
        self.events = []

    def _publish_session(self, chat_id, kind, **payload):
        self.events.append((chat_id, kind, payload))

    def show_status(self, text, timeout=0):
        self.statuses.append(text)

    def show_toast(self, text, *args, timeout=0):
        self.toasts.append(text)

    def render_chat(self):
        self.renders += 1

    def save(self):
        self.saves += 1


def test_runtime_persists_compaction_notice_updates_and_reports_completion():
    harness = _CompactionHarness()
    harness._on_session_compaction("r1", {
        "id": "msg_c1",
        "state": "running",
        "summary": "",
        "reason": "auto",
        "started": 10.0,
    })

    messages = harness.chats[0]["messages"]
    assert len(messages) == 1
    assert messages[0]["role"] == "compaction"
    assert messages[0]["status"] == "running"
    assert messages[0]["reason"] == "auto"
    assert messages[0]["server_message_id"] == "msg_c1"
    assert harness.statuses == ["Compacting context…"]
    assert harness.renders == 1
    assert harness.events[-1][1] == "compaction_changed"

    # Streaming deltas update the summary without rebuilding the transcript.
    harness._on_session_compaction("r1", {
        "id": "msg_c1", "state": "running", "summary": "Partial",
        "reason": "auto",
    })
    assert harness.renders == 1
    assert len(harness.chats[0]["messages"]) == 1

    harness._on_session_compaction("r1", {
        "id": "msg_c1", "state": "completed", "summary": "Final summary",
        "reason": "auto", "finished": 15.0,
    })
    assert len(harness.chats[0]["messages"]) == 1
    notice = harness.chats[0]["messages"][0]
    assert notice["status"] == "completed"
    assert notice["content"] == "Final summary"
    assert notice["completed"] == 15.0
    assert harness.renders == 2
    assert "Context compacted automatically." in harness.statuses
    assert harness.toasts == []


def test_runtime_surfaces_compaction_failure():
    harness = _CompactionHarness()
    harness._on_session_compaction("r1", {
        "id": "msg_c2",
        "state": "failed",
        "summary": "",
        "error": "Context limit exceeded",
        "finished": 12.0,
    })

    notice = harness.chats[0]["messages"][0]
    assert notice["status"] == "failed"
    assert notice["error"] == "Context limit exceeded"
    assert harness.toasts == [
        "Context compaction failed: Context limit exceeded"]


def test_import_projects_server_compaction_messages():
    chats = []
    repository = ConversationRepository(chats)

    class _Actions:
        def __init__(self):
            self.saved = 0

        def request_for_chat(self, _chat_id):
            return None, None

        def record_diagnostic(self, *_args, **_kwargs):
            return None

        def save_data(self):
            self.saved += 1

        def render_chat_list(self):
            return None

        def render_chat(self):
            return None

        def sync_written_files_feed(self):
            return None

        def projected_tool(self, _part, _root):
            return {}

    profile = {
        "id": "p1",
        "name": "OpenCode Local",
        "provider": "OpenCode Local",
        "selected_model": "openai/gpt",
    }
    session = {
        "id": "s1",
        "title": "Compacted",
        "location": {"directory": "/project"},
        "model": {"id": "gpt", "providerID": "openai"},
    }
    projected = [
        {
            "id": "m1",
            "type": "user",
            "text": "hello",
            "time": {"created": 1.0},
        },
        {
            "id": "m2",
            "type": "compaction",
            "status": "completed",
            "reason": "auto",
            "summary": "The summary",
            "time": {"created": 2.0},
        },
        {
            "id": "m3",
            "type": "assistant",
            "model": {"id": "gpt", "providerID": "openai"},
            "content": [{"type": "text", "text": "done"}],
            "time": {"created": 3.0},
        },
    ]

    import_session(
        repository, None, _Actions(), profile, session, projected,
        activate=False)

    messages = repository.find_session("s1", "p1")["messages"]
    assert [message["role"] for message in messages] == [
        "user", "compaction", "assistant"]
    assert messages[1]["content"] == "The summary"
    assert messages[1]["status"] == "completed"
    assert messages[1]["reason"] == "auto"
    assert messages[1]["server_message_id"] == "m2"


def test_runtime_does_not_reopen_a_finished_compaction_on_late_running_event():
    harness = _CompactionHarness()
    harness._on_session_compaction("r1", {
        "id": "msg_c3",
        "state": "running",
        "reason": "auto",
    })
    harness._on_session_compaction("r1", {
        "id": "msg_c3",
        "state": "completed",
        "summary": "Final summary",
        "reason": "auto",
        "finished": 15.0,
    })
    renders = harness.renders
    events = len(harness.events)

    harness._on_session_compaction("r1", {
        "id": "msg_c3",
        "state": "running",
        "summary": "Stale partial",
        "reason": "auto",
    })

    notice = harness.chats[0]["messages"][0]
    assert notice["status"] == "completed"
    assert notice["content"] == "Final summary"
    assert harness.renders == renders
    assert len(harness.events) == events


def test_merge_keeps_finished_local_compaction_over_stale_running_server_copy():
    from skynet.providers.opencode.session_merge import reconcile_session_messages

    local = [{
        "role": "compaction",
        "content": "Final summary",
        "status": "failed",
        "reason": "auto",
        "error": "Stopped by user",
        "aborted": True,
        "completed": 20.0,
        "server_message_id": "msg_c4",
    }]
    server = [{
        "role": "compaction",
        "content": "Partial",
        "status": "running",
        "reason": "manual",
        "server_message_id": "msg_c4",
        "server_complete": False,
    }]

    result = reconcile_session_messages(local, server)

    assert len(result.messages) == 1
    merged = result.messages[0]
    assert merged["status"] == "failed"
    assert merged["content"] == "Final summary"
    assert merged["reason"] == "auto"
    assert merged["error"] == "Stopped by user"
    assert merged["aborted"] is True
    assert merged["completed"] == 20.0
