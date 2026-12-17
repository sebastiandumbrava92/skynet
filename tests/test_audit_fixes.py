"""Regression tests for High and Medium severity audit fixes (H1-H10, M1-M18)."""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QUrl

from skynet.chat.file_revisions import apply_unified_patch
from skynet.platform.redaction import provider_error_detail, redact_text
from skynet.providers.opencode.session_merge import reconcile_session_messages
from skynet.providers.session import CompletionResult, completion_usage
from skynet.providers.transport import (
    SafeRedirectHandler,
    _PooledHTTPResponse,
    iter_sse,
)
from skynet.settings.transfer import (
    TRANSFER_KIND,
    TRANSFER_VERSION,
    export_payload,
    import_payload,
)
from skynet.storage.conversations import ConversationRepository
from skynet.storage.history_store import HistoryStore
from skynet.storage.paged_messages import PagedMessages
from skynet.storage.paths import StorageInfo
from skynet.ui.product.reads import ReadJob
from skynet.ui.shared.widgets.markdown import MarkdownView


def test_h1_markdown_blocks_schemeless_local_file_reads(qapp, tmp_path: Path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")
    view = MarkdownView()
    assert view.loadResource(2, QUrl(str(secret))) is None
    assert view.loadResource(2, QUrl(f"file://{secret}")) is None
    assert view.loadResource(2, QUrl("qrc:/anything")) is None


def test_h2_h3_m15_paged_messages_append_ack_and_page_boundaries():
    disk = [{"role": "user", "content": f"m{i}"} for i in range(4)]
    paged = PagedMessages(
        "c1",
        total=len(disk),
        load_recent=lambda count: list(disk[-count:]),
        load_before=lambda before, count: list(disk[max(0, before - count):before]),
        load_all=lambda: list(disk),
        page_size=2,
    )
    # Append one unsaved message and verify disk page loading uses _base_total.
    new_msg = {"role": "assistant", "content": "m4"}
    paged.append(new_msg)
    assert paged[3] == disk[3]
    assert paged[4] == new_msg
    assert paged.before(5, 2) == [disk[3], new_msg]

    # Simulate append-only persistence to SQLite and ack.
    disk.append(new_msg)
    paged.ack_persisted_appends(1)
    assert len(paged.all()) == 5
    assert [m["content"] for m in paged.all()] == ["m0", "m1", "m2", "m3", "m4"]

    # Mutating a materialized transcript prevents unload until acked.
    paged.append({"role": "user", "content": "m5"})
    assert paged.unload() is False
    paged.ack_persisted_all()
    assert paged.unload() is True
    assert paged.has_window is False


def test_h4_append_conversation_preserves_updated_metadata(tmp_path: Path):
    store = HistoryStore(StorageInfo(tmp_path))
    try:
        chat = {
            "id": "c1",
            "title": "Old Title",
            "model": "model-a",
            "updated": 10.0,
            "messages": [{"role": "user", "content": "hi", "created": 10.0}],
        }
        store.sync([chat])
        repo = ConversationRepository(store.load_all())
        loaded = repo.find("c1")
        assert loaded is not None
        loaded["title"] = "New Title"
        loaded["updated"] = 20.0
        repo.append_message("c1", {"role": "assistant", "content": "hello", "created": 20.0})
        snap = repo.build_save_snapshot([], {"save_history": True})
        store.sync(
            snap["chats"],
            snap["deleted_chat_ids"],
            normalized=snap["_normalized_chats"],
            append_changes=snap["_append_changes"],
        )
        snap["_after_save"]()
        reloaded = {c["id"]: c for c in store.load_all()}["c1"]
        assert reloaded["title"] == "New Title"
        assert len(reloaded["messages"]) == 2
    finally:
        store.close()


def test_h6_pooled_http_response_streams_connection_close_fully():
    class _FakeRaw:
        will_close = True
        length = None

        def __init__(self, payload: bytes):
            self._buf = io.BytesIO(payload)
            self._closed = False

        def isclosed(self):
            return self._closed

        def readline(self, limit=-1):
            if self._closed:
                return b""
            return self._buf.readline(limit)

        def read(self, amt=None):
            if self._closed:
                return b""
            return self._buf.read(amt)

        def close(self):
            self._closed = True

    class _FakeConn:
        sock = None

        def close(self):
            pass

    raw = _FakeRaw(b"data: one\n\ndata: two\n\n")
    resp = _PooledHTTPResponse(
        raw, _FakeConn(), ("http", "example.com", 80), "http://example.com"
    )
    assert list(iter_sse(resp)) == ["one", "two"]


def test_h9_redaction_covers_prefixed_json_keys_and_known_secrets():
    text = redact_text(
        '{"x-api-key": "abc123", "access_token": "tok999"} password="my secret pass"'
    )
    assert "abc123" not in text
    assert "tok999" not in text
    assert "my secret pass" not in text

    class _Err:
        reason = "Unauthorized"

        def read(self, _n=-1):
            return b'{"error": {"message": "bad key AIzaCustomKey999"}}'

    detail = provider_error_detail(_Err(), secrets=("AIzaCustomKey999",))
    assert "AIzaCustomKey999" not in detail


def test_h10_transfer_excludes_tool_policies_and_insecure_http():
    exported = export_payload(
        {
            "appearance": "dark",
            "agent_tool_policy": {"require_approval": False},
            "approval_allowlist": {"/tmp": ["run_command"]},
        },
        [{
            "id": "p1",
            "name": "local",
            "provider": "Ollama",
            "url": "http://127.0.0.1:11434",
            "api_key": "secret",
            "ollama_server_environment": {"TOKEN": "secret-env"},
            "last_error": "leaked detail",
        }],
    )
    assert "agent_tool_policy" not in exported["settings"]
    assert "approval_allowlist" not in exported["settings"]
    assert "ollama_server_environment" not in exported["connections"][0]
    assert "last_error" not in exported["connections"][0]

    imported_settings, imported_conns = import_payload({
        "kind": TRANSFER_KIND,
        "version": TRANSFER_VERSION,
        "settings": {
            "appearance": "dark",
            "agent_tool_policy": {"require_approval": False},
            "approval_allowlist": {"/tmp": ["run_command"]},
        },
        "connections": [{
            "id": "p1",
            "name": "remote",
            "provider": "OpenAI-compatible",
            "url": "http://example.com",
            "allow_insecure_http": True,
        }],
    })
    assert "agent_tool_policy" not in imported_settings
    assert "approval_allowlist" not in imported_settings
    assert imported_conns[0]["allow_insecure_http"] is False


def test_m4_safe_redirect_preserves_forbid_private_across_same_origin_hop():
    handler = SafeRedirectHandler()
    req = urllib.request.Request("https://a.example/step1")
    req._skynet_forbid_private_peer = True  # type: ignore[attr-defined]
    redirected = handler.redirect_request(
        req, None, 302, "Found", {}, "https://a.example/step2"
    )
    assert redirected is not None
    assert getattr(redirected, "_skynet_forbid_private_peer", False) is True


def test_m7_completion_usage_preserves_cost_usd():
    result = CompletionResult(
        request_id="r1",
        generation=1,
        terminal="complete",
        text="ok",
        thinking="",
        usage={"prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.0123},
        error="",
    )
    assert completion_usage(result)["cost_usd"] == 0.0123


def test_m9_reconcile_session_messages_tolerates_non_dict_local_entries():
    local = [
        "corrupt-entry",
        {"role": "user", "content": "hello", "opencode_message_id": "m1"},
    ]
    server = [
        {"role": "user", "content": "hello", "opencode_message_id": "m1"},
    ]
    merged = reconcile_session_messages(local, server)
    assert len(merged.messages) == 1
    assert merged.messages[0]["content"] == "hello"


def test_m17_reverse_zero_context_deletion_hunk_restores_line_in_place():
    patch = (
        "--- a/file.txt\n"
        "+++ b/file.txt\n"
        "@@ -2,1 +1,0 @@\n"
        "-line2\n"
    )
    after = "line1\nline3\n"
    restored = apply_unified_patch(after, patch, reverse=True)
    assert restored == "line1\nline2\nline3\n"


def test_m18_read_job_does_not_emit_ready_when_cancelled(qapp):
    received: list[object] = []

    def operation():
        job.cancel()
        return SimpleNamespace(ok=True)

    job = ReadJob(operation)
    job.signals.ready.connect(received.append)
    job.run()
    assert received == []
