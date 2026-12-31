"""OpenCode Follow session integration with the conversation repository."""

import pytest

from skynet.providers.opencode import sessions
from skynet.providers.opencode.product_sessions import ProductSessionMixin
from skynet.providers.opencode.sessions import import_session
from skynet.storage.conversations import ConversationRepository


class _Actions:
    def __init__(self):
        self.saved = 0
        self.diagnostics = []

    def request_for_chat(self, chat_id):
        return None, None

    def load_chat(self, chat_id):
        return None

    def record_diagnostic(self, event, detail=None):
        self.diagnostics.append((event, detail))

    def save_data(self):
        self.saved += 1

    def render_chat_list(self):
        return None

    def render_chat(self):
        return None

    def sync_written_files_feed(self):
        return None

    def projected_tool(self, part, root):
        return ProductSessionMixin._projected_tool(part, root)


def _message(role, content, *, created=1.0, **fields):
    message = {"role": role, "content": content, "created": created}
    message.update(fields)
    return message


def _projected(role, content, *, message_id, created=1.0, **fields):
    message = {
        "id": message_id,
        "role": role,
        "content": [{"type": "text", "text": content}],
        "time": {"created": created},
    }
    message.update(fields)
    return message


def _profile():
    return {
        "id": "p1",
        "name": "OpenCode Local",
        "provider": "OpenCode Local",
        "selected_model": "openai/gpt",
    }


def _session(directory="/project"):
    return {
        "id": "s1",
        "title": "Recovery",
        "location": {"directory": directory},
        "model": {"id": "gpt", "providerID": "openai"},
    }


def _chat(repository, messages):
    return repository.create(
        "c1",
        title="Recovery",
        messages=list(messages),
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
    )


def test_import_reconciles_a_recovered_partial_instead_of_duplicating():
    repository = ConversationRepository([])
    chat = _chat(repository, [
        _message("user", "run the build", created=1.0),
        _message(
            "assistant",
            "working",
            created=2.0,
            status="disconnected",
        ),
    ])
    actions = _Actions()

    import_session(
        repository,
        None,
        actions,
        _profile(),
        _session(),
        [
            _projected("user", "run the build", message_id="m1", created=1.0),
            _projected("assistant", "working on it", message_id="m2", created=2.0),
        ],
    )

    messages = repository.find(chat["id"])["messages"]
    assert [message.get("server_message_id") for message in messages] == ["m1", "m2"]
    assert messages[-1]["server_complete"] is False
    assert messages[-1]["content"] == "working on it"


def test_import_merges_a_local_watch_reply_with_its_server_copy():
    repository = ConversationRepository([])
    chat = _chat(repository, [
        _message("user", "question", created=1.0, server_message_id="m1"),
        _message("assistant", "answer", created=2.0),
    ])

    import_session(
        repository,
        None,
        _Actions(),
        _profile(),
        _session(),
        [
            _projected("user", "question", message_id="m1", created=1.0),
            _projected("assistant", "answer", message_id="m2", created=2.0),
        ],
    )

    messages = repository.find(chat["id"])["messages"]
    assert [message.get("server_message_id") for message in messages] == ["m1", "m2"]
    assert [message.get("content") for message in messages] == ["question", "answer"]


def test_import_is_idempotent_for_a_reconciled_session():
    repository = ConversationRepository([])
    chat = _chat(repository, [
        _message("user", "hello", created=1.0),
        _message("assistant", "hi", created=2.0),
    ])
    actions = _Actions()
    projected = [
        _projected("user", "hello", message_id="m1", created=1.0),
        _projected("assistant", "hi there", message_id="m2", created=2.0),
    ]

    import_session(
        repository, None, actions, _profile(), _session(), projected)
    first = [
        (message.get("server_message_id"), message.get("content"))
        for message in repository.find(chat["id"])["messages"]
    ]

    import_session(
        repository, None, actions, _profile(), _session(), projected)
    second = [
        (message.get("server_message_id"), message.get("content"))
        for message in repository.find(chat["id"])["messages"]
    ]

    assert second == first == [("m1", "hello"), ("m2", "hi there")]


