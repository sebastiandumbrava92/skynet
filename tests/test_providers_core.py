"""Comprehensive unit tests for skynet.providers (bodies, transport, usage, worker helpers)."""

from __future__ import annotations

import io
import urllib.error
import urllib.request

import pytest

from skynet.providers.bodies import ollama_chat_body, openai_chat_body, supports_temperature
from skynet.providers.transport import SafeRedirectHandler, iter_ndjson, iter_sse
from skynet.providers.usage import (
    aggregate_chat_usage,
    format_compact_count,
    format_cost_usd,
    merge_usage,
    usage_adapter_for,
)
from skynet.providers.worker import APIWorker, _StreamBuffer


def test_ollama_chat_body_local_and_thinking_flags():
    profile = {
        "provider": "Ollama",
        "location": "local",
        "context_length": 16384,
        "ollama_keep_alive": "15m",
        "ollama_options": {"top_p": 0.9},
    }
    messages = [{"role": "user", "content": "hello"}]
    body = ollama_chat_body(
        profile, "qwen3:8b", messages, thinking_enabled=True, temperature=0.5, supports_thinking=True
    )
    assert body["model"] == "qwen3:8b"
    assert body["think"] is True
    assert body["keep_alive"] == "15m"
    assert body["options"]["num_ctx"] == 16384
    assert body["options"]["temperature"] == 0.5
    assert body["options"]["top_p"] == 0.9

    # Unknown thinking support with thinking enabled omits `think`; disabled sets `think: False`
    omitted = ollama_chat_body(profile, "m", messages, thinking_enabled=True, supports_thinking=None)
    assert "think" not in omitted
    disabled = ollama_chat_body(profile, "m", messages, thinking_enabled=False, supports_thinking=None)
    assert disabled["think"] is False


def test_openai_chat_body_provider_variants_and_temperature_capability():
    messages = [{"role": "user", "content": "hi"}]

    deepseek = openai_chat_body({"provider": "DeepSeek"}, "deepseek-reasoner", messages, thinking_enabled=True)
    assert deepseek["thinking"] == {"type": "enabled"}
    assert deepseek["stream_options"] == {"include_usage": True}

    gemini = openai_chat_body({"provider": "Google Gemini"}, "gemini-2.5-pro", messages, thinking_enabled=True)
    assert gemini["google"] == {"thinking_config": {"include_thoughts": True}}

    no_temp_profile = {
        "provider": "OpenCode API",
        "model_metadata": {"o3": {"opencode": {"capabilities": {"temperature": False}}}},
    }
    assert supports_temperature(no_temp_profile, "o3") is False
    no_temp_body = openai_chat_body(no_temp_profile, "o3", messages, temperature=0.7)
    assert "temperature" not in no_temp_body


def test_iter_sse_and_iter_ndjson():
    sse_lines = [
        b": heartbeat\n",
        b"event: message\n",
        b"data: line1\n",
        b"data: line2\n",
        b"\n",
        b"data: final",
    ]
    assert list(iter_sse(sse_lines)) == ["line1\nline2", "final"]

    ndjson_lines = [b'{"a": 1}\n', b"\n", b'{"b": 2}\n']
    assert list(iter_ndjson(ndjson_lines)) == [{"a": 1}, {"b": 2}]


def test_safe_redirect_handler_header_stripping_and_scheme_policy():
    handler = SafeRedirectHandler()
    req = urllib.request.Request(
        "https://api.example.com/v1/chat",
        headers={"Authorization": "Bearer secret", "Cookie": "sid=1", "X-Custom": "ok"},
    )

    same_origin = handler.redirect_request(
        req, io.BytesIO(), 302, "Found", {}, "https://api.example.com/v2/chat"
    )
    assert same_origin.get_header("Authorization") == "Bearer secret"
    assert same_origin.get_header("Cookie") == "sid=1"

    cross_origin = handler.redirect_request(
        req, io.BytesIO(), 302, "Found", {}, "https://cdn.other.com/v2/chat"
    )
    assert cross_origin.get_header("Authorization") is None
    assert cross_origin.get_header("Cookie") is None
    assert cross_origin.get_header("X-custom") == "ok"

    with pytest.raises(urllib.error.HTTPError, match="HTTPS-to-HTTP"):
        handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "http://api.example.com/v1/chat")

    with pytest.raises(urllib.error.HTTPError, match="unsupported scheme"):
        handler.redirect_request(req, io.BytesIO(), 302, "Found", {}, "ftp://api.example.com/file")


def test_usage_adapters_merge_and_formatting():
    ollama = usage_adapter_for({"provider": "Ollama"})
    parsed_ollama = ollama.parse({
        "prompt_eval_count": 100,
        "eval_count": 50,
        "prompt_eval_cached_count": 20,
        "eval_duration": 2_000_000_000,
    })
    assert parsed_ollama == {
        "input_tokens": 100,
        "output_tokens": 50,
        "cache_read_tokens": 20,
        "context_tokens": 150,
        "generation_seconds": 2.0,
    }

    openai = usage_adapter_for({"provider": "OpenAI-compatible"})
    parsed_openai = openai.parse({
        "usage": {
            "prompt_tokens": 80,
            "completion_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 10},
            "cost": 0.0025,
        }
    })
    assert parsed_openai == {
        "input_tokens": 80,
        "output_tokens": 40,
        "cache_read_tokens": 10,
        "cost_usd": 0.0025,
    }

    opencode = usage_adapter_for({"provider": "OpenCode Local"})
    parsed_oc = opencode.parse(
        {"tokens": {"input": 10, "output": 5, "reasoning": 3, "cache": {"read": 2, "write": 1}}, "cost": 0.01},
        context_usage=True,
    )
    assert parsed_oc["context_tokens"] == 21
    assert parsed_oc["cost_usd"] == 0.01

    total = {}
    round_vals = {}
    merge_usage(total, {"input_tokens": 10, "output_tokens": 5, "context_tokens": 15}, round_values=round_vals)
    merge_usage(total, {"input_tokens": 10, "output_tokens": 12, "context_tokens": 22}, round_values=round_vals)
    assert total == {"input_tokens": 10, "output_tokens": 12, "context_tokens": 22}

    assert format_compact_count(12500) == "12.5k"
    assert format_compact_count(2_000_000) == "2M"
    assert format_cost_usd(0) == "$0.00"
    assert format_cost_usd(0.0123) == "$0.0123"

    agg = aggregate_chat_usage([{
        "id": "c1",
        "messages": [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a", "metrics": {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.01}},
        ],
    }])
    assert agg["conversations"] == 1
    assert agg["input_tokens"] == 10
    assert agg["output_tokens"] == 5
    assert agg["cost_reported"] is True


