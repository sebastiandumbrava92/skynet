"""Conversation repository dirty tracking and snapshot ownership."""

from skynet.storage.conversations import ConversationRepository
from skynet.storage.history_store import HistoryStore


def test_create_append_and_reload_shape():
    repo = ConversationRepository([])

    chat = repo.create("c1", title="Hello", model="llama")
    repo.append_message("c1", {"role": "user", "content": "hi"})

    assert repo.find("c1") is chat
    assert chat["messages"][0]["content"] == "hi"
    assert "llama" in chat["message_models"]
    assert "c1" in repo.dirty_ids()


def test_snapshot_includes_only_dirty_conversations():
    repo = ConversationRepository([])
    repo.create("dirty", title="Dirty")
    repo.create("clean", title="Clean")
    revisions = dict(repo._dirty)
    repo.ack_saved(revisions, {})

    repo.mark_dirty("dirty")
    snapshot = repo.build_save_snapshot([], {}, "")

    assert [chat["id"] for chat in snapshot["chats"]] == ["dirty"]
    assert snapshot["deleted_chat_ids"] == []


def test_append_snapshot_copies_metadata_and_new_messages_only():
    repo = ConversationRepository([])
    repo.create("c1", title="Hello")
    repo.ack_saved(dict(repo._dirty), {})

    repo.append_message("c1", {"role": "user", "content": "hello"})
    snapshot = repo.build_save_snapshot([], {}, "")

    assert snapshot["chats"][0]["id"] == "c1"
    assert "messages" not in snapshot["chats"][0]
    assert snapshot["_append_changes"]["c1"]["messages"] == [
        (0, {"role": "user", "content": "hello"}),
    ]


def test_snapshot_defers_normalization_and_copies_raw_state():
    repo = ConversationRepository([{
        "id": "c1",
        "title": "Raw",
        "messages": [{
            "role": "user",
            "content": "hello",
            "tool_events": [{
                "id": "t1",
                "name": "read_file",
                "state": "completed",
                "metadata": {"path": "a.py"},
            }],
        }],
    }])
    repo.mark_dirty("c1")
    snapshot = repo.build_save_snapshot([], {}, "")
    chat = snapshot["chats"][0]

    assert snapshot["_normalized_chats"] is False
    assert chat["id"] == "c1"
    assert chat["messages"][0]["content"] == "hello"
    assert chat["messages"][0]["tool_events"][0]["metadata"] == {
        "path": "a.py"}

    repo.find("c1")["messages"][0]["content"] = "changed later"
    repo.find("c1")["messages"][0]["tool_events"][0]["metadata"]["path"] = "b.py"
    assert chat["messages"][0]["content"] == "hello"
    assert chat["messages"][0]["tool_events"][0]["metadata"] == {
        "path": "a.py"}


def test_acknowledging_an_older_revision_does_not_clear_a_newer_dirty_flag():
    repo = ConversationRepository([])
    repo.create("c1")
    old_revision = repo._dirty["c1"]
    repo.mark_dirty("c1")
    new_revision = repo._dirty["c1"]

    repo.ack_saved({"c1": old_revision}, {})

    assert repo._dirty["c1"] == new_revision


def test_delete_removes_chat_and_tracks_a_tombstone():
    repo = ConversationRepository([])
    repo.create("c1")
    repo.create("c2")

    removed = repo.delete("c1")

    assert removed["id"] == "c1"
    assert [chat["id"] for chat in repo.all()] == ["c2"]
    assert "c1" in repo.deleted_ids()
    snapshot = repo.build_save_snapshot([], {}, "")
    assert snapshot["deleted_chat_ids"] == ["c1"]


def test_ack_saved_clears_tombstones_in_the_same_snapshot():
    repo = ConversationRepository([])
    repo.create("c1")
    repo.delete("c1")
    revisions = dict(repo._deleted)

    repo.ack_saved({}, revisions)

    assert repo.deleted_ids() == []


def test_set_project_clears_a_session_only_when_the_root_changes():
    repo = ConversationRepository([
        {"id": "c1", "messages": [], "project_root": "/old", "opencode_session_id": "s1"},
    ])

    repo.set_project("c1", "/old")
    assert repo.find("c1")["opencode_session_id"] == "s1"

    repo.set_project("c1", "/new")
    chat = repo.find("c1")
    assert chat["project_root"] == "/new"
    assert "opencode_session_id" not in chat
    assert chat["updated"] > 0
    assert "c1" in repo.dirty_ids()


def test_set_model_clears_provider_state_only_on_connection_change():
    repo = ConversationRepository([{
        "id": "c1",
        "messages": [],
        "connection_id": "p1",
        "model": "old",
        "opencode_session_id": "s1",
        "subagents": {"s1": {}},
    }])

    repo.set_model("c1", "p1", "new", "Local", clear_subagents=False)
    chat = repo.find("c1")
    assert chat["model"] == "new"
    assert chat["opencode_session_id"] == "s1"
    assert chat["subagents"] == {"s1": {}}

    repo.set_model("c1", "p2", "remote", "Remote")
    chat = repo.find("c1")
    assert chat["connection_id"] == "p2"
    assert chat["connection_name"] == "Remote"
    assert chat["model"] == "remote"
    assert "opencode_session_id" not in chat
    assert "subagents" not in chat


