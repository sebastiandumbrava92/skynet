"""Connections networking page: validation, persistence, and status."""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from skynet.ui.connections.feature import ConnectionsFeature


class _SettingsService:
    def __init__(self, values):
        self.values = values

    def set(self, key, value, save="none"):
        self.values[key] = value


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


class _Actions:
    def page_container(self):
        page = QWidget()
        return page, QVBoxLayout(page)


def _feature():
    settings = {
        "request_timeout": 90,
        "request_retries": 1,
        "proxy_url": "http://proxy.test:8080",
    }
    return ConnectionsFeature(
        settings=settings,
        settings_service=_SettingsService(settings),
        connections=[],
        persistence=_Persistence(),
        status=_Status(),
        actions=_Actions(),
    )


def test_networking_page_loads_current_settings(qtbot):
    feature = _feature()
    page = feature._make_networking_page()
    qtbot.addWidget(page)

    assert feature.request_timeout_spin.value() == 90
    assert feature.request_retries_spin.value() == 1
    assert feature.proxy_url_edit.text() == "http://proxy.test:8080"
    assert feature._connections_page_visible() is True


def test_networking_changes_are_saved(qtbot):
    feature = _feature()
    page = feature._make_networking_page()
    qtbot.addWidget(page)

    feature.request_timeout_spin.setValue(120)
    feature.request_retries_spin.setValue(2)
    feature.proxy_url_edit.setText("https://proxy.test:8443")
    feature._network_settings_changed()

    assert feature.settings["request_timeout"] == 120
    assert feature.settings["request_retries"] == 2
    assert feature.settings["proxy_url"] == "https://proxy.test:8443"
    assert feature.persistence.saved >= 1
    assert feature.status.messages[-1] == "Network settings updated."


def test_invalid_proxy_is_rejected_and_reverted(qtbot):
    feature = _feature()
    page = feature._make_networking_page()
    qtbot.addWidget(page)

    feature.proxy_url_edit.setText("ftp://proxy.test")
    feature._network_settings_changed()

    assert feature.settings["proxy_url"] == "http://proxy.test:8080"
    assert feature.proxy_url_edit.text() == "http://proxy.test:8080"
    assert "HTTP or HTTPS" in feature.status.messages[-1]
