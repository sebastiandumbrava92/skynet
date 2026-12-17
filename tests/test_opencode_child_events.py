"""Child-session event routing for OpenCode subagent followers."""

from skynet.providers.opencode.agent_worker import OpenCodeAgentWorker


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


def test_child_shell_completion_uses_shell_terminal_state():
    worker = _worker()
    child = worker._new_subagent("child-1")

    worker._handle_child_event(child, "session.shell.ended", {
        "id": "shell-1",
        "shellID": "shell-1",
        "name": "shell",
        "status": "completed",
        "exit": 0,
        "output": {"output": "done"},
    }, {})

    event = child["tool_events"][-1]
    assert event["id"] == "child-1:shell-1"
    assert event["kind"] == "shell"
    assert event["state"] == "completed"


def test_child_inbox_event_ignores_a_non_synthetic_item():
    worker = _worker()
    child = worker._new_subagent("child-1")

    worker._handle_child_event(child, "session.inbox.enqueued", {
        "item": {"id": "item-1", "type": "steer"},
    }, {})

    assert child["tool_events"] == []


def test_child_synthetic_inbox_shell_merges_completion():
    worker = _worker()
    child = worker._new_subagent("child-1")

    worker._handle_child_event(child, "session.inbox.enqueued", {
        "item": {
            "id": "item-1",
            "type": "synthetic",
            "payload": {
                "metadata": {
                    "source": "shell",
                    "shell_id": "shell-1",
                    "status": "completed",
                    "exit": 0,
                },
                "text": '<shell id="shell-1" state="completed">\ndone\n</shell>',
            },
        },
    }, {})

    event = child["tool_events"][-1]
    assert event["id"] == "child-1:shell-1"
    assert event["state"] == "completed"
    assert event["output"] == "done"
