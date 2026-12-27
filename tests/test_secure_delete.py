"""Secure conversation deletion verifies erasure and retries failures."""

from __future__ import annotations

import sqlite3

from skynet.storage.conversations import ConversationRepository
from skynet.storage.history_store import HistoryStore
from skynet.storage.store import SkynetStore

SECRET = "SUPER_SECRET_MESSAGE_12345"


def _chat(chat_id="c1"):
    return {
        "id": chat_id,
        "title": chat_id,
        "model": "llama",
        "messages": [{"role": "user", "content": SECRET}],
    }


def _files_contain(history, secret):
    needle = secret.encode("utf-8")
    for suffix in ("", "-wal", "-shm"):
        path = history.path.with_name(history.path.name + suffix)
        if path.exists() and needle in path.read_bytes():
            return True
    return False


def test_secure_delete_erases_database_and_wal_and_clears_marker(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.sync([_chat()])
        history.connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert _files_contain(history, SECRET)

        assert history.sync([], ["c1"], secure_delete=True) is True

        assert not history.has_pending_secure_delete()
        assert history.load_all() == []
        assert not _files_contain(history, SECRET)
    finally:
        history.close()


def test_busy_checkpoint_keeps_erase_pending_until_retry(storage_info):
    history = HistoryStore(storage_info)
    reader = None
    try:
        history.sync([_chat()])
        reader = sqlite3.connect(str(history.path))
        reader.execute("BEGIN")
        reader.execute("SELECT id FROM conversations").fetchall()

        assert history.sync([], ["c1"], secure_delete=True) is False
        assert history.has_pending_secure_delete()
        assert _files_contain(history, SECRET)

        reader.rollback()
        reader.close()
        reader = None

        # A later save retries the persisted pending erase even without new
        # deletions or a new secure_delete flag from the caller.
        assert history.sync([], []) is True
        assert not history.has_pending_secure_delete()
        assert not _files_contain(history, SECRET)
    finally:
        if reader is not None:
            reader.rollback()
            reader.close()
        history.close()


def test_failed_vacuum_keeps_repository_secure_revision_for_retry(
        storage_info, monkeypatch):
    store = SkynetStore(storage_info.home)
    store.load()
    try:
        repo = ConversationRepository([])
        repo.add(_chat())
        assert store.save(repo.build_save_snapshot(
            [], {"save_history": True})) is True

        repo.delete("c1")
        repo.request_secure_delete()
        monkeypatch.setattr(store._history, "vacuum", lambda: False)
        failed_snapshot = repo.build_save_snapshot([], {"save_history": True})

        assert store.save(failed_snapshot) is False
        assert repo.deleted_ids() == []
        retry_snapshot = repo.build_save_snapshot([], {"save_history": True})
        assert retry_snapshot["deleted_chat_ids"] == []
        assert retry_snapshot["secure_delete"] is True

        monkeypatch.setattr(store._history, "vacuum", lambda: True)
        assert store.save(retry_snapshot) is True
        assert repo.build_save_snapshot([], {})["secure_delete"] is False
    finally:
        store.close()


def test_pending_secure_delete_is_retried_on_profile_load(storage_info):
    history = HistoryStore(storage_info)
    reader = None
    try:
        history.sync([_chat()])
        reader = sqlite3.connect(str(history.path))
        reader.execute("BEGIN")
        reader.execute("SELECT id FROM conversations").fetchall()
        assert history.sync([], ["c1"], secure_delete=True) is False
        assert history.has_pending_secure_delete()
    finally:
        if reader is not None:
            reader.rollback()
            reader.close()
        history.close()

    reopened = SkynetStore(storage_info.home)
    try:
        reopened.load()
        assert not reopened._history.has_pending_secure_delete()
        assert _files_contain(reopened._history, SECRET) is False
    finally:
        reopened.close()


def test_failed_startup_erase_warns_and_next_save_retries(
        storage_info):
    history = HistoryStore(storage_info)
    reader = None
    try:
        history.sync([_chat()])
        reader = sqlite3.connect(str(history.path))
        reader.execute("BEGIN")
        reader.execute("SELECT id FROM conversations").fetchall()
        assert history.sync([], ["c1"], secure_delete=True) is False
    finally:
        history.close()

    reopened = SkynetStore(storage_info.home)
    try:
        # Keep the reader open so the startup retry cannot truncate the WAL.
        reopened.load()
        assert "secure deletion" in reopened.load_warning.lower()
        assert reopened._history.has_pending_secure_delete()

        reader.rollback()
        reader.close()
        reader = None
        assert reopened.save({
            "connections": [],
            "settings": {},
            "chats": [],
        }) is True
        assert not reopened._history.has_pending_secure_delete()
        assert not _files_contain(reopened._history, SECRET)
    finally:
        if reader is not None:
            reader.rollback()
            reader.close()
        reopened.close()
