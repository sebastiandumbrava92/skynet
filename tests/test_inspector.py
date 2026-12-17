"""Focused Inspector behavior tests for layout state and cross-tab data."""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QWidget

from skynet.chat import ActivityEntry, activity_summary, build_activity
from skynet.chat.subagent import ChatSubagentMixin
from skynet.ui.inspector.activity import ActivityDashboard
from skynet.ui.inspector.activity_detail import ActivityDetail
from skynet.ui.inspector.changes import ChangesView
from skynet.ui.inspector.context import ContextView
from skynet.ui.inspector.feature import InspectorFeature
from skynet.ui.inspector.output import OutputViewer
from skynet.ui.inspector.report import build_json, build_markdown
from skynet.ui.inspector.request import RequestView
from skynet.ui.inspector.search import InspectorSearchDialog
from skynet.ui.inspector.trace import TraceView
from skynet.ui.inspector.window import InspectorWindow


class _FakeInspector:
    def _inspector_request_turns(self, chat_id):
        return [{
            "key": "latest",
            "label": "Latest turn",
            "message_index": None,
        }]

    def _inspector_request_context(self, chat_id, message_index=None):
        return {"source": "unavailable", "system_messages": None}

    def _inspector_preview_snapshot(self, chat_id=None):
        return {
            "source": "preview",
            "provider": "",
            "model": "",
            "system_messages": [],
            "tools": None,
            "messages": [],
        }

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


class _SystemPromptInspector(_FakeInspector):
    def _inspector_request_context(self, chat_id, message_index=None):
        return {
            "source": "request_payload",
            "system_messages": [
                {"role": "system", "content": "first prompt"},
                {"role": "developer", "content": "second prompt"},
            ],
            "tools": None,
        }


class _SystemPromptProduct(_FakeProduct):
    inspector = _SystemPromptInspector()


class _SystemPromptHost(_FakeHost):
    def __init__(self):
        super().__init__()
        self.product_feature = _SystemPromptProduct()


class _RecordingProduct(_FakeProduct):
    def __init__(self):
        self.scheduled = []

    def schedule_save(self, delay_ms=500):
        self.scheduled.append(delay_ms)


class _RecordingHost(_FakeHost):
    def __init__(self):
        super().__init__()
        self.product_feature = _RecordingProduct()


def _change_event(event_id, path, patch="@@ -1 +1 @@"):
    return {
        "id": event_id,
        "kind": "file_edit",
        "name": "edit_file",
        "state": "completed",
        "started": 1.0,
        "finished": 2.0,
        "metadata": {
            "path": path,
            "patch": patch,
            "additions": 1,
            "deletions": 1,
        },
    }


def _command_event(event_id, command):
    return {
        "id": event_id,
        "kind": "shell",
        "name": "bash",
        "state": "completed",
        "started": 1.0,
        "finished": 2.0,
        "metadata": {"command": command, "exit_code": 0},
        "output": "done",
    }


def _large_script_command():
    return "#!/bin/bash\n" + "\n".join(
        f"echo line {index}" for index in range(5000))


class _RailActions:
    def __init__(self):
        self.opened = []

    def open_inspector(self, tab, **kwargs):
        self.opened.append((tab, kwargs))


class _RailHarness(ChatSubagentMixin):
    def __init__(self, project_root="/repo"):
        self.parent = QObject()
        self.actions = _RailActions()
        self.toasts = []
        self._chat = {"id": "chat-1", "project_root": project_root}

    def active_chat(self):
        return self._chat

    def show_toast(self, message, *args, **kwargs):
        self.toasts.append(message)


def _chat_with_changes():
    return {
        "id": "chat-1",
        "title": "Chat",
        "messages": [
            {"role": "user", "content": "first"},
            {
                "role": "assistant",
                "content": "",
                "status": "completed",
                "tool_events": [_change_event("e1", "first.py")],
            },
            {"role": "user", "content": "second"},
            {
                "role": "assistant",
                "content": "",
                "status": "completed",
                "tool_events": [_change_event("e2", "second.py")],
            },
        ],
    }


