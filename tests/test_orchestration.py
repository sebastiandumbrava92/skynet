"""Skynet conversation orchestration: stage facade, tools, bridge, and UI hooks."""

from __future__ import annotations

import json
import threading
import time

import pytest
from PySide6.QtCore import QTimer

from skynet.chat.orchestration import Stage
from skynet.chat.orchestration_bridge import OrchestrationBridge
from skynet.tools.runtime import ToolRuntime


class _Conversations:
    def __init__(self):
        self.chats = []
        self._next = 0

    def create(self, chat_id=None, **fields):
        self._next += 1
        chat = {"id": chat_id or f"chat-{self._next}", "messages": []}
        chat.update(fields)
        self.chats.append(chat)
        return chat

    def add(self, **fields):
        return self.create(**fields)

    def all(self):
        return self.chats

    def find(self, chat_id):
        return next((chat for chat in self.chats if chat.get("id") == chat_id), None)

    def rename(self, chat_id, title):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["title"] = title
        return chat

    def set_project(self, chat_id, root, **_kwargs):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["project_root"] = root
        return chat

    def set_model(self, chat_id, connection_id, model, connection_name="",
                  **_kwargs):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat["connection_id"] = connection_id
        chat["model"] = model
        if connection_name:
            chat["connection_name"] = connection_name
        return chat

    def update(self, chat_id, **fields):
        chat = self.find(chat_id)
        if chat is None:
            return None
        chat.update(fields)
        return chat

    def delete(self, chat_id):
        chat = self.find(chat_id)
        if chat is not None:
            self.chats.remove(chat)
        return chat


class _Queue:
    def __init__(self):
        self.pending = set()

    def has(self, chat_id):
        return chat_id in self.pending


def _make_stage(conversations=None, *, requests=None, queue=None, policy=None,
                defaults=None, connections=None, **extra):
    conversations = conversations or _Conversations()
    requests = requests if requests is not None else {}
    queue = queue if queue is not None else _Queue()
    events = []
    opened = []
    submitted = []
    created = []
    stopped = []

    def submit(chat_id, text, files, origin, delivery):
        submitted.append({
            "chat_id": chat_id, "text": text, "files": files,
            "origin": origin, "delivery": delivery,
        })
        return True

    def open_chat(chat_id):
        opened.append(chat_id)
        return True

    def stop_chat(chat_id):
        stopped.append(chat_id)
        return True

    def inherited_defaults(origin):
        parent = conversations.find((origin or {}).get("chat_id"))
        if parent is not None and parent.get("connection_id"):
            return {
                "connection_id": parent.get("connection_id"),
                "connection_name": parent.get("connection_name", ""),
                "model": parent.get("model", ""),
                "project_root": parent.get("project_root", ""),
            }
        return {
            "connection_id": "p1",
            "connection_name": "Local",
            "model": "m1",
            "project_root": "/tmp/project",
        }

    stage = Stage(
        chats=conversations.chats,
        conversations=conversations,
        requests=requests,
        queue=queue,
        submit_prompt=submit,
        stop_chat=stop_chat,
        open_chat=open_chat,
        defaults=defaults or inherited_defaults,
        on_chat_created=created.append,
        save=lambda: events.append("save"),
        policy=lambda: dict(policy or {}),
        connections=connections if connections is not None else [
            {"id": "p1", "name": "Local", "selected_model": "m1",
             "default_model": "m1"},
        ],
        **extra,
    )
    return stage, {
        "events": events, "opened": opened, "submitted": submitted,
        "created": created, "stopped": stopped,
        "conversations": conversations, "requests": requests, "queue": queue,
    }


def _root_chat(conversations, chat_id="root"):
    return conversations.add(
        id=chat_id, title="Root", connection_id="p1", connection_name="Local",
        model="m1", project_root="/repo", messages=[],
    )


def test_create_chat_records_lineage_opens_and_prompts_with_origin():
    conversations = _Conversations()
    _root_chat(conversations)
    stage, calls = _make_stage(conversations)
    origin = {"kind": "agent", "chat_id": "root", "request_id": "req-1",
              "call_id": "call-1"}

    result = stage.create_chat(
        title="Investigate", prompt="Look at the parser", open=True,
        origin=origin)

    chat = conversations.find(result["chat_id"])
    assert chat["title"] == "Investigate"
    assert chat["parent_chat_id"] == "root"
    assert chat["parent_call_id"] == "call-1"
    assert chat["parent_request_id"] == "req-1"
    assert chat["orchestration_depth"] == 1
    assert chat["project_root"] == "/repo"
    assert chat["connection_id"] == "p1"
    assert chat["model"] == "m1"
    assert result["prompted"] is True
    assert calls["opened"] == [chat["id"]]
    assert calls["submitted"] == [{
        "chat_id": chat["id"], "text": "Look at the parser", "files": [],
        "origin": origin, "delivery": "steer",
    }]
    assert calls["created"] == [chat]
    assert "save" in calls["events"]


