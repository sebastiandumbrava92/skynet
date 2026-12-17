"""Observe-only recovery state seeded before an OpenCode event stream starts."""

import queue
import time

import pytest

from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker
from skynet.providers.opencode.client import OpenCodeServiceError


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


def test_seed_observer_state_tracks_background_shells_and_subagents():
    worker = _worker()

    worker.seed_observer_state(
        tool_events=[
            {
                "id": "tool-1",
                "kind": "shell",
                "name": "shell",
                "state": "background",
                "metadata": {"shell_id": "shell-1"},
            },
        ],
        subagents={
            "child-1": {
                "status": "running",
                "title": "Reviewer",
                "agent": "review",
                "started": 10.0,
            },
        },
    )

    assert worker._tool_events["tool-1"]["state"] == "background"
    assert worker._background_shells_pending() is True
    assert "child-1" in worker._subagent_children
    assert worker._subagent_children["child-1"]["title"] == "Reviewer"
    assert "child-1" in worker._background_subagents
    assert worker._background_tasks_pending() is True


def test_seed_observer_state_tracks_a_running_subagent_tool_event():
    worker = _worker()

    worker.seed_observer_state(tool_events=[{
        "id": "call-1",
        "kind": "subagent",
        "name": "subagent",
        "state": "completed",
        "arguments": {
            "description": "Review the patch",
            "agent": "review",
        },
        "started": 1.0,
        "metadata": {
            "child_session_id": "child-1",
            "child_status": "running",
        },
    }])

    assert "child-1" in worker._subagent_children
    assert worker._subagent_children["child-1"]["title"] == "Review the patch"
    assert worker._subagent_children["child-1"]["agent"] == "review"
    assert "child-1" in worker._background_subagents
    assert worker._background_tasks_pending() is True


def test_seed_observer_state_does_not_mark_terminal_subagents_background():
    worker = _worker()

    worker.seed_observer_state(
        subagents={
            "child-1": {"status": "completed", "title": "Done"},
        },
    )

    assert "child-1" in worker._subagent_children
    assert "child-1" not in worker._background_subagents


def test_pending_inbox_snapshot_is_seeded_into_the_worker():
    worker = _worker()

    worker._seed_pending_inbox_ids([
        {"id": "item-1"},
        {"messageID": "item-2"},
        {"item": {"inboxID": "item-3"}},
        {},
        "not-an-item",
    ])

    assert worker._pending_inbox_ids == {"item-1", "item-2", "item-3"}


def test_observer_only_finishes_a_clean_terminal_session():
    worker = _worker()

    assert worker._observer_should_finish({
        "outcome": "succeeded",
        "time": {"busy": 1, "idle": 2},
    }) is True


def test_observer_keeps_running_for_pending_forms_and_permissions():
    worker = _worker()
    session = {"outcome": "succeeded", "time": {"busy": 1, "idle": 2}}

    assert worker._observer_should_finish(
        session, pending_forms=[{"id": "form-1"}]) is False
    assert worker._observer_should_finish(
        session, pending_permissions=[{"id": "permission-1"}]) is False


def test_observer_keeps_running_for_pending_inbox_or_background_work():
    worker = _worker()
    session = {"outcome": "succeeded", "time": {"busy": 1, "idle": 2}}

    worker._pending_inbox_ids.add("item-1")
    assert worker._observer_should_finish(session) is False

    worker._pending_inbox_ids.clear()
    worker._tool_events["tool-1"] = {
        "id": "tool-1",
        "kind": "shell",
        "state": "background",
    }
    assert worker._observer_should_finish(session) is False


def test_observer_does_not_finish_a_busy_session():
    worker = _worker()

    assert worker._observer_should_finish({
        "outcome": "succeeded",
        "time": {"busy": 3, "idle": 2},
    }) is False


class _PermissionClient:
    def __init__(self):
        self.replies = []

    def reply_permission(self, session_id, request_id, decision):
        self.replies.append((session_id, request_id, decision))


