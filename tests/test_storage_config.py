"""Atomic config storage preserves privacy and recovers from bad JSON."""

import json
import os

from skynet.storage.config_store import ConfigStore, atomic_write_text


def test_atomic_write_sets_private_mode_on_posix(tmp_path):
    path = tmp_path / "nested" / "config.json"

    atomic_write_text(path, "{}")

    assert path.read_text(encoding="utf-8") == "{}"
    if os.name != "nt":
        assert (path.stat().st_mode & 0o777) == 0o600


def test_missing_config_loads_defaults_without_writing(storage_info):
    store = ConfigStore(storage_info)

    config = store.load()

    assert config["connections"] == []
    assert config["settings"]
    assert not storage_info.config_path.exists()
    assert not store.existed


def test_config_round_trip_keeps_settings_and_connections(storage_info):
    store = ConfigStore(storage_info)
    store.save({
        "connections": [{
            "id": "p1",
            "name": "local",
            "provider": "Ollama",
            "url": "http://127.0.0.1:11434",
        }],
        "settings": {"appearance": "fog"},
        "selected_connection_id": "p1",
    })

    loaded = ConfigStore(storage_info).load()

    assert loaded["selected_connection_id"] == "p1"
    assert loaded["settings"]["appearance"] == "fog"
    assert loaded["connections"][0]["id"] == "p1"


def test_invalid_json_is_preserved_and_reset(storage_info):
    storage_info.home.mkdir(parents=True, exist_ok=True)
    storage_info.config_path.write_text("{not json", encoding="utf-8")
    store = ConfigStore(storage_info)

    config = store.load()

    assert config["connections"] == []
    assert "could not be read" in store.load_warning.lower()
    backups = list(storage_info.home.glob("config.invalid-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"


def test_save_is_skipped_when_payload_is_unchanged(storage_info, monkeypatch):
    from skynet.storage import config_store

    writes = []
    original = config_store.atomic_write_json
    monkeypatch.setattr(
        config_store,
        "atomic_write_json",
        lambda path, payload: (writes.append(path), original(path, payload))[1],
    )
    store = ConfigStore(storage_info)
    payload = {"connections": [], "settings": {}, "selected_connection_id": ""}

    store.save(payload)
    store.save(payload)

    assert len(writes) == 1


def test_keyring_key_is_not_hydrated_for_unapproved_plain_http(storage_info, monkeypatch):
    from skynet.storage.store import SkynetStore

    store = SkynetStore(storage_info.home)
    try:
        monkeypatch.setattr(store, "get_secret", lambda profile_id: "secret-key")
        data = {
            "connections": [{
                "id": "p1",
                "name": "remote",
                "provider": "OpenAI-compatible",
                "location": "remote",
                "url": "http://example.com/v1",
                "api_key": "",
                "allow_insecure_http": False,
            }]
        }
        store._hydrate_secrets(data)
        assert data["connections"][0]["api_key"] == ""
        assert "p1" in store._withheld_secrets
    finally:
        store.close()


def test_removed_connection_secret_is_deleted(storage_info, monkeypatch):
    from skynet.storage.store import SkynetStore

    store = SkynetStore(storage_info.home)
    try:
        deleted = []
        monkeypatch.setattr(store, "delete_secret", deleted.append)
        store._saved_secrets["old-profile"] = "secret"
        store._withheld_secrets.add("other-profile")

        assert store._prepare_connections([]) == []

        assert sorted(deleted) == ["old-profile", "other-profile"]
        assert "old-profile" not in store._saved_secrets
        assert "other-profile" not in store._withheld_secrets
    finally:
        store.close()


def test_rebinding_store_closes_old_history(storage_info, tmp_path):
    from skynet.storage.store import SkynetStore

    store = SkynetStore(storage_info.home)
    try:
        old_history = store._history
        old_history.connection()
        store.path = tmp_path / "other" / "config.json"

        assert old_history._closed is True
        assert store._history is not old_history
    finally:
        store.close()


def test_saved_payload_is_json_and_excludes_chats(storage_info):
    store = ConfigStore(storage_info)
    store.save({
        "connections": [],
        "settings": {},
        "selected_connection_id": "",
        "chats": [{"id": "should-not-appear"}],
    })

    payload = json.loads(storage_info.config_path.read_text(encoding="utf-8"))
    assert "chats" not in payload
    assert payload["version"]