def test_create_chat_requires_a_model_before_prompting():
    conversations = _Conversations()
    stage, _calls = _make_stage(
        conversations,
        defaults=lambda _origin: {},
        connections=[],
    )
    with pytest.raises(ValueError, match="Choose a model"):
        stage.create_chat(prompt="hello")


def test_depth_children_and_ownership_limits_are_enforced():
    conversations = _Conversations()
    _root_chat(conversations)
    unrelated = conversations.add(id="other", title="Other", messages=[])
    policy = {"max_orchestration_depth": 1, "max_children_per_turn": 1}
    stage, calls = _make_stage(conversations, policy=policy)
    origin = {"kind": "agent", "chat_id": "root", "request_id": "req-1",
              "call_id": "call-1"}

    child = stage.create_chat(title="Child", origin=origin)
    with pytest.raises(PermissionError, match="Too many child"):
        stage.create_chat(title="Second child", origin=origin)
    # A new turn gets a fresh per-turn child budget.
    child_2 = stage.create_chat(
        title="Other child",
        origin={**origin, "request_id": "req-2", "call_id": "call-2"})
    assert child_2["chat_id"] != child["chat_id"]

    grandchild_origin = {"kind": "agent", "chat_id": child["chat_id"],
                         "request_id": "req-3", "call_id": "call-3"}
    with pytest.raises(PermissionError, match="depth limit"):
        stage.create_chat(title="Grandchild", origin=grandchild_origin)

    with pytest.raises(PermissionError, match="Only conversations created"):
        stage.send_message(unrelated["id"], "hijack", origin=origin)
    with pytest.raises(PermissionError, match="cannot prompt itself"):
        stage.send_message("root", "loop", origin=origin)
    row = stage.send_message(child["chat_id"], "continue", origin=origin)
    assert row["chat_id"] == child["chat_id"]
    assert calls["submitted"][-1]["origin"] == origin

    with pytest.raises(PermissionError, match="Only conversations created"):
        stage.stop_chat(unrelated["id"], origin=origin)
    stopped = stage.stop_chat(child["chat_id"], origin=origin)
    assert stopped["stopped"] is True
    assert calls["stopped"] == [child["chat_id"]]


def test_statuses_cover_running_waiting_and_terminal_outcomes():
    conversations = _Conversations()
    conversations.add(
        id="done", title="Done",
        messages=[{"role": "user", "content": "hi"},
                  {"role": "assistant", "content": "ready"}])
    conversations.add(
        id="failed", title="Failed",
        messages=[{"role": "user", "content": "hi"},
                  {"role": "assistant", "content": "", "status": "failed",
                   "error": "HTTP 500"}])
    conversations.add(
        id="stopped", title="Stopped",
        messages=[{"role": "user", "content": "hi"},
                  {"role": "assistant", "content": "partial",
                   "status": "stopped"}])
    conversations.add(
        id="approval", title="Approval",
        messages=[{"role": "user", "content": "edit"}])
    conversations.add(
        id="form", title="Form",
        messages=[{"role": "user", "content": "ask"}])
    conversations.add(
        id="queued", title="Queued",
        messages=[{"role": "user", "content": "later"}])
    conversations.add(
        id="inbox", title="Inbox",
        messages=[{"role": "user", "content": "sent",
                   "inbox_status": "waiting"}])
    requests = {
        "r1": {"chat_id": "approval", "awaiting_approval": True},
        "r2": {"chat_id": "form", "forms": {"f1": {"title": "Question"}}},
    }
    queue = _Queue()
    queue.pending.add("queued")
    stage, _calls = _make_stage(
        conversations, requests=requests, queue=queue, connections=[])

    results = {row["chat_id"]: row for row in stage.statuses([
        "done", "failed", "stopped", "approval", "form", "queued", "inbox",
        "missing"])["results"]}
    assert results["done"]["state"] == "idle"
    assert results["done"]["outcome"] == "completed"
    assert results["done"]["reply"] == "ready"
    assert results["done"]["settled"] is True
    assert results["failed"]["outcome"] == "failed"
    assert results["failed"]["error"] == "HTTP 500"
    assert results["stopped"]["outcome"] == "stopped"
    assert results["approval"]["state"] == "waiting"
    assert results["approval"]["needs"] == "approval"
    assert results["approval"]["settled"] is True
    assert results["form"]["needs"] == "form"
    assert results["queued"]["state"] == "running"
    assert results["queued"]["settled"] is False
    assert results["inbox"]["state"] == "running"
    assert results["missing"]["state"] == "unknown"
    assert results["missing"]["settled"] is True

    running = stage.list_chats(status="running")
    assert {row["chat_id"] for row in running["chats"]} == {"queued", "inbox"}
    found = stage.list_chats(query="appro")
    assert [row["chat_id"] for row in found["chats"]] == ["approval"]


