"""History storage round trips metadata, paged messages, and search."""

import json

from skynet.storage.history_limits import HistoryLimits
from skynet.storage.history_store import HistoryStore


def _chat(chat_id="c1", title="Hello"):
    return {
        "id": chat_id,
        "title": title,
        "connection_id": "p1",
        "model": "llama",
        "messages": [
            {"role": "user", "content": "deploy the release"},
            {"role": "assistant", "content": "use the release tag"},
        ],
    }


def test_sync_load_and_search_round_trip(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])

        chats = history.load_all()
        assert len(chats) == 1
        assert chats[0]["id"] == "c1"
        assert chats[0]["message_count"] == 2
        assert chats[0]["preview"]

        messages = history.load_chat("c1")
        assert [message["content"] for message in messages] == [
            "deploy the release",
            "use the release tag",
        ]
        assert history.search_chat_ids("release") == {"c1"}
        assert "release" in history.search_text_for_chat("c1")
    finally:
        history.close()


def test_search_fields_for_chats_batches_known_ids(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([
            _chat("c1", "First"),
            _chat("c2", "Second"),
        ])

        fields = history.search_fields_for_chats(
            ["c1", "c2", "c2", "missing", "", None])
        assert set(fields) == {"c1", "c2"}
        assert "release" in fields["c1"]["user"]
        assert "release" in fields["c2"]["user"]
        assert history.search_fields_for_chats([]) == {}
    finally:
        history.close()


def test_deleted_conversations_are_removed(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])
        history.sync([], ["c1"])

        assert history.load_all() == []
        assert history.search_chat_ids("release") == set()
    finally:
        history.close()


def test_unchanged_payload_is_not_rewritten(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])
        before = history.maintenance_stats()["conversations"]

        history.sync([_chat()])

        assert history.maintenance_stats()["conversations"] == before
    finally:
        history.close()


def _change_chat(chat_id="c1"):
    return {
        "id": chat_id,
        "title": "Changed file",
        "connection_id": "p1",
        "model": "llama",
        "messages": [
            {"role": "user", "content": "edit the file"},
            {
                "role": "assistant",
                "content": "",
                "tool_events": [{
                    "id": "edit-1",
                    "kind": "file_edit",
                    "name": "write_file",
                    "state": "completed",
                    "started": 1.0,
                    "finished": 2.0,
                    "metadata": {
                        "path": "file.py",
                        "operation": "Edited",
                        "patch": "@@ -1 +1 @@",
                    },
                    "revision_snapshot": {
                        "before": "old\n",
                        "after": "new\n",
                    },
                }],
            },
        ],
    }


def test_snapshots_are_stored_outside_the_chat_payload(storage_info):
    history = HistoryStore(storage_info)
    try:
        chat = _change_chat()
        history.sync([chat])

        messages = history.load_chat("c1")
        event = messages[1]["tool_events"][0]
        assert "revision_snapshot" not in event

        revisions = history.load_file_revisions("c1")
        assert len(revisions) == 1
        assert revisions[0]["before_text"] == "old\n"
        assert revisions[0]["after_text"] == "new\n"
        assert revisions[0]["path"] == "file.py"
    finally:
        history.close()


def test_append_writes_also_capture_snapshots(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])
        change_chat = _change_chat()
        message = change_chat["messages"][1]
        metadata = {
            key: value for key, value in change_chat.items()
            if key != "messages"
        }
        metadata["messages"] = []
        history.sync(
            [metadata],
            append_changes={
                "c1": {
                    "base_count": 2,
                    "message_count": 3,
                    "messages": [(2, message)],
                },
            },
        )

        revisions = history.load_file_revisions("c1")
        assert len(revisions) == 1
        assert revisions[0]["after_text"] == "new\n"
        messages = history.load_chat("c1")
        event = messages[2]["tool_events"][0]
        assert "revision_snapshot" not in event
    finally:
        history.close()


def test_deleting_a_chat_deletes_its_revisions(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_change_chat()])
        assert history.load_file_revisions("c1")

        history.sync([], ["c1"])

        assert history.load_file_revisions("c1") == []
        assert history.connection().execute(
            "SELECT COUNT(*) FROM file_revision_blobs").fetchone()[0] == 0
    finally:
        history.close()


def test_paged_reads_fall_back_to_payload_messages_for_partial_migration(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])
        connection = history.connection()
        payload = json.dumps({
            "id": "c1",
            "title": "Hello",
            "connection_id": "p1",
            "model": "llama",
            "messages": [
                {"role": "user", "content": "first"},
                {"role": "assistant", "content": "second"},
            ],
        })
        with connection:
            connection.execute(
                "DELETE FROM conversation_messages WHERE conversation_id = 'c1'")
            connection.execute(
                "UPDATE conversations SET payload = ?, payload_version = 2 "
                "WHERE id = 'c1'",
                (payload,),
            )

        assert history.load_recent("c1", 1) == [
            {"role": "assistant", "content": "second"},
        ]
        assert history.load_before("c1", 1, 1) == [
            {"role": "user", "content": "first"},
        ]
    finally:
        history.close()


def test_history_limits_are_bounded_and_defaulted():
    limits = HistoryLimits.from_settings({
        "history_search_scope": "bogus",
        "history_trace_detail": "budgeted",
        "history_trace_budget_kb": 99999,
        "history_tool_output_max_kb": -1,
        "history_keep_reasoning": False,
        "history_keep_attachment_text": False,
    })

    assert limits.search_scope == "all"
    assert limits.trace_detail == "budgeted"
    assert limits.trace_budget_kb == 4096
    assert limits.tool_output_max_kb == 0
    assert limits.keep_reasoning is False
    assert limits.keep_attachment_text is False


def test_large_profile_skips_inline_fts5_upgrade_and_searches_via_like(
        storage_info, monkeypatch):
    from skynet.storage import history_schema, history_store

    history = HistoryStore(storage_info)
    try:
        history.sync([_chat("c1", "Release notes")])
        connection = history.connection()
        with connection:
            connection.execute("DROP TRIGGER IF EXISTS conversations_fts_ai")
            connection.execute("DROP TRIGGER IF EXISTS conversations_fts_ad")
            connection.execute("DROP TRIGGER IF EXISTS conversations_fts_au")
            connection.execute("DROP TABLE IF EXISTS conversation_search_fts")
            connection.execute("PRAGMA user_version = 6")
    finally:
        history.close()

    monkeypatch.setattr(history_schema, "DEFERRED_FTS_BYTES", 4)
    monkeypatch.setattr(history_store, "DEFERRED_MIGRATION_BYTES", 4)
    reopened = HistoryStore(storage_info)
    try:
        connection = reopened.connection()
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 7
        fts_row = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name = 'conversation_search_fts'"
        ).fetchone()
        assert fts_row is None
        assert reopened.search_chat_ids("release") == {"c1"}
        assert reopened.search_chat_ids("release", fields=("user",), mode="all") == {"c1"}
    finally:
        reopened.close()
