"""History search mixin: sorting, matching, haystacks, and previews."""

from __future__ import annotations

from skynet.ui.history.search import HistorySearchMixin


class _DummyHistory(HistorySearchMixin):
    def __init__(self, chats, matching=None, search_text=""):
        self._host = object()
        self.settings = {"history_sort": "newest"}
        self.chats = chats
        self._history_match_fields = {}
        self.search_chat_ids = lambda query, **kwargs: set(matching or ())
        self.search_text_for_chat = lambda chat_id: search_text
        self.search_fields_for_chat = lambda chat_id: {
            "all": "indexed deploy text",
            "user": "indexed deploy text",
        }

    def _advanced_search_active(self):
        return False

    def _advanced_search_fields(self):
        return ["user", "assistant", "thinking", "tools", "files", "meta"]

    def _advanced_search_mode(self):
        return "phrase"


def _chat(chat_id, title, updated=0, favorite=False, content="", **extra):
    chat = {
        "id": chat_id,
        "title": title,
        "updated": updated,
        "favorite": favorite,
        "messages": [
            {"role": "user", "content": content or title},
            {"role": "assistant", "content": f"reply to {title}"},
        ],
    }
    chat.update(extra)
    return chat


def test_sorted_history_chats_supports_newest_oldest_and_title():
    chats = [
        _chat("old", "Bravo", updated=10),
        _chat("new", "Alpha", updated=30),
        _chat("fav", "Zulu", updated=20, favorite=True),
    ]
    history = _DummyHistory(chats)

    newest = history._sorted_history_chats(chats)
    assert [chat["id"] for chat in newest] == ["fav", "new", "old"]

    history.settings["history_sort"] = "oldest"
    oldest = history._sorted_history_chats(chats)
    assert [chat["id"] for chat in oldest] == ["fav", "old", "new"]

    history.settings["history_sort"] = "title"
    by_title = history._sorted_history_chats(chats)
    assert [chat["id"] for chat in by_title] == ["fav", "new", "old"]


def test_status_running_filters_terminal_labels():
    assert not _DummyHistory([])._status_is_running("")
    assert not _DummyHistory([])._status_is_running("Stopped")
    assert not _DummyHistory([])._status_is_running("Delivery paused")
    assert _DummyHistory([])._status_is_running("Streaming")


def test_matching_chat_ids_combines_index_and_loaded_transcripts():
    loaded = _chat("c1", "Deploy notes", content="deploy the service")
    lazy_messages = type("Lazy", (), {"_lazy_messages": True, "loaded": False})()
    unloaded = _chat("c2", "Indexed only")
    unloaded["messages"] = lazy_messages
    history = _DummyHistory([loaded, unloaded], matching={"c2"})

    assert history._matching_chat_ids("deploy") == {"c1", "c2"}
    assert "c1" in history._history_match_fields
    assert "c2" not in history._history_match_fields

    preview = history._history_match_preview("c1", "deploy")
    assert preview.startswith("User input:")
    assert "deploy the service" in preview


def test_history_search_haystack_uses_loaded_text_then_index():
    loaded = _chat("c1", "Deploy notes", content="deploy the service")
    lazy_messages = type("Lazy", (), {"_lazy_messages": True, "loaded": False})()
    unloaded = _chat("c2", "Indexed only")
    unloaded["messages"] = lazy_messages
    history = _DummyHistory([loaded, unloaded], search_text="Indexed deploy text")

    assert "deploy the service" in history._history_search_haystack(loaded)
    assert history._history_search_haystack(unloaded) == "indexed deploy text"
    assert history._history_search_haystack(None) == ""


def test_history_search_haystack_falls_back_to_metadata_without_index():
    lazy_messages = type("Lazy", (), {"_lazy_messages": True, "loaded": False})()
    chat = _chat("c3", "Local title", project_root="/work/demo", model="llama3")
    chat["messages"] = lazy_messages
    history = _DummyHistory([chat])
    history.search_text_for_chat = None

    haystack = history._history_search_haystack(chat)
    assert "/work/demo" in haystack
    assert "llama3" in haystack
    assert "local title" in haystack


