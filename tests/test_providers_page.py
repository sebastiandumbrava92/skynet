"""Providers settings page: connection list, selection, and model routing."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from skynet.ui.models.feature import ModelsFeature
from skynet.ui.settings.providers_page import ProvidersPage


class _SettingsService:
    def __init__(self):
        self.values = {}

    def set(self, key, value, save="none"):
        self.values[key] = value


class _Actions:
    def __init__(self):
        self.calls = []

    def page_container(self):
        page = QWidget()
        return page, QVBoxLayout(page)

    def card_heading(self, icon_name, title):
        return QHBoxLayout()

    def refresh_default_chat_models(self):
        self.calls.append("refresh_default_chat_models")

    def default_chat_model(self):
        return ("c1", "llama3")

    def set_default_chat_model(self, *args):
        self.calls.append(("set_default_chat_model", args))

    def install_context_menu(self, *args):
        pass

    def model_context_menu(self, *args):
        return None

    def test_connection(self, *args):
        self.calls.append(("test_connection", args))

    def default_chat_model_changed(self, *args):
        pass

    def update_models(self):
        pass

    def refresh_agent_model_system_choices(self):
        pass

    def open_settings_tab(self, *args):
        pass

    def schedule_save(self, *args):
        pass


class _Persistence:
    def __init__(self):
        self.saved = 0

    def save(self):
        self.saved += 1


class _Status:
    def __init__(self):
        self.messages = []

    def show(self, message, timeout=5000):
        self.messages.append(message)


class _Connections:
    def __init__(self, profiles):
        self.connections = profiles
        self.settings = {"models_connection_id": "c1"}
        self.settings_service = _SettingsService()
        self.selected = ""
        self.tested = ""
        self.removed = ""
        self.added = 0
        self.connections_dirty = True
        self.provider_hub = None

    def _add_connection(self):
        self.added += 1

    def select_settings_connection(self, connection_id):
        self.selected = connection_id

    def apply_connection_values(self, profile, values):
        self.applied = (profile, values)
        return profile

    def test_connection(self, connection_id):
        self.tested = connection_id

    def remove_connection(self, connection_id):
        self.removed = connection_id


def _profiles():
    return [
        {
            "id": "c1",
            "name": "Local Ollama",
            "provider": "Ollama",
            "location": "local",
            "url": "http://localhost:11434",
            "state": "Connected",
            "models": ["llama3", "qwen3"],
            "default_model": "llama3",
            "model_settings": {},
            "ollama_options": {},
        },
        {
            "id": "c2",
            "name": "Remote API",
            "provider": "OpenAI-compatible",
            "location": "remote",
            "url": "https://example.test/v1",
            "state": "Not checked",
            "models": ["gpt-x"],
            "model_settings": {},
            "ollama_options": {},
        },
    ]


def _page(qtbot):
    profiles = _profiles()
    connections = _Connections(profiles)
    actions = _Actions()
    models = ModelsFeature(
        settings={"models_connection_id": "c1"},
        connections=profiles,
        selected_connection_id=lambda: "c1",
        persistence=_Persistence(),
        status=_Status(),
        actions=actions,
    )
    page = ProvidersPage(connections, models)
    qtbot.addWidget(page)
    return page, connections, models, actions


def test_providers_page_builds_lists_and_selects_active_profile(qtbot):
    page, connections, models, _actions = _page(qtbot)

    assert page.connection_list.count() == 2
    assert page.compact_connection.count() == 2
    assert page.heading.text().startswith("Local Ollama · Connected")
    assert "Ollama" in page.endpoint.text()
    assert page.profile()["id"] == "c1"
    assert page.tabs.count() == 3
    assert page.tabs.isTabVisible(2) is True
    assert models.provider_hub is page
    assert connections.provider_hub is page

    page._selected(page.connection_list.item(1), None)
    assert connections.selected == "c2"
    assert page.tabs.currentIndex() == 0


def test_providers_page_actions_route_to_connection_feature(qtbot):
    page, connections, _models, _actions = _page(qtbot)

    page._compact_selected(0)
    assert connections.selected == "c1"

    page._test()
    assert connections.tested == "c1"

    page._remove()
    assert connections.removed == "c1"


def test_providers_page_switches_to_compact_layout_on_narrow_width(qtbot):
    page, _connections, _models, _actions = _page(qtbot)
    page.resize(600, 500)
    page.resizeEvent(None)

    assert not page.compact_row.isHidden()
    assert page.connection_rail.isHidden()
    assert page.heading.isHidden()

    page.resize(900, 500)
    page.resizeEvent(None)

    assert page.compact_row.isHidden()
    assert not page.connection_rail.isHidden()
    assert not page.heading.isHidden()
