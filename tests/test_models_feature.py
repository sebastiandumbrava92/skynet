"""Models feature: rendering, filtering, defaults, and Ollama optimization."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from skynet.ui.models.feature import ModelsFeature


class _Actions:
    def __init__(self):
        self.calls = []
        self.saved = 0

    def page_container(self):
        page = QWidget()
        return page, QVBoxLayout(page)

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
        self.calls.append("update_models")

    def refresh_agent_model_system_choices(self):
        pass

    def open_settings_tab(self, *args):
        self.calls.append(("open_settings_tab", args))

    def schedule_save(self, *args):
        self.saved += 1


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


def _profiles():
    return [
        {
            "id": "c1",
            "name": "Local Ollama",
            "provider": "Ollama",
            "location": "local",
            "url": "http://localhost:11434",
            "models": ["llama3", "qwen3"],
            "default_model": "llama3",
            "model_settings": {},
            "ollama_options": {"temperature": 0.4},
            "ollama_keep_alive": "5m",
            "ollama_server_environment": {"OLLAMA_FLASH_ATTENTION": "1"},
        },
        {
            "id": "c2",
            "name": "Remote API",
            "provider": "OpenAI-compatible",
            "location": "remote",
            "url": "https://example.test/v1",
            "models": ["gpt-x"],
            "model_settings": {},
            "ollama_options": {},
        },
    ]


def _feature():
    profiles = _profiles()
    actions = _Actions()
    feature = ModelsFeature(
        settings={"models_connection_id": "c1", "temperature": 0.7},
        connections=profiles,
        selected_connection_id=lambda: "c1",
        persistence=_Persistence(),
        status=_Status(),
        actions=actions,
    )
    return feature, profiles, actions


def test_models_page_renders_selected_connection_and_filters(qtbot):
    feature, _profiles, actions = _feature()
    page = feature._make_models_page()
    qtbot.addWidget(page)
    feature._render_models(force=True)

    assert "Local Ollama" in feature.models_connection_notice.text()
    assert "2 models available" in feature.models_connection_notice.text()
    assert actions.calls.count("refresh_default_chat_models") >= 1
    assert feature.model_list_layout.count() >= 1

    feature.model_filter.setText("qwen")
    feature._render_models(force=True)
    assert "1 model shown" in feature.models_connection_notice.text()

    feature.model_filter.setText("does-not-exist")
    feature._render_models(force=True)
    labels = [label.text() for label in feature.model_list.findChildren(QLabel)]
    assert "No matching models" in labels

    feature.model_filter.clear()
    feature._render_models(force=True)
    assert "2 models available" in feature.models_connection_notice.text()


def test_optimization_page_tracks_ollama_connection_and_settings(qtbot):
    feature, profiles, actions = _feature()
    page = feature._make_optimization_page()
    qtbot.addWidget(page)
    feature._refresh_optimization_connections()

    assert feature.optimization_connection.count() == 1
    assert feature.optimization_connection.currentData() == "c1"
    assert feature.optimization_controls["temperature"][0].isChecked()
    assert feature.optimization_controls["temperature"][1].value() == 0.4
    assert feature.optimization_keep_alive.currentData() == "5m"
    assert feature.optimization_server_controls["OLLAMA_FLASH_ATTENTION"][0].isChecked()

    feature.optimization_controls["top_k"][0].setChecked(True)
    feature.optimization_controls["top_k"][1].setValue(50)
    feature._optimization_changed()

    profile = profiles[0]
    assert profile["ollama_options"]["top_k"] == 50
    assert profile["ollama_keep_alive"] == "5m"
    assert profile["ollama_server_environment"]["OLLAMA_FLASH_ATTENTION"] == "1"
    assert actions.saved >= 1


def test_empty_models_page_offers_provider_navigation(qtbot):
    feature = ModelsFeature(
        settings={"models_connection_id": "missing"},
        connections=[],
        selected_connection_id=lambda: "",
        persistence=_Persistence(),
        status=_Status(),
        actions=_Actions(),
    )
    page = feature._make_models_page()
    qtbot.addWidget(page)
    feature._render_models(force=True)

    labels = [label.text() for label in feature.model_list.findChildren(QLabel)]
    assert "No models discovered" in labels
    assert "Add a connection" in feature.models_connection_notice.text()
