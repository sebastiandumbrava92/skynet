"""The header bell reflects unread activity events."""


def test_completed_chat_lights_the_header_bell(qtbot, profile_home):
    from skynet.app.window import SkynetWindow

    window = SkynetWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.wait(20)

    dashboard = window.dashboard_feature
    badge = window.shell_feature.activity_unread_badge
    assert dashboard.activity_events is window.activity_events
    assert badge.isVisible() is False

    dashboard.record_activity(
        "finished", "Agent finished", "c1", "test-model", "completed")

    assert dashboard.activity_events is window.activity_events
    assert dashboard._activity_unread_count() == 1
    assert badge.isVisible() is True
    assert badge.text() == "1"
    assert "1 unread" in window.shell_feature.activity_button.toolTip()

    dashboard.mark_activity_read()

    assert dashboard._activity_unread_count() == 0
    assert badge.isVisible() is False

    window._quit_requested = True
    window.close()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
