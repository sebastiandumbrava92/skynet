"""Recovery storage keeps only bounded, typed in-flight data."""

from skynet.storage.recovery_store import MAX_RECOVERY_BYTES, RecoveryStore


def test_recovery_round_trip(storage_info):
    store = RecoveryStore(storage_info)
    store.save({
        "r1": {
            "chat_id": "c1",
            "content": "partial",
            "thinking": "why",
            "model": "llama",
        },
    })

    loaded = store.load()

    assert loaded["r1"]["content"] == "partial"
    assert loaded["r1"]["thinking"] == "why"


def test_empty_recovery_removes_the_file(storage_info):
    store = RecoveryStore(storage_info)
    store.save({"r1": {"chat_id": "c1", "content": "x"}})
    assert store.path.exists()

    store.save({})

    assert not store.path.exists()
    assert store.load() == {}


def test_unchanged_recovery_save_skips_rewrite(storage_info, monkeypatch):
    from skynet.storage import recovery_store

    writes = []
    original = recovery_store.atomic_write_json
    monkeypatch.setattr(
        recovery_store,
        "atomic_write_json",
        lambda path, payload: (writes.append(path), original(path, payload))[1],
    )
    store = RecoveryStore(storage_info)
    payload = {
        "r1": {
            "chat_id": "c1",
            "content": "partial",
            "model": "llama",
        },
    }

    store.save(payload)
    store.save(payload)

    assert len(writes) == 1


def test_oversized_recovery_is_trimmed_before_write(storage_info):
    store = RecoveryStore(storage_info)
    store.save({
        f"r{index}": {
            "chat_id": f"c{index}",
            "content": "x" * 200_000,
            "tool_events": [{"id": "t", "output": "y" * 200_000}],
        }
        for index in range(20)
    })

    assert store.path.stat().st_size <= MAX_RECOVERY_BYTES
    assert store.load()


def test_oversized_recovery_caps_text_instead_of_dropping_tail_chunks(storage_info):
    store = RecoveryStore(storage_info)
    store.save({
        f"r{index}": {
            "chat_id": f"c{index}",
            "content": "x" * 5000,
            "thinking": "y" * 50000,
        }
        for index in range(20)
    })

    loaded = store.load()
    assert loaded
    assert all(len(item["content"]) == 4096 for item in loaded.values())
    assert all(len(item["thinking"]) == 4096 for item in loaded.values())
    assert all(item["content"] == "x" * 4096 for item in loaded.values())