def test_stream_buffer_coalesces_and_finishes():
    class _Signal:
        def __init__(self):
            self.items = []

        def emit(self, req_id, text):
            self.items.append((req_id, text))

    class _Signals:
        def __init__(self):
            self.content = _Signal()
            self.thinking = _Signal()

    now = [0.0]
    signals = _Signals()
    buf = _StreamBuffer(signals, "req-1", interval=0.1, chunk_chars=10, clock=lambda: now[0])
    buf.content("abc")
    buf.content("def")
    assert signals.content.items == []
    now[0] = 0.2
    buf.content("ghi")
    assert signals.content.items == [("req-1", "abcdefghi")]
    buf.thinking("thought")
    acc = buf.finish({})
    assert acc["content"] == "abcdefghi"
    assert signals.thinking.items == [("req-1", "thought")]


def test_api_worker_headers_url_catalog_and_tool_call_helpers():
    insecure = APIWorker(
        {"id": "p1", "provider": "OpenAI-compatible", "location": "cloud",
         "url": "http://api.example.com/v1", "api_key": "secret-key", "allow_insecure_http": False},
        "models",
    )
    assert "Authorization" not in insecure._headers()

    secure = APIWorker(
        {"id": "p2", "provider": "OpenAI-compatible", "location": "cloud",
         "url": "https://api.example.com/v1/", "api_key": "secret-key"},
        "models",
    )
    assert secure._headers()["Authorization"] == "Bearer secret-key"
    assert secure._url("/models") == "https://api.example.com/v1/models"

    ollama = APIWorker({"id": "p3", "provider": "Ollama", "location": "local", "url": "http://127.0.0.1:11434"}, "models")
    assert ollama._url("/chat") == "http://127.0.0.1:11434/api/chat"

    models, catalog = secure._opencode_catalog([
        {"id": "free-model", "type": "chat", "cost": {"text": {"input": {"price": 0}, "output": {"price": 0}}}},
        {"id": "paid-model", "type": "chat", "cost": {"text": {"input": {"price": 1}, "output": {"price": 2}}},
         "capabilities": {"tools": {"supported": True}, "reasoning": {"supported": True}}},
    ])
    assert models == ["paid-model"]
    assert set(catalog["paid-model"]["capabilities"]) == {"tools", "thinking"}

    calls = {0: {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": ""}, "_argument_parts": ['{"path":', '"a.txt"}']}}
    acc = {}
    APIWorker._finish_tool_calls(acc, calls)
    assert acc["tool_calls"][0]["function"]["arguments"] == '{"path":"a.txt"}'


def test_quota_adapter_for_opencode_and_unsupported(monkeypatch, tmp_path):
    import json
    import sqlite3

    from skynet.providers.usage import quota_adapter_for

    assert quota_adapter_for({"provider": "Ollama"}) is None
    adapter = quota_adapter_for({"provider": "OpenCode Local"})
    assert adapter is not None

    db_path = tmp_path / "opencode.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE credential (integration_id TEXT, value TEXT, active INTEGER)")
    conn.execute(
        "INSERT INTO credential VALUES (?, ?, ?)",
        ("opencode-go", json.dumps({"key": "oc_test_key"}), 1),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr("skynet.providers.usage._OPENCODE_DB_PATH", str(db_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))

    class _Resp:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit=-1):
            payload = json.dumps({
                "usage": {
                    "rolling": {"status": "ok", "percent": 2, "resetsAt": "2026-12-14T10:42:54.000Z"},
                    "weekly": {"status": "ok", "percent": 3, "resetsAt": "2026-12-21T00:00:00.000Z"},
                    "monthly": {"status": "ok", "percent": 46, "resetsAt": "2026-12-31T02:44:30.000Z"},
                }
            }).encode("utf-8")
            return payload if limit < 0 else payload[:limit]

    captured = {}

    def fake_open(request, timeout, proxy_url=""):
        captured["request"] = request
        captured["timeout"] = timeout
        captured["proxy_url"] = proxy_url
        return _Resp()

    monkeypatch.setattr("skynet.providers.usage.open_safely", fake_open)
    quota = adapter.fetch({"provider": "OpenCode Local"}, proxy_url="http://proxy:8080")
    assert captured["proxy_url"] == "http://proxy:8080"
    assert captured["request"].get_header("Authorization") == "Bearer oc_test_key"
    assert quota == {
        "rolling_5h": {"percent": 2, "status": "ok", "resets_at": "2026-12-14T10:42:54.000Z"},
        "weekly": {"percent": 3, "status": "ok", "resets_at": "2026-12-21T00:00:00.000Z"},
        "monthly": {"percent": 46, "status": "ok", "resets_at": "2026-12-31T02:44:30.000Z"},
    }
