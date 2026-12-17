"""Composer saved-prompt defaults survive the first profile setup."""

from skynet.ui.chat.composer import ComposerFeature


class _SettingsService:
    def __init__(self, settings):
        self.settings = settings

    def set(self, key, value, *, save="debounced", delay_ms=None):
        self.settings[key] = value
        return value


def _composer(settings):
    return ComposerFeature(
        object(), settings=settings,
        settings_service=_SettingsService(settings))


def test_empty_library_is_seeded_with_continue_once():
    settings = {"saved_prompts": [], "saved_prompts_seeded": False}

    _composer(settings)

    assert settings["saved_prompts"] == ["Continue"]
    assert settings["saved_prompts_seeded"] is True

    # A user who deletes the default must not get it back on the next start.
    settings["saved_prompts"] = []
    _composer(settings)
    assert settings["saved_prompts"] == []


def test_existing_saved_prompts_are_left_alone_and_marked_seeded():
    settings = {"saved_prompts": ["Summarize this"], "saved_prompts_seeded": False}

    _composer(settings)

    assert settings["saved_prompts"] == ["Summarize this"]
    assert settings["saved_prompts_seeded"] is True