def test_inspector_is_a_maximizable_top_level_window(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    flags = window.windowFlags()

    assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Window
    assert flags & Qt.WindowType.WindowMaximizeButtonHint


def test_escape_does_not_close_the_inspector(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)

    qtbot.keyClick(window, Qt.Key.Key_Escape)
    assert window.isVisible()

    qtbot.keyClick(window.tabs.currentWidget(), Qt.Key.Key_Escape)
    assert window.isVisible()


def test_pause_clears_the_live_tint_and_resume_restores_it(qtbot):
    window = InspectorWindow(_FakeHost())
    qtbot.addWidget(window)
    window.set_chat(
        {"id": "chat-1", "title": "Chat", "model": "model"},
        request={"model": "model"},
        request_id="request-1",
    )

    assert window.meta.property("live") == "true"

    window.set_paused(True)
    assert window.meta.property("live") == "false"
    assert "Paused" in window.meta.text()

    window.set_paused(False)
    assert window.meta.property("live") == "true"


def test_context_meter_is_hidden_when_no_limit_is_known(qtbot):
    view = ContextView(_FakeHost())
    qtbot.addWidget(view)
    chat = {
        "id": "chat-1",
        "model": "local-model",
        "messages": [{
            "role": "assistant",
            "content": "",
            "metrics": {"context_tokens": 100},
        }],
    }

    view.set_chat(chat, profile={})
    assert view.meter.isHidden()

    profile = {
        "id": "profile-1",
        "provider": "OpenCode",
        "model_metadata": {
            "local-model": {
                "model_info": {"opencode.context_length": 1000},
            },
        },
    }
    view.set_chat(chat, profile=profile)
    assert not view.meter.isHidden()
    assert view.meter.value() == 10


def test_trace_expansion_is_kept_per_turn(qtbot):
    view = TraceView(_FakeHost())
    qtbot.addWidget(view)
    chat = {
        "id": "chat-1",
        "messages": [
            {"role": "user", "content": "first"},
            {
                "role": "assistant",
                "content": "",
                "execution_steps": [
                    {"kind": "thinking", "text": "one", "started": 1.0},
                ],
            },
            {"role": "user", "content": "second"},
            {
                "role": "assistant",
                "content": "",
                "execution_steps": [
                    {"kind": "thinking", "text": "two", "started": 2.0},
                ],
            },
        ],
    }

    view.set_chat(chat)
    assert len(view._entries) == 2

    view.turns.setCurrentIndex(0)
    view._remember("step:0", True)
    assert "step:0" in view.trace.expanded_keys

    view.turns.setCurrentIndex(1)
    assert "step:0" not in view.trace.expanded_keys


def test_files_search_covers_every_turn_and_server_changes(qtbot):
    view = ChangesView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_chat_with_changes())
    view.server_values = [{
        "file": "server.py",
        "patch": "@@ -1 +1 @@",
    }]

    # The Files tab defaults to "Current turn"; search must not inherit it.
    assert view.scope.currentData() == "current"
    documents = view.search_documents()
    titles = {document["title"] for document in documents}
    assert "Turn 1 · first.py" in titles
    assert "Turn 2 · second.py" in titles
    assert "server.py" in titles

    first = next(
        document for document in documents
        if "first.py" in document["title"])
    assert view.focus_key(first["key"])
    assert view.scope.currentData() == "all"
    assert view._selected_path() == "first.py"

    server = next(
        document for document in documents
        if document["title"] == "server.py")
    assert view.focus_key(server["key"])
    assert view.source.currentData() == "server"
    assert view._selected_path() == "server.py"


def test_rail_card_opens_inspector_at_the_project_relative_path(qtbot):
    harness = _RailHarness()

    harness._open_chat_file_change("/repo/src/app.py")

    assert harness.actions.opened == [
        ("Files", {"focus_path": "src/app.py"}),
    ]
    assert harness.toasts == []


def test_rail_card_rejects_paths_outside_the_chat_project(qtbot):
    harness = _RailHarness()

    harness._open_chat_file_change("/etc/passwd")

    assert harness.actions.opened == []
    assert harness.toasts == ["That change is outside this chat project."]


def test_rail_focus_wins_over_the_previous_inspector_selection(qtbot):
    view = ChangesView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_chat_with_changes())
    view.scope.setCurrentIndex(view.scope.findData("all"))
    view.refresh()

    view.files.setCurrentRow(1)
    assert view._selected_path() == "second.py"

    # Files changed cards call focus_path; the Inspector may already have a
    # different row selected from an earlier visit.
    view.focus_path("first.py")

    assert view._selected_path() == "first.py"
    assert view._focus_path == ""


def test_files_view_emits_an_event_aware_view_request(qtbot):
    view = ChangesView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_chat_with_changes())
    requests = []
    view.view_file.connect(lambda path, event_id: requests.append((path, event_id)))

    view.focus_path("first.py")
    view._open_selected()

    assert requests == [("first.py", "e1")]