def test_permission_snapshot_is_tracked_and_blocks_terminal_drain():
    worker = _worker()
    approvals = []
    worker.signals.approval_requested.connect(
        lambda request_id, proposal: approvals.append(proposal))
    worker._pending_terminal = "finished"
    worker._pending_terminal_at = time.monotonic() - 10.0
    worker._pending_terminal_quiet = 0.0

    worker._permission_asked({
        "id": "permission-1",
        "action": "edit",
        "resources": ["src/app.py"],
        "source": "agent",
        "save": "always",
    })

    event = worker._permission_events["permission-1"]
    assert event["state"] == "awaiting_approval"
    assert event["arguments"]["action"] == "edit"
    assert approvals[0]["id"] == "permission-1"
    assert worker._terminal_drain_ready() is False


def test_permission_reply_maps_allowed_and_rejected_decisions():
    worker = _worker()
    client = _PermissionClient()
    worker._client = client
    worker._permission_events["permission-1"] = {
        "id": "permission-1",
        "state": "awaiting_approval",
    }

    worker._send_permission_reply("permission-1", "once")
    assert client.replies == [("session-1", "permission-1", "once")]
    assert worker._permission_events["permission-1"]["state"] == "completed"

    worker._permission_events["permission-2"] = {
        "id": "permission-2",
        "state": "awaiting_approval",
    }
    worker._send_permission_reply("permission-2", "reject")
    assert worker._permission_events["permission-2"]["state"] == "denied"


def test_rejecting_one_permission_denies_other_pending_permissions():
    worker = _worker()
    client = _PermissionClient()
    worker._client = client
    worker._permission_events["permission-1"] = {
        "id": "permission-1",
        "state": "awaiting_approval",
    }
    worker._permission_events["permission-2"] = {
        "id": "permission-2",
        "state": "awaiting_approval",
    }

    worker._send_permission_reply("permission-1", "reject")

    assert worker._permission_events["permission-1"]["state"] == "denied"
    assert worker._permission_events["permission-2"]["state"] == "denied"


def test_terminal_subagent_event_without_a_start_event_keeps_its_identity():
    worker = _worker()

    worker._tool_finished(
        {
            "id": "call-1",
            "content": "child finished",
            "metadata": {
                "sessionID": "child-1",
                "status": "running",
            },
        },
        completed=True,
    )

    event = worker._tool_events["call-1"]
    assert event["name"] == "subagent"
    assert event["kind"] == "subagent"
    assert event["metadata"]["child_session_id"] == "child-1"
    assert "child-1" in worker._subagent_children
    assert "child-1" in worker._background_subagents


def test_seeded_tool_progress_updates_the_existing_event():
    worker = _worker()
    worker.seed_observer_state(tool_events=[{
        "id": "tool-1",
        "kind": "shell",
        "name": "shell",
        "state": "running",
        "arguments": {"command": "make"},
        "started": 1.0,
        "metadata": {},
    }])

    worker._tool_progress({
        "id": "tool-1",
        "metadata": {"status": "running", "output": "partial"},
    })

    event = worker._tool_events["tool-1"]
    assert event["arguments"]["command"] == "make"
    assert event["metadata"]["status"] == "running"


def test_seeded_tool_completion_updates_the_existing_event():
    worker = _worker()
    worker.seed_observer_state(tool_events=[{
        "id": "tool-1",
        "kind": "shell",
        "name": "shell",
        "state": "running",
        "arguments": {"command": "make"},
        "started": 1.0,
        "metadata": {},
    }])

    worker._tool_finished(
        {"id": "tool-1", "content": "done", "metadata": {"exit": 0}},
        completed=True,
    )

    event = worker._tool_events["tool-1"]
    assert event["state"] == "completed"
    assert event["arguments"]["command"] == "make"
    assert event["output"] == "done"
    assert event["started"] == 1.0


