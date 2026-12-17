"""Features and state views can be exercised with small fakes."""

from types import SimpleNamespace

from skynet.ui.chat.state import ChatState


class FakeWorkspace:
    def request_for_chat(self, chat_id):
        return ("r1", {"chat_id": chat_id})

    def active_chat(self):
        return {"id": "c1"}

    def chat_context(self, chat):
        return ("p1", "model")

    def selected_profile(self):
        return {"id": "p1"}

    def current_project_root(self):
        return "/work"


class FakeProduct:
    def save(self):
        return "saved"


class FakeShell:
    def show_toast(self, *args, **kwargs):
        return ("toast", args, kwargs)


def test_chat_state_exposes_public_feature_api_without_the_window():
    window = SimpleNamespace(
        workspace_feature=FakeWorkspace(),
        product_feature=FakeProduct(),
        shell_feature=FakeShell(),
        active_chat_id="c1",
        chats=[],
        connections=[],
        settings={},
    )
    state = ChatState(window)

    assert state.request_for_chat("c1")[0] == "r1"
    assert state.active_chat()["id"] == "c1"
    assert state.chat_context({"id": "c1"}) == ("p1", "model")
    assert state.selected_profile()["id"] == "p1"
    assert state.current_project_root() == "/work"
    assert state.save() == "saved"
    assert state.show_toast("hello")[0] == "toast"


def test_lightweight_usage_feature_constructs_with_a_fake_host():
    from skynet.ui.dashboard import UsageFeature

    feature = UsageFeature(chats=[{"id": "c1"}], parent=None)
    assert feature.chats == [{"id": "c1"}]


def test_runtime_state_opencode_compactions_is_symmetric():
    from skynet.ui.chat.runtime_state import RuntimeState

    window = SimpleNamespace()
    state = RuntimeState(window)

    assert state.opencode_compactions is None
    compactions = {"c1": {"state": "queued"}}
    state.opencode_compactions = compactions
    assert state.opencode_compactions == compactions
    assert window._opencode_compactions == compactions