def test_files_view_and_summary_ignore_noop_and_failed_changes(qtbot):
    chat = {
        "id": "chat-1",
        "title": "Chat",
        "messages": [
            {"role": "user", "content": "change files"},
            {
                "role": "assistant",
                "content": "",
                "status": "completed",
                "tool_events": [
                    _change_event("e1", "changed.py"),
                    {
                        **_change_event("e2", "noop.py"),
                        "metadata": {
                            "path": "noop.py",
                            "changed": False,
                            "operation": "No changes",
                        },
                    },
                    {
                        **_change_event("e3", "failed.py"),
                        "state": "failed",
                    },
                ],
            },
        ],
    }

    view = ChangesView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(chat)
    view.scope.setCurrentIndex(view.scope.findData("all"))
    view.refresh()

    assert view.files.count() == 1
    assert view._selected_path() == "changed.py"
    assert [document["title"] for document in view.search_documents()] == [
        "Turn 1 · changed.py"]

    summary = activity_summary(build_activity(chat))
    assert summary.changed_files == 1
    assert summary.additions == 1
    assert summary.deletions == 1


def test_files_empty_state_uses_the_empty_view(qtbot):
    view = ChangesView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat({"id": "chat-1", "messages": []})

    assert view.content.currentWidget() is view.empty
    assert "No file changes" in view.empty.text()


def test_report_includes_server_tasks():
    chat = {"id": "chat-1", "title": "Chat", "messages": []}
    tasks = [{
        "id": "task-1",
        "command": "pytest -q",
        "status": "completed",
        "output": "2 passed",
    }]

    markdown = build_markdown(chat, server_tasks=tasks)
    assert "Server tasks" in markdown
    assert "pytest -q" in markdown

    data = json.loads(build_json(chat, server_tasks=tasks))
    assert data["turns"][0]["title"] == "Server tasks"
    assert data["turns"][0]["entries"][0]["target"] == "pytest -q"


def test_large_command_does_not_inflate_the_detail_header(qtbot):
    entry = ActivityEntry(
        key="k", event_id="e", turn_key="t", message_index=None,
        started=1.0, finished=2.0, category="command", kind="shell",
        name="bash", state="completed", target=_large_script_command(),
        output="done")
    detail = ActivityDetail()
    qtbot.addWidget(detail)

    detail.set_entry(entry)

    title = detail.title.text()
    assert "\n" not in title
    assert len(title) <= 260
    assert detail.minimumSizeHint().height() < 600
    # The full command is still available through the preview and copy action.
    assert detail.preview.text().startswith("#!/bin/bash")