class _SessionRuntime:
    def __init__(self):
        self.connected = []
        self.activated = 0
        self.finished = []

    def connect_session_worker(self, worker, finished, stopped):
        self.connected.append((worker, finished, stopped))

    def activate_session(self):
        self.activated += 1

    def finish_session(self, request_id):
        self.finished.append(request_id)

    def stop_session(self, request_id):
        return None


class _FollowHarness(ProductSessionMixin):
    def __init__(self, chat, profile, *, fail_start=False):
        self.chats = [chat]
        self.connections = [profile]
        self.conversations = ConversationRepository(self.chats)
        self.requests = {}
        self.workers = {}
        self.session_runtime = _SessionRuntime()
        self.fail_start = fail_start
        self.started = []
        self.toasts = []
        self.diagnostics = []
        self.imports = []
        self.session_client_factory = None
        self.read_mutator = None
        self._chat = chat
        self._profile = profile

    def active_chat(self):
        return self._chat

    def selected_profile(self):
        return self._profile

    def request_for_chat(self, chat_id):
        return None, None

    def show_toast(self, message, *args, **kwargs):
        self.toasts.append(message)

    def show_status(self, message, *args, **kwargs):
        return None

    def record_activity(self, *args, **kwargs):
        return None

    def _record_diagnostic(self, *args, **kwargs):
        self.diagnostics.append((args, kwargs))

    def closing(self):
        return False

    def render_chat(self):
        return None

    def _run_read(self, operation, ready, error=None):
        result = operation()
        if self.read_mutator is not None:
            self.read_mutator(self)
        ready(result)

    def _import_session(self, *args, **kwargs):
        self.imports.append((args, kwargs))

    def start_worker(self, worker):
        if self.fail_start:
            raise RuntimeError("worker start failed")
        self.started.append(worker)


def test_attach_selects_a_seed_behind_pending_messages_and_seeds_the_worker():
    profile = _profile()
    chat = ConversationRepository([]).create(
        "c1",
        title="Recovery",
        messages=[
            _message("user", "go", created=1.0, server_message_id="m1"),
            _message(
                "assistant",
                "partial",
                created=2.0,
                server_message_id="m2",
                server_complete=False,
                tool_events=[{
                    "id": "tool-1",
                    "kind": "shell",
                    "name": "shell",
                    "state": "background",
                    "arguments": {"command": "make"},
                    "started": 2.0,
                    "metadata": {},
                }],
            ),
            _message(
                "user",
                "queued",
                created=3.0,
                inbox_delivery="queue",
                inbox_status="waiting",
            ),
        ],
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
        subagents={"child-1": {"status": "running", "title": "Reviewer"}},
    )
    harness = _FollowHarness(chat, profile)

    harness._attach_current_session()

    request_id = next(iter(harness.requests))
    request = harness.requests[request_id]
    worker = harness.workers[request_id]
    assert request["content"] == "partial"
    assert request["seed_index"] == 1
    assert request["seed_server_message_id"] == "m2"
    assert [message["content"] for message in harness.conversations.find("c1")["messages"]] == [
        "go",
        "queued",
    ]
    assert "tool-1" in worker._tool_events
    assert "child-1" in worker._subagent_children
    assert harness.started == [worker]
    assert harness.session_runtime.connected[0][0] is worker


def test_attach_uses_a_recovered_local_partial_when_the_server_has_no_copy():
    profile = _profile()
    chat = ConversationRepository([]).create(
        "c1",
        title="Recovery",
        messages=[
            _message("user", "go", created=1.0, server_message_id="m1"),
            _message(
                "assistant",
                "local partial",
                created=2.0,
                status="disconnected",
            ),
        ],
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
    )
    harness = _FollowHarness(chat, profile)

    harness._attach_current_session()

    request = harness.requests[next(iter(harness.requests))]
    assert request["content"] == "local partial"
    assert request["seed_index"] == 1
    assert request["seed_server_message_id"] == ""
    assert [message["content"] for message in harness.conversations.find("c1")["messages"]] == [
        "go",
    ]