def test_read_chat_returns_bounded_tail_and_origin_metadata():
    conversations = _Conversations()
    conversations.add(
        id="child", title="Child",
        parent_chat_id="root", orchestration_depth=1,
        messages=[
            {"role": "user", "content": "old"},
            {"role": "assistant", "content": "old reply"},
            {"role": "user", "content": "fresh",
             "origin": {"kind": "agent", "chat_id": "root",
                        "call_id": "call-1"}},
            {"role": "assistant", "content": "new reply",
             "tool_events": [{"name": "read_file", "state": "completed"}]},
        ])
    stage, _calls = _make_stage(conversations, connections=[])

    read = stage.read_chat("child", tail=2)
    assert [item["role"] for item in read["messages"]] == ["user", "assistant"]
    assert read["messages"][0]["origin"] == {
        "kind": "agent", "chat_id": "root", "call_id": "call-1"}
    assert read["messages"][1]["tools"] == ["read_file"]
    assert read["parent_chat_id"] == "root"
    assert read["depth"] == 1
    assert read["reply"] == "new reply"
    with pytest.raises(ValueError, match="Conversation not found"):
        stage.read_chat("missing")


def test_status_phases_wait_until_and_revision_reads():
    conversations = _Conversations()
    conversations.add(
        id="done", title="Done", updated=10,
        messages=[{"role": "user", "content": "hi"},
                  {"role": "assistant", "content": "ready"}])
    conversations.add(
        id="blocked", title="Blocked", updated=20,
        messages=[{"role": "user", "content": "edit"}])
    conversations.add(
        id="inbox", title="Inbox", updated=30,
        messages=[{"role": "user", "content": "sent",
                   "inbox_status": "waiting"}])
    requests = {"r1": {"chat_id": "blocked", "awaiting_approval": True}}
    stage, _calls = _make_stage(
        conversations, requests=requests, connections=[])

    rows = {row["chat_id"]: row for row in stage.statuses(
        ["done", "blocked", "inbox"])["results"]}
    assert rows["done"]["phase"] == "terminal"
    assert rows["done"]["terminal"] is True
    assert rows["done"]["blocked"] is False
    assert rows["done"]["revision"].startswith("2:")
    assert rows["blocked"]["phase"] == "blocked"
    assert rows["blocked"]["terminal"] is False
    assert rows["blocked"]["blocked"] is True
    assert rows["blocked"]["waiting_for"] == "approval"
    assert rows["blocked"]["settled"] is True
    assert rows["inbox"]["phase"] == "queued"
    assert rows["inbox"]["terminal"] is False

    first = stage.read_chat("done", tail=1)
    assert [item["content"] for item in first["messages"]] == ["ready"]
    assert first["revision"] == first["next_revision"]
    assert first["total_messages"] == 2
    conversations.find("done")["messages"].append(
        {"role": "user", "content": "again"})
    incremental = stage.read_chat("done", after_revision=first["revision"])
    assert [item["content"] for item in incremental["messages"]] == ["again"]
    assert incremental["total_messages"] == 3
    assert incremental["revision"] != first["revision"]

    for index in range(5):
        conversations.find("done")["messages"].append(
            {"role": "user", "content": f"burst-{index}"})
    first_page = stage.read_chat(
        "done", tail=2, after_revision=incremental["next_revision"])
    assert [item["content"] for item in first_page["messages"]] == [
        "burst-0", "burst-1"]
    assert first_page["first_index"] == 3
    assert first_page["has_more"] is True
    second_page = stage.read_chat(
        "done", tail=2, after_revision=first_page["next_revision"])
    assert [item["content"] for item in second_page["messages"]] == [
        "burst-2", "burst-3"]
    assert second_page["first_index"] == 5
    assert second_page["has_more"] is True
    last_page = stage.read_chat(
        "done", tail=2, after_revision=second_page["next_revision"])
    assert [item["content"] for item in last_page["messages"]] == ["burst-4"]
    assert last_page["has_more"] is False
    assert last_page["next_revision"] == last_page["revision"]


def test_wait_terminal_ignores_blocked_children(qtbot):
    conversations = _Conversations()
    conversations.add(
        id="blocked", title="Blocked", updated=1,
        messages=[{"role": "user", "content": "edit"}])
    requests = {"r1": {"chat_id": "blocked", "awaiting_approval": True}}
    stage, _calls = _make_stage(
        conversations, requests=requests, connections=[])
    bridge = OrchestrationBridge(stage)
    results = {}

    def work():
        results["settled"] = bridge.client().wait(
            ["blocked"], timeout_seconds=1, until="settled")
        results["terminal"] = bridge.client().wait(
            ["blocked"], timeout_seconds=0.25, until="terminal")

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=4000)
    worker.join(timeout=1)
    assert results["settled"]["timed_out"] is False
    assert results["settled"]["until"] == "settled"
    assert results["settled"]["blocked_chat_ids"] == ["blocked"]
    assert results["terminal"]["timed_out"] is True
    assert results["terminal"]["until"] == "terminal"