def test_large_command_rows_stay_bounded_when_wrapping(qtbot):
    chat = {
        "id": "chat-1",
        "title": "Chat",
        "messages": [
            {"role": "user", "content": "run the script"},
            {
                "role": "assistant",
                "content": "",
                "status": "completed",
                "tool_events": [
                    _command_event("e1", _large_script_command()),
                ],
            },
        ],
    }
    view = ActivityDashboard(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(chat)
    view._set_wrap(True)

    row = view.tree.topLevelItem(0).child(0)
    assert "\n" not in row.text(1)
    assert len(row.text(1)) <= 260
    assert len(row.toolTip(0)) < 3000


def test_output_pagination_stops_at_the_viewer_limit(qtbot, monkeypatch):
    from skynet.ui.inspector import output

    monkeypatch.setattr(output, "MAX_SEARCH_PAGE", 100)
    view = OutputViewer()
    qtbot.addWidget(view)
    view._full_text = "x" * 200
    view._visible_limit = 100
    view._render()

    assert not view.pagination_row.isHidden()
    assert not view.load_more_button.isEnabled()
    assert "viewer limit reached" in view.pagination_note.text()


def test_trace_focus_keeps_a_recorded_turn_across_refreshes(qtbot):
    view = TraceView(_FakeHost())
    qtbot.addWidget(view)
    chat = {
        "id": "chat-1",
        "messages": [
            {"role": "user", "content": "first"},
            {
                "role": "assistant",
                "content": "",
                "execution_steps": [
                    {"kind": "thinking", "text": "one", "started": 1.0},
                ],
            },
            {"role": "user", "content": "second"},
            {
                "role": "assistant",
                "content": "",
                "execution_steps": [
                    {"kind": "thinking", "text": "two", "started": 2.0},
                ],
            },
        ],
    }
    request = {
        "model": "model",
        "execution_steps": [
            {"kind": "thinking", "text": "live", "started": 3.0},
        ],
    }

    view.set_chat(chat, request=request, request_id="request-1")
    assert view.turns.currentData() == "live:request-1"

    assert view.focus_key("message:1")
    view.refresh()

    # A focused recorded turn must not be pulled back to the live turn when
    # the next activity refresh arrives.
    assert view.turns.currentData() == "message:1"


def test_activity_focus_on_a_past_turn_stops_live_follow(qtbot):
    view = ActivityDashboard(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat(_chat_with_changes())
    assert view._follow_live
    assert view.follow_button.isChecked()

    assert view.select_message(1)

    assert not view._follow_live
    assert not view.follow_button.isChecked()


def test_request_search_focuses_the_matching_system_message(qtbot):
    view = RequestView(_SystemPromptHost())
    qtbot.addWidget(view)
    view.set_chat({"id": "chat-1", "title": "Chat", "messages": []})

    keys = {
        document["key"] for document in view.search_documents()
        if document["tab"] == "Request"
    }
    assert {"system:0", "system:1"} <= keys

    assert view.focus_section("system:1")
    assert view.prompt.currentIndex() == 1
    assert view.system_prompt.toPlainText() == "second prompt"


def test_removed_request_comparison_is_not_searchable(qtbot):
    view = RequestView(_FakeHost())
    qtbot.addWidget(view)
    view.set_chat({"id": "chat-1", "title": "Chat", "messages": []})
    view.inputs.addTab(view.compare_diff, "Changes")
    view.compare_diff.setPlainText("old comparison")
    assert any(
        document["key"] == "diff" for document in view.search_documents())

    view._remove_compare_tab()

    assert view.compare_diff.toPlainText() == ""
    assert not any(
        document["key"] == "diff" for document in view.search_documents())


def test_report_includes_server_reported_system_context():
    chat = {"id": "chat-1", "title": "Chat", "messages": []}
    snapshot = {
        "source": "server",
        "data": {
            "messages": [
                {"role": "system", "content": "server prompt"},
                {"role": "user", "content": "ignored"},
            ],
            "tools": [{"name": "read_file"}],
            "model": "server-model",
        },
    }

    data = json.loads(build_json(chat, snapshot=snapshot))
    assert data["request"]["system_messages"] == [
        {"role": "system", "content": "server prompt"}]
    assert data["request"]["tools"] == ["read_file"]
    assert data["request"]["model"] == "server-model"

    markdown = build_markdown(chat, snapshot=snapshot)
    assert "server prompt" in markdown
    assert "read_file" in markdown


def test_report_includes_live_subagent_follows():
    chat = {"id": "chat-1", "title": "Chat", "messages": []}
    follows = {
        "chat-1": {
            "sub-1": {
                "title": "Explorer",
                "status": "running",
                "started": 1.0,
            },
        },
    }

    data = json.loads(build_json(chat, subagent_follows=follows))

    assert [row["id"] for row in data["subagents"]] == ["sub-1"]
    assert "Explorer" in build_markdown(chat, subagent_follows=follows)


def test_turn_numbers_stay_aligned_across_inspector_tabs(qtbot):
    chat = {
        "id": "chat-1",
        "messages": [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "plain reply"},
            {"role": "user", "content": "second"},
            {
                "role": "assistant",
                "content": "",
                "status": "completed",
                "execution_steps": [
                    {"kind": "thinking", "text": "working", "started": 1.0},
                ],
                "tool_events": [_command_event("e1", "echo hi")],
                "metrics": {"context_tokens": 100},
            },
        ],
    }

    activity = ActivityDashboard(_FakeHost())
    qtbot.addWidget(activity)
    activity.set_chat(chat)
    assert activity.tree.topLevelItem(0).text(0).startswith("Turn 2")

    trace = TraceView(_FakeHost())
    qtbot.addWidget(trace)
    trace.set_chat(chat)
    assert trace.turns.itemText(0).startswith("Turn 2")

    context = ContextView(_FakeHost())
    qtbot.addWidget(context)
    context.set_chat(chat)
    assert context.table.topLevelItem(0).text(0).startswith("Turn 2")


def test_task_cache_discards_a_previous_opencode_session():
    feature = InspectorFeature.__new__(InspectorFeature)
    feature._task_cache = {}
    state = feature._task_state_for_chat(
        {"id": "chat-1", "opencode_session_id": "session-1"})
    state["tasks"] = [{"id": "old-task"}]

    same = feature._task_state_for_chat(
        {"id": "chat-1", "opencode_session_id": "session-2"})

    assert same is state
    assert state["tasks"] == []
    assert state["session_id"] == "session-2"

    state["tasks"] = [{"id": "new-task"}]
    assert feature._task_state_for_chat(
        {"id": "chat-1", "opencode_session_id": "session-2"})["tasks"] == [
            {"id": "new-task"}]


def test_search_dialog_persists_its_size(qtbot):
    host = _RecordingHost()
    parent = QWidget()
    parent.host = host
    qtbot.addWidget(parent)
    dialog = InspectorSearchDialog(parent, [])
    qtbot.addWidget(dialog)
    dialog.resize(700, 500)

    dialog.done(0)

    assert host.settings["inspector_search_size"] == [700, 500]
    assert host.product_feature.scheduled == [500]