def test_attach_restores_the_seed_at_its_original_position_when_start_fails():
    profile = _profile()
    chat = ConversationRepository([]).create(
        "c1",
        title="Recovery",
        messages=[
            _message("user", "go", created=1.0, server_message_id="m1"),
            _message(
                "assistant",
                "partial",
                created=2.0,
                server_message_id="m2",
                server_complete=False,
            ),
            _message("user", "later", created=3.0),
        ],
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
    )
    harness = _FollowHarness(chat, profile, fail_start=True)

    with pytest.raises(RuntimeError, match="worker start failed"):
        harness._attach_current_session()

    assert [message["content"] for message in harness.conversations.find("c1")["messages"]] == [
        "go",
        "partial",
        "later",
    ]
    assert harness.requests == {}
    assert harness.workers == {}


class _FakeSessionClient:
    def __init__(self, session, messages):
        self._session = session
        self._messages = messages

    def get_session(self, session_id):
        return self._session

    def session_messages(self, session_id, cancelled=None):
        return self._messages


def test_follow_skips_import_when_the_conversation_changes_while_loading():
    profile = _profile()
    chat = ConversationRepository([]).create(
        "c1",
        title="Recovery",
        messages=[_message("user", "go", created=1.0)],
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
    )
    harness = _FollowHarness(chat, profile)
    harness.session_client_factory = lambda *args: _FakeSessionClient(
        _session(),
        [_projected("user", "go", message_id="m1", created=1.0)],
    )
    harness.read_mutator = lambda owner: owner._chat.update(updated=99.0)

    harness._follow_current_session()

    assert harness.imports == []
    assert harness.toasts == [
        "The conversation changed while loading. Follow the session again."
    ]


def test_post_watch_import_is_skipped_when_a_newer_turn_changes_the_chat():
    profile = _profile()
    chat = ConversationRepository([]).create(
        "c1",
        title="Recovery",
        messages=[_message("user", "go", created=1.0)],
        connection_id="p1",
        connection_name="OpenCode Local",
        opencode_session_id="s1",
        project_root="/project",
    )
    harness = _FollowHarness(chat, profile)
    harness.requests["r1"] = {
        "kind": "watch",
        "chat_id": "c1",
        "connection_id": "p1",
    }
    harness.session_client_factory = lambda *args: _FakeSessionClient(
        _session(),
        [_projected("user", "go", message_id="m1", created=1.0)],
    )
    harness.read_mutator = lambda owner: owner._chat.update(updated=99.0)

    harness._on_chat_finished("r1")

    assert harness.session_runtime.finished == ["r1"]
    assert harness.imports == []


