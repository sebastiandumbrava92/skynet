"""Local Python control API: IPC server, client, and running-window wiring."""

from __future__ import annotations

import threading

import pytest

from skynet.control import (
    ChatNotFoundError,
    InvalidArgumentError,
    SkynetClient,
    SkynetNotRunningError,
    WaitCancelledError,
)


def test_control_server_roundtrip_without_qt_event_loop(tmp_path):
    from skynet.chat.control_server import ControlServer

    class _Bridge:
        def __init__(self):
            self.calls = []

        def call(self, method, params):
            self.calls.append((method, dict(params)))
            if method == "list_chats":
                return {"chats": []}
            if method == "create_chat":
                return {"chat_id": "c1", "title": params.get("title", "")}
            if method == "statuses":
                return {"results": [{
                    "chat_id": "c1", "title": "Child", "state": "running",
                    "settled": False, "outcome": "", "reply": "",
                    "error": "", "needs": None,
                }]}
            raise AssertionError(method)

    bridge = _Bridge()
    server = ControlServer(bridge, tmp_path)
    server.start()
    try:
        client = SkynetClient(home=tmp_path)
        assert client.ping()["name"] == "Skynet"
        assert client.ping()["api_version"] == 1
        assert client.list_chats() == {"chats": []}
        assert client.create_chat(title="Explicit") == {
            "chat_id": "c1", "title": "Explicit"}
        assert client.wait("c1", timeout_seconds=0.1)["timed_out"] is True
        create_call = next(
            params for method, params in bridge.calls
            if method == "create_chat")
        assert create_call["origin"]["kind"] == "python"
        with pytest.raises(InvalidArgumentError):
            client._request("not_a_control_method", {})
    finally:
        server.stop()

    with pytest.raises(SkynetNotRunningError):
        SkynetClient(home=tmp_path).ping()


def test_control_server_delegates_wait_and_honors_cancellation(tmp_path):
    from skynet.chat.control_server import ControlServer

    wait_calls = []

    class _BridgeClient:
        def wait(self, chat_ids, *, mode, timeout_seconds, until):
            wait_calls.append({
                "chat_ids": list(chat_ids), "mode": mode,
                "timeout_seconds": timeout_seconds, "until": until,
            })
            return {
                "results": [{"chat_id": "c1", "state": "idle",
                             "settled": True}],
                "settled_chat_ids": ["c1"],
                "blocked_chat_ids": [],
                "until": until,
                "timed_out": False,
            }

    class _Bridge:
        def call(self, method, params):
            raise AssertionError(method)

        def client(self):
            return _BridgeClient()

    server = ControlServer(_Bridge(), tmp_path)
    server.start()
    try:
        client = SkynetClient(home=tmp_path)
        waited = client.wait("c1", timeout_seconds=2)
        assert waited["timed_out"] is False
        assert wait_calls == [{
            "chat_ids": ["c1"], "mode": "all",
            "timeout_seconds": 2.0, "until": "settled",
        }]
        stop = threading.Event()
        stop.set()
        with pytest.raises(WaitCancelledError):
            client.wait("c1", timeout_seconds=5, stop_event=stop)
    finally:
        server.stop()


def test_control_client_controls_running_window(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    client = SkynetClient(home=profile_home)
    assert client.endpoint.exists()
    results = {}
    errors = []

    def work():
        try:
            results["ping"] = client.ping()
            created = client.create_chat(title="From Python", label="script")
            results["created"] = created
            handle = client.chat(created["chat_id"])
            results["status"] = handle.status()
            results["listed"] = client.list_chats(label="script")
            results["read"] = handle.read()
            results["result"] = handle.result()
            handle.spawn(title="Child")
            results["children"] = [
                item.chat_id for item in handle.children()]
            results["tree"] = client.tree(created["chat_id"])
            results["opened"] = client.open_chat(created["chat_id"])
            try:
                client.read_chat("missing")
            except ChatNotFoundError as exc:
                results["missing_code"] = exc.code
        except Exception as exc:  # noqa: BLE001 - asserted below
            errors.append(exc)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=10000)
    worker.join(timeout=1)

    assert not errors
    assert results["ping"]["name"] == "Skynet"
    created = results["created"]
    assert created["title"] == "From Python"
    assert created["label"] == "script"
    assert results["status"]["chat_id"] == created["chat_id"]
    assert results["listed"]["chats"][0]["chat_id"] == created["chat_id"]
    assert results["read"]["messages"] == []
    assert results["result"]["label"] == "script"
    assert len(results["children"]) == 1
    assert {row["chat_id"] for row in results["tree"]["chats"]} == {
        created["chat_id"], results["children"][0]}
    assert results["opened"]["chat_id"] == created["chat_id"]
    assert results["missing_code"] == "not_found"

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not client.endpoint.exists(), timeout=5000)
    with pytest.raises(SkynetNotRunningError):
        client.ping()


