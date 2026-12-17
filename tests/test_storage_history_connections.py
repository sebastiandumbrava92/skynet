"""HistoryStore closes connections created by every thread."""

from __future__ import annotations

import queue
import sqlite3
import threading

import pytest

from skynet.storage import HistoryStore, StorageError
from skynet.storage.store import SkynetStore


def _chat(chat_id="c1"):
    return {
        "id": chat_id,
        "title": chat_id,
        "connection_id": "p1",
        "model": "llama",
        "messages": [{"role": "user", "content": "hello"}],
    }


def _open_on_thread(history, opened, failures):
    try:
        connection = history.connection()
        connection.execute("SELECT 1").fetchone()
        opened.put(connection)
    except Exception as exc:  # noqa: BLE001 - report worker failure to the test
        failures.put(exc)


def test_close_closes_connections_from_multiple_threads(storage_info):
    history = HistoryStore(storage_info)
    opened = queue.Queue()
    failures = queue.Queue()
    threads = [
        threading.Thread(
            target=_open_on_thread,
            args=(history, opened, failures),
            name=f"history-reader-{index}",
        )
        for index in range(2)
    ]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5.0)
            assert not thread.is_alive()

        assert failures.empty()
        threads_connections = [opened.get_nowait(), opened.get_nowait()]

        history.close()

        for connection in threads_connections:
            with pytest.raises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")
    finally:
        history.close()


def test_release_thread_keeps_the_store_usable(storage_info):
    history = HistoryStore(storage_info)
    try:
        history.connection().execute("SELECT 1").fetchone()
        history.release_thread()

        history.sync([_chat()])
        assert [chat["id"] for chat in history.load_all()] == ["c1"]
    finally:
        history.close()


def test_reads_and_writes_after_close_fail_cleanly(storage_info):
    history = HistoryStore(storage_info)
    history.sync([_chat()])
    history.close()
    history.close()

    with pytest.raises(StorageError, match="closed"):
        history.load_all()
    with pytest.raises(StorageError, match="closed"):
        history.sync([_chat("c2")])


def test_store_and_save_writer_share_an_idempotent_close(qapp, profile_home):
    from skynet.app.save_coordinator import SaveCoordinator

    store = SkynetStore(profile_home)
    store.load()
    coordinator = SaveCoordinator(store)
    try:
        assert coordinator.shutdown(timeout=2.0)
    finally:
        coordinator.shutdown(timeout=1.0)

    # The writer closes the store; a second GUI-thread close is harmless.
    store.close()
    store.close()

    reopened = SkynetStore(profile_home)
    try:
        reopened.load()
    finally:
        reopened.close()


def test_reopen_profile_after_close_does_not_hit_stale_handles(profile_home):
    first = SkynetStore(profile_home)
    first.load()
    first.close()
    first.close()

    for suffix in ("", "-wal", "-shm", "-journal"):
        path = first.storage.db_path.with_name(
            first.storage.db_path.name + suffix)
        path.unlink(missing_ok=True)

    second = SkynetStore(profile_home)
    try:
        second.load()
        second.save({
            "connections": [],
            "settings": {},
            "chats": [],
        })
    finally:
        second.close()