def test_follow_projects_and_reconciles_in_the_read_worker(monkeypatch):
    from skynet.providers.opencode import product_sessions

    profile = _profile()
    chat = _chat(ConversationRepository([]), [
        _message("user", "go", created=1.0),
    ])
    harness = _FollowHarness(chat, profile)
    harness.session_client_factory = lambda *args: _FakeSessionClient(
        _session(),
        [_projected("user", "go", message_id="m1", created=1.0)],
    )
    calls = []
    original = product_sessions.project_session

    def wrapped(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(product_sessions, "project_session", wrapped)
    harness._follow_current_session()

    assert calls == [True]
    assert harness.imports
    _args, kwargs = harness.imports[0]
    assert kwargs["projection"] is not None


def test_import_session_accepts_a_precomputed_projection(monkeypatch):
    repository = ConversationRepository([])
    chat = _chat(repository, [
        _message("user", "go", created=1.0),
    ])
    projection = sessions.project_session(
        _profile(), _session(),
        [_projected("user", "go", message_id="m1", created=1.0)],
        existing_messages=list(chat["messages"]),
        existing_model=chat.get("model", ""),
        existing_subagents=chat.get("subagents"),
    )

    def fail(*args, **kwargs):
        raise AssertionError("projection should not be recomputed")

    monkeypatch.setattr(sessions, "reconcile_session_messages", fail)
    import_session(
        repository, None, _Actions(), _profile(), _session(), [],
        activate=False, follow=False, projection=projection)

    messages = repository.find(chat["id"])["messages"]
    assert [message.get("server_message_id") for message in messages] == ["m1"]
    assert messages[0]["content"] == "go"


def test_follow_and_attach_forward_proxy_url():
    profile = _profile()
    chat = _chat(ConversationRepository([]), [
        _message("user", "go", created=1.0),
    ])
    harness = _FollowHarness(chat, profile)
    harness.settings = {"proxy_url": "http://proxy.local:8080"}
    seen = {}

    def factory(url, password, proxy_url=""):
        seen["proxy_url"] = proxy_url
        return _FakeSessionClient(_session(), [])

    harness.session_client_factory = factory

    harness._follow_current_session()

    assert seen["proxy_url"] == "http://proxy.local:8080"
    assert harness.started
    assert harness.started[0].proxy_url == "http://proxy.local:8080"


def test_import_failure_leaves_the_local_transcript_unchanged(monkeypatch):
    repository = ConversationRepository([])
    local = [
        _message("user", "keep me", created=1.0),
    ]
    chat = _chat(repository, local)

    def fail(*args, **kwargs):
        raise ValueError("merge failed")

    monkeypatch.setattr(sessions, "reconcile_session_messages", fail)

    with pytest.raises(ValueError, match="merge failed"):
        import_session(
            repository,
            None,
            _Actions(),
            _profile(),
            _session(),
            [_projected("user", "server", message_id="m1", created=1.0)],
        )

    assert repository.find(chat["id"])["messages"] == local


def test_import_reconstructs_a_subagent_summary_from_transcript_tools():
    repository = ConversationRepository([])
    chat = _chat(repository, [])
    projected = [{
        "id": "m1",
        "role": "assistant",
        "content": [{
            "type": "tool",
            "id": "call-1",
            "name": "subagent",
            "state": {
                "status": "running",
                "input": {
                    "description": "Review the patch",
                    "agent": "review",
                    "prompt": "Review the patch",
                },
                "metadata": {
                    "sessionID": "child-1",
                    "status": "running",
                },
                "content": [{"type": "text", "text": "working"}],
            },
        }],
        "time": {"created": 1.0},
    }]

    import_session(
        repository,
        None,
        _Actions(),
        _profile(),
        _session(),
        projected,
        activate=False,
        follow=False,
    )

    subagents = repository.find(chat["id"])["subagents"]
    assert subagents["child-1"]["status"] == "running"
    assert subagents["child-1"]["title"] == "Review the patch"
    assert subagents["child-1"]["agent"] == "review"
    assert subagents["child-1"]["parent_call_id"] == "call-1"


def test_import_does_not_regress_a_terminal_local_subagent():
    repository = ConversationRepository([])
    chat = _chat(repository, [])
    chat["subagents"] = {
        "child-1": {
            "id": "child-1",
            "status": "completed",
            "title": "Reviewer",
            "finished": 2.0,
        },
    }
    projected = [{
        "id": "m1",
        "role": "assistant",
        "content": [{
            "type": "tool",
            "id": "call-1",
            "name": "subagent",
            "state": {
                "status": "running",
                "input": {"description": "Reviewer"},
                "metadata": {
                    "sessionID": "child-1",
                    "status": "running",
                },
            },
        }],
        "time": {"created": 1.0},
    }]

    import_session(
        repository,
        None,
        _Actions(),
        _profile(),
        _session(),
        projected,
        activate=False,
        follow=False,
    )

    summary = repository.find(chat["id"])["subagents"]["child-1"]
    assert summary["status"] == "completed"
    assert summary["finished"] == 2.0


def test_import_preserves_pending_local_inbox_work():
    repository = ConversationRepository([])
    chat = _chat(repository, [
        _message(
            "user",
            "queued prompt",
            created=1.0,
            server_message_id="m2",
            inbox_delivery="queue",
            inbox_status="waiting",
        ),
    ])

    import_session(
        repository,
        None,
        _Actions(),
        _profile(),
        _session(),
        [
            _projected("user", "current", message_id="m1", created=0.0),
        ],
    )

    messages = repository.find(chat["id"])["messages"]
    assert [message.get("server_message_id") for message in messages] == ["m1", "m2"]
    assert messages[-1]["inbox_status"] == "waiting"
