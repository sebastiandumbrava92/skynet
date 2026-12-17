"""OpenCode client pagination and request-shape checks."""

import pytest

from skynet.providers.opencode.client import (
    OpenCodeClient,
    OpenCodeServiceError,
)


class _PagingClient(OpenCodeClient):
    def __init__(self, pages):
        super().__init__("http://127.0.0.1:1", "")
        self.pages = list(pages)
        self.paths = []

    def request(self, method, path, body=None, timeout=30):
        self.paths.append(path)
        return self.pages.pop(0)


def test_session_messages_does_not_send_order_with_a_cursor():
    client = _PagingClient([
        {
            "data": [{"id": "m1", "role": "user"}],
            "cursor": {"next": "cursor-1"},
        },
        {
            "data": [{"id": "m2", "role": "assistant"}],
            "cursor": {},
        },
    ])

    messages = client.session_messages("session-1")

    assert [message["id"] for message in messages] == ["m1", "m2"]
    assert "order=asc" in client.paths[0]
    assert "order=" not in client.paths[1]
    assert "cursor=cursor-1" in client.paths[1]


def test_session_messages_rejects_a_repeated_cursor():
    client = _PagingClient([
        {
            "data": [{"id": "m1"}],
            "cursor": {"next": "cursor-1"},
        },
        {
            "data": [{"id": "m2"}],
            "cursor": {"next": "cursor-1"},
        },
    ])

    with pytest.raises(OpenCodeServiceError, match="repeated a history cursor"):
        client.session_messages("session-1")


def test_events_parses_sse_stream_and_ignores_invalid_frames():
    class _FakeResponse:
        def __init__(self, lines):
            self._lines = lines

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __iter__(self):
            return iter(self._lines)

    client = OpenCodeClient("http://127.0.0.1:1", "")
    client._open = lambda request, timeout: _FakeResponse([
        b": keepalive\n",
        b"\n",
        b"event: message\n",
        b'data: {"type": "server.connected"}\n',
        b"\n",
        b"data: not-json\n",
        b"\n",
        b'data: {"type": "session.idle",\n',
        b'data: "data": {"sessionID": "s1"}}\n',
    ])

    events = list(client.events())
    assert events == [
        {"type": "server.connected"},
        {"type": "session.idle", "data": {"sessionID": "s1"}},
    ]


def test_raise_service_error_redacts_and_formats_http_errors():
    import io
    import urllib.error

    exc = urllib.error.HTTPError(
        "http://127.0.0.1:1/api/session",
        402,
        "Payment Required",
        hdrs=None,
        fp=io.BytesIO(b'{"error": {"message": "Bearer secret-token-123"}}'),
    )
    with pytest.raises(OpenCodeServiceError) as caught:
        OpenCodeClient._raise_service_error(exc)

    text = str(caught.value)
    assert "HTTP 402:" in text
    assert "secret-token-123" not in text
    assert "Choose another model" in text


class _RecordingClient(OpenCodeClient):
    def __init__(self):
        super().__init__("http://127.0.0.1:1", "")
        self.calls = []

    def request(self, method, path, body=None, timeout=30):
        self.calls.append((method, path, body, timeout))


def test_form_actions_use_a_short_timeout_so_the_card_cannot_stay_locked():
    client = _RecordingClient()

    client.reply_form("session-1", "frm_1", {"q0": "One"})
    client.cancel_form("session-1", "frm_1")

    assert [call[3] for call in client.calls] == [
        client.FORM_ACTION_TIMEOUT, client.FORM_ACTION_TIMEOUT]
    assert client.FORM_ACTION_TIMEOUT < 30
    assert client.calls[0][0] == "POST"
    assert client.calls[0][2] == {"answer": {"q0": "One"}}
    assert client.calls[1][0] == "DELETE"


def test_open_forwards_proxy_url(monkeypatch):
    import urllib.request

    import skynet.providers.opencode.client as client_mod

    seen = {}

    def fake_open_safely(request, timeout, proxy_url="", *, on_connection=None):
        seen["proxy_url"] = proxy_url
        seen["timeout"] = timeout
        return object()

    monkeypatch.setattr(client_mod, "open_safely", fake_open_safely)
    client = OpenCodeClient("http://127.0.0.1:4096", "", proxy_url="http://proxy.local:8080")
    req = urllib.request.Request("http://127.0.0.1:4096/api/model", method="GET")
    client._open(req, timeout=15)

    assert seen == {"proxy_url": "http://proxy.local:8080", "timeout": 15}
