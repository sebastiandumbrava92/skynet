"""Account usage pulls and the statistics dialog contract."""

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from skynet.settings.service import SettingsMapping, SettingsService
from skynet.ui.dashboard import UsageFeature
from skynet.ui.dashboard import usage as usage_module
from skynet.ui.settings.feature import SettingsFeature
from skynet.ui.shared.widgets.usage_dialog import UsageDialog


class _Actions:
    def card_heading(self, _icon_name, _title):
        return QHBoxLayout()


def _labels(dialog):
    return [widget.text() for widget in dialog.findChildren(QLabel)]


def test_usage_feature_fetches_account_quota_when_enabled(monkeypatch):
    calls = []

    class _Adapter:
        def fetch(self, profile):
            calls.append(profile)
            return {"weekly": {"percent": 4, "status": "ok", "resets_at": ""}}

    monkeypatch.setattr(usage_module, "quota_adapter_for", lambda _profile: _Adapter())
    feature = UsageFeature(
        chats=[],
        settings={"fetch_account_usage": True},
        selected_profile=lambda: {"provider": "OpenCode Local"},
    )

    assert feature._fetch_account_quota() == {
        "weekly": {"percent": 4, "status": "ok", "resets_at": ""}
    }
    assert calls == [{"provider": "OpenCode Local"}]


def test_usage_feature_skips_account_quota_when_disabled(monkeypatch):
    calls = []

    class _Adapter:
        def fetch(self, profile):
            calls.append(profile)
            return {"monthly": {"percent": 10}}

    monkeypatch.setattr(usage_module, "quota_adapter_for", lambda _profile: _Adapter())
    feature = UsageFeature(
        chats=[],
        settings={"fetch_account_usage": False},
        selected_profile=lambda: {"provider": "OpenCode Local"},
    )

    assert feature._fetch_account_quota() is None
    assert calls == []


def test_usage_feature_refreshes_cached_dialog_when_account_usage_is_enabled(
    qtbot, monkeypatch,
):
    class _Adapter:
        def fetch(self, _profile):
            return {
                "rolling_5h": {"percent": 2, "status": "ok", "resets_at": ""},
                "weekly": {"percent": 3, "status": "ok", "resets_at": ""},
                "monthly": {"percent": 46, "status": "ok", "resets_at": ""},
            }

    monkeypatch.setattr(usage_module, "quota_adapter_for", lambda _profile: _Adapter())
    settings = {"fetch_account_usage": False}
    feature = UsageFeature(
        chats=[],
        settings=settings,
        selected_profile=lambda: {"provider": "OpenCode Local"},
    )

    feature._open_usage()
    dialog = feature._dialog
    qtbot.addWidget(dialog)
    assert "Monthly limit" not in _labels(dialog)

    settings["fetch_account_usage"] = True
    feature._open_usage()

    assert feature._dialog is dialog
    texts = _labels(dialog)
    assert {"5-hour limit", "Weekly limit", "Monthly limit"} <= set(texts)
    dialog.close()


def test_usage_feature_runs_quota_fetch_in_the_host_pool(qtbot, monkeypatch):
    calls = []

    class _Adapter:
        def fetch(self, profile):
            calls.append(profile)
            return {"monthly": {"percent": 21, "status": "ok", "resets_at": ""}}

    class _Pool:
        def __init__(self):
            self.jobs = []

        def start(self, job):
            self.jobs.append(job)

    monkeypatch.setattr(usage_module, "quota_adapter_for", lambda _profile: _Adapter())
    host = QWidget()
    host.pool = _Pool()
    qtbot.addWidget(host)
    feature = UsageFeature(
        host=host,
        chats=[],
        settings={"fetch_account_usage": True},
        selected_profile=lambda: {"provider": "OpenCode Local"},
    )

    feature._open_usage()
    dialog = feature._dialog
    qtbot.addWidget(dialog)
    assert len(host.pool.jobs) == 1
    assert calls == []
    assert "Monthly limit" not in _labels(dialog)

    host.pool.jobs[0].run()

    assert len(calls) == 1
    assert "Monthly limit" in _labels(dialog)
    dialog.close()


def test_usage_dialog_refresh_replaces_the_previous_snapshot(qtbot):
    dialog = UsageDialog(
        None, device_stats={}, activity={}, account_quota=None, account_enabled=False)
    qtbot.addWidget(dialog)
    assert "Account usage" not in _labels(dialog)

    dialog.refresh(
        device_stats={"conversations": 1, "messages": 1, "prompts": 1},
        activity={},
        account_quota={"monthly": {"percent": 12, "status": "ok", "resets_at": ""}},
        account_enabled=True,
    )

    texts = _labels(dialog)
    assert "Account usage" in texts
    assert "Monthly limit" in texts
    assert "1" in texts


def test_usage_dialog_separates_account_usage_and_labels_cost(qtbot):
    dialog = UsageDialog(
        None,
        device_stats={
            "conversations": 1,
            "messages": 2,
            "turns": 1,
            "prompts": 1,
            "input_tokens": 10,
            "output_tokens": 5,
            "cost_usd": 0.01,
            "cost_reported": True,
        },
        activity={},
        account_quota={
            "rolling_5h": {"percent": 5, "status": "ok", "resets_at": ""},
            "weekly": {"percent": 4, "status": "ok", "resets_at": ""},
            "monthly": {"percent": 46, "status": "ok", "resets_at": ""},
        },
        account_enabled=True,
    )
    qtbot.addWidget(dialog)
    texts = _labels(dialog)

    assert "Cost" in texts
    assert "Recorded cost" not in texts
    assert {"5-hour limit", "Weekly limit", "Monthly limit"} <= set(texts)
    assert "Account usage" in texts


def test_usage_dialog_reports_unavailable_account_usage(qtbot):
    dialog = UsageDialog(
        None, device_stats={}, activity={}, account_quota=None, account_enabled=True)
    qtbot.addWidget(dialog)
    texts = _labels(dialog)

    assert any("not available for the active connection" in text for text in texts)
    assert "Account usage" in texts


def test_account_usage_toggle_persists_through_the_settings_service(qtbot):
    settings = SettingsMapping({"fetch_account_usage": False})
    service = SettingsService(settings, save=lambda: None)
    settings.attach(service)
    feature = SettingsFeature(settings=settings, settings_service=service, actions=_Actions())
    card = feature._make_account_usage_card()
    qtbot.addWidget(card)

    feature.fetch_account_usage_check.setChecked(True)

    assert settings["fetch_account_usage"] is True
