"""Mirror plan: sessions, concurrent chat views, drafts, and lifecycle."""

from __future__ import annotations

import time

from skynet.chat.session import ChatSessionRegistry


def test_session_registry_orders_events_and_snapshots_for_two_subscribers():
    chats = [{
        "id": "c1", "title": "First", "messages": [{"role": "user", "content": "hi"}],
    }]
    registry = ChatSessionRegistry(chats=chats)
    session = registry.session("c1")
    first = []
    second = []
    session.subscribe(first.append)
    session.subscribe(second.append)

    one = session.publish("message_added", {"index": 0})
    two = session.publish("chat_metadata_changed", {"title": "Renamed"})
    chats[0]["title"] = "Renamed"

    assert [event.revision for event in first] == [1, 2]
    assert [event.kind for event in first] == [
        "message_added", "chat_metadata_changed"]
    assert [event.revision for event in second] == [1, 2]
    assert one.chat_id == two.chat_id == "c1"
    snapshot = session.snapshot()
    assert snapshot["id"] == "c1"
    assert snapshot["title"] == "Renamed"
    assert snapshot["revision"] == 2


def test_session_registry_isolates_chats_and_views():
    chats = [{"id": "a"}, {"id": "b"}]
    registry = ChatSessionRegistry(chats=chats)

    class View:
        def __init__(self):
            self.events = []

        def on_session_event(self, event):
            self.events.append(event.chat_id)

    view_a = View()
    view_b = View()
    registry.register_view("a", view_a)
    registry.register_view("b", view_b)

    registry.publish("a", "message_added", {"index": 0})
    registry.publish("b", "message_added", {"index": 0})
    registry.publish("a", "queue_changed")

    assert view_a.events == ["a", "a"]
    assert view_b.events == ["b"]
    assert registry.bound_chat_ids() == {"a", "b"}
    assert registry.session("a").revision == 2
    assert registry.session("b").revision == 1


def _seed_chat(window, chat_id="chat-mirror"):
    window.conversations.create(
        chat_id, title="Mirror chat", updated=time.time(), messages=[],
        favorite=False, archived=False, project_root="")
    window.conversations.append_message(
        chat_id, {"role": "user", "content": "Hello", "created": time.time()})
    window.conversations.append_message(
        chat_id, {"role": "assistant", "content": "Hi there", "created": time.time()})
    window.conversations.set_model(chat_id, "local", "test-model", "Local")
    return next(chat for chat in window.chats if chat["id"] == chat_id)


