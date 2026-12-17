"""Shell transcript tab: grouping, filtering, and export behavior."""

from __future__ import annotations

import pytest

from skynet.ui.inspector.shell import ShellView
from skynet.ui.inspector.window import InspectorWindow


class _FakeInspector:
    def _inspector_request_turns(self, chat_id):
        return []

    def _inspector_request_context(self, chat_id, message_index=None):
        return {"source": "unavailable", "system_messages": None}

    def _inspector_preview_snapshot(self, chat_id=None):
        return {"source": "preview", "system_messages": [], "messages": []}

    def _server_context_system_messages(self, payload):
        return []


class _FakeProduct:
    inspector = _FakeInspector()

    @staticmethod
    def redact(value):
        return value

    @staticmethod
    def save():
        return None


class _FakeWorkspace:
    @staticmethod
    def request_for_chat(chat_id):
        return None, None


class _FakeHost:
    def __init__(self):
        self.settings = {}
        self.connections = []
        self.subagent_follows = {}
        self.product_feature = _FakeProduct()
        self.workspace_feature = _FakeWorkspace()


def _command_event(event_id, command, *, cwd="/repo", exit_code=0,
                   output="done", state="completed"):
    metadata = {
        "command": command,
        "cwd": cwd,
    }
    if exit_code is not None:
        metadata["exit_code"] = exit_code
    return {
        "id": event_id,
        "kind": "shell",
        "name": "bash",
        "state": state,
        "started": 1.0,
        "finished": 2.0,
        "metadata": metadata,
        "output": output,
    }


def _chat(event_groups):
    messages = []
    for index, events in enumerate(event_groups):
        messages.append({"role": "user", "content": f"task {index + 1}"})
        messages.append({
            "role": "assistant",
            "content": "",
            "status": "completed",
            "tool_events": events,
        })
    return {"id": "chat-shell", "title": "Shell chat", "messages": messages}


def _shell_chat():
    return _chat([
        [
            _command_event(
                "e1", "nmap -sV 10.10.10.5", output="22/tcp open ssh"),
            _command_event(
                "e2", "gobuster dir -u http://10.10.10.5", output="admin",
                cwd="/repo/www"),
        ],
        [
            _command_event(
                "e3", "hydra -l admin -P rockyou.txt ssh://10.10.10.5",
                cwd="/repo/loot", exit_code=255,
                output="[ERROR] target unreachable", state="failed"),
        ],
    ])


def test_shell_tab_sits_next_to_activity(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)

    labels = [window.tabs.tabText(index) for index in range(window.tabs.count())]
    assert "Shell" in window.TABS
    assert labels.index("Shell") == labels.index("Activity") + 1
    assert window.tabs.widget(labels.index("Shell")) is window.shell


def test_shell_runner_bounds_inline_output(qtbot):
    from PySide6.QtWidgets import QTextEdit

    from skynet.ui.inspector.shell_runner import (
        MAX_SHELL_OUTPUT_CHARS,
        ShellCommandRunner,
    )

    runner = ShellCommandRunner(None)
    runner.output = QTextEdit()
    qtbot.addWidget(runner.output)
    runner.output.setPlainText("x" * (MAX_SHELL_OUTPUT_CHARS + 100))

    runner._trim_output(force=True)

    assert len(runner.output.toPlainText()) <= MAX_SHELL_OUTPUT_CHARS


def test_shell_transcript_groups_commands_by_turn(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)

    view.set_chat(_shell_chat())

    assert len(view._all_turns) == 2
    assert len(view._blocks) == 3
    first = next(block for block in view._blocks.values()
                 if "nmap" in block.command.text())
    assert first.cwd.text() == "/repo"
    assert first.exit.text() == "exit 0"
    assert "22/tcp open ssh" in first.preview.text()
    second = next(block for block in view._blocks.values()
                  if "gobuster" in block.command.text())
    assert second.cwd.text() == "/repo/www"


