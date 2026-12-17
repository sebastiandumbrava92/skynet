"""Cancelling a queued prompt must clear the footer's "Queued" phase."""

from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker
from skynet.providers.opencode.events import dispatch_event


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


def _phases(worker):
    phases = []
    worker.signals.phase.connect(lambda _request_id, text: phases.append(text))
    return phases


def _session_event(event_type, **data):
    return {"type": event_type, "data": {"sessionID": "session-1", **data}}


def test_cancelling_the_last_queued_prompt_returns_to_working():
    worker = _worker()
    phases = _phases(worker)

    dispatch_event(
        worker, _session_event("session.inbox.enqueued", inboxID="item-1"))
    dispatch_event(
        worker, _session_event("session.inbox.cancelled", inboxID="item-1"))

    assert phases == ["Queued", "Working"]


def test_cancelling_one_prompt_keeps_queued_while_another_waits():
    worker = _worker()
    phases = _phases(worker)

    dispatch_event(
        worker, _session_event("session.inbox.enqueued", inboxID="item-1"))
    dispatch_event(
        worker, _session_event("session.inbox.enqueued", inboxID="item-2"))
    dispatch_event(
        worker, _session_event("session.inbox.cancelled", inboxID="item-1"))

    assert phases == ["Queued", "Queued"]

    dispatch_event(
        worker, _session_event("session.inbox.cancelled", inboxID="item-2"))

    assert phases == ["Queued", "Queued", "Working"]


def test_worker_issued_cancel_clears_the_queued_phase():
    worker = _worker()
    phases = _phases(worker)
    cancelled = []

    class Client:
        def cancel_inbox_item(self, session_id, item_id):
            cancelled.append((session_id, item_id))

    dispatch_event(
        worker, _session_event("session.inbox.enqueued", inboxID="item-1"))

    worker._cancel_inbox_item(Client(), "item-1")

    assert cancelled == [("session-1", "item-1")]
    assert phases == ["Queued", "Working"]
