"""Regression coverage for the Dashboard context row while an agent is live."""

from types import SimpleNamespace

from skynet.ui.dashboard.feature import DashboardFeature
from skynet.ui.shared.live_views import LiveViewRegistry


class FakeQueue:
    def has(self, _chat_id):
        return False


class FakeItem:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text

    def setData(self, *_args):
        pass

    def setToolTip(self, *_args):
        pass


class FakeSpinner:
    def set_active(self, _active):
        pass


class FakeCard:
    def __init__(self):
        self.context_calls = []
        self.context_label = object()
        self.context_meter = object()
        self.context_row = object()
        self.spinner = FakeSpinner()

    def set_featured(self, _featured):
        pass

    def update_summary(self, *_args, **_kwargs):
        pass

    def update_context(self, *args, **kwargs):
        self.context_calls.append((args, kwargs))


class FakeList:
    def __init__(self, card):
        self.card = card

    def itemWidget(self, _item):
        return self.card


def _feature(*, request, last_context_tokens=None):
    chat = {"id": "c1", "title": "Background work", "messages": []}
    profile = {
        "id": "p1",
        "name": "Local",
        "provider": "OpenCode Local",
        "location": "local",
    }
    refreshed = []
    actions = SimpleNamespace(
        history_metadata=lambda _chat: ("", "metadata"),
        refresh_response_activity=refreshed.append,
    )
    host = SimpleNamespace(
        queue=FakeQueue(),
        dashboard_inline_open=set(),
        dashboard_inline_drafts={},
        live_views=LiveViewRegistry(),
    )
    feature = DashboardFeature(
        host=host,
        settings={},
        chats=[chat],
        connections=[profile],
        requests={} if request is None else {"r1": request},
        active_chat_id=lambda: "c1",
        request_for_chat=lambda _chat_id: (None, None) if request is None else ("r1", request),
        selected_profile=lambda: profile,
        chat_context=lambda _chat: ("p1", "model"),
        last_context_tokens=last_context_tokens or (lambda _chat: None),
        actions=actions,
    )
    card = FakeCard()
    feature.dashboard_chat_list = FakeList(card)
    feature._resize_dashboard_card = lambda _chat_id: None
    return feature, chat, card, refreshed


def test_running_row_shows_reported_context_before_live_refresh():
    request = {"chat_id": "c1", "metrics": {"context_tokens": 55_000}}
    feature, chat, card, refreshed = _feature(request=request)

    # Simulate a render that happens before the Dashboard becomes the current
    # page, where the live refresh deliberately skips off-screen trackers.
    feature._update_dashboard_row(FakeItem(), (chat, False))

    assert card.context_calls
    _args, _kwargs = card.context_calls[-1]
    assert "55,000" in _args[0]
    assert "starting" not in _args[0].lower()
    assert refreshed == [request]


def test_running_row_keeps_starting_state_without_a_context_report():
    request = {"chat_id": "c1", "metrics": {}}
    feature, chat, card, _refreshed = _feature(request=request)

    feature._update_dashboard_row(FakeItem(), (chat, False))

    _args, _kwargs = card.context_calls[-1]
    assert _args[0] == "Context usage starting…"
