"""Exact revision snapshot storage tests."""

from __future__ import annotations

import hashlib
import sqlite3
import zlib

from skynet.storage.history_schema import SCHEMA_VERSION, ensure_schema
from skynet.storage.history_sql import _SCHEMA_STATEMENTS
from skynet.storage.revisions import (
    delete_all_revisions,
    delete_chat_revisions,
    load_revisions,
    record_chat_revisions,
)


def test_revision_blob_decompression_is_bounded():
    from skynet.storage.revisions import _load_blob

    compressed = zlib.compress(b"x" * 300_000)
    assert _load_blob(compressed, max_bytes=1024) is None
    assert _load_blob(zlib.compress(b"ok"), max_bytes=1024) == "ok"


def _connection():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    for statement in _SCHEMA_STATEMENTS:
        connection.execute(statement)
    return connection


def test_schema_upgrade_creates_revision_tables(tmp_path):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA user_version = 5")
    ensure_schema(connection, tmp_path / "history.db", 0)

    assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == SCHEMA_VERSION
    names = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert {"file_revision_blobs", "file_revisions"} <= names


def _event(event_id, before, after, *, path="file.py", state="completed",
           external=False):
    return {
        "id": event_id,
        "kind": "file_edit",
        "name": "write_file",
        "state": state,
        "started": 1.0,
        "finished": 2.0,
        "metadata": {
            "path": path,
            "operation": "Edited",
            "additions": 1,
            "deletions": 1,
            "external": external,
            "patch": "@@ -1 +1 @@",
        },
        "revision_snapshot": {"before": before, "after": after},
    }


def _messages(events):
    return [{"role": "assistant", "content": "", "tool_events": list(events)}]


def test_record_strips_transient_snapshot_and_loads_exact_text():
    connection = _connection()
    event = _event("e1", "a\n", "b\n")
    messages = _messages([event])

    assert record_chat_revisions(connection, "chat-1", messages) == 1
    assert "revision_snapshot" not in event

    revisions = load_revisions(connection, "chat-1")
    assert len(revisions) == 1
    assert revisions[0]["event_id"] == "e1"
    assert revisions[0]["before_text"] == "a\n"
    assert revisions[0]["after_text"] == "b\n"
    assert revisions[0]["after_sha"]


def test_large_snapshot_keeps_hash_without_storing_text():
    connection = _connection()
    huge = "x" * 300_000
    event = _event("e1", None, None)
    event["revision_snapshot"] = {
        "after_sha": hashlib.sha256(huge.encode("utf-8")).hexdigest(),
    }

    assert record_chat_revisions(
        connection, "chat-1", _messages([event])) == 1

    revisions = load_revisions(connection, "chat-1")
    assert len(revisions) == 1
    assert revisions[0]["after_text"] is None
    assert revisions[0]["after_sha"] == hashlib.sha256(
        huge.encode("utf-8")).hexdigest()


def test_upsert_updates_an_existing_event_without_duplicating_the_row():
    connection = _connection()
    record_chat_revisions(connection, "chat-1", _messages([
        _event("e1", "a\n", "b\n"),
    ]))
    record_chat_revisions(connection, "chat-1", _messages([
        _event("e1", "a\n", "final\n"),
    ]))

    revisions = load_revisions(connection, "chat-1")
    assert len(revisions) == 1
    assert revisions[0]["after_text"] == "final\n"


def test_failed_change_snapshot_is_stripped_but_not_stored():
    connection = _connection()
    event = _event("e1", "a\n", "b\n", state="failed")
    record_chat_revisions(connection, "chat-1", _messages([event]))

    assert "revision_snapshot" not in event
    assert load_revisions(connection, "chat-1") == []


def test_retention_keeps_the_newest_revisions_per_file():
    connection = _connection()
    events = [
        _event(f"e{index}", f"before {index}\n", f"after {index}\n")
        for index in range(105)
    ]
    for index, event in enumerate(events):
        event["finished"] = float(index + 1)
    record_chat_revisions(connection, "chat-1", _messages(events))

    revisions = load_revisions(connection, "chat-1")
    assert len(revisions) == 100
    assert revisions[-1]["event_id"] == "e104"
    assert revisions[0]["event_id"] == "e5"


def test_chat_deletion_removes_only_unreferenced_blobs():
    connection = _connection()
    record_chat_revisions(connection, "chat-1", _messages([
        _event("shared", "a\n", "b\n"),
    ]))
    record_chat_revisions(connection, "chat-2", _messages([
        _event("shared", "a\n", "b\n"),
    ]))
    assert connection.execute(
        "SELECT COUNT(*) FROM file_revision_blobs").fetchone()[0] == 2

    delete_chat_revisions(connection, "chat-1")
    assert load_revisions(connection, "chat-1") == []
    assert load_revisions(connection, "chat-2")
    assert connection.execute(
        "SELECT COUNT(*) FROM file_revision_blobs").fetchone()[0] == 2

    delete_chat_revisions(connection, "chat-2")
    assert connection.execute(
        "SELECT COUNT(*) FROM file_revision_blobs").fetchone()[0] == 0


def test_clear_removes_revisions_and_blobs():
    connection = _connection()
    record_chat_revisions(connection, "chat-1", _messages([
        _event("e1", "a\n", "b\n"),
    ]))
    delete_all_revisions(connection)

    assert load_revisions(connection, "chat-1") == []
    assert connection.execute(
        "SELECT COUNT(*) FROM file_revision_blobs").fetchone()[0] == 0
