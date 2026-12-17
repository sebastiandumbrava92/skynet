"""Subagent starts appear in the session activity log without duplicate rows."""

from skynet.chat.subagent import ChatSubagentMixin
from skynet.notifications import (
    DEFAULT_NOTIFICATION_EVENTS,
    event_enabled,
)


class _Dashboard:
    def __init__(self):
        self.events = []

    def record_activity(self, *args):
        self.events.append(args)


class _Host:
    chat_page_feature = None
    active_chat_id = "c1"

    def __init__(self):
        self.dashboard_feature = _Dashboard()


class _Harness(ChatSubagentMixin):
    def __init__(self, notification_events=None):
        self.host = _Host()
        self.settings = {
            "notification_events": notification_events
            if notification_events is not None else {},
        }
        self.requests = {
            "r1": {"chat_id": "c1", "model": "parent-model"},
        }

    def start_subagent(self, **payload):
        self._on_subagent_event("r1", {
            "type": "started",
            "session_id": "child-1",
            "status": "starting",
            **payload,
        })


def test_subagent_start_is_disabled_by_default():
    assert DEFAULT_NOTIFICATION_EVENTS["subagent_started"] is False
    assert event_enabled({}, "subagent_started") is False

    harness = _Harness()

    harness.start_subagent(model="child-model")

    assert harness.host.dashboard_feature.events == []


def test_subagent_start_records_one_activity_event_when_enabled():
    harness = _Harness({"subagent_started": True})

    harness.start_subagent(model="child-model")
    harness._on_subagent_event("r1", {
        "type": "status",
        "session_id": "child-1",
        "status": "running",
    })

    assert harness.host.dashboard_feature.events == [
        ("started", "Subagent started", "c1", "child-model",
         "subagent_started"),
    ]


def test_subagent_start_falls_back_to_the_parent_model():
    harness = _Harness({"subagent_started": True})

    harness.start_subagent()

    assert harness.host.dashboard_feature.events == [
        ("started", "Subagent started", "c1", "parent-model",
         "subagent_started"),
    ]