def test_control_client_covers_discovery_metadata_and_chat_management(
        qtbot, profile_home, tmp_path):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.connections[:] = [{
        "id": "p1", "name": "Local", "provider": "Ollama", "location": "local",
        "url": "http://localhost:11434", "api_key": "secret-key",
        "models": ["m1", "m2"], "selected_model": "m1",
        "default_model": "m1", "context_length": 8192,
        "model_metadata": {"m1": {"capabilities": ["tools"]}},
    }]
    window.workspace_feature.refresh_connection_choices(select="p1", save=False)
    project = tmp_path / "project"
    project.mkdir()
    client = SkynetClient(home=profile_home)
    results = {}
    errors = []

    def work():
        try:
            results["defaults"] = client.get_defaults()
            results["connections"] = client.list_connections()
            results["models"] = client.list_models("p1")
            results["metadata"] = client.list_models("p1", include_metadata=True)
            created = client.create_chat(
                title="Managed", model="m1", connection_id="p1")
            results["created"] = created
            chat = client.chat(created["chat_id"])
            results["renamed"] = chat.rename("Renamed")
            results["project"] = chat.set_project(str(project))
            results["model"] = chat.set_model("m2")
            results["favorite"] = chat.set_favorite(True)
            results["archived"] = chat.set_archived(True)
            results["updated"] = chat.update(
                title="Updated", project_root=str(project),
                favorite=False, archived=False)
            results["status"] = chat.status()
            results["export"] = chat.export("markdown")
            results["list"] = client.list_chats(
                model="m2", favorite=False, offset=0, limit=1)
            child = chat.spawn(title="Child")
            results["deleted"] = child.delete()
            results["deleted_status"] = client.status(child.chat_id)
            try:
                chat.resolve_approval()
            except Exception as exc:  # noqa: BLE001 - asserted below
                results["approval_error"] = type(exc).__name__
        except Exception as exc:  # noqa: BLE001 - asserted below
            errors.append(exc)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    qtbot.waitUntil(lambda: not worker.is_alive(), timeout=10000)
    worker.join(timeout=1)

    assert not errors
    assert results["defaults"]["connection_id"] == "p1"
    assert results["connections"]["connections"][0]["name"] == "Local"
    assert "secret-key" not in str(results["connections"])
    assert results["models"]["models"] == ["m1", "m2"]
    assert "model_metadata" in results["metadata"]
    assert results["created"]["model"] == "m1"
    assert results["renamed"]["title"] == "Renamed"
    assert results["project"]["project_root"] == str(project.resolve())
    assert results["model"]["model"] == "m2"
    assert results["favorite"]["favorite"] is True
    assert results["archived"]["archived"] is True
    assert results["updated"]["title"] == "Updated"
    assert results["updated"]["favorite"] is False
    assert results["updated"]["archived"] is False
    assert results["status"]["project_root"] == str(project.resolve())
    assert results["export"]["format"] == "markdown"
    assert "# Updated" in results["export"]["content"]
    assert results["list"]["chats"][0]["title"] == "Updated"
    assert results["deleted"]["deleted"] is True
    assert results["deleted_status"]["state"] == "unknown"
    assert results["approval_error"] == "InvalidArgumentError"

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not client.endpoint.exists(), timeout=5000)
