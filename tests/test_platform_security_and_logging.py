"""Unit and regression tests for platform redaction, logging, files, and security boundaries."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from skynet.platform.files import (
    MAX_REVISION_SNAPSHOT_BYTES,
    revision_snapshot,
    write_private_text,
)
from skynet.platform.logging import (
    LOG_FILENAME,
    LOGGER_NAME,
    _redacted_traceback,
    configure_logging,
    set_log_level,
    set_retention,
    set_secret_provider,
)
from skynet.platform.redaction import provider_error_detail, redact, redact_text
from skynet.providers.transport import SafeRedirectHandler, _verify_redirect_peer
from skynet.tools.runtime import ToolRuntime


def test_redact_and_redact_text_mask_structured_and_custom_secrets():
    custom_secret = "AIzaCustomGeminiKey987654321"
    payload = {
        "api_key": "raw-secret",
        "nested": [
            "Authorization: Bearer tok_abc123",
            f"endpoint failed with {custom_secret}",
            "https://alice:hunter2@example.com/v1?token=xyz999&ok=1",
        ],
    }
    cleaned = redact(payload, secrets=(custom_secret,))
    assert cleaned["api_key"] == "[redacted]"
    assert "tok_abc123" not in cleaned["nested"][0]
    assert custom_secret not in cleaned["nested"][1]
    assert "hunter2" not in cleaned["nested"][2]
    assert "xyz999" not in cleaned["nested"][2]

    free_text = redact_text(
        f"upstream rejected {custom_secret} and sk-liveSecretToken12345",
        secrets=(custom_secret,),
    )
    assert custom_secret not in free_text
    assert "sk-liveSecretToken12345" not in free_text


def test_provider_error_detail_extracts_json_and_redacts_credentials():
    class FakeHTTPError:
        reason = "Bad Gateway"

        def __init__(self, body: bytes):
            self._stream = io.BytesIO(body)

        def read(self, limit: int = -1) -> bytes:
            return self._stream.read(limit)

    err = FakeHTTPError(
        json.dumps({"error": {"message": "Invalid key sk-secretValue999"}}).encode("utf-8")
    )
    detail = provider_error_detail(err)
    assert "Invalid key" in detail
    assert "sk-secretValue999" not in detail

    empty_err = FakeHTTPError(b"not-json")
    assert "not-json" in provider_error_detail(empty_err)


def test_logging_configuration_permissions_and_secret_provider(tmp_path: Path):
    logger = logging.getLogger(LOGGER_NAME)
    saved_handlers = list(logger.handlers)
    saved_configured = getattr(logger, "_skynet_configured", False)
    saved_level = logger.level
    saved_propagate = logger.propagate
    try:
        logger.handlers.clear()
        logger._skynet_configured = False  # type: ignore[attr-defined]
        log_dir = tmp_path / "logs"
        configured = configure_logging(log_dir, level=logging.INFO)
        assert configured is logger
        log_file = log_dir / LOG_FILENAME
        logger.info("hello log")
        for handler in logger.handlers:
            handler.flush()
        assert log_file.is_file()
        if os.name == "posix":
            assert (log_file.stat().st_mode & 0o777) == 0o600
            assert (log_dir.stat().st_mode & 0o777) == 0o700

        assert set_log_level("debug") == logging.DEBUG
        set_retention(1024 * 1024, 2)

        secret = "CustomOpenCodePassword_42"
        set_secret_provider(lambda: [secret])
        try:
            raise RuntimeError(f"Auth error for {secret}")
        except RuntimeError as exc:
            formatted = _redacted_traceback(type(exc), exc, exc.__traceback__)
        assert secret not in formatted
        assert "[redacted]" in formatted
        logger.warning("ordinary log record contains %s", secret)
        for handler in logger.handlers:
            handler.flush()
        assert secret not in log_file.read_text(encoding="utf-8")
    finally:
        set_secret_provider(None)
        for handler in list(logger.handlers):
            if handler not in saved_handlers:
                handler.close()
        logger.handlers[:] = saved_handlers
        logger._skynet_configured = saved_configured  # type: ignore[attr-defined]
        logger.setLevel(saved_level)
        logger.propagate = saved_propagate


def test_write_private_text_is_atomic_and_owner_only(tmp_path: Path):
    target = tmp_path / "exports" / "chat.md"
    write_private_text(target, "first export\n")
    assert target.read_text(encoding="utf-8") == "first export\n"
    if os.name == "posix":
        assert (target.stat().st_mode & 0o777) == 0o600

    with pytest.raises(TypeError):
        write_private_text(target, None)  # type: ignore[arg-type]
    # Existing destination remains intact when atomic replacement fails mid-write
    assert target.read_text(encoding="utf-8") == "first export\n"
    assert list(target.parent.glob(".*.tmp")) == []


def test_allowed_tools_never_auto_approves_external_file_edits(tmp_path: Path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("original", encoding="utf-8")
    prompts: list[dict] = []

    runtime = ToolRuntime(
        project,
        threading.Event(),
        policy={
            "require_approval": True,
            "scoped_edits": False,
            "allowed_tools": ["write_file", "edit_file"],
        },
        approve=lambda proposal: (prompts.append(proposal), False)[1],
    )

    inside_res = json.loads(
        runtime.execute("write_file", {"path": "inside.txt", "content": "safe"})
    )
    assert inside_res["bytes_written"] == 4
    assert prompts == []

    outside_res = json.loads(
        runtime.execute("write_file", {"path": str(outside), "content": "overwritten"})
    )
    assert outside_res["denied"] is True
    assert len(prompts) == 1
    assert outside.read_text(encoding="utf-8") == "original"
    assert revision_snapshot("a", "b") is not None


def test_revision_snapshot_hashes_text_too_large_to_store():
    huge = "x" * (MAX_REVISION_SNAPSHOT_BYTES + 1)

    snapshot = revision_snapshot(None, huge)

    assert snapshot is not None
    assert "after" not in snapshot
    assert snapshot["after_sha"] == hashlib.sha256(
        huge.encode("utf-8")).hexdigest()


def test_denied_action_guard_canonicalizes_command_and_path_variants(tmp_path: Path):
    prompts: list[str] = []
    runtime = ToolRuntime(
        tmp_path,
        threading.Event(),
        policy={"require_approval": True},
        approve=lambda proposal: (prompts.append(proposal["name"]), False)[1],
    )

    first_cmd = json.loads(
        runtime.execute("run_command", {"command": "echo danger   ", "timeout_seconds": 120})
    )
    assert first_cmd["denied"] is True
    assert len(prompts) == 1

    retry_cmd = json.loads(
        runtime.execute(
            "run_command",
            {"command": "  echo danger", "timeout_seconds": 15, "cwd": "."},
        )
    )
    assert retry_cmd["denied"] is True
    assert "already denied" in retry_cmd["error"]
    assert len(prompts) == 1

    first_write = json.loads(
        runtime.execute("write_file", {"path": "target.py", "content": "x = 1\n"})
    )
    assert first_write["denied"] is True
    assert len(prompts) == 2

    retry_write = json.loads(
        runtime.execute("write_file", {"path": "./target.py", "content": "x = 1\n"})
    )
    assert retry_write["denied"] is True
    assert "already denied" in retry_write["error"]
    assert len(prompts) == 2


def test_safe_redirect_handler_blocks_public_to_private_or_local_ssrf(monkeypatch):
    handler = SafeRedirectHandler()
    public_req = urllib.request.Request("https://api.example.com/v1/chat")

    blocked_targets = [
        "https://localhost:4096/api/config",
        "https://sub.localhost/api",
        "http://127.0.0.1:11434/api/tags",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.8/internal",
        "https://192.168.1.10/admin",
        "https://[::1]:8080/v1",
        "https://[::ffff:127.0.0.1]/v1",
        "https://0x7f000001/v1",
    ]
    for target in blocked_targets:
        with pytest.raises(urllib.error.HTTPError):
            handler.redirect_request(public_req, io.BytesIO(), 302, "Found", {}, target)

    # DNS-rebinding redirect target is rejected at peer verification time
    redirected = handler.redirect_request(
        public_req, io.BytesIO(), 302, "Found", {}, "https://rebind.attacker.invalid/v1"
    )
    assert getattr(redirected, "_skynet_forbid_private_peer", False) is True
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda *_args, **_kwargs: [(2, 1, 6, "", ("127.0.0.1", 443))],
    )
    with pytest.raises(urllib.error.URLError, match="private or local"):
        _verify_redirect_peer(redirected)

    # Direct local endpoint redirecting to local endpoint remains allowed
    local_req = urllib.request.Request("http://127.0.0.1:4096/v1")
    allowed = handler.redirect_request(
        local_req, io.BytesIO(), 302, "Found", {}, "http://127.0.0.1:4096/v2"
    )
    assert allowed is not None
