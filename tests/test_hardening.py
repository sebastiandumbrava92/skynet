"""Unit tests for transport, runtime process cleanup, and bounded file reads."""

from __future__ import annotations

import io
import sys
import threading
import urllib.error
import urllib.request

import pytest

from skynet.platform.files import (
    read_display_text,
    read_display_text_with_encoding,
)
from skynet.providers.transport import (
    SafeRedirectHandler,
    _opener,
    open_safely,
    pooled_open_safely,
)
from skynet.tools.runtime import ToolRuntime


def test_safe_redirect_handler_rejects_unsupported_schemes():
    handler = SafeRedirectHandler()
    req = urllib.request.Request("https://example.com/api", headers={"Authorization": "Bearer secret"})
    with pytest.raises(urllib.error.HTTPError, match="unsupported scheme"):
        handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "ftp://example.com/file")


def test_safe_redirect_handler_rejects_https_to_http_downgrade():
    handler = SafeRedirectHandler()
    req = urllib.request.Request("https://example.com/api")
    with pytest.raises(urllib.error.HTTPError, match="HTTPS-to-HTTP"):
        handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "http://example.com/api")


def test_opener_cache_returns_same_instance():
    first = _opener("http://127.0.0.1:8888")
    second = _opener("http://127.0.0.1:8888")
    assert first is second


def test_proxy_connection_tracking_keeps_redirect_peer_checks(monkeypatch):
    import skynet.providers.transport as transport_module

    handlers = []

    class FakeOpener:
        def open(self, request, timeout=None):
            return "opened"

    def fake_build(*items, proxy_url=""):
        handlers.extend(items)
        return FakeOpener()

    monkeypatch.setattr(transport_module, "_build_safe_opener", fake_build)
    request = urllib.request.Request("https://example.com/api")

    assert transport_module.open_safely(
        request, 5, proxy_url="http://proxy:8080",
        on_connection=lambda _connection: None) == "opened"

    tracker = next(
        handler for handler in handlers
        if isinstance(handler, transport_module._ConnectionTrackingHandler))
    assert tracker.check_peer is True


def test_redirect_peer_check_rejects_private_dns_resolution(monkeypatch):
    import socket

    import skynet.providers.transport as transport_module

    request = urllib.request.Request("https://internal.example/api")
    request._skynet_forbid_private_peer = True
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 80)),
        ])

    with pytest.raises(urllib.error.URLError, match="private"):
        transport_module._verify_redirect_peer(request)


def test_safe_transport_rejects_non_http_schemes_and_local_handlers():
    for url in ("file:///etc/passwd", "data:text/plain,hello", "ftp://example.com/x"):
        request = urllib.request.Request(url)
        with pytest.raises(ValueError, match="Unsupported URL"):
            open_safely(request, timeout=1)
    handlers = _opener().handlers
    assert not any(
        isinstance(handler, (
            urllib.request.FileHandler,
            urllib.request.FTPHandler,
            urllib.request.DataHandler,
        ))
        for handler in handlers
    )


def test_pooled_open_safely_reuses_keep_alive_connection():
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    connections = []

    class _Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            connections.append(self.client_address)
            super().setup()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            body = json.dumps({"ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/transcribe"
    try:
        for _ in range(3):
            request = urllib.request.Request(
                url, data=b"{}", method="POST",
                headers={"Content-Type": "application/json"})
            with pooled_open_safely(request, 5) as response:
                assert response.status == 200
                assert json.loads(response.read()) == {"ok": True}
        assert len(connections) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_pooled_open_safely_uses_shared_opener_for_proxies(monkeypatch):
    import skynet.providers.transport as transport_module

    calls = []

    def fake_open(request, timeout, proxy_url="", *, on_connection=None):
        calls.append((request.full_url, proxy_url, on_connection))
        return "proxied"

    monkeypatch.setattr(transport_module, "open_safely", fake_open)
    request = urllib.request.Request("https://example.com/api")
    assert pooled_open_safely(
        request, 5, proxy_url="http://proxy:8080") == "proxied"
    assert calls == [("https://example.com/api", "http://proxy:8080", None)]


def test_run_command_does_not_force_kill_cleanly_exited_child(tmp_path):
    stop = threading.Event()
    runtime = ToolRuntime(tmp_path, stop)
    cancel_calls = []
    original_cancel = runtime.cancel_process

    def spy_cancel(force=False):
        cancel_calls.append(force)
        return original_cancel(force=force)

    runtime.cancel_process = spy_cancel  # type: ignore[method-assign]
    result = runtime.run_command(
        {"command": [sys.executable, "-c", "print('ok')"], "timeout_seconds": 10},
        shell=False,
    )
    assert result["exit_code"] == 0
    assert result["output"].strip() == "ok"
    assert cancel_calls == []


def test_read_display_text_truncates_at_max_bytes(tmp_path):
    target = tmp_path / "sample.txt"
    target.write_text("abcdefghij", encoding="utf-8")

    text, truncated = read_display_text(target, max_bytes=4)
    assert text == "abcd"
    assert truncated is True

    full, full_truncated = read_display_text(target, max_bytes=10)
    assert full == "abcdefghij"
    assert full_truncated is False


def test_read_display_text_detects_utf16_bom(tmp_path):
    target = tmp_path / "utf16.txt"
    target.write_bytes("hello\n".encode("utf-16"))

    text, truncated, encoding = read_display_text_with_encoding(target)

    assert text == "hello\n"
    assert truncated is False
    assert encoding == "utf-16"


def test_read_display_text_falls_back_to_cp1252(tmp_path):
    target = tmp_path / "legacy.txt"
    target.write_bytes("café\n".encode("cp1252"))

    text, truncated, encoding = read_display_text_with_encoding(target)

    assert text == "café\n"
    assert truncated is False
    assert encoding == "cp1252"
