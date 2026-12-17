"""Retry banners clear as soon as OpenCode resumes the model call."""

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


def test_step_started_clears_a_scheduled_retry_banner():
    worker = _worker()
    phases = _phases(worker)

    dispatch_event(worker, _session_event("session.retry.scheduled", attempt=1))
    dispatch_event(worker, _session_event("session.step.started", id="step-1"))

    assert phases == ["Server retry scheduled", "Working"]
    assert worker._retry_scheduled is False


def test_step_started_without_a_retry_keeps_the_phase_quiet():
    worker = _worker()
    phases = _phases(worker)

    dispatch_event(worker, _session_event("session.step.started", id="step-1"))

    assert phases == []


def test_execution_started_supersedes_a_pending_retry():
    worker = _worker()
    phases = _phases(worker)

    dispatch_event(worker, _session_event("session.retry.scheduled", attempt=1))
    dispatch_event(worker, _session_event("session.execution.started"))
    dispatch_event(worker, _session_event("session.step.started", id="step-1"))

    assert phases == ["Server retry scheduled", "Working"]
    assert worker._retry_scheduled is False