def test_events_before_server_connected_are_processed_after_snapshot(monkeypatch):
    worker = _worker()
    events = queue.Queue()
    events.put(("event", {
        "type": "session.error",
        "data": {"sessionID": "session-1", "error": "server failed"},
    }))
    events.put(("event", {"type": "server.connected"}))
    worker._queue = events
    monkeypatch.setattr(
        "skynet.providers.opencode.agent_worker.spawn",
        lambda *args, **kwargs: None,
    )

    worker._start_stream()

    assert list(worker._prelude) == [{
        "type": "session.error",
        "data": {"sessionID": "session-1", "error": "server failed"},
    }]
    worker._consume()
    assert worker._terminal == "failed"
    assert worker._error == "server failed"


def test_observer_terminal_drain_waits_for_a_pending_form():
    worker = _worker()
    worker._pending_terminal = "finished"
    worker._pending_terminal_at = time.monotonic() - 10.0
    worker._pending_terminal_quiet = 0.0
    worker._pending_forms["form-1"] = "Question"

    assert worker._terminal_drain_ready() is False

    worker._pending_forms.clear()
    assert worker._terminal_drain_ready() is True


def test_observer_terminal_drain_waits_for_a_pending_permission():
    worker = _worker()
    worker._pending_terminal = "finished"
    worker._pending_terminal_at = time.monotonic() - 10.0
    worker._pending_terminal_quiet = 0.0
    worker._permission_events["permission-1"] = {
        "id": "permission-1",
        "state": "awaiting_approval",
    }

    assert worker._terminal_drain_ready() is False

    worker._permission_events["permission-1"]["state"] = "completed"
    assert worker._terminal_drain_ready() is True


class _MissingSessionClient:
    def get_session(self, session_id):
        raise OpenCodeServiceError("HTTP 404: session not found")


def test_missing_server_session_has_a_clear_error():
    worker = _worker()
    worker._client = _MissingSessionClient()

    with pytest.raises(OpenCodeServiceError, match="no longer exists"):
        worker._ensure_session()


class _CancelClient:
    def __init__(self):
        self.cancelled = False
        self.interrupted = False

    def cancel(self):
        self.cancelled = True

    def interrupt(self, session_id):
        self.interrupted = True


def test_observe_only_cancel_does_not_interrupt_server_work():
    worker = _worker()
    client = _CancelClient()
    worker._client = client

    worker.cancel()

    deadline = time.monotonic() + 1.0
    while not client.cancelled and time.monotonic() < deadline:
        time.sleep(0.01)
    assert client.cancelled is True
    assert client.interrupted is False


def test_observer_reports_a_stream_eof_without_terminal(monkeypatch):
    worker = _worker()
    worker._queue = queue.Queue()
    worker._queue.put(("eof", None))

    with pytest.raises(OpenCodeServiceError, match="disconnected before completion"):
        worker._consume()


def test_start_stream_reports_eof_before_connection(monkeypatch):
    worker = _worker()
    worker._queue = queue.Queue()
    worker._queue.put(("eof", None))
    monkeypatch.setattr(
        "skynet.providers.opencode.agent_worker.spawn",
        lambda *args, **kwargs: None,
    )

    with pytest.raises(OpenCodeServiceError, match="before the request started"):
        worker._start_stream()


def test_observer_deadline_finishes_a_watch_with_unreported_background_work():
    worker = _worker()
    worker._observer_deadline = time.monotonic() - 1.0

    worker._consume()

    assert worker._terminal == "finished"


def test_observer_wait_timeout_is_bounded_for_seeded_work():
    worker = _worker()

    assert worker._observer_wait_timeout() == 0.0

    worker._pending_inbox_ids.add("item-1")
    assert worker._observer_wait_timeout() == worker._pending_inbox_timeout

    worker._pending_inbox_ids.clear()
    worker._tool_events["tool-1"] = {
        "id": "tool-1",
        "kind": "shell",
        "state": "background",
    }
    assert worker._observer_wait_timeout() == worker._background_shell_wait_timeout

    worker._pending_inbox_ids.add("item-1")
    assert worker._observer_wait_timeout() == worker._background_shell_wait_timeout