def test_session_subagent_queue_and_activity_operations_mark_dirty():
    repo = ConversationRepository([{"id": "c1", "messages": []}])

    repo.set_session("c1", "s1")
    repo.set_subagents("c1", {"s1": {"status": "running"}})
    repo.set_queued_messages("c1", [{"text": "queued"}])
    repo.touch("c1", last_user_submission=True)
    chat = repo.find("c1")

    assert chat["opencode_session_id"] == "s1"
    assert chat["subagents"] == {"s1": {"status": "running"}}
    assert chat["queued_messages"] == [{"text": "queued"}]
    assert chat["last_user_submission"] == chat["updated"]
    assert "c1" in repo.dirty_ids()

    repo.clear_session("c1")
    repo.set_queued_messages("c1", [])
    assert "opencode_session_id" not in repo.find("c1")
    assert "queued_messages" not in repo.find("c1")


def test_ensure_last_user_submission_backfills_old_profiles():
    repo = ConversationRepository([
        {"id": "old", "messages": [], "updated": 12},
        {"id": "new", "messages": [], "updated": 20, "last_user_submission": 3},
    ])

    repo.ensure_last_user_submission()

    assert repo.find("old")["last_user_submission"] == 12
    assert repo.find("new")["last_user_submission"] == 3


def test_message_updates_are_repository_owned_and_survive_reload(storage_info):
    repo = ConversationRepository([{
        "id": "c1",
        "messages": [{"role": "user", "content": "hello"}],
    }])
    message = repo.find("c1")["messages"][0]

    repo.update_message("c1", message, inbox_status="waiting")
    repo.update_message("c1", message, remove=("inbox_status",))
    repo.update_message("c1", message, inbox_status="delivered")
    snapshot = repo.build_save_snapshot([], {}, "")

    history = HistoryStore(storage_info)
    try:
        history.sync(
            snapshot["chats"],
            snapshot["deleted_chat_ids"],
            normalized=snapshot["_normalized_chats"],
            append_changes=snapshot["_append_changes"],
        )
        loaded = history.load_chat("c1")
    finally:
        history.close()

    assert loaded[0]["inbox_status"] == "delivered"


def test_pop_restore_and_replace_messages_are_repository_operations():
    repo = ConversationRepository([{
        "id": "c1",
        "messages": [{"role": "user", "content": "one"}],
    }])

    removed = repo.pop_last_message("c1")
    assert removed["content"] == "one"
    assert repo.find("c1")["messages"] == []

    repo.restore_message("c1", removed)
    assert repo.find("c1")["messages"][0] is removed

    repo.replace_messages("c1", [{"role": "assistant", "content": "two"}])
    assert repo.find("c1")["messages"] == [{"role": "assistant", "content": "two"}]


def test_pop_message_at_restores_an_incomplete_follow_seed_in_place():
    repo = ConversationRepository([{
        "id": "c1",
        "messages": [
            {"role": "user", "content": "one"},
            {"role": "assistant", "content": "partial"},
            {"role": "user", "content": "queued"},
        ],
    }])

    seed = repo.pop_message_at("c1", 1)

    assert seed["content"] == "partial"
    assert [message["content"] for message in repo.find("c1")["messages"]] == [
        "one",
        "queued",
    ]
    assert repo.pop_message_at("c1", 99) is None
    assert repo.pop_message_at("c1", True) is None

    repo.restore_message("c1", seed, 1)
    assert [message["content"] for message in repo.find("c1")["messages"]] == [
        "one",
        "partial",
        "queued",
    ]


def test_repository_operations_survive_save_and_reload(storage_info):
    repo = ConversationRepository([{
        "id": "c1",
        "title": "Before",
        "messages": [{"role": "user", "content": "hello"}],
        "connection_id": "p1",
        "model": "old",
    }])
    repo.set_project("c1", "/work")
    repo.set_model("c1", "p2", "new", "Remote")
    repo.rename("c1", "After")
    repo.touch("c1", last_user_submission=True)
    snapshot = repo.build_save_snapshot([], {}, "")

    history = HistoryStore(storage_info)
    try:
        history.sync(
            snapshot["chats"],
            snapshot["deleted_chat_ids"],
            normalized=snapshot["_normalized_chats"],
            append_changes=snapshot["_append_changes"],
        )
        loaded = history.load_all()[0]
    finally:
        history.close()

    assert loaded["title"] == "After"
    assert loaded["project_root"] == "/work"
    assert loaded["connection_id"] == "p2"
    assert loaded["connection_name"] == "Remote"
    assert loaded["model"] == "new"
    assert loaded["last_user_submission"] == loaded["updated"]


def test_metadata_updates_preserve_pending_append_snapshot():
    repo = ConversationRepository([
        {"id": "c1", "title": "Old", "messages": []},
    ])

    repo.append_message("c1", {"role": "user", "content": "hello"})
    repo.touch("c1", last_user_submission=True)
    repo.update("c1", title="New")
    snapshot = repo.build_save_snapshot([], {}, "")

    assert "c1" in snapshot["_append_changes"]
    assert snapshot["_append_changes"]["c1"]["messages"] == [
        (0, {"role": "user", "content": "hello"}),
    ]
    assert "messages" not in snapshot["chats"][0]
    assert snapshot["chats"][0]["title"] == "New"