def test_create_chat_labels_idempotency_tree_and_result():
    conversations = _Conversations()
    _root_chat(conversations)
    stage, calls = _make_stage(conversations)
    origin = {"kind": "agent", "chat_id": "root", "request_id": "req-1",
              "call_id": "call-1"}

    first = stage.create_chat(
        title="Audit", prompt="check", label="audit",
        idempotency_key="audit-1", origin=origin)
    retry = stage.create_chat(
        title="Different title", prompt="again", label="other",
        idempotency_key="audit-1", origin=origin)
    assert retry["chat_id"] == first["chat_id"]
    assert retry["deduplicated"] is True
    assert first["deduplicated"] is False
    chat = conversations.find(first["chat_id"])
    assert chat["orchestration_label"] == "audit"
    assert chat["orchestration_idempotency_key"] == "audit-1"
    assert len(calls["submitted"]) == 1

    grandchild = stage.create_chat(
        title="Nested", label="deeper",
        origin={"kind": "agent", "chat_id": chat["id"],
                "request_id": "req-2", "call_id": "call-2"})
    by_label = stage.list_chats(label="audit")
    assert [row["chat_id"] for row in by_label["chats"]] == [chat["id"]]
    by_key = stage.list_chats(idempotency_key="audit-1")
    assert [row["chat_id"] for row in by_key["chats"]] == [chat["id"]]
    assert by_key["chats"][0]["idempotency_key"] == "audit-1"
    children = stage.list_chats(parent_chat_id="root")
    assert {row["chat_id"] for row in children["chats"]} == {chat["id"]}
    subtree = stage.list_chats(root_chat_id="root")
    assert {row["chat_id"] for row in subtree["chats"]} == {
        "root", chat["id"], grandchild["chat_id"]}
    tree = stage.tree("root")
    assert [row["depth"] for row in tree["chats"]] == [0, 1, 2]

    conversations.find(chat["id"])["messages"] = [
        {"role": "user", "content": "check"},
        {"role": "assistant", "content": "all good",
         "metrics": {"context_tokens": 123},
         "tool_events": [
             {"name": "write_file", "kind": "file_edit", "state": "completed",
              "metadata": {"path": "src/a.py", "changed": True,
                           "additions": 2, "deletions": 1}},
             {"name": "run_command", "kind": "shell", "state": "completed",
              "metadata": {"command": "pytest", "exit_code": 0}},
         ]},
    ]
    result = stage.result_chat(chat["id"])
    assert result["phase"] == "terminal"
    assert result["outcome"] == "completed"
    assert result["changed_files"] == ["src/a.py"]
    assert result["summary"]["changed_files"] == 1
    assert result["summary"]["additions"] == 2
    assert result["commands"] == [
        {"command": "pytest", "state": "completed", "exit_code": 0}]
    assert result["metrics"] == {"context_tokens": 123}


def test_orchestration_errors_expose_stable_codes():
    from skynet.chat.orchestration import (
        ChatNotFoundError,
        ModelRequiredError,
    )

    conversations = _Conversations()
    _root_chat(conversations)
    stage, _calls = _make_stage(conversations)
    stage_empty, _ = _make_stage(
        conversations, defaults=lambda _origin: {}, connections=[])
    with pytest.raises(ChatNotFoundError) as exc:
        stage.read_chat("missing")
    assert exc.value.code == "not_found"
    with pytest.raises(ModelRequiredError) as exc:
        stage_empty.create_chat(prompt="hello")
    assert exc.value.code == "model_required"


def test_python_client_handles_spawn_many_and_children():
    conversations = _Conversations()
    _root_chat(conversations)
    stage, _calls = _make_stage(conversations)
    bridge = OrchestrationBridge(stage)
    client = bridge.client(origin={
        "kind": "agent", "chat_id": "root", "request_id": "req-1"})

    handles = client.spawn_many([
        {"title": "One", "label": "one"},
        {"title": "Two", "prompt": "work", "label": "two"},
    ])
    assert [handle.title for handle in handles] == ["One", "Two"]
    assert all(handle.chat_id for handle in handles)
    assert handles[1].status()["chat_id"] == handles[1].chat_id
    assert handles[1].result()["label"] == "two"
    sent = handles[0].send("follow up")
    assert sent["accepted"] is True
    assert sent["delivery"] == "steer"
    assert handles[0].read()["messages"] == []
    assert handles[0].result()["chat_id"] == handles[0].chat_id

    parent = client.chat("root")
    child = parent.spawn(title="Three", label="three")
    assert {item.chat_id for item in parent.children()} == {
        handles[0].chat_id, handles[1].chat_id, child.chat_id}
    assert client.tree("root")["root_chat_id"] == "root"
    assert [row["chat_id"] for row in client.list_chats(
        label="three")["chats"]] == [child.chat_id]
    scoped = client.with_origin({"kind": "agent", "chat_id": "root"})
    assert scoped.origin["chat_id"] == "root"

    retry = client.spawn(
        title="One retry", idempotency_key="one", label="one",
        origin={"chat_id": "root", "request_id": "req-1"})
    first = client.spawn(
        title="Keyed", idempotency_key="key-1", label="keyed",
        origin={"chat_id": "root", "request_id": "req-1"})
    assert first.deduplicated is False
    duplicate = client.spawn(
        title="Keyed again", idempotency_key="key-1",
        origin={"chat_id": "root", "request_id": "req-1"})
    assert duplicate.deduplicated is True
    assert duplicate.chat_id == first.chat_id
    assert first.parent().chat_id == "root"
    deleted = client.delete_chats([child])
    assert deleted["count"] == 1
    assert deleted["failed"] == []
    assert retry.chat_id != first.chat_id