def _async_history(chats, matching=None):
    from PySide6.QtCore import Qt

    from skynet.ui.shared.widgets.conversation_list import (
        HISTORY_SEARCH_PREVIEW_ROLE,
    )

    class _Item:
        def __init__(self, chat_id):
            self.values = {Qt.ItemDataRole.UserRole: chat_id}
            self.hidden = True

        def data(self, role):
            return self.values.get(role)

        def setData(self, role, value):
            self.values[role] = value

        def setHidden(self, hidden):
            self.hidden = hidden

    class _Widget:
        def __init__(self, rows):
            self._items = [_Item(chat["id"]) for chat in rows]
            self.properties = {}

        def count(self):
            return len(self._items)

        def item(self, index):
            return self._items[index]

        def setProperty(self, key, value):
            self.properties[key] = value

        def itemDelegate(self):
            return object()

        def doItemsLayout(self):
            pass

        def viewport(self):
            return type("Viewport", (), {"update": lambda self: None})()

    class _Actions:
        @staticmethod
        def chat_job_status(_chat_id):
            return ""

        @staticmethod
        def history_scope_matches(_chat):
            return True

    class _Recents:
        @staticmethod
        def contains(_chat_id):
            return False

    class _Host:
        def __init__(self, rows):
            self.history_list = _Widget(rows)
            self.history_filter = "all"

    class _Job:
        def __init__(self, operation, ready, error):
            self.operation = operation
            self.ready = ready
            self.error = error
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    class _AsyncHistory(_DummyHistory):
        def __init__(self, rows):
            super().__init__(rows, matching=matching)
            self._host = _Host(rows)
            self.actions = _Actions()
            self.recents = _Recents()
            self.jobs = []
            self.run_read = self._run_read
            self._history_search_generation = 0
            self._history_search_job = None

        def _run_read(self, operation, ready, error):
            job = _Job(operation, ready, error)
            self.jobs.append(job)
            return job

        @staticmethod
        def _update_history_filter_counts(*_args, **_kwargs):
            return None

    history = _AsyncHistory(chats)
    history.search_chat_ids = (
        lambda query, **kwargs: {"c2"} if "deploy" in query else set())
    return history, HISTORY_SEARCH_PREVIEW_ROLE


def test_async_history_search_runs_worker_and_drops_stale_results():
    chats = [
        _chat("c1", "Alpha", content="hello"),
        _chat("c2", "Beta", content="world"),
    ]
    lazy = type("Lazy", (), {"_lazy_messages": True, "loaded": False})()
    for chat in chats:
        chat["messages"] = lazy
    history, preview_role = _async_history(chats)

    history._filter_chats("other")
    stale = history.jobs[-1]
    history._filter_chats("deploy")
    current = history.jobs[-1]
    assert stale.cancelled
    assert len(history.jobs) == 2

    stale.ready(stale.operation())
    items = history._host.history_list._items
    assert all(item.hidden for item in items)
    assert items[1].data(preview_role) is None

    current.ready(current.operation())
    assert items[0].hidden
    assert not items[1].hidden
    preview = items[1].data(preview_role)
    assert preview.startswith("User input:")
    assert "indexed deploy text" in preview


def test_async_history_search_batches_preview_field_queries():
    chats = [_chat("c1", "Alpha"), _chat("c2", "Beta")]
    lazy = type("Lazy", (), {"_lazy_messages": True, "loaded": False})()
    for chat in chats:
        chat["messages"] = lazy
    history, preview_role = _async_history(chats)
    requested = []

    def batch(ids):
        requested.append(list(ids))
        return {
            chat_id: {"all": "deploy text", "user": "deploy text"}
            for chat_id in ids
        }

    history.search_fields_for_chats = batch

    def fail_single(_chat_id):
        raise AssertionError("preview fields must be fetched in one batch")

    history.search_fields_for_chat = fail_single
    history._filter_chats("deploy")
    job = history.jobs[-1]
    job.ready(job.operation())

    assert requested == [["c2"]]
    item = history._host.history_list._items[1]
    assert not item.hidden
    assert "deploy text" in item.data(preview_role)