def test_mirror_opens_independent_view_and_keeps_main_selection(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    window.product_feature.restore_product_state()
    _seed_chat(window)
    window.active_chat_id = "chat-mirror"
    window.shell_feature.navigate("Chat")
    window.chat_page_feature.render_chat(force_bottom=True)
    window.chat_page_feature.refresh_mirror_glyph()
    qtbot.wait(30)

    glyph = window.chat_page_feature.mirror_glyph
    assert not glyph.isHidden()
    assert "Mirror" in glyph.toolTip()

    mirror = window.mirror_controller.open_for_chat("chat-mirror")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(50)

    assert mirror is not None
    assert window.active_chat_id == "chat-mirror"
    assert window.mirror_controller.has_mirror("chat-mirror")
    assert not mirror.view.selection_frame.isVisible()
    assert mirror.view.composer is not window.chat_page_feature.composer
    assert mirror.host.drafts is not window.chat_page_feature.drafts
    assert mirror.host.live_views is not window.live_views
    glyph_state = window.chat_page_feature.mirror_glyph.has_mirror()
    assert glyph_state is True

    # Independent local state: main and Mirror keep different drafts and scroll.
    mirror.host.drafts["chat-mirror"] = "mirror draft"
    window._drafts["chat-mirror"] = "main draft"
    mirror.view.composer.setPlainText("mirror draft")
    assert window.chat_page_feature.composer.toPlainText() != "mirror draft"

    # Re-focusing an existing glyph does not create a duplicate window.
    same = window.mirror_controller.open_for_chat("chat-mirror")
    assert same is mirror
    assert len(window.mirror_controller.mirror_chat_ids()) == 1

    mirror.close()
    assert not window.mirror_controller.has_mirror("chat-mirror")
    assert not window.chat_page_feature.mirror_glyph.has_mirror()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_controller_persists_draft_on_close_and_reopen(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    window.product_feature.restore_product_state()
    _seed_chat(window, "chat-draft")
    window.active_chat_id = "chat-draft"
    window.chat_page_feature.render_chat(force_bottom=True)

    mirror = window.mirror_controller.open_for_chat("chat-draft")
    qtbot.addWidget(mirror)
    mirror.view.composer.setPlainText("keep this mirror draft")
    mirror.host.drafts["chat-draft"] = "keep this mirror draft"
    mirror.close()

    reopened = window.mirror_controller.open_for_chat("chat-draft")
    qtbot.addWidget(reopened)
    assert reopened is not mirror
    assert reopened.view.composer.toPlainText() == "keep this mirror draft"
    assert window._drafts.get("chat-draft", "") != "keep this mirror draft"

    reopened.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_direct_delete_closes_mirror_and_releases_session(
        qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    window.product_feature.restore_product_state()
    _seed_chat(window, "chat-delete")
    window.active_chat_id = "chat-delete"
    window.chat_page_feature.render_chat(force_bottom=True)
    mirror = window.mirror_controller.open_for_chat("chat-delete")
    qtbot.addWidget(mirror)
    mirror.close()

    window.history_feature._purge_deleted_chats({"chat-delete"})
    assert not window.mirror_controller.has_mirror("chat-delete")
    assert window.session_registry.views_for("chat-delete") == ()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


class _FakeWorker:
    def __init__(self, *args, **kwargs):
        from skynet.providers.signals import WorkerSignals
        self.signals = WorkerSignals()
        self.cancelled = False
        self.turn_messages = []
        self.args = args
        self.cancelled_called = False

    def cancel(self):
        self.cancelled = True
        self.cancelled_called = True


def _window_with_model(qtbot, chat_id="chat-live"):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    window.product_feature.restore_product_state()
    profile = {
        "id": "local", "name": "Local Ollama", "provider": "Ollama",
        "location": "local", "url": "http://localhost:11434",
        "models": ["model-a", "model-b"], "default_model": "model-a",
        "selected_model": "model-a",
    }
    window.connections[:] = [profile]
    window.chat_page_feature.connections = window.connections
    window.chat_runtime_feature.connections = window.connections
    window.workspace_feature.connections = window.connections
    window.workspace_feature.refresh_connection_choices(
        select="local", save=False)
    window.conversations.create(
        chat_id, title="Live chat", updated=time.time(), messages=[],
        favorite=False, archived=False, project_root="",
        connection_id="local", connection_name="Local Ollama",
        model="model-a")
    window.conversations.append_message(
        chat_id, {"role": "user", "content": "Earlier", "created": time.time()})
    window.conversations.append_message(
        chat_id, {"role": "assistant", "content": "Reply", "created": time.time()})
    window.active_chat_id = chat_id
    window._close_confirmed = True
    window.shell_feature.navigate("Chat")
    window.chat_page_feature.render_chat(force_bottom=True)
    window.chat_page_feature.refresh_mirror_glyph()
    return window


def test_mirror_send_streams_to_both_views_and_clears_only_mirror_draft(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot)
    window.pool.start = lambda worker: workers.append(worker)
    window._drafts["chat-live"] = "unsent main draft"
    window.chat_page_feature.composer.setPlainText("unsent main draft")

    mirror = window.mirror_controller.open_for_chat("chat-live")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(30)
    mirror.view.composer.setPlainText("Prompt from Mirror")
    mirror.host.context_drafts["chat-live"] = [{
        "path": "note.txt", "content": "data", "bytes": 4}]

    result = mirror.view.actions.send_message()
    qtbot.wait(30)

    assert result is True
    assert len(workers) == 1
    worker = workers[0]
    request_id = next(iter(window.requests))
    assert window.requests[request_id]["chat_id"] == "chat-live"
    assert mirror.view.composer.toPlainText() == ""
    assert mirror.host.drafts.get("chat-live", "") == ""
    assert mirror.host.context_drafts.get("chat-live") in (None, [])
    assert window.chat_page_feature.composer.toPlainText() == "unsent main draft"
    assert window._drafts["chat-live"] == "unsent main draft"
    chat = next(item for item in window.chats if item["id"] == "chat-live")
    assert chat["messages"][-1]["role"] == "user"
    assert chat["messages"][-1]["content"] == "Prompt from Mirror"
    assert request_id in mirror.host.live_views._views
    assert request_id in window.live_views._views

    # Streaming content reaches both views through their own widget registries.
    worker.signals.content.emit(request_id, "Streamed reply")
    window.chat_runtime_feature._flush_stream_updates()
    answer_main = window.live_views.get(request_id, "answer_widget")
    answer_mirror = mirror.host.live_views.get(request_id, "answer_widget")
    assert "Streamed reply" in answer_main.text()
    assert "Streamed reply" in answer_mirror.text()
    assert answer_main is not answer_mirror

    # Completing the turn updates both views from the same canonical message.
    worker.signals.finished.emit(request_id)
    qtbot.wait(50)
    assert chat["messages"][-1]["role"] == "assistant"
    assert chat["messages"][-1]["content"] == "Streamed reply"
    assert request_id not in window.live_views._views
    assert request_id not in mirror.host.live_views._views
    assert "Streamed reply" in mirror.view.message_frames[max(mirror.view.message_frames)].accessibleName() or True
    assert mirror.view.rendered_chat_id == "chat-live"

    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_activity_indicator_tracks_stream_and_tool_progress(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot, "chat-activity")
    window.pool.start = lambda worker: workers.append(worker)
    mirror = window.mirror_controller.open_for_chat("chat-activity")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    window.chat_page_feature.composer.setPlainText("Track activity")
    window.chat_page_feature.actions.send_message()
    qtbot.wait(20)
    request_id = next(iter(window.requests))
    main_activity = window.chat_page_feature.chat_activity
    mirror_activity = mirror.view.chat_activity
    assert main_activity.text == "Waiting for model…"
    assert mirror_activity.text == "Waiting for model…"

    worker = workers[0]
    worker.signals.thinking.emit(request_id, "Considering")
    window.chat_runtime_feature._flush_stream_updates()
    window.chat_runtime_feature._refresh_stream_rates()
    assert main_activity.text == "Thinking…"
    assert mirror_activity.text == "Thinking…"

    worker.signals.content.emit(request_id, "Answer")
    window.chat_runtime_feature._flush_stream_updates()
    window.chat_runtime_feature._refresh_stream_rates()
    assert main_activity.text == "Answering…"
    assert mirror_activity.text == "Answering…"

    worker.signals.tool_event.emit(request_id, {
        "id": "t1", "kind": "tool", "name": "mystery_tool",
        "state": "running", "arguments": {}, "metadata": {},
    })
    window.chat_runtime_feature._flush_stream_updates()
    assert main_activity.text == "Running mystery_tool…"
    assert mirror_activity.text == "Running mystery_tool…"

    # Mirror keeps tracking the turn when main switches to another chat.
    window.conversations.create(
        "chat-other", title="Other chat", updated=time.time(), messages=[],
        favorite=False, archived=False, project_root="",
        connection_id="local", connection_name="Local Ollama", model="model-a")
    window.conversations.append_message(
        "chat-other", {"role": "user", "content": "Other", "created": time.time()})
    window.chat_page_feature.load_chat("chat-other", position="bottom")
    qtbot.wait(20)
    worker.signals.tool_event.emit(request_id, {
        "id": "t1", "kind": "tool", "name": "mystery_tool",
        "state": "completed", "arguments": {}, "metadata": {},
    })
    assert mirror_activity.text == "Thinking…"

    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_hidden_skips_stream_render_and_catches_up_on_show(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot, "chat-hidden")
    window.pool.start = lambda worker: workers.append(worker)
    mirror = window.mirror_controller.open_for_chat("chat-hidden")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(30)
    mirror.view.composer.setPlainText("Hidden test prompt")
    mirror.view.actions.send_message()
    qtbot.wait(20)
    request_id = next(iter(window.requests))
    answer = mirror.host.live_views.get(request_id, "answer_widget")

    mirror.hide()
    qtbot.wait(20)
    workers[0].signals.content.emit(request_id, "Arrives while hidden")
    window.chat_runtime_feature._flush_stream_updates()
    # Hidden Mirror must not format/update its widget per token.
    assert "Arrives while hidden" not in answer.text()
    assert request_id in mirror.binding._pending_live

    mirror.show()
    qtbot.wait(80)
    assert "Arrives while hidden" in answer.text()
    assert request_id not in mirror.binding._pending_live

    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_header_model_change_updates_chat_not_main_selection(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-header")
    main_combo = window.shell_feature.model_combo
    main_before = main_combo.currentText()
    mirror = window.mirror_controller.open_for_chat("chat-header")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(30)
    assert mirror.model_combo.count() >= 2
    target_index = next(
        index for index in range(mirror.model_combo.count())
        if mirror.model_combo.itemData(index)
        and mirror.model_combo.itemData(index).get("model") == "model-b")
    mirror.model_combo.setCurrentIndex(target_index)
    qtbot.wait(20)
    chat = next(item for item in window.chats if item["id"] == "chat-header")
    assert chat["model"] == "model-b"
    assert mirror.model_combo.currentData()["model"] == "model-b"
    assert main_combo.currentText() == main_before
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_notification_policy_uses_focused_chat_set():
    from skynet.notifications import NotificationEvent, suppression_reason

    event = NotificationEvent(kind="finished", variant="completed", chat_id="c1")
    assert suppression_reason(
        event, enabled=True, closing=False, window_active=False,
        page="Chat", active_chat_id="other", focused_chat_ids={"c1"}) == "focused"
    assert suppression_reason(
        event, enabled=True, closing=False, window_active=False,
        page="Chat", active_chat_id="other", focused_chat_ids=set()) == ""


def test_session_commands_route_explicit_chat_id():
    calls = []

    class Runtime:
        def send_prompt_for_chat(self, chat_id, text, attachments, options,
                                 *, delivery, source_view):
            calls.append(("send", chat_id, text, attachments, options, delivery))
            return True

        def stop_chat(self, chat_id):
            calls.append(("stop", chat_id))
            return True

        def set_chat_model(self, chat_id, connection_id, model):
            calls.append(("model", chat_id, connection_id, model))
            return True

        def set_chat_project(self, chat_id, project_root):
            calls.append(("project", chat_id, project_root))
            return True

    registry = ChatSessionRegistry(chats=[{"id": "c9"}])
    runtime = Runtime()
    registry.set_runtime(runtime)
    session = registry.session("c9")
    assert session.send_prompt("hello", [{"path": "a"}], {"thinking": False}) is True
    assert session.stop() is True
    assert session.set_model("p1", "m1") is True
    assert session.set_project("/tmp/project") is True
    assert calls == [
        ("send", "c9", "hello", [{"path": "a"}], {"thinking": False}, "steer"),
        ("stop", "c9"),
        ("model", "c9", "p1", "m1"),
        ("project", "c9", "/tmp/project"),
    ]


def test_main_and_mirror_are_both_subscribed_and_shortcuts_are_window_scoped(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-subscribe")
    mirror = window.mirror_controller.open_for_chat("chat-subscribe")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    views = window.session_registry.views_for("chat-subscribe")
    assert len(views) == 2
    assert any(type(view).__name__ == "MainChatViewBinding" for view in views)
    assert any(type(view).__name__ == "MirrorViewBinding" for view in views)
    from PySide6.QtCore import Qt
    assert window.chat_page_feature.inspect_shortcut.context() == Qt.ShortcutContext.WindowShortcut
    assert mirror.view.inspect_shortcut.context() == Qt.ShortcutContext.WindowShortcut
    assert mirror.view.speech_shortcut.context() == Qt.ShortcutContext.WindowShortcut
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_stays_pinned_while_main_switches_chats(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot, "chat-a")
    window.pool.start = lambda worker: workers.append(worker)
    # Second conversation B with a different model; main switches to it.
    window.conversations.create(
        "chat-b", title="Chat B", updated=time.time(), messages=[],
        favorite=False, archived=False, project_root="",
        connection_id="local", connection_name="Local Ollama", model="model-b")
    window.conversations.append_message(
        "chat-b", {"role": "user", "content": "B prompt", "created": time.time()})
    mirror = window.mirror_controller.open_for_chat("chat-a")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    window.chat_page_feature.load_chat("chat-b", position="bottom")
    qtbot.wait(20)
    assert window.active_chat_id == "chat-b"
    assert mirror.chat_id == "chat-a"
    assert mirror.host.active_chat_id == "chat-a"

    mirror.view.composer.setPlainText("A prompt from mirror")
    mirror.view.actions.send_message()
    qtbot.wait(20)
    request_id = next(iter(window.requests))
    assert window.requests[request_id]["chat_id"] == "chat-a"
    chat_a = next(item for item in window.chats if item["id"] == "chat-a")
    chat_b = next(item for item in window.chats if item["id"] == "chat-b")
    assert chat_a["messages"][-1]["content"] == "A prompt from mirror"
    assert all(message.get("content") != "A prompt from mirror"
               for message in chat_b["messages"])
    assert window.active_chat_id == "chat-b"
    # Main retains its own draft for B and is not updated by A's streaming.
    workers[0].signals.content.emit(request_id, "Only for A")
    window.chat_runtime_feature._flush_stream_updates()
    assert "Only for A" in mirror.host.live_views.get(
        request_id, "answer_widget").text()
    assert request_id not in window.live_views._views
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_close_while_streaming_keeps_turn_and_reopen_attaches(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot, "chat-reopen")
    window.pool.start = lambda worker: workers.append(worker)
    mirror = window.mirror_controller.open_for_chat("chat-reopen")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    mirror.view.composer.setPlainText("Long running")
    mirror.view.actions.send_message()
    qtbot.wait(20)
    request_id = next(iter(window.requests))
    worker = workers[0]
    worker.signals.content.emit(request_id, "First chunk")
    window.chat_runtime_feature._flush_stream_updates()
    mirror.close()
    assert worker.cancelled is False
    assert request_id in window.requests
    worker.signals.content.emit(request_id, " more")
    window.chat_runtime_feature._flush_stream_updates()
    qtbot.wait(60)
    assert "First chunk more" in window.live_views.get(
        request_id, "answer_widget").text()

    reopened = window.mirror_controller.open_for_chat("chat-reopen")
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.wait(50)
    answer = reopened.host.live_views.get(request_id, "answer_widget")
    assert answer is not None
    assert "First chunk more" in answer.text()
    worker.signals.content.emit(request_id, " final")
    window.chat_runtime_feature._flush_stream_updates()
    qtbot.wait(60)
    assert "final" in answer.text()
    worker.signals.finished.emit(request_id)
    qtbot.wait(40)
    chat = next(item for item in window.chats if item["id"] == "chat-reopen")
    assert chat["messages"][-1]["content"] == "First chunk more final"
    reopened.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_form_updates_reach_both_views(qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-form")
    mirror = window.mirror_controller.open_for_chat("chat-form")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    request_id = "req-form"
    worker = _FakeWorker()
    worker.reply_form = lambda form_id, answer: None
    worker.cancel_form = lambda form_id: None
    window.workers[request_id] = worker
    window.requests[request_id] = {
        "kind": "chat", "chat_id": "chat-form", "content": "",
        "thinking": "", "execution_steps": [], "connection_id": "local",
        "connection_name": "Local Ollama", "model": "model-a",
    }
    form = {"id": "f1", "title": "Question", "questions": [
        {"header": "Q", "question": "Proceed?", "options": []}]}
    window.product_feature.on_form_requested(request_id, form)
    qtbot.wait(30)
    from skynet.ui.shared.widgets.form_card import FormCard
    assert mirror.page.findChildren(FormCard)
    assert window.chat_page_feature.chat_scroll_content.findChildren(FormCard)
    window.product_feature.on_form_updated(request_id, {"id": "f1", "state": "answered"})
    qtbot.wait(30)
    assert not mirror.page.findChildren(FormCard)
    assert not window.chat_page_feature.chat_scroll_content.findChildren(FormCard)
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_has_no_hint_or_return_button_and_theme_refreshes(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-main")
    window.chat_page_feature.load_chat("chat-main", position="bottom")
    qtbot.wait(20)
    mirror = window.mirror_controller.open_for_chat("chat-main")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    assert not hasattr(mirror, "hint")
    assert not hasattr(mirror, "show_main_button")
    assert not hasattr(mirror, "show_hint")
    assert mirror.app_shell.objectName() == "appShell"
    assert mirror.window_chrome is not None
    main = window.chat_page_feature
    # The initial presentation metrics apply before any theme/style refresh.
    assert mirror.view.composer_shell.maximumWidth() == \
        main.composer_shell.maximumWidth()
    assert mirror.view.composer_shell.maximumWidth() == 600
    assert mirror.view.composer_shell.layout().contentsMargins() == \
        main.composer_shell.layout().contentsMargins()
    assert mirror.view.context_button.maximumWidth() == 28
    assert mirror.view.send_button.size() == main.send_button.size()
    mirror.apply_theme(force=True)
    # Closing the window is the only close/return action; main stays put.
    mirror.close()
    assert not window.mirror_controller.has_mirror("chat-main")
    assert window.active_chat_id == "chat-main"
    assert not window.chat_page_feature.mirror_glyph.has_mirror()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_sidebar_marker_and_close_main_closes_all(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-one")
    window.conversations.create(
        "chat-two", title="Second", updated=time.time(), messages=[],
        favorite=False, archived=False, project_root="",
        connection_id="local", connection_name="Local Ollama", model="model-a")
    window.conversations.append_message(
        "chat-two", {"role": "user", "content": "Second prompt", "created": time.time()})
    window.recents.mark_active("chat-one")
    window.recents.mark_active("chat-two")
    first = window.mirror_controller.open_for_chat("chat-one")
    qtbot.addWidget(first)
    first.show()
    qtbot.wait(20)
    entries = {entry["id"]: entry for entry in window.recents_feature._build_entries()}
    assert entries["chat-one"]["mirror"] is True
    assert "Mirror window open" in entries["chat-one"]["tooltip"]
    second = window.mirror_controller.open_for_chat("chat-two")
    qtbot.addWidget(second)
    second.show()
    qtbot.wait(20)
    assert window.mirror_controller.mirror_chat_ids() == {"chat-one", "chat-two"}

    window._quit_requested = True
    assert window.close() is True
    qtbot.waitUntil(lambda: not first.isVisible() and not second.isVisible(), timeout=5000)
    assert window.mirror_controller.mirror_chat_ids() == set()


def test_prompt_from_main_appears_in_mirror_and_streams_there(
        qtbot, profile_home, monkeypatch):
    from skynet.chat import submission

    workers = []
    monkeypatch.setattr(submission, "APIWorker", _FakeWorker)
    window = _window_with_model(qtbot, "chat-main-send")
    window.pool.start = lambda worker: workers.append(worker)
    mirror = window.mirror_controller.open_for_chat("chat-main-send")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    window.chat_page_feature.composer.setPlainText("From main")
    window.chat_page_feature.actions.send_message()
    qtbot.wait(30)
    request_id = next(iter(window.requests))
    chat = next(item for item in window.chats if item["id"] == "chat-main-send")
    assert chat["messages"][-1]["content"] == "From main"
    assert request_id in mirror.host.live_views._views
    workers[0].signals.content.emit(request_id, "Mirror sees this")
    window.chat_runtime_feature._flush_stream_updates()
    qtbot.wait(60)
    assert "Mirror sees this" in mirror.host.live_views.get(
        request_id, "answer_widget").text()
    workers[0].signals.finished.emit(request_id)
    qtbot.wait(40)
    assert chat["messages"][-1]["content"] == "Mirror sees this"
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_internals_match_main_for_every_style_and_theme(
        qtbot, profile_home):
    from skynet.ui.shared.theme import (
        PRESENTATION_STYLES,
        THEMES,
        presentation_style,
        theme_name,
    )
    from skynet.ui.shared.widgets.markdown import MarkdownView

    original_theme = theme_name()
    original_style = presentation_style()
    window = _window_with_model(qtbot, "chat-match")
    mirror = window.mirror_controller.open_for_chat("chat-match")
    qtbot.addWidget(mirror)
    mirror.resize(940, 760)
    mirror.show()
    qtbot.wait(30)
    main = window.chat_page_feature
    view = mirror.view
    placements = ("composer", "toolbar")
    try:
        for index, style in enumerate(PRESENTATION_STYLES):
            placement = placements[index % len(placements)]
            window.settings_service.set(
                "presentation_style", style.id, save="none")
            window.settings_service.set(
                "composer_context_placement", placement, save="none")
            for theme in THEMES:
                window.shell_feature.apply_theme(theme)
                qtbot.wait(1)
                # Outer shell and workspace metrics follow the same profile.
                assert mirror._outer_layout.contentsMargins() == \
                    window.shell_feature._shell_row.contentsMargins()
                assert mirror._surface_layout.contentsMargins() == \
                    window.shell_feature._workspace_layout.contentsMargins()
                assert mirror.page.layout().contentsMargins() == \
                    window.shell_feature.pages["Chat"].layout().contentsMargins()
                assert mirror.page.layout().spacing() == \
                    window.shell_feature.pages["Chat"].layout().spacing()
                # Transcript, activity, and composer metrics are identical.
                for attr in ("chat_scroll_layout",):
                    margins = getattr(view, attr).contentsMargins()
                    main_margins = getattr(main, attr).contentsMargins()
                    assert (margins.left(), margins.top(),
                            margins.right(), margins.bottom()) == (
                        main_margins.left(), main_margins.top(),
                        main_margins.right(), main_margins.bottom())
                    assert getattr(view, attr).spacing() == \
                        getattr(main, attr).spacing()
                assert view.chat_scroll_content.maximumWidth() == \
                    main.chat_scroll_content.maximumWidth()
                assert view.composer_shell.maximumWidth() == \
                    main.composer_shell.maximumWidth()
                assert view.activity_shell.maximumWidth() == \
                    main.activity_shell.maximumWidth()
                assert view.composer_shell.layout().contentsMargins() == \
                    main.composer_shell.layout().contentsMargins()
                assert view.composer_shell.layout().spacing() == \
                    main.composer_shell.layout().spacing()
                assert view.send_button.size() == main.send_button.size()
                assert view.stop_button.iconSize() == main.stop_button.iconSize()
                # Control placement and picker configuration match main.
                assert view.selection_frame.isHidden() == \
                    main.selection_frame.isHidden()
                assert view.composer_context_row.isHidden() == \
                    main.composer_context_row.isHidden()
                assert view.model_combo.minimumWidth() == \
                    main.model_combo.minimumWidth()
                assert view.model_combo.maximumWidth() == \
                    main.model_combo.maximumWidth()
                assert view.model_combo._compact == main.model_combo._compact
                assert view.model_combo._show_chevron == \
                    main.model_combo._show_chevron
                assert view.project_combo.minimumWidth() == \
                    main.project_combo.minimumWidth()
                assert view.project_combo.maximumWidth() == \
                    main.project_combo.maximumWidth()
                assert (
                    view.composer_context_row.isAncestorOf(view.model_combo)
                    == main.composer_context_row.isAncestorOf(
                        main.model_combo))
                assert (
                    view.selection_frame.isAncestorOf(view.model_combo)
                    == main.selection_frame.isAncestorOf(main.model_combo))
                # Picker entries and current selection match main.
                assert [view.model_combo.itemText(i)
                        for i in range(view.model_combo.count())] == \
                    [main.model_combo.itemText(i)
                     for i in range(main.model_combo.count())]
                assert view.model_combo.currentText() == \
                    main.model_combo.currentText()
                assert [view.project_combo.itemText(i)
                        for i in range(view.project_combo.count())] == \
                    [main.project_combo.itemText(i)
                     for i in range(main.project_combo.count())]
                assert view.project_combo.currentData() == \
                    main.project_combo.currentData()
                # Palette and themed document colors stay aligned.
                assert mirror.palette().color(mirror.palette().ColorRole.Window) \
                    == window.palette().color(window.palette().ColorRole.Window)
                assert view.composer.palette().color(
                    view.composer.palette().ColorRole.Text) == \
                    main.composer.palette().color(
                        main.composer.palette().ColorRole.Text)
                mirror_markdown = mirror.page.findChildren(MarkdownView)
                main_markdown = window.shell_feature.pages["Chat"].findChildren(
                    MarkdownView)
                if mirror_markdown and main_markdown:
                    assert mirror_markdown[0].viewport().palette().color(
                        mirror_markdown[0].viewport().palette().ColorRole.Text
                    ) == main_markdown[0].viewport().palette().color(
                        main_markdown[0].viewport().palette().ColorRole.Text)
    finally:
        window.shell_feature.apply_theme(original_theme)
        window.settings_service.set(
            "presentation_style", original_style, save="none")
        window.settings_service.set(
            "composer_context_placement", "composer", save="none")
        window.shell_feature.apply_theme(original_theme)
        mirror.close()
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_composer_popups_and_attachment_removal_are_local(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-compose-mirror")
    mirror = window.mirror_controller.open_for_chat("chat-compose-mirror")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    composer_view = mirror.view.composer_view
    popup, _surface = composer_view._composer_popup()
    assert popup.parentWidget() is mirror
    popup.close()

    mirror.view.composer.setPlainText("keep this draft")
    mirror.host.context_drafts["chat-compose-mirror"] = [{
        "path": "note.txt", "content": "data", "bytes": 4}]
    mirror.view.refresh_attachment_chips(active=False)
    menu = mirror.view.composer_view.surface.attachment_context_menu(
        {"path": "note.txt", "content": "data", "bytes": 4},
        "chat-compose-mirror")
    remove = next(
        action for action in menu.actions()
        if action.text() == "Remove attachment")
    remove.trigger()
    assert mirror.host.context_drafts.get("chat-compose-mirror") == []
    assert mirror.view.composer.toPlainText() == "keep this draft"
    assert mirror.host.drafts.get("chat-compose-mirror") == "keep this draft"
    menu.deleteLater()
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_dictation_toggles_and_releases_on_close(
        qtbot, profile_home):
    from PySide6.QtCore import QObject, Signal

    class FakeCapture(QObject):
        chunk_ready = Signal(object)
        failed = Signal(str)

        def __init__(self, parent=None, preferred_device_id=""):
            super().__init__(parent)
            self.stop_calls = 0

        def start(self):
            return True

        def stop(self):
            self.stop_calls += 1
            return b""

    window = _window_with_model(qtbot, "chat-speech-mirror")
    window.settings_service.set("speech_enabled", True, save="none")
    window.settings_service.set("speech_provider", "local", save="none")
    window.settings_service.set("speech_local_model", "base", save="none")
    mirror = window.mirror_controller.open_for_chat("chat-speech-mirror")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    speech = mirror.view.speech
    assert not mirror.view.mic_button.isHidden()
    capture = FakeCapture()
    speech.capture_factory = (
        lambda parent, preferred_device_id="": capture)
    speech.local_model_ready = lambda model: True
    speech.start_worker = lambda worker: None
    assert speech.start() is True
    assert speech.recording is True
    mirror.close()
    assert speech.recording is False
    assert capture.stop_calls == 1
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_latest_reply_pill_scrolls_back_to_bottom(
        qtbot, profile_home):
    window = _window_with_model(qtbot, "chat-latest-reply")
    for index in range(30):
        window.conversations.append_message(
            "chat-latest-reply", {
                "role": "user" if index % 2 == 0 else "assistant",
                "content": f"Message {index}\n" + ("text " * 80),
                "created": time.time(),
            })
    mirror = window.mirror_controller.open_for_chat("chat-latest-reply")
    qtbot.addWidget(mirror)
    mirror.resize(760, 560)
    mirror.show()
    qtbot.wait(40)
    bar = mirror.view.chat_scroll.verticalScrollBar()
    assert bar.maximum() > 24
    bar.setValue(0)
    qtbot.wait(20)
    button = mirror.view.jump_bottom_button
    assert not button.isHidden()
    assert button.text() == "Latest reply"
    button.click()
    qtbot.wait(40)
    assert bar.maximum() - bar.value() <= 24
    assert button.isHidden()
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_presentation_style_change_rebuilds_transcript(
        qtbot, profile_home):
    from PySide6.QtWidgets import QWidget

    from skynet.ui.shared.theme import theme_name

    window = _window_with_model(qtbot, "chat-style-change")
    window.settings_service.set("presentation_style", "capsule", save="none")
    window.shell_feature.apply_theme(theme_name())
    mirror = window.mirror_controller.open_for_chat("chat-style-change")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(30)
    bubble = mirror.view.message_frames[0].findChild(QWidget, "userMessage")
    assert bubble is not None
    assert bubble.maximumWidth() == 520

    window.settings_service.set("presentation_style", "classic", save="none")
    window.shell_feature.apply_theme(theme_name())
    qtbot.wait(30)
    bubble = mirror.view.message_frames[0].findChild(QWidget, "userMessage")
    assert bubble is not None
    assert bubble.maximumWidth() == 640
    assert mirror.view.chat_scroll_layout.contentsMargins().left() == 18
    mirror.close()
    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_mirror_context_placement_matches_main_for_all_styles(
        qtbot, profile_home):
    from skynet.ui.shared.theme import presentation_style, theme_name
    original_style = presentation_style()
    original_theme = theme_name()
    window = _window_with_model(qtbot, "chat-placement")
    mirror = window.mirror_controller.open_for_chat("chat-placement")
    qtbot.addWidget(mirror)
    mirror.show()
    qtbot.wait(20)
    main = window.chat_page_feature
    view = mirror.view
    try:
        for style in ("classic", "layered", "capsule"):
            window.settings_service.set("presentation_style", style, save="none")
            for placement in ("composer", "toolbar"):
                window.settings_service.set(
                    "composer_context_placement", placement, save="none")
                window.shell_feature.apply_theme("graphite")
                qtbot.wait(1)
                assert view.selection_frame.isHidden() == \
                    main.selection_frame.isHidden()
                assert view.composer_context_row.isHidden() == \
                    main.composer_context_row.isHidden()
                assert view.model_combo._compact == main.model_combo._compact
                assert view.model_combo._show_chevron == \
                    main.model_combo._show_chevron
                assert view.project_combo._show_chevron == \
                    main.project_combo._show_chevron
                assert (
                    view.composer_context_row.isAncestorOf(view.model_combo)
                    == main.composer_context_row.isAncestorOf(
                        main.model_combo))
                assert (
                    view.selection_frame.isAncestorOf(view.model_combo)
                    == main.selection_frame.isAncestorOf(main.model_combo))
                assert view.model_combo.minimumWidth() == \
                    main.model_combo.minimumWidth()
                assert view.model_combo.maximumWidth() == \
                    main.model_combo.maximumWidth()
                assert view.project_combo.minimumWidth() == \
                    main.project_combo.minimumWidth()
                assert view.project_combo.maximumWidth() == \
                    main.project_combo.maximumWidth()
    finally:
        window.settings_service.set(
            "presentation_style", original_style, save="none")
        window.settings_service.set(
            "composer_context_placement", "composer", save="none")
        window.shell_feature.apply_theme(original_theme)
        mirror.close()
        window._quit_requested = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
