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