def test_tool_runtime_merges_external_tools_and_reports_metadata(tmp_path):
    class _Provider:
        @staticmethod
        def definitions():
            return [{
                "type": "function",
                "function": {
                    "name": "external_probe",
                    "description": "List chats",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "limit": {"type": "integer", "minimum": 1,
                                      "maximum": 10},
                            "chat_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 1,
                            },
                        },
                        "required": [],
                        "additionalProperties": False,
                    },
                },
            }]

        def execute(self, name, arguments, call_id=""):
            assert name == "external_probe"
            assert call_id == "call-1"
            return {"chat_id": "child", "state": "running", "limit": arguments.get("limit")}

    reports = []
    stop = threading.Event()
    provider = _Provider()
    runtime = ToolRuntime(
        None, stop, policy={"disabled_tools": []},
        report=reports.append, external_tools=[provider],
        include_project_tools=False)

    names = [item["function"]["name"] for item in runtime.definitions()]
    assert names == ["external_probe"]
    runtime.validate("external_probe", {"limit": 2, "chat_ids": ["a"]})
    with pytest.raises(ValueError, match="chat_ids\\[0\\] must be a string"):
        runtime.validate("external_probe", {"chat_ids": [1]})
    with pytest.raises(ValueError, match="must be between"):
        runtime.validate("external_probe", {"limit": 20})

    output = json.loads(runtime.execute(
        "external_probe", {"chat_ids": ["a"], "limit": 3}, "call-1"))
    assert output["chat_id"] == "child"
    final_event = reports[-1]
    assert final_event["state"] == "completed"
    assert final_event["metadata"]["chat_id"] == "child"
    assert final_event["metadata"]["state"] == "running"

    disabled = ToolRuntime(
        None, stop, policy={"disabled_tools": ["external_probe"]},
        external_tools=[provider], include_project_tools=False)
    assert disabled.definitions() == []
    denied = json.loads(disabled.execute("external_probe", {}, "call-1"))
    assert "Unknown or disabled tool" in denied["error"]


def test_bridge_marshals_worker_calls_and_polls_wait_until_settled(qtbot):
    class _Stage:
        def __init__(self):
            self.calls = []
            self.done = False

        def _remember(self, method, params):
            self.calls.append({
                "method": method,
                "params": dict(params),
                "main": threading.current_thread() is threading.main_thread(),
            })

        def list_chats(self, **params):
            self._remember("list_chats", params)
            return {"chats": []}

        def statuses(self, chat_ids):
            self._remember("statuses", {"chat_ids": list(chat_ids)})
            if self.done:
                return {"results": [{
                    "chat_id": "child", "title": "Child", "state": "idle",
                    "settled": True, "outcome": "completed",
                    "reply": "finished", "error": "", "needs": None,
                }]}
            return {"results": [{
                "chat_id": "child", "title": "Child", "state": "running",
                "settled": False, "outcome": "", "reply": "",
                "error": "", "needs": None,
            }]}

        def create_chat(self, **params):
            self._remember("create_chat", params)
            return {"chat_id": "new", "prompted": False}

    stage = _Stage()
    bridge = OrchestrationBridge(stage)
    results = {}

    def work():
        client = bridge.client(origin={
            "kind": "agent", "chat_id": "root", "request_id": "req-1"})
        results["list"] = client.list_chats()
        results["create"] = client.create_chat(
            title="Child", origin={"call_id": "call-42"})
        results["wait"] = client.wait(
            ["child"], mode="all", timeout_seconds=5)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    QTimer.singleShot(120, lambda: setattr(stage, "done", True))
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=5000)
    worker.join(timeout=1)

    assert results["list"] == {"chats": []}
    assert results["create"]["chat_id"] == "new"
    assert results["wait"]["timed_out"] is False
    assert results["wait"]["results"][0]["reply"] == "finished"
    assert all(call["main"] for call in stage.calls)
    create_call = next(call for call in stage.calls
                       if call["method"] == "create_chat")
    assert create_call["params"]["origin"]["call_id"] == "call-42"
    assert create_call["params"]["origin"]["request_id"] == "req-1"


