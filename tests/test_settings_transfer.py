"""Settings transfer must never export or import credentials."""

import pytest

from skynet.settings.transfer import (
    TRANSFER_KIND,
    TRANSFER_VERSION,
    TransferError,
    export_payload,
    import_payload,
)


def test_export_filters_lifecycle_and_strips_credentials():
    payload = export_payload(
        {
            "appearance": "dark",
            "last_chat_id": "session-only",
            "prompt_library": [{"id": "p1"}],
        },
        [{
            "id": "p1",
            "name": "remote",
            "provider": "OpenAI-compatible",
            "url": "https://example.com",
            "api_key": "secret",
        }],
    )

    assert payload["kind"] == TRANSFER_KIND
    assert payload["version"] == TRANSFER_VERSION
    assert payload["settings"]["appearance"] == "dark"
    assert "last_chat_id" not in payload["settings"]
    assert payload["settings"]["prompt_library"] == [{"id": "p1"}]
    assert "api_key" not in payload["connections"][0]


def test_import_filters_unknown_keys_and_always_drops_credentials():
    settings, connections = import_payload({
        "kind": TRANSFER_KIND,
        "version": TRANSFER_VERSION,
        "settings": {
            "appearance": "light",
            "unknown_key": "ignored",
            "last_chat_id": "not-transferable",
        },
        "connections": [{
            "id": "p1",
            "name": "remote",
            "provider": "OpenAI-compatible",
            "url": "https://example.com",
            "api_key": "hand-edited-secret",
        }],
    })

    assert settings == {"appearance": "graphite"}
    assert len(connections) == 1
    assert connections[0]["api_key"] == ""


def test_import_rejects_wrong_kind_and_version():
    with pytest.raises(TransferError, match="Not a Skynet"):
        import_payload({"kind": "other", "version": TRANSFER_VERSION})
    with pytest.raises(TransferError, match="Unsupported"):
        import_payload({"kind": TRANSFER_KIND, "version": 999})
    with pytest.raises(TransferError, match="settings"):
        import_payload({"kind": TRANSFER_KIND, "version": TRANSFER_VERSION, "settings": []})


def test_import_skips_registered_secret_settings(monkeypatch):
    from skynet.settings import schema

    spec = schema.SettingSpec(
        "transfer_secret", "models", schema.PREFERENCE, "str",
        "skynet/settings/transfer.py", default="", secret=True)
    monkeypatch.setitem(schema.SETTING_SPECS, "transfer_secret", spec)

    settings, _connections = import_payload({
        "kind": TRANSFER_KIND,
        "version": TRANSFER_VERSION,
        "settings": {
            "appearance": "light",
            "transfer_secret": "must-not-import",
        },
        "connections": [],
    })

    assert settings == {"appearance": "graphite"}