def test_shell_follow_starts_at_the_newest_command(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.resize(900, 500)
    view.show()

    events = [
        _command_event(
            f"e{index}", f"echo {index}",
            output="\n".join(f"line {line}" for line in range(10)))
        for index in range(20)
    ]
    view.set_chat(_chat([events]))

    bar = view.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=2000)
    # The first layout pass happens after set_chat returns; follow should
    # anchor to the newest command once the real scroll range exists.
    qtbot.waitUntil(lambda: bar.value() == bar.maximum(), timeout=2000)
    assert view._follow_live
    assert view.follow_button.isChecked()


@pytest.mark.slow
def test_shell_tab_opens_at_the_newest_command(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    window.resize(1040, 720)
    window.show()

    events = [
        _command_event(
            f"e{index}", f"echo {index}",
            output="\n".join(f"line {line}" for line in range(10)))
        for index in range(20)
    ]
    window.set_chat(_chat([events]))
    window.select_lens("Shell")

    bar = window.shell.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=2000)
    # Selecting a tab that was hidden syncs the chat before the page is laid
    # out, so follow has to recover once the scroll range is real.
    qtbot.waitUntil(lambda: bar.value() == bar.maximum(), timeout=2000)
    assert window.shell.follow_button.isChecked()


@pytest.mark.slow
def test_shell_unfollowed_view_keeps_its_scroll_position(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.resize(900, 500)
    view.show()

    first = [
        _command_event(
            f"e{index}", f"echo {index}",
            output="\n".join(f"line {line}" for line in range(10)))
        for index in range(20)
    ]
    view.set_chat(_chat([first]))
    bar = view.scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=2000)

    view.follow_button.setChecked(False)
    bar.setValue(0)

    second = first + [
        _command_event(
            f"e{index}", f"echo {index}",
            output="\n".join(f"line {line}" for line in range(10)))
        for index in range(20, 40)
    ]
    view.set_chat(_chat([second]))

    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=2000)
    assert not view._follow_live
    assert bar.value() == 0


def test_shell_failures_filter_keeps_only_failed_commands(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_shell_chat())

    view.failures_button.setChecked(True)
    view._render()

    assert len(view._blocks) == 1
    block = next(iter(view._blocks.values()))
    assert "hydra" in block.command.text()
    assert "failed" in block.property("state")


def test_shell_search_filters_commands_and_output(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_shell_chat())

    view.search.setText("22/tcp")
    view._apply_filter_now()

    assert len(view._blocks) == 1
    block = next(iter(view._blocks.values()))
    assert "nmap" in block.command.text()

    view.search.setText("gobuster")
    view._apply_filter_now()
    block = next(iter(view._blocks.values()))
    assert "gobuster" in block.command.text()

    view.search.setText("unreachable")
    view._apply_filter_now()
    block = next(iter(view._blocks.values()))
    assert "hydra" in block.command.text()


def test_shell_compact_mode_hides_previews_until_expanded(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_shell_chat())

    view.compact_button.setChecked(True)

    for block in view._blocks.values():
        assert block.output_frame.isHidden()
        assert block._browser is None

    block = next(iter(view._blocks.values()))
    block._toggle_expanded()

    assert not block.output_frame.isHidden()
    assert block._browser is not None
    assert not block._browser.isHidden()
    assert block.preview.isHidden()


def test_shell_running_command_shows_waiting_output(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_chat([[
        _command_event(
            "e1", "nmap -p- 10.10.10.5", exit_code=None, output="",
            state="running"),
    ]]))

    block = next(iter(view._blocks.values()))
    assert not block.output_frame.isHidden()
    assert block.preview.text() == "Waiting for output…"
    assert block.property("state") == "running"