def test_bridge_wait_times_out_and_honors_cancellation(qtbot):
    class _Stage:
        def statuses(self, chat_ids):
            return {"results": [{
                "chat_id": chat_ids[0], "title": "Child", "state": "running",
                "settled": False, "outcome": "", "reply": "",
                "error": "", "needs": None,
            }]}

    bridge = OrchestrationBridge(_Stage())
    results = {}

    def timed_out():
        results["timeout"] = bridge.client().wait(
            ["child"], mode="all", timeout_seconds=0.25)

    worker = threading.Thread(target=timed_out, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=5000)
    worker.join(timeout=1)
    assert results["timeout"]["timed_out"] is True

    stop = threading.Event()
    stop.set()
    errors = {}

    def cancelled():
        try:
            bridge.client(stop_event=stop).wait(
                ["child"], mode="all", timeout_seconds=5)
        except InterruptedError as exc:
            errors["error"] = str(exc)

    worker = threading.Thread(target=cancelled, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=5000)
    worker.join(timeout=1)
    assert "stopped" in errors["error"]


def test_window_stage_opens_child_chat_and_attaches_prompt_origin(
        qtbot, profile_home, monkeypatch):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.connections[:] = [{
        "id": "p1", "name": "Local", "provider": "Ollama",
        "location": "local", "url": "http://localhost:11434",
        "models": ["m1"], "default_model": "m1", "selected_model": "m1",
    }]
    window.workspace_feature.refresh_connection_choices(select="p1", save=False)
    window.conversations.create(
        id="root", title="Root", connection_id="p1", connection_name="Local",
        model="m1", project_root=str(profile_home), messages=[])

    runtime = window.chat_runtime_feature

    def fake_start(chat, profile, model, user_message, queued, **kwargs):
        request_id = "req-child"
        window.requests[request_id] = {
            "kind": "chat", "chat_id": chat["id"], "connection_id": profile["id"],
            "connection_name": profile["name"], "model": model,
            "content": "", "thinking": "", "execution_steps": [],
            "started_at": time.monotonic(),
        }
        return request_id

    monkeypatch.setattr(runtime, "_start_submission_worker", fake_start)
    origin = {"kind": "agent", "chat_id": "root", "request_id": "req-root",
              "call_id": "call-9"}
    created = window.stage.create_chat(
        title="Child chat", prompt="Please inspect the parser", open=True,
        origin=origin)

    chat = window.conversations.find(created["chat_id"])
    assert chat is not None
    assert window.active_chat_id == chat["id"]
    assert window.shell_feature.current_page == "Chat"
    assert chat["messages"][0]["origin"] == origin
    assert chat["title"] == "Child chat"
    assert chat["parent_chat_id"] == "root"
    assert created["state"] == "running"
    assert window.chat_page_feature.rendered_chat_id == chat["id"]
    # The created chat is visible in recents/session state immediately.
    assert chat["id"] in window.session_chat_ids
    assert chat["id"] in window.recents.recent_ids()
    recent_titles = [
        entry["title"] for entry in
        window.shell_feature.sidebar_recent_panel.entries()
    ]
    assert recent_titles[0] == "Child chat"
    dock_ids = [
        entry["id"] for entry in
        window.shell_feature.sidebar_chat_dock.entries()
    ]
    assert chat["id"] in dock_ids

    window.requests.pop("req-child")
    chat["messages"].append({"role": "assistant", "content": "done",
                             "created": time.time()})
    status = window.stage.statuses([chat["id"]])["results"][0]
    assert status["outcome"] == "completed"
    assert status["reply"] == "done"

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_api_worker_does_not_expose_skynet_control_tools(tmp_path):
    from skynet.providers.worker import APIWorker

    profile = {
        "id": "p1", "provider": "Ollama", "location": "local",
        "url": "http://localhost:11434",
    }
    worker = APIWorker(
        profile, "chat", request_id="req-1", model="m1",
        tools_enabled=True, project_root="")
    assert worker.tools_enabled is False
    assert worker.tool_runtime.definitions() == []

    rooted = APIWorker(
        profile, "chat", request_id="req-2", model="m1",
        tools_enabled=True, project_root=str(tmp_path))
    names = {
        item["function"]["name"]
        for item in rooted.tool_runtime.definitions()
    }
    assert names
    assert not any(name.startswith("skynet_") for name in names)


