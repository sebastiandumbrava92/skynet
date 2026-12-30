"""Skynet conversation orchestration: stage facade, tools, bridge, and UI hooks."""

from __future__ import annotations

import json
import threading
import time

import pytest
from PySide6.QtCore import QTimer

from skynet.chat.orchestration import ORCHESTRATION_TOOL_NAMES, Stage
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


class _Queue:
    def __init__(self):
        self.pending = set()

    def has(self, chat_id):
        return chat_id in self.pending


def _make_stage(conversations=None, *, requests=None, queue=None, policy=None,
                defaults=None, connections=None):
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


def test_tool_runtime_merges_external_tools_and_reports_metadata(tmp_path):
    class _Provider:
        @staticmethod
        def definitions():
            return [{
                "type": "function",
                "function": {
                    "name": "skynet_list_chats",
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
            assert name == "skynet_list_chats"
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
    assert names == ["skynet_list_chats"]
    runtime.validate("skynet_list_chats", {"limit": 2, "chat_ids": ["a"]})
    with pytest.raises(ValueError, match="chat_ids\\[0\\] must be a string"):
        runtime.validate("skynet_list_chats", {"chat_ids": [1]})
    with pytest.raises(ValueError, match="must be between"):
        runtime.validate("skynet_list_chats", {"limit": 20})

    output = json.loads(runtime.execute(
        "skynet_list_chats", {"chat_ids": ["a"], "limit": 3}, "call-1"))
    assert output["chat_id"] == "child"
    final_event = reports[-1]
    assert final_event["state"] == "completed"
    assert final_event["metadata"]["chat_id"] == "child"
    assert final_event["metadata"]["state"] == "running"

    disabled = ToolRuntime(
        None, stop, policy={"disabled_tools": ["skynet_list_chats"]},
        external_tools=[provider], include_project_tools=False)
    assert disabled.definitions() == []
    denied = json.loads(disabled.execute("skynet_list_chats", {}, "call-1"))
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
        provider = bridge.provider(
            origin={"kind": "agent", "chat_id": "root", "request_id": "req-1"},
            stop_event=threading.Event())
        results["create"] = provider.execute(
            "skynet_create_chat", {"title": "Child"}, call_id="call-42")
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

    window.requests.pop("req-child")
    chat["messages"].append({"role": "assistant", "content": "done",
                             "created": time.time()})
    status = window.stage.statuses([chat["id"]])["results"][0]
    assert status["outcome"] == "completed"
    assert status["reply"] == "done"

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_api_worker_exposes_orchestration_tools_without_project_root():
    from skynet.chat.orchestration import ORCHESTRATION_TOOL_SCHEMAS
    from skynet.providers.worker import APIWorker

    class _Provider:
        @staticmethod
        def definitions():
            return list(ORCHESTRATION_TOOL_SCHEMAS)

        @staticmethod
        def execute(name, arguments, call_id=""):
            return {}

    class _Bridge:
        def provider(self, origin, stop_event):
            assert origin == {"kind": "agent", "chat_id": "root",
                              "request_id": "req-1"}
            assert stop_event is not None
            return _Provider()

    worker = APIWorker(
        {"id": "p1", "provider": "Ollama", "location": "local",
         "url": "http://localhost:11434"},
        "chat", request_id="req-1", model="m1",
        tools_enabled=True, project_root="",
        app_tools=_Bridge(),
        app_origin={"kind": "agent", "chat_id": "root", "request_id": "req-1"})
    assert worker.tools_enabled is True
    names = {item["function"]["name"] for item in worker.tool_runtime.definitions()}
    assert names == set(ORCHESTRATION_TOOL_NAMES)
    assert "list_files" not in names


def test_generic_tool_card_offers_open_chat_for_orchestration_events(qtbot):
    from skynet.ui.shared.widgets.event_widgets import GenericEventCard

    card = GenericEventCard({
        "id": "call-1", "kind": "agent", "name": "skynet_create_chat",
        "state": "completed", "arguments": {},
        "metadata": {"chat_id": "child", "title": "Child"}, "output": "{}",
    })
    qtbot.addWidget(card)
    emitted = []
    card.open_chat_requested.connect(emitted.append)
    assert not card.open_chat_button.isHidden()
    card.open_chat_button.click()
    assert emitted == ["child"]