def test_shell_and_activity_keep_server_tasks_when_tab_was_hidden(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    tasks_a = [{
        "id": "task-a", "command": "id", "status": "completed",
        "output": "uid=0", "cwd": "/",
    }]
    tasks_b = [{
        "id": "task-b", "command": "whoami", "status": "completed",
        "output": "root", "cwd": "/root",
    }]

    window.set_chat({"id": "chat-a", "title": "A", "messages": []})
    window.set_server_tasks(tasks_a)
    window.select_lens("Shell")

    # Apply a new chat while Shell is active; Activity stays lazy and must
    # still receive the new task snapshot when it is next shown.
    window.set_chat({"id": "chat-b", "title": "B", "messages": []})
    window.set_server_tasks(tasks_b)
    window.select_lens("Activity")

    assert window.activity.server_tasks == tasks_b
    window.select_lens("Shell")
    assert window.shell.server_tasks == tasks_b


def test_shell_server_tasks_are_shared_with_activity(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    tasks = [{
        "id": "task-1",
        "command": "sudo -l",
        "status": "completed",
        "cwd": "/root",
        "output": "Matching Defaults entries",
        "started": 1.0,
        "finished": 2.0,
    }]

    window.set_server_tasks(tasks)

    assert window.activity.server_tasks == tasks
    assert window.shell.server_tasks == tasks
    assert any("sudo -l" in block.command.text()
               for block in window.shell._blocks.values())

    window.select_lens("Shell")
    assert window.tabs.currentWidget() is window.shell


def test_shell_exports_a_runnable_script(qtbot, monkeypatch, tmp_path):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_shell_chat())
    target = tmp_path / "commands.sh"
    monkeypatch.setattr(
        "skynet.ui.inspector.shell.QFileDialog.getSaveFileName",
        staticmethod(lambda *args, **kwargs: (str(target), "")),
    )

    view._export_commands()

    text = target.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh")
    assert "cd /repo" in text
    assert "nmap -sV 10.10.10.5" in text
    assert "hydra -l admin -P rockyou.txt ssh://10.10.10.5" in text
    assert "# Turn 2" in text


def test_shell_search_documents_cover_commands(qtbot):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_shell_chat())

    documents = view.search_documents()

    assert len(documents) == 3
    assert all(document["tab"] == "Shell" for document in documents)
    assert any("nmap" in document["title"] for document in documents)


def test_shell_view_rerun_and_stop_buttons(qtbot):
    host = _FakeHost()
    ran = []
    stopped = []
    host.run_shell_command = lambda cmd, cwd: ran.append((cmd, cwd))
    host.stop_command = lambda event_id: stopped.append(event_id)

    view = ShellView(host)
    qtbot.addWidget(view)
    chat = {
        "id": "chat-actions",
        "messages": [
            {"role": "user", "content": "run"},
            {
                "role": "assistant",
                "content": "done",
                "tool_events": [
                    _command_event("ev-done", "echo ok", cwd="/tmp", state="completed"),
                    _command_event("ev-run", "sleep 10", cwd="/tmp", exit_code=None, output="", state="running"),
                ],
            },
        ],
    }
    view.set_chat(chat)

    blocks = list(view._blocks.values())
    assert len(blocks) == 2
    done_block, run_block = blocks[0], blocks[1]

    assert done_block.rerun_button.isHidden() is False
    assert done_block.stop_button.isHidden() is True
    assert run_block.rerun_button.isHidden() is True
    assert run_block.stop_button.isHidden() is False

    done_block.rerun_button.click()
    run_block.stop_button.click()

    assert ran == [("echo ok", "/tmp")]
    assert stopped == ["ev-run"]


def test_shell_view_local_runner_executes_command(qtbot, tmp_path):
    view = ShellView(_FakeHost())
    qtbot.addWidget(view)
    chat = {
        "id": "chat-local",
        "messages": [
            {"role": "user", "content": "run"},
            {
                "role": "assistant",
                "content": "done",
                "tool_events": [
                    _command_event("ev-1", "echo hello_runner", cwd=str(tmp_path), state="completed"),
                ],
            },
        ],
    }
    view.set_chat(chat)

    block = next(iter(view._blocks.values()))
    block.rerun_button.click()

    qtbot.waitUntil(lambda: view.runner.status.text() == "exit 0", timeout=5000)
    assert "hello_runner" in view.runner.output.toPlainText()
    assert view.runner.frame.isHidden() is False