def test_generic_tool_card_offers_open_chat_for_chat_metadata(qtbot):
    from skynet.ui.shared.widgets.event_widgets import GenericEventCard

    card = GenericEventCard({
        "id": "call-1", "kind": "tool", "name": "create_chat",
        "state": "completed", "arguments": {},
        "metadata": {"chat_id": "child", "title": "Child"}, "output": "{}",
    })
    qtbot.addWidget(card)
    emitted = []
    card.open_chat_requested.connect(emitted.append)
    assert not card.open_chat_button.isHidden()
    card.open_chat_button.click()
    assert emitted == ["child"]


def test_stage_lists_filters_pagination_and_exposes_metadata():
    conversations = _Conversations()
    conversations.add(
        id="a", title="Alpha", model="m1", connection_id="p1",
        connection_name="Local", project_root="/one", favorite=True,
        archived=False, messages=[])
    conversations.add(
        id="b", title="Beta", model="m2", connection_id="p2",
        connection_name="Remote", project_root="/two", favorite=False,
        archived=True, messages=[])
    conversations.add(
        id="c", title="Gamma", model="m1", connection_id="p1",
        connection_name="Local", project_root="/one", favorite=False,
        archived=False, messages=[])
    stage, _calls = _make_stage(conversations)

    listed = stage.list_chats(limit=1, offset=0)
    assert listed["total"] == 3
    assert listed["has_more"] is True
    assert len(listed["chats"]) == 1
    page = stage.list_chats(limit=1, offset=1)
    assert page["offset"] == 1
    assert page["has_more"] is True
    assert stage.list_chats(favorite=True)["total"] == 1
    assert stage.list_chats(archived=True)["total"] == 1
    assert stage.list_chats(project_root="/one")["total"] == 2
    assert stage.list_chats(model="m2")["total"] == 1
    assert stage.list_chats(connection_id="p1")["total"] == 2
    row = stage.list_chats(query="alpha")["chats"][0]
    assert row["project_root"] == "/one"
    assert row["favorite"] is True
    assert row["model"] == "m1"
    status = stage.statuses(["a"])["results"][0]
    assert status["connection_name"] == "Local"
    assert status["project_root"] == "/one"


def test_stage_metadata_mutations_discovery_and_export(tmp_path):
    from skynet.chat.orchestration import InvalidArgumentError

    conversations = _Conversations()
    conversations.add(
        id="chat", title="Original", model="m1", connection_id="p1",
        connection_name="Local", project_root="", messages=[
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ])
    connections = [{
        "id": "p1", "name": "Local", "provider": "Ollama", "location": "local",
        "url": "http://localhost:11434", "api_key": "secret-value",
        "models": ["m1", "m2"], "selected_model": "m1",
        "default_model": "m1", "context_length": 8192,
        "model_metadata": {"m1": {"capabilities": ["tools"]}},
    }, {
        "id": "p2", "name": "Remote", "provider": "OpenAI", "location": "remote",
        "url": "https://example.test", "models": ["m3"],
    }]
    stage, _calls = _make_stage(conversations, connections=connections)
    project = tmp_path / "project"
    project.mkdir()

    defaults = stage.get_defaults()
    assert defaults["connection_id"] == "p1"
    listed_connections = stage.list_connections()
    assert [item["connection_id"] for item in listed_connections["connections"]] == [
        "p1", "p2"]
    assert "secret-value" not in str(listed_connections)
    assert stage.list_models("p1")["models"] == ["m1", "m2"]
    assert "model_metadata" not in stage.list_models("p1")
    assert "model_metadata" in stage.list_models("p1", include_metadata=True)
    assert stage.list_models()["connections"][0]["connection_id"] == "p1"
    with pytest.raises(InvalidArgumentError):
        stage.list_models("missing")

    renamed = stage.rename_chat("chat", "Renamed")
    assert renamed["title"] == "Renamed"
    with pytest.raises(InvalidArgumentError):
        stage.rename_chat("chat", "  ")
    moved = stage.set_project("chat", str(project))
    assert moved["project_root"] == str(project.resolve())
    model = stage.set_model("chat", "m2")
    assert model["model"] == "m2"
    assert model["connection_id"] == "p1"
    model = stage.set_model("chat", "m3", "p2")
    assert model["connection_id"] == "p2"
    assert model["connection_name"] == "Remote"
    with pytest.raises(InvalidArgumentError):
        stage.set_model("chat", "m3", "missing")
    assert stage.set_favorite("chat", True)["favorite"] is True
    assert stage.set_archived("chat", True)["archived"] is True
    updated = stage.update_chat(
        "chat", title="Final", project_root="", favorite=False,
        archived=False)
    assert updated["title"] == "Final"
    assert updated["project_root"] == ""
    assert updated["favorite"] is False
    assert updated["archived"] is False
    with pytest.raises(InvalidArgumentError):
        stage.update_chat("chat", unknown=1)
    with pytest.raises(InvalidArgumentError):
        stage.update_chat("chat", title="Should not stick",
                          favorite="yes")
    assert conversations.find("chat")["title"] == "Final"

    exported = stage.export_chat("chat", "markdown")
    assert exported["format"] == "markdown"
    assert "# Final" in exported["content"]
    assert "hello" in exported["content"]
    assert stage.export_chat("chat", "json")["format"] == "json"
    with pytest.raises(InvalidArgumentError):
        stage.export_chat("chat", "html")
    deleted = stage.delete_chat("chat")
    assert deleted["deleted"] is True
    assert conversations.find("chat") is None
    with pytest.raises(ValueError, match="not found"):
        stage.delete_chat("chat")


