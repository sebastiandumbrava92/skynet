"""SettingsService validation, debounce, and reset semantics."""

import pytest

from skynet.platform.appearance import DEFAULT_THEME
from skynet.settings.schema import SettingsValidationError
from skynet.settings.service import SettingsMapping, SettingsService


def test_set_validates_clamps_and_debounces(qapp):
    settings = {}
    scheduled = []
    saved = []
    changed = []
    service = SettingsService(
        settings,
        save=lambda: saved.append(True),
        schedule=lambda delay: scheduled.append(delay),
    )
    service.changed.connect(lambda domain, key: changed.append((domain, key)))

    service.set("text_scale", 999)
    service.set("reduced_motion", True, save="immediate")

    assert settings["text_scale"] == 150
    assert settings["reduced_motion"] is True
    assert scheduled == [500]
    assert saved == [True]
    assert ("appearance", "text_scale") in changed
    assert ("appearance", "reduced_motion") in changed


def test_set_rejects_unknown_keys_and_wrong_types(qapp):
    service = SettingsService({})

    with pytest.raises(KeyError):
        service.set("not_a_setting", 1)
    with pytest.raises(SettingsValidationError):
        service.set("text_scale", "large")


def test_update_mutates_a_deep_copy(qapp):
    settings = {"project_preferences": {"/work": {"model": "llama"}}}
    service = SettingsService(settings)

    service.update("project_preferences", lambda value: value.update({"/other": {"model": "x"}}))

    assert "/other" in settings["project_preferences"]
    assert "/work" in settings["project_preferences"]


def test_apply_only_accepts_preference_and_content_keys(qapp):
    settings = {}
    service = SettingsService(settings, save=lambda: None, schedule=lambda delay: None)

    changed = service.apply({
        "appearance": "light",
        "unknown": "ignored",
        "last_chat_id": "session-only",
    })

    assert changed == ["appearance"]
    assert settings["appearance"] == "light"
    assert "last_chat_id" not in settings


def test_apply_skips_registered_secret_settings(qapp, monkeypatch):
    from skynet.settings import schema

    spec = schema.SettingSpec(
        "apply_secret", "models", schema.PREFERENCE, "str",
        "skynet/settings/service.py", default="", secret=True)
    monkeypatch.setitem(schema.SETTING_SPECS, "apply_secret", spec)
    settings = {}
    service = SettingsService(settings, save=lambda: None, schedule=lambda delay: None)

    changed = service.apply({
        "appearance": "light",
        "apply_secret": "must-not-apply",
    })

    assert changed == ["appearance"]
    assert "apply_secret" not in settings


def test_every_registered_key_can_be_written_through_the_service(qapp):
    from skynet.settings.schema import SETTING_SPECS, default_for

    settings = {}
    service = SettingsService(settings, save=lambda: None, schedule=lambda delay: None)
    for key in SETTING_SPECS:
        value = default_for(key)
        service.set(key, value, save="none")
        assert key in settings


def test_direct_mapping_writes_validate_and_notify(qapp):
    settings = SettingsMapping({"text_scale": 100})
    changed = []
    service = SettingsService(settings, save=lambda: None, schedule=lambda delay: None)
    settings.attach(service)
    service.changed.connect(lambda domain, key: changed.append((domain, key)))

    settings["text_scale"] = 999
    assert settings["text_scale"] == 150
    assert ("appearance", "text_scale") in changed

    with pytest.raises(SettingsValidationError):
        settings["text_scale"] = "large"

    copied = __import__("copy").deepcopy(settings)
    assert type(copied) is dict


def test_reset_preview_and_reset_respect_preference_lane(qapp):
    settings = {"appearance": "light", "prompt_library": [{"id": "p"}]}
    service = SettingsService(settings, save=lambda: None, schedule=lambda delay: None)

    preview = service.reset_preview("appearance")
    assert ("appearance", "light", DEFAULT_THEME) in preview

    changed = service.reset("appearance")

    assert "appearance" in changed
    assert settings["appearance"] == DEFAULT_THEME
    assert settings["prompt_library"] == [{"id": "p"}]
