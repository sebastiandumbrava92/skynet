"""Settings -> Animations composer glow selection contracts."""

from types import SimpleNamespace

from PySide6.QtCore import QEvent, QPointF
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QHBoxLayout

from skynet.settings.service import SettingsMapping, SettingsService
from skynet.ui.chat.feature import ChatPageFeature
from skynet.ui.settings.feature import SettingsFeature
from skynet.ui.shared.theme import build_stylesheet
from skynet.ui.shared.widgets.composer import ComposerShell


class _Actions:
    def card_heading(self, _icon_name, _title):
        return QHBoxLayout()


def _make_features(qtbot, *, glow_style="perimeter", typing_glow=True):
    saved = []
    settings = SettingsMapping({
        "composer_glow_style": glow_style,
        "composer_typing_glow": typing_glow,
    })
    service = SettingsService(settings, save=lambda: saved.append(dict(settings)))
    settings.attach(service)
    feature = SettingsFeature(
        settings=settings, settings_service=service, actions=_Actions())
    frame = feature._make_composer_glow_card()
    feature._composer_glow_frame = frame
    qtbot.addWidget(frame)
    frame.show()
    return feature, settings, saved


def test_composer_glow_defaults_to_perimeter(qtbot):
    settings = SettingsMapping()
    service = SettingsService(settings, save=lambda: None)
    settings.attach(service)
    feature = SettingsFeature(
        settings=settings, settings_service=service, actions=_Actions())
    frame = feature._make_composer_glow_card()
    qtbot.addWidget(frame)

    assert feature._composer_glow_cards["perimeter"].isChecked()


def test_composer_glow_cards_select_and_save(qtbot):
    feature, settings, saved = _make_features(qtbot)
    cards = feature._composer_glow_cards

    assert cards["perimeter"].isChecked()

    cards["halo"].click()
    assert cards["halo"].isChecked()
    assert not cards["perimeter"].isChecked()
    assert settings.get("composer_glow_style") == "halo"
    assert settings.get("composer_typing_glow") is True
    assert saved

    cards["off"].click()
    assert cards["off"].isChecked()
    assert settings.get("composer_glow_style") == "off"
    assert settings.get("composer_typing_glow") is False


def test_saved_radiation_style_selects_halo(qtbot):
    feature, settings, _saved = _make_features(
        qtbot, glow_style="radiation")

    assert feature._composer_glow_cards["halo"].isChecked()
    assert settings.get("composer_glow_style") == "radiation"


def test_composer_glow_cards_have_a_selected_visual_state(qtbot):
    feature, _settings, _saved = _make_features(qtbot)
    cards = feature._composer_glow_cards

    assert all(card.objectName() == "choiceCard" for card in cards.values())
    assert "QPushButton#choiceCard:checked" in build_stylesheet()


def test_glow_preview_animates_on_hover_and_stops_on_leave(qtbot):
    feature, _settings, _saved = _make_features(qtbot)
    card = feature._composer_glow_cards["perimeter"]

    card.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
    assert card._timer.isActive()

    card.preview._glow_intensity = 0.5
    card.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not card._timer.isActive()
    assert card.preview.glow_intensity == 0.0


def test_composer_glow_settings_reach_the_live_composer():
    shell = ComposerShell()
    feature = SimpleNamespace(
        settings=SettingsMapping({
            "composer_glow_style": "halo",
            "composer_typing_glow": True,
        }),
        composer_shell=shell,
    )

    ChatPageFeature._apply_composer_glow_settings(feature)
    assert shell.glow_style == "halo"

    feature.settings["composer_typing_glow"] = False
    ChatPageFeature._apply_composer_glow_settings(feature)
    assert shell.glow_style == "off"