def test_stage_exposes_and_resolves_pending_approvals_and_forms():
    conversations = _Conversations()
    conversations.add(id="approval", title="Approval", messages=[])
    conversations.add(id="form", title="Form", messages=[])
    requests = {
        "req-approval": {
            "chat_id": "approval", "kind": "chat", "awaiting_approval": True,
            "tool_events": [{
                "id": "call-1", "name": "run_command",
                "state": "awaiting_approval",
                "arguments": {"command": "pytest"},
                "metadata": {"cwd": "."},
            }],
        },
        "req-form": {
            "chat_id": "form", "kind": "chat",
            "forms": {
                "form-1": {
                    "id": "form-1", "title": "Choose",
                    "fields": [{"id": "answer"}], "_draft": "private",
                },
            },
        },
    }
    resolved = []
    stage, _calls = _make_stage(
        conversations,
        requests=requests,
        resolve_approval=lambda chat_id, call_id, allowed, always: (
            resolved.append(("approval", chat_id, call_id, allowed, always))
            or True),
        resolve_form=lambda chat_id, form_id, answer, dismiss: (
            resolved.append(("form", chat_id, form_id, answer, dismiss))
            or True),
    )

    approval_status = stage.statuses(["approval"])["results"][0]
    assert approval_status["needs"] == "approval"
    assert approval_status["pending_approvals"] == [{
        "request_id": "req-approval", "call_id": "call-1",
        "name": "run_command", "arguments": {"command": "pytest"},
        "metadata": {"cwd": "."},
    }]
    result = stage.resolve_approval("approval", always=True)
    assert result["resolved"] is True
    assert result["allowed"] is True
    assert resolved[-1] == (
        "approval", "approval", "call-1", True, True)

    form_status = stage.statuses(["form"])["results"][0]
    assert form_status["needs"] == "form"
    pending = form_status["pending_forms"][0]
    assert pending["form_id"] == "form-1"
    assert pending["form"]["title"] == "Choose"
    assert "_draft" not in pending["form"]
    form_result = stage.resolve_form("form", answer={"answer": "yes"})
    assert form_result["action"] == "submit"
    assert resolved[-1] == (
        "form", "form", "form-1", {"answer": "yes"}, False)
    stage.resolve_form("form", form_id="form-1", dismiss=True)
    assert resolved[-1] == ("form", "form", "form-1", None, True)
    with pytest.raises(ValueError, match="no pending approval"):
        stage.resolve_approval("form")
    with pytest.raises(ValueError, match="no pending form"):
        stage.resolve_form("approval", answer={})


def test_parent_chat_id_cannot_escape_origin_ownership():
    from skynet.chat.orchestration import ChatNotOwnedError

    conversations = _Conversations()
    _root_chat(conversations)
    conversations.add(id="other", title="Other", messages=[])
    stage, _calls = _make_stage(conversations)
    origin = {"kind": "agent", "chat_id": "root", "request_id": "req-1"}

    with pytest.raises(ChatNotOwnedError):
        stage.create_chat(
            title="Escape", parent_chat_id="other", origin=origin)
    created = stage.create_chat(title="Child", parent_chat_id="root",
                                origin=origin)
    assert created["parent_chat_id"] == "root"


def test_client_ask_sends_waits_and_returns_result(qtbot):
    calls = []

    class _Stage:
        def send_message(self, **params):
            calls.append(("send_message", params))
            return {"chat_id": "child", "accepted": True}

        def statuses(self, chat_ids):
            return {"results": [{
                "chat_id": chat_ids[0], "title": "Child", "state": "idle",
                "settled": True, "outcome": "completed",
                "reply": "ready", "error": "", "needs": None,
            }]}

        def result_chat(self, chat_id):
            calls.append(("result_chat", {"chat_id": chat_id}))
            return {"chat_id": chat_id, "reply": "ready",
                    "outcome": "completed"}

    bridge = OrchestrationBridge(_Stage())
    results = {}

    def work():
        results["result"] = bridge.client().chat("child").ask(
            "do it", timeout_seconds=2)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=4000)
    worker.join(timeout=1)
    assert results["result"]["reply"] == "ready"
    assert results["result"]["timed_out"] is False
    assert calls[0][0] == "send_message"
    assert calls[0][1]["text"] == "do it"
