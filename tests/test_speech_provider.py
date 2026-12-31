"""Speech provider payloads, routing, and error mapping."""

from __future__ import annotations

import base64
import io
import json
import sys
import urllib.error
from types import SimpleNamespace
from typing import ClassVar

import pytest

from skynet.domain.speech import MAX_AUDIO_BYTES, SpeechRequest
from skynet.providers import speech
from skynet.providers.speech import (
    batch,
    http,
    live_base,
    live_google,
    live_local,
    live_openai,
    local_models,
    workers,
)


class _Response:
    def __init__(self, payload):
        self._payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self, _limit=None):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _header(request, name):
    return next(
        (value for key, value in request.headers.items()
         if key.lower() == name.lower()),
        None,
    )


def _google_request(**overrides):
    values = {
        "provider": "google",
        "model": "gemini-2.5-flash",
        "api_key": "secret",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "dynamic_correct": True,
    }
    values.update(overrides)
    return SpeechRequest(**values)


def test_google_payload_uses_header_key_and_inline_audio(monkeypatch):
    captured = {}

    def fake_open(request, timeout, proxy_url=""):
        captured["request"] = request
        captured["timeout"] = timeout
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello "}, {"text": "world"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    audio = b"RIFF-audio"
    assert speech.transcribe(_google_request(), audio) == "hello world"
    request = captured["request"]
    assert request.full_url == (
        "https://generativelanguage.googleapis.com/v1beta/"
        "models/gemini-2.5-flash:generateContent"
    )
    assert _header(request, "x-goog-api-key") == "secret"
    body = json.loads(request.data.decode())
    parts = body["contents"][0]["parts"]
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == audio
    assert "self-corrections" in parts[0]["text"]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_google_pro_model_keeps_default_thinking_budget(monkeypatch):
    captured = {}

    def fake_open(request, timeout, proxy_url=""):
        captured["body"] = json.loads(request.data.decode())
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    request = _google_request(model="gemini-2.5-pro")
    assert speech.transcribe(request, b"RIFF-audio") == "hello"
    assert "thinkingConfig" not in captured["body"]["generationConfig"]


def test_local_live_snapshots_use_fast_decoding_options(monkeypatch):
    calls = []

    class _Segment:
        text = " hello "

    class _Model:
        def transcribe(self, _audio, **options):
            calls.append(options)
            return iter([_Segment()]), None

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _Model())
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")

    assert batch._transcribe_local(
        request, b"wav", final=False) == "hello"
    live = calls[-1]
    assert live["beam_size"] == 1
    assert live["best_of"] == 1
    assert live["without_timestamps"] is True
    assert "temperature" not in live
    assert live["vad_filter"] is False
    assert "vad_parameters" not in live
    assert live["initial_prompt"] is None

    assert batch._transcribe_local(
        request, b"wav", final=True) == "hello"
    final = calls[-1]
    assert "beam_size" not in final
    assert "best_of" not in final
    assert final["without_timestamps"] is True
    assert "temperature" not in final
    assert final["vad_filter"] is True
    assert final["vad_parameters"] == {
        "min_silence_duration_ms": 500,
        "speech_pad_ms": 200,
    }


def test_openai_multipart_transcription_endpoint(monkeypatch):
    captured = []

    def fake_open(request, timeout, proxy_url=""):
        captured.append(request)
        return _Response({"text": "hello"})

    monkeypatch.setattr(http, "open_safely", fake_open)
    request = SpeechRequest(
        provider="openai",
        model="gpt-4o-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )
    assert speech.transcribe(request, b"abc") == "hello"
    first = captured[0]
    assert first.full_url.endswith("/audio/transcriptions")
    assert _header(first, "Authorization") == "Bearer secret"
    assert b'name="model"\r\n\r\ngpt-4o-transcribe' in first.data
    assert b'name="file"; filename="speech.wav"' in first.data
    assert b"abc" in first.data
    assert b'name="language"' not in first.data


def test_cross_origin_redirect_strips_speech_api_key_headers():
    from skynet.providers.transport import SafeRedirectHandler

    handler = SafeRedirectHandler()
    request = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        headers={
            "x-goog-api-key": "secret",
            "X-Api-Key": "other",
            "Authorization": "Bearer secret",
        },
    )
    redirected = handler.redirect_request(
        request, io.BytesIO(), 302, "Found", {}, "https://evil.example/collect")
    headers = {key.lower() for key in redirected.headers}
    assert "x-goog-api-key" not in headers
    assert "x-api-key" not in headers
    assert "authorization" not in headers


def test_worker_preserves_fillers_when_dynamic_correction_is_off(
        qtbot, monkeypatch):
    monkeypatch.setattr(
        workers, "transcribe", lambda *args, **kwargs: "um, hello")
    worker = speech.SpeechWorker(
        _google_request(dynamic_correct=False), b"audio", "1")
    transcribed = []
    worker.signals.transcribed.connect(
        lambda request_id, text: transcribed.append(text))
    worker.run()
    assert transcribed == ["um, hello"]


def test_speech_worker_cancel_aborts_tracked_connection():
    worker = speech.SpeechWorker(_google_request(), b"audio", "1")
    aborted = []

    class _Connection:
        def abort(self):
            aborted.append(True)

    worker._track_connection(_Connection())
    worker.cancel()
    assert worker.cancelled is True
    assert aborted == [True]
    worker._track_connection(_Connection())
    assert len(aborted) == 2


def test_http_errors_map_to_plain_messages(monkeypatch):
    def fake_open(request, timeout, proxy_url=""):
        raise urllib.error.HTTPError(
            request.full_url, 429, "rate", {}, io.BytesIO(b""))

    monkeypatch.setattr(http, "open_safely", fake_open)
    with pytest.raises(speech.SpeechError, match="rate limit"):
        speech.transcribe(_google_request(), b"audio")


def test_empty_provider_result_raises(monkeypatch):
    monkeypatch.setattr(
        http, "open_safely",
        lambda request, timeout, proxy_url="": _Response({"candidates": []}),
    )
    with pytest.raises(speech.SpeechError, match="no transcript"):
        speech.transcribe(_google_request(), b"audio")


def test_worker_rejects_oversized_audio_without_network(qtbot, monkeypatch):
    monkeypatch.setattr(
        http, "open_safely",
        lambda *args, **kwargs: pytest.fail("network must not be touched"),
    )
    worker = speech.SpeechWorker(
        _google_request(), b"x" * (MAX_AUDIO_BYTES + 1), "1")
    failed = []
    worker.signals.failed.connect(lambda request_id, message: failed.append(message))
    worker.run()
    assert failed
    assert "too long" in failed[0]


def test_worker_drops_timestamp_only_transcript(qtbot, monkeypatch):
    monkeypatch.setattr(
        http, "open_safely",
        lambda request, timeout, proxy_url="": _Response({
            "candidates": [{"content": {"parts": [{"text": "0:00"}]}}],
        }),
    )
    worker = speech.SpeechWorker(_google_request(), b"audio", "1")
    transcribed = []
    worker.signals.transcribed.connect(
        lambda request_id, text: transcribed.append(text))
    worker.run()
    assert transcribed == [""]


def test_local_segment_confidence_filter_rejects_weak_decodes():
    from types import SimpleNamespace

    good = SimpleNamespace(
        text=" hello ", no_speech_prob=0.1, avg_logprob=-0.2,
        compression_ratio=1.1)
    assert batch._confident_segment_text(good) == "hello"
    noisy = SimpleNamespace(
        text="hmm", no_speech_prob=0.9, avg_logprob=-0.8,
        compression_ratio=1.1)
    assert batch._confident_segment_text(noisy) == ""
    improbable = SimpleNamespace(
        text="gibberish", no_speech_prob=0.1, avg_logprob=-1.6,
        compression_ratio=1.1)
    assert batch._confident_segment_text(improbable) == ""
    looping = SimpleNamespace(
        text="repeat", no_speech_prob=0.1, avg_logprob=-0.2,
        compression_ratio=3.1)
    assert batch._confident_segment_text(looping) == ""


def test_local_model_candidates_prefer_accelerated_runtimes(monkeypatch):
    import types

    monkeypatch.setitem(
        sys.modules, "ctranslate2",
        types.SimpleNamespace(get_cuda_device_count=lambda: 1))
    candidates = local_models._local_model_candidates(8)
    assert candidates[0] == {
        "device": "cuda", "compute_type": "float16", "cpu_threads": 8}
    assert candidates[1] == {
        "device": "cpu", "compute_type": "int8", "cpu_threads": 8}
    assert candidates[2]["device"] == "auto"


def test_local_model_loader_falls_back_from_failed_cuda(monkeypatch):
    import types

    attempts = []

    class _FakeWhisperModel:
        def __init__(self, _path, device="auto", compute_type="default",
                     cpu_threads=0):
            attempts.append((device, compute_type, cpu_threads))
            if device == "cuda":
                raise RuntimeError("CUDA unavailable")

    monkeypatch.setitem(
        sys.modules, "ctranslate2",
        types.SimpleNamespace(get_cuda_device_count=lambda: 1))
    model = local_models._load_local_model(_FakeWhisperModel, "model.bin", 4)
    assert isinstance(model, _FakeWhisperModel)
    assert attempts == [
        ("cuda", "float16", 4),
        ("cpu", "int8", 4),
    ]


def test_google_live_url_builds_wss_and_rejects_insecure_public_http():
    request = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret key",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    url = live_google._google_live_url(request)
    assert url == (
        "wss://generativelanguage.googleapis.com/ws/google.ai."
        "generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
    assert "secret" not in url
    assert "key=" not in url
    insecure = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret",
        base_url="http://example.com/v1beta",
    )
    with pytest.raises(speech.SpeechError, match="HTTPS"):
        live_google._google_live_url(insecure)
    local = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret",
        base_url="http://127.0.0.1:8080/v1beta",
    )
    assert live_google._google_live_url(local).startswith(
        "ws://127.0.0.1:8080/ws/google.ai.")


def test_google_live_connect_sends_api_key_in_header(monkeypatch):
    captured = {}

    def fake_connect(url, request, timeout, *, additional_headers=None):
        captured["url"] = url
        captured["headers"] = additional_headers
        return object()

    monkeypatch.setattr(live_google, "_websocket_connect", fake_connect)
    request = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret key",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    live_google._connect_google_live(
        live_google._google_live_url(request), request, 5.0)
    assert "secret" not in captured["url"]
    assert captured["headers"] == {"x-goog-api-key": "secret key"}


def test_live_workers_fail_when_finishing_without_a_connection(monkeypatch):
    for module_name, worker_class, module, available_name, connect_name in (
        ("Google", speech.GoogleLiveSpeechWorker, live_google,
         "google_live_available", "_connect_google_live"),
        ("OpenAI", speech.OpenAILiveSpeechWorker, live_openai,
         "streaming_speech_available", "_connect_openai_realtime"),
    ):
        monkeypatch.setattr(module, available_name, lambda: True)
        monkeypatch.setattr(
            module, connect_name,
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                OSError("offline")))
        request = SpeechRequest(
            provider="google" if module_name == "Google" else "openai",
            model=("gemini-transcribe-live-1" if module_name == "Google"
                   else "gpt-live-transcribe"),
            api_key="secret",
            base_url=("https://generativelanguage.googleapis.com/v1beta"
                      if module_name == "Google"
                      else "https://api.openai.com/v1"),
        )
        worker = worker_class(request, f"session-{module_name.lower()}")
        failed = []
        worker.signals.failed.connect(
            lambda session_id, message, failed=failed: failed.append(
                (session_id, message)))
        worker.finish()
        worker.run()
        assert failed and failed[0][0] == f"session-{module_name.lower()}"
        assert "could not connect" in failed[0][1]


class _FakeLiveConnection:
    def __init__(self, committed):
        self.committed = committed
        self.sent = []
        self.incoming = []
        self.closed = False
        self.audio = []

    def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        if "setup" in message:
            self.committed.put(json.dumps({"setupComplete": {}}))
            return
        realtime = message.get("realtimeInput") or {}
        audio = realtime.get("audio")
        if isinstance(audio, dict):
            self.audio.append(base64.b64decode(audio["data"]))
            if len(self.audio) == 1:
                self.committed.put(json.dumps({
                    "serverContent": {
                        "interimInputTranscription": {"text": "hello"},
                    },
                }))
        if realtime.get("audioStreamEnd"):
            self.committed.put(json.dumps({
                "serverContent": {
                    "inputTranscription": {"text": "hello world"},
                },
            }))
            self.committed.put(json.dumps({
                "serverContent": {"turnComplete": True},
            }))

    def recv(self, timeout=None):
        import queue

        try:
            return self.committed.get(timeout=timeout or 0.02)
        except queue.Empty:
            raise TimeoutError from None

    def close(self):
        self.closed = True


def test_google_live_worker_streams_pcm_and_finalizes(qtbot, monkeypatch):
    import queue
    import threading
    import time

    committed = queue.Queue()
    connections = []

    def fake_connect(url, request, timeout):
        connection = _FakeLiveConnection(committed)
        connections.append((url, connection))
        return connection

    monkeypatch.setattr(live_google, "_connect_google_live", fake_connect)
    monkeypatch.setattr(live_google, "google_live_available", lambda: True)
    request = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    worker = speech.GoogleLiveSpeechWorker(request, "session-1")
    partials = []
    transcribed = []
    finished = []
    worker.signals.partial.connect(
        lambda session_id, text: partials.append((session_id, text)))
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append((session_id, text)))
    worker.signals.finished.connect(finished.append)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 2.0
    while not connections and time.monotonic() < deadline:
        time.sleep(0.01)
    assert connections
    setup = connections[0][1].sent[0]["setup"]
    assert setup["model"] == "models/gemini-transcribe-live-1"
    assert setup["inputAudioTranscription"]["languageCodes"] == []
    assert setup["inputAudioTranscription"]["mode"] == "VERBATIM"

    pcm = b"\x00\x40" * 1600
    worker.send_audio(pcm)
    qtbot.waitUntil(lambda: bool(partials), timeout=2000)
    assert partials == [("session-1", "hello")]
    assert b"".join(connections[0][1].audio) == pcm

    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(finished), timeout=2000)
    assert transcribed == [("session-1", "hello world")]
    assert finished == ["session-1"]
    assert connections[0][1].closed is True


def test_google_live_waits_for_setup_complete_before_sending_audio(
        qtbot, monkeypatch):
    import threading

    class _SetupConnection:
        def __init__(self):
            self.sent = []
            self.incoming = []
            self.closed = False
            self.audio = []

        def send(self, raw):
            message = json.loads(raw)
            self.sent.append(message)
            realtime = message.get("realtimeInput") or {}
            if isinstance(realtime.get("audio"), dict):
                self.audio.append(realtime["audio"]["data"])
            if realtime.get("audioStreamEnd"):
                self.incoming.append(json.dumps({
                    "serverContent": {
                        "inputTranscription": {"text": "hello"},
                    },
                }))

        def recv(self, timeout=None):
            try:
                return self.incoming.pop(0)
            except IndexError:
                raise TimeoutError from None

        def close(self):
            self.closed = True

    connection = _SetupConnection()
    monkeypatch.setattr(
        live_google, "_connect_google_live",
        lambda url, request, timeout: connection)
    monkeypatch.setattr(live_google, "google_live_available", lambda: True)
    request = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    worker = speech.GoogleLiveSpeechWorker(request, "session-setup")
    transcribed = []
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append(text))
    worker.send_audio(b"\x00\x40" * 1600)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    qtbot.waitUntil(lambda: bool(connection.sent), timeout=2000)
    assert "setup" in connection.sent[0]
    qtbot.wait(80)
    assert connection.audio == []

    connection.incoming.append(json.dumps({"setupComplete": {}}))
    qtbot.waitUntil(lambda: bool(connection.audio), timeout=2000)
    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(transcribed), timeout=2000)
    assert transcribed == ["hello"]


def test_google_live_worker_rolls_over_long_sessions(qtbot, monkeypatch):
    import queue
    import threading

    monkeypatch.setattr(live_google, "GOOGLE_LIVE_SESSION_ROLLOVER_SECONDS", 0.05)
    monkeypatch.setattr(live_google, "google_live_available", lambda: True)
    session_finals = iter(["first part", "second part"])
    connections = []

    class _RolloverConnection:
        def __init__(self):
            self.sent = []
            self.closed = False
            self.committed = queue.Queue()
            self.audio = []

        def send(self, raw):
            message = json.loads(raw)
            self.sent.append(message)
            if "setup" in message:
                self.committed.put(json.dumps({"setupComplete": {}}))
                return
            realtime = message.get("realtimeInput") or {}
            audio = realtime.get("audio")
            if isinstance(audio, dict):
                self.audio.append(base64.b64decode(audio["data"]))
            if realtime.get("audioStreamEnd"):
                self.committed.put(json.dumps({
                    "serverContent": {
                        "inputTranscription": {
                            "text": next(session_finals, "")},
                    },
                }))

        def recv(self, timeout=None):
            try:
                return self.committed.get(timeout=timeout or 0.02)
            except queue.Empty:
                raise TimeoutError from None

        def close(self):
            self.closed = True

    def fake_connect(url, request, timeout):
        connection = _RolloverConnection()
        connections.append(connection)
        return connection

    monkeypatch.setattr(live_google, "_connect_google_live", fake_connect)
    request = SpeechRequest(
        provider="google",
        model="gemini-transcribe-live-1",
        api_key="secret",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    worker = speech.GoogleLiveSpeechWorker(request, "session-2")
    transcribed = []
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append((session_id, text)))
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    qtbot.waitUntil(lambda: len(connections) == 1, timeout=2000)
    worker.send_audio(b"\x00\x40" * 1600)
    qtbot.waitUntil(lambda: len(connections) == 2, timeout=2000)
    assert connections[0].closed is True
    worker.send_audio(b"\x00\x40" * 1600)
    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(transcribed), timeout=2000)
    assert transcribed == [("session-2", "first part second part")]


def test_google_live_worker_reports_missing_websockets(monkeypatch):
    monkeypatch.setattr(live_google, "google_live_available", lambda: False)
    worker = speech.GoogleLiveSpeechWorker(
        SpeechRequest(
            provider="google",
            model="gemini-transcribe-live-1",
            api_key="secret",
            base_url="https://generativelanguage.googleapis.com/v1beta",
        ),
        "session-1",
    )
    failed = []
    worker.signals.failed.connect(
        lambda session_id, message: failed.append((session_id, message)))
    worker.run()
    assert failed and failed[0][0] == "session-1"
    assert "websockets" in failed[0][1]


def test_websocket_proxy_unsupported_refuses_direct_connection(monkeypatch):
    import websockets.sync.client as websocket_client

    attempts = []

    def unsupported_proxy(url, **kwargs):
        attempts.append(kwargs)
        if "proxy" in kwargs:
            raise TypeError("connect() got an unexpected keyword argument 'proxy'")
        raise AssertionError("proxy fallback attempted a direct connection")

    monkeypatch.setattr(websocket_client, "connect", unsupported_proxy)
    proxied = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
        proxy_url="http://127.0.0.1:8080",
    )
    with pytest.raises(speech.SpeechError, match="proxy"):
        live_base._websocket_connect("wss://api.openai.com/v1/realtime", proxied, 5)
    assert len(attempts) == 1

    direct = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )

    def legacy_connect(url, **kwargs):
        attempts.append(kwargs)
        if "proxy" in kwargs:
            raise TypeError("connect() got an unexpected keyword argument 'proxy'")
        return "connected"

    monkeypatch.setattr(websocket_client, "connect", legacy_connect)
    assert live_base._websocket_connect(
        "wss://api.openai.com/v1/realtime", direct, 5) == "connected"


def test_openai_realtime_url_and_setup_configuration():
    request = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )
    assert live_openai._openai_realtime_url(request) == (
        "wss://api.openai.com/v1/realtime?intent=transcription")
    insecure = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="http://example.com/v1",
    )
    with pytest.raises(speech.SpeechError, match="HTTPS"):
        live_openai._openai_realtime_url(insecure)
    local = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="http://127.0.0.1:9000/v1",
    )
    assert live_openai._openai_realtime_url(local).startswith(
        "ws://127.0.0.1:9000/v1/realtime?intent=transcription")
    setup = live_openai._openai_realtime_setup(request)
    assert setup["type"] == "session.update"
    session = setup["session"]
    assert session["type"] == "transcription"
    audio_input = session["audio"]["input"]
    assert audio_input["format"] == {
        "type": "audio/pcm", "rate": 24000}
    assert audio_input["turn_detection"] is None
    assert audio_input["transcription"] == {
        "model": "gpt-live-transcribe"}


def test_pcm16_resampler_upsamples_16k_to_24k():
    import array

    resampler = live_openai._PCM16Resampler()
    pcm = array.array("h", [1000] * 1600).tobytes()
    first = resampler.process(pcm)
    second = resampler.process(pcm)
    output = array.array("h")
    output.frombytes(first + second)
    assert len(output) == pytest.approx(4800, abs=2)
    assert all(950 <= sample <= 1050 for sample in output)


class _FakeRealtimeConnection:
    def __init__(self):
        self.incoming = []
        self.sent = []
        self.closed = False
        self.audio = []
        self._index = 0

    def push(self, payload):
        self.incoming.append(json.dumps(payload))

    def send(self, raw):
        message = json.loads(raw)
        self.sent.append(message)
        event_type = message.get("type")
        if event_type == "session.update":
            self.push({"type": "session.updated"})
        elif event_type == "input_audio_buffer.append":
            self.audio.append(base64.b64decode(message["audio"]))
            self._index += 1
            if self._index == 1:
                self.push({
                    "type": "conversation.item.input_audio_transcription.delta",
                    "item_id": "item_1",
                    "content_index": 0,
                    "delta": "hel",
                })
                self.push({
                    "type": "conversation.item.input_audio_transcription.delta",
                    "item_id": "item_1",
                    "content_index": 0,
                    "delta": "lo",
                })
        elif event_type == "input_audio_buffer.commit":
            self.push({
                "type": "input_audio_buffer.committed",
                "item_id": "item_1",
            })
            self.push({
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": "item_1",
                "content_index": 0,
                "transcript": "hello world",
            })

    def recv(self, timeout=None):
        try:
            return self.incoming.pop(0)
        except IndexError:
            raise TimeoutError from None

    def close(self):
        self.closed = True


def test_openai_realtime_worker_streams_and_finalizes(qtbot, monkeypatch):
    import threading

    connection = _FakeRealtimeConnection()
    connection.push({"type": "session.created"})
    connections = []

    def fake_connect(url, request, timeout):
        connections.append((url, request))
        return connection

    monkeypatch.setattr(live_openai, "_connect_openai_realtime", fake_connect)
    monkeypatch.setattr(live_openai, "streaming_speech_available", lambda: True)
    request = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )
    worker = speech.OpenAILiveSpeechWorker(request, "session-oai")
    partials = []
    transcribed = []
    finished = []
    worker.signals.partial.connect(
        lambda session_id, text: partials.append((session_id, text)))
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append((session_id, text)))
    worker.signals.finished.connect(finished.append)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    qtbot.waitUntil(
        lambda: bool(connection.sent) and connection.sent[0].get("type")
        == "session.update", timeout=2000)
    assert connection.sent[0]["session"]["type"] == "transcription"
    assert connections[0][0] == (
        "wss://api.openai.com/v1/realtime?intent=transcription")

    pcm = b"\x00\x40" * 3200
    worker.send_audio(pcm)
    qtbot.waitUntil(lambda: bool(partials), timeout=2000)
    assert partials[-1] == ("session-oai", "hello")
    assert len(b"".join(connection.audio)) >= 4800

    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(finished), timeout=2000)
    assert transcribed == [("session-oai", "hello world")]
    assert finished == ["session-oai"]
    assert connection.closed is True
    assert any(
        event.get("type") == "input_audio_buffer.commit"
        for event in connection.sent)


def test_openai_realtime_worker_commits_turns_on_pause(qtbot, monkeypatch):
    import threading

    class _CommitConnection(_FakeRealtimeConnection):
        def __init__(self):
            super().__init__()
            self.commit_count = 0

        def send(self, raw):
            message = json.loads(raw)
            self.sent.append(message)
            event_type = message.get("type")
            if event_type == "session.update":
                self.push({"type": "session.updated"})
            elif event_type == "input_audio_buffer.append":
                self.audio.append(base64.b64decode(message["audio"]))
            elif event_type == "input_audio_buffer.commit":
                self.commit_count += 1
                item = f"item_{self.commit_count}"
                text = "first" if self.commit_count == 1 else "second"
                self.push({
                    "type": "input_audio_buffer.committed",
                    "item_id": item,
                })
                self.push({
                    "type": "conversation.item.input_audio_transcription.completed",
                    "item_id": item,
                    "content_index": 0,
                    "transcript": text,
                })

    connection = _CommitConnection()
    connection.push({"type": "session.created"})
    monkeypatch.setattr(
        live_openai, "_connect_openai_realtime",
        lambda url, request, timeout: connection)
    monkeypatch.setattr(live_openai, "streaming_speech_available", lambda: True)
    request = SpeechRequest(
        provider="openai",
        model="gpt-live-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )
    worker = speech.OpenAILiveSpeechWorker(request, "session-commit")
    partials = []
    transcribed = []
    worker.signals.partial.connect(
        lambda session_id, text: partials.append(text))
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append(text))
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    qtbot.waitUntil(
        lambda: bool(connection.sent)
        and connection.sent[0].get("type") == "session.update",
        timeout=2000)
    pcm = b"\x00\x40" * 3200
    worker.send_audio(pcm)
    worker.commit_audio()
    qtbot.waitUntil(
        lambda: connection.commit_count == 1 and "first" in partials,
        timeout=2000)
    worker.send_audio(pcm)
    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(transcribed), timeout=2000)
    assert transcribed == ["first second"]


def test_openai_realtime_worker_reports_missing_websockets(monkeypatch):
    monkeypatch.setattr(
        live_openai, "streaming_speech_available", lambda: False)
    worker = speech.OpenAILiveSpeechWorker(
        SpeechRequest(
            provider="openai",
            model="gpt-live-transcribe",
            api_key="secret",
            base_url="https://api.openai.com/v1",
        ),
        "session-oai",
    )
    failed = []
    worker.signals.failed.connect(
        lambda session_id, message: failed.append((session_id, message)))
    worker.run()
    assert failed and failed[0][0] == "session-oai"
    assert "websockets" in failed[0][1]


def test_local_streaming_worker_commits_at_pauses_and_finishes(qtbot, monkeypatch):
    import threading

    final_texts = iter(["first part", "second part"])

    def fake_transcribe(_request, _audio, *, final=True, context="", **_kwargs):
        if final:
            return next(final_texts, "")
        return "draft"

    monkeypatch.setattr(live_local, "_transcribe_local", fake_transcribe)
    request = SpeechRequest(
        provider="local", model="base", local_model="base",
        local_streaming=True)
    worker = speech.LocalStreamingSpeechWorker(request, "session-local")
    partials = []
    transcribed = []
    finished = []
    worker.signals.partial.connect(
        lambda session_id, text: partials.append(text))
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append(text))
    worker.signals.finished.connect(finished.append)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    pcm = b"\x00\x40" * 6400
    worker.send_audio(pcm)
    qtbot.waitUntil(lambda: "draft" in partials, timeout=2000)
    worker.set_speech_active(False)
    qtbot.waitUntil(lambda: "first part" in partials, timeout=2000)
    worker.send_audio(pcm)
    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(finished), timeout=2000)
    assert transcribed == ["first part second part"]
    assert finished == ["session-local"]


def test_openai_realtime_worker_rolls_over_sessions(qtbot, monkeypatch):
    import threading

    monkeypatch.setattr(
        live_openai, "OPENAI_REALTIME_SESSION_ROLLOVER_SECONDS", 0.05)
    monkeypatch.setattr(live_openai, "OPENAI_REALTIME_ROLLOVER_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(live_openai, "streaming_speech_available", lambda: True)
    connections = []
    texts = iter(["first", "second"])

    class _Connection:
        def __init__(self, index):
            self.index = index
            self.incoming = []
            self.sent = []
            self.closed = False
            self.audio = []
            self.commits = 0

        def push(self, payload):
            self.incoming.append(json.dumps(payload))

        def send(self, raw):
            message = json.loads(raw)
            self.sent.append(message)
            event_type = message.get("type")
            if event_type == "session.update":
                self.push({"type": "session.updated"})
            elif event_type == "input_audio_buffer.append":
                self.audio.append(base64.b64decode(message["audio"]))
            elif event_type == "input_audio_buffer.commit":
                self.commits += 1
                item = f"conn{self.index}_item{self.commits}"
                self.push({
                    "type": "input_audio_buffer.committed",
                    "item_id": item,
                })
                self.push({
                    "type": "conversation.item.input_audio_transcription.completed",
                    "item_id": item,
                    "content_index": 0,
                    "transcript": next(texts, ""),
                })

        def recv(self, timeout=None):
            try:
                return self.incoming.pop(0)
            except IndexError:
                raise TimeoutError from None

        def close(self):
            self.closed = True

    def fake_connect(url, request, timeout):
        connection = _Connection(len(connections) + 1)
        connection.push({"type": "session.created"})
        connections.append(connection)
        return connection

    monkeypatch.setattr(live_openai, "_connect_openai_realtime", fake_connect)
    request = SpeechRequest(
        provider="openai", model="gpt-live-transcribe",
        api_key="secret", base_url="https://api.openai.com/v1")
    worker = speech.OpenAILiveSpeechWorker(request, "session-rollover")
    transcribed = []
    worker.signals.transcribed.connect(
        lambda session_id, text: transcribed.append(text))
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    qtbot.waitUntil(lambda: len(connections) == 1, timeout=2000)
    worker.send_audio(b"\x00\x40" * 6400)
    qtbot.waitUntil(lambda: len(connections) == 2, timeout=2000)
    assert connections[0].closed is True
    worker.send_audio(b"\x00\x40" * 6400)
    worker.finish()
    thread.join(timeout=2.0)
    assert not thread.is_alive()
    qtbot.waitUntil(lambda: bool(transcribed), timeout=2000)
    assert transcribed == ["first second"]


def test_local_whisper_missing_dependency_is_actionable(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    local_models._LOCAL_MODELS.clear()
    with pytest.raises(speech.SpeechError, match="not installed"):
        speech.transcribe(
            SpeechRequest(provider="local", model="base", local_model="base"),
            b"wav",
        )


def test_local_wav_is_decoded_without_pyav():
    import numpy as np

    from skynet.domain.speech import pcm_to_wav

    stereo_48k = pcm_to_wav(
        b"\x00\x01" * 2 * 48_000,
        sample_rate=48_000,
        channels=2,
        sample_width=2,
    )
    samples = local_models._wav_to_float32(stereo_48k)
    assert samples.dtype == np.float32
    assert samples.ndim == 1
    assert len(samples) == 16_000


def test_whisper_prepare_worker_reports_status_and_failure(qtbot, monkeypatch):
    def fail(model, *, status=None, progress=None, cancel_event=None):
        status("Preparing Whisper 'base'.")
        raise speech.SpeechError("Local Whisper is not installed.")

    monkeypatch.setattr(workers, "prepare_local_model", fail)
    worker = speech.WhisperPrepareWorker("base")
    statuses = []
    failures = []
    worker.signals.status.connect(statuses.append)
    worker.signals.failed.connect(failures.append)
    worker.run()
    assert statuses == ["Preparing Whisper 'base'."]
    assert "not installed" in failures[0]


def test_whisper_download_progress_callback_reports_percent():
    progress = []
    bar_class = local_models._download_progress_tqdm(progress.append, None)
    bar = bar_class(
        name="huggingface_hub.snapshot_download",
        total=100_000_000,
        unit="B",
        disable=True,
    )
    bar.update(25_000_000)
    bar.update(25_000_000)
    bar.update(24_000_000)
    bar.update(26_000_000)
    assert progress == [25, 50, 74, 100]


def test_whisper_download_progress_tracks_cache_bytes(monkeypatch):
    values = iter([0, 20_000_000, 50_000_000, 99_000_000])
    monkeypatch.setattr(
        local_models, "_whisper_cache_blob_bytes",
        lambda repo_id: next(values),
    )
    progress = []
    reporter = local_models._WhisperDownloadProgress(
        "Systran/faster-whisper-base",
        total=100_000_000,
        progress=progress.append,
    )
    for _ in range(4):
        reporter._sample_disk()
    reporter.emit(100)
    assert progress == [0, 20, 50, 99, 100]


def test_whisper_download_progress_uses_tqdm_with_known_total():
    progress = []
    reporter = local_models._WhisperDownloadProgress(
        "Systran/faster-whisper-base",
        total=100_000_000,
        progress=progress.append,
    )
    # A first file reports its own 10 MB total; progress is relative to the
    # full model total instead of jumping to 100%.
    reporter.report_tqdm(5_000_000, 10_000_000)
    reporter.report_tqdm(25_000_000, 50_000_000)
    reporter.report_tqdm(25_000_000, 50_000_000)
    reporter.report_tqdm(10_000_000, 10_000_000)
    assert progress == [5, 25]


def test_whisper_download_progress_reports_xet_transfer_bytes():
    # The aggregate snapshot bar owns the model total while the Xet transfer
    # bar advances during the download, before reconstruction finishes.
    progress = []
    bar_class = local_models._download_progress_tqdm(
        local_models._WhisperDownloadProgress(
            "Systran/faster-whisper-tiny",
            total=100_000_000,
            progress=progress.append,
        ),
        None,
    )
    transfer = bar_class(
        name="huggingface_hub.snapshot_download.transfer",
        total=0,
        unit="B",
        disable=True,
    )
    transfer.update(25_000_000)
    transfer.update(25_000_000)
    transfer.update(100_000_000)
    assert progress == [25, 50, 99]


def test_whisper_cache_blob_bytes_follows_shared_store_symlinks(
        tmp_path, monkeypatch):
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    (blobs / "partial.incomplete").write_bytes(b"x" * 40)
    shared = tmp_path / "shared"
    shared.write_bytes(b"y" * 60)
    (blobs / "model.bin").symlink_to(shared)
    monkeypatch.setattr(
        local_models, "_whisper_cache_blob_dir", lambda repo_id: blobs)
    assert local_models._whisper_cache_blob_bytes("Systran/faster-whisper-base") == 100


def test_whisper_cache_blob_bytes_ignores_missing_cache_dir(monkeypatch):
    monkeypatch.setattr(
        local_models, "_whisper_cache_blob_dir", lambda repo_id: local_models.Path())
    assert local_models._whisper_cache_blob_bytes("Systran/faster-whisper-base") == 0


def test_whisper_download_cancel_aborts_xet_session(monkeypatch):
    from threading import Event

    import huggingface_hub

    cancel_event = Event()
    aborted = Event()
    started = Event()

    def abort():
        aborted.set()
        cancel_event.set()

    def snapshot_download(repo_id, allow_patterns, tqdm_class, revision=None):
        assert revision == speech.WHISPER_MODEL_REVISIONS["tiny"]
        started.set()
        assert aborted.wait(2.0), "cancel did not abort the Xet session"
        raise RuntimeError("session aborted")

    monkeypatch.setattr(
        local_models, "_whisper_download_total", lambda name: 100_000_000)
    monkeypatch.setattr(
        local_models, "_whisper_cache_blob_bytes", lambda repo_id: 0)
    monkeypatch.setattr(
        huggingface_hub, "snapshot_download", snapshot_download)
    monkeypatch.setattr(
        local_models, "_abort_whisper_download", abort)

    def request_cancel():
        assert started.wait(2.0)
        cancel_event.set()

    from threading import Thread

    canceller = Thread(target=request_cancel, daemon=True)
    canceller.start()
    with pytest.raises(speech.WhisperPrepareCancelled):
        local_models._download_local_model(
            "tiny", progress=lambda value: None, cancel_event=cancel_event)
    canceller.join(timeout=1.0)
    assert aborted.is_set()


def test_whisper_download_progress_can_be_cancelled():
    from threading import Event

    cancel_event = Event()
    progress = []
    bar_class = local_models._download_progress_tqdm(progress.append, cancel_event)
    bar = bar_class(
        name="huggingface_hub.snapshot_download",
        total=100_000_000,
        unit="B",
        disable=True,
    )
    bar.update(10_000_000)
    cancel_event.set()
    with pytest.raises(speech.WhisperPrepareCancelled):
        bar.update(10_000_000)
    assert progress == [10]


def test_whisper_prepare_worker_emits_progress_and_cancel(qtbot, monkeypatch):
    holder = {}

    def fake_prepare(model, *, status=None, progress=None, cancel_event=None):
        status(f"Downloading Whisper '{model}'…")
        progress(42)
        holder["worker"].cancel()
        raise speech.WhisperPrepareCancelled()

    monkeypatch.setattr(workers, "prepare_local_model", fake_prepare)
    worker = speech.WhisperPrepareWorker("base")
    holder["worker"] = worker
    statuses, progresses, cancelled, failures, ready = [], [], [], [], []
    worker.signals.status.connect(statuses.append)
    worker.signals.progress.connect(progresses.append)
    worker.signals.cancelled.connect(lambda: cancelled.append(True))
    worker.signals.failed.connect(failures.append)
    worker.signals.ready.connect(ready.append)
    worker.run()
    assert statuses == ["Downloading Whisper 'base'…"]
    assert progresses == [42]
    assert cancelled == [True]
    assert failures == []
    assert ready == []
    assert worker.cancelled is True


def test_local_model_warmup_actually_decodes_without_vad(monkeypatch):
    from skynet.providers.speech import local_models

    calls = {}

    class _Model:
        def transcribe(self, audio, **kwargs):
            calls["audio"] = audio
            calls["kwargs"] = kwargs
            consumed = []

            def segments():
                consumed.append("first")
                yield SimpleNamespace(text="warm up")
                consumed.append("done")

            calls["consumed"] = consumed
            return segments(), None

    monkeypatch.setattr(
        local_models, "_wav_to_float32", lambda audio: [0.0])
    local_models._LOCAL_WARMED.discard("base")
    local_models._warm_local_model("base", _Model())
    assert "base" in local_models._LOCAL_WARMED
    assert calls["kwargs"]["vad_filter"] is False
    assert calls["consumed"] == ["first", "done"]


def test_whisper_cache_detection_and_deletion(monkeypatch):
    import huggingface_hub

    class Revision:
        commit_hash = "abc"

    class Repository:
        def __init__(self):
            self.repo_id = "Systran/faster-whisper-base"
            self.revisions = [Revision()]
            self.size_on_disk = 145_000_000

    class Strategy:
        def __init__(self):
            self.expected_freed_size = 145_000_000
            self.executed = False

        def execute(self):
            self.executed = True

    strategy = Strategy()

    class Info:
        def __init__(self):
            self.repos = [Repository()]

        def delete_revisions(self, *revisions):
            assert revisions == ("abc",)
            return strategy

    monkeypatch.setattr(huggingface_hub, "scan_cache_dir", lambda: Info())
    assert speech.whisper_model_cached("base") is True
    assert speech.whisper_model_cache_size("base") == 145_000_000
    ok, message = local_models.delete_local_model("base")
    assert ok is True
    assert "Deleted" in message
    assert strategy.executed is True


def test_local_whisper_silence_is_not_reported_as_an_error(qtbot, monkeypatch):
    class _SilentModel:
        def transcribe(self, *_args, **_kwargs):
            return iter(()), None

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _SilentModel())
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")
    worker = speech.SpeechWorker(request, b"wav", "1")
    transcribed = []
    failed = []
    worker.signals.transcribed.connect(
        lambda request_id, text: transcribed.append(text))
    worker.signals.failed.connect(
        lambda request_id, message: failed.append(message))
    worker.run()
    assert transcribed == [""]
    assert failed == []


def test_whisper_delete_worker_emits_result(monkeypatch):
    monkeypatch.setattr(
        workers, "delete_local_model",
        lambda model: (True, f"Deleted {model}."))
    worker = speech.WhisperDeleteWorker("base")
    results = []
    finished = []
    worker.signals.done.connect(lambda ok, message: results.append((ok, message)))
    worker.signals.finished.connect(lambda: finished.append(True))
    worker.run()
    assert results == [(True, "Deleted base.")]
    assert finished == [True]


def test_delete_local_model_refuses_while_transcribing():
    local_models._LOCAL_MODEL_ACTIVE["base"] = 1
    try:
        ok, message = local_models.delete_local_model("base")
    finally:
        local_models._LOCAL_MODEL_ACTIVE.pop("base", None)
    assert ok is False
    assert "in use" in message


def test_local_model_hold_blocks_deletion_until_released(monkeypatch):
    monkeypatch.setattr(
        speech, "scan_cache_dir", lambda: None, raising=False)
    held = speech.hold_local_model("base")
    try:
        ok, message = local_models.delete_local_model(held)
    finally:
        speech.release_local_model(held)
    assert ok is False
    assert "in use" in message
    assert "base" not in local_models._LOCAL_MODEL_ACTIVE


def test_local_model_hold_refuses_while_deletion_is_running(monkeypatch):
    import huggingface_hub

    class Revision:
        commit_hash = "abc"

    class Repository:
        repo_id = "Systran/faster-whisper-base"
        revisions: ClassVar[list[Revision]] = [Revision()]
        size_on_disk = 145_000_000

    class Info:
        repos: ClassVar[list[Repository]] = [Repository()]

        def delete_revisions(self, *_revisions):
            class Strategy:
                expected_freed_size = 145_000_000

                def execute(self):
                    with pytest.raises(speech.SpeechError, match="being deleted"):
                        local_models._hold_model_active("base")
            return Strategy()

    monkeypatch.setattr(
        huggingface_hub, "scan_cache_dir", lambda: Info())
    ok, message = local_models.delete_local_model("base")
    assert ok is True
    assert "Deleted" in message
    assert "base" not in local_models._LOCAL_MODEL_DELETING
    assert "base" not in local_models._LOCAL_MODEL_ACTIVE
    local_models._hold_model_active("base")
    local_models._release_model_active("base")


def test_only_one_local_whisper_model_is_cached(monkeypatch):
    import types

    class _FakeModel:
        def __init__(self, path, device=None, compute_type=None):
            self.path = path

    monkeypatch.setitem(
        sys.modules, "faster_whisper",
        types.SimpleNamespace(WhisperModel=_FakeModel))
    monkeypatch.setattr(local_models, "_whisper_repo_id", lambda name: "")
    local_models._LOCAL_MODELS.clear()
    local_models._LOCAL_MODEL_ACTIVE.clear()
    try:
        local_models._local_model("tiny")
        local_models._local_model("base")
        assert list(local_models._LOCAL_MODELS) == ["base"]
        assert speech.local_model_loaded("base") is True
        assert speech.local_model_loaded("tiny") is False
    finally:
        local_models._LOCAL_MODELS.clear()
        local_models._LOCAL_MODEL_ACTIVE.clear()


def test_cancelled_local_decode_waiter_exits_without_blocking(monkeypatch):
    import time
    from threading import Event, Thread

    started = Event()
    release = Event()
    calls = []

    class _Model:
        def transcribe(self, _audio, **_options):
            calls.append(time.monotonic())
            if len(calls) == 1:
                started.set()
                release.wait(2.0)
            return iter([]), None

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _Model())
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")

    active = Thread(
        target=batch._transcribe_local, args=(request, b"wav"),
        kwargs={"final": False}, daemon=True)
    active.start()
    try:
        assert started.wait(1.0)
        cancel = Event()
        result = []

        def waiting_decode():
            began = time.monotonic()
            result.append((batch._transcribe_local(
                request, b"wav", cancel_event=cancel, final=False),
                time.monotonic() - began))

        waiter = Thread(target=waiting_decode, daemon=True)
        waiter.start()
        time.sleep(0.1)
        cancel_started = time.monotonic()
        cancel.set()
        waiter.join(timeout=1.0)
        assert not waiter.is_alive()
        assert result and result[0][0] == ""
        assert result[0][1] < 0.8
        assert time.monotonic() - cancel_started < 0.5
        assert len(calls) == 1
    finally:
        release.set()
        active.join(timeout=1.0)
        assert not active.is_alive()


def test_local_transcription_forwards_cancel_to_model_preparation(monkeypatch):
    from threading import Event

    cancel = Event()
    seen = {}

    class _Model:
        def transcribe(self, *_args, **_kwargs):
            return iter([]), None

    def fake_local_model(name, *, status=None, progress=None, cancel_event=None):
        seen["cancel_event"] = cancel_event
        return _Model()

    monkeypatch.setattr(batch, "_local_model", fake_local_model)
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")

    assert batch._transcribe_local(request, b"wav", cancel_event=cancel) == ""
    assert seen["cancel_event"] is cancel


def test_local_transcription_stops_when_cancelled_between_segments(monkeypatch):
    from threading import Event

    class _Segment:
        def __init__(self, text):
            self.text = text

    class _Model:
        def __init__(self):
            self.yielded = 0

        def transcribe(self, *_args, **_kwargs):
            def segments():
                self.yielded += 1
                cancel.set()
                yield _Segment("first")
                self.yielded += 1
                yield _Segment("second")
            return segments(), None

    model = _Model()
    cancel = Event()
    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: model)
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")
    assert batch._transcribe_local(
        request, b"wav", cancel_event=cancel) == ""
    assert model.yielded == 1


def test_local_partials_skip_vad_and_pass_context_as_plain_prompt(monkeypatch):
    calls = []

    class _Segment:
        text = " hello "

    class _Model:
        def transcribe(self, _audio, **options):
            calls.append(options)
            return iter([_Segment()]), None

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _Model())
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")

    assert batch._transcribe_local(
        request, b"wav", final=False,
        context="Context only. Old dictation.") == "hello"
    assert calls[-1]["vad_filter"] is False
    assert calls[-1]["initial_prompt"] == "Old dictation."
    assert "Transcribe accurately" not in calls[-1]["initial_prompt"]
    assert "chat" not in calls[-1]["initial_prompt"].lower()

    assert batch._transcribe_local(
        request, b"wav", final=True) == "hello"
    assert calls[-1]["vad_filter"] is True
    assert calls[-1]["vad_parameters"] == {
        "min_silence_duration_ms": 500,
        "speech_pad_ms": 200,
    }


def test_local_transcription_drops_prompt_echo_and_gates_fillers(
        monkeypatch):
    class _Info:
        language = "pt"

    class _Segment:
        text = " um, olá "

    class _Model:
        def transcribe(self, _audio, **options):
            return iter([_Segment()]), _Info()

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _Model())
    monkeypatch.setattr(batch, "_wav_to_float32", lambda _audio: [])
    request = SpeechRequest(
        provider="local", model="base", local_model="base")
    assert batch._transcribe_local(request, b"wav") == "um, olá"

    class _EchoModel:
        def transcribe(self, _audio, **options):
            class _EchoSegment:
                text = "Old dictation."

            return iter([_EchoSegment()]), _Info()

    monkeypatch.setattr(
        batch, "_local_model",
        lambda name, status=None, progress=None, cancel_event=None: _EchoModel())
    assert batch._transcribe_local(
        request, b"wav", context="Old dictation.") == ""


class _SSEResponse:
    def __init__(self, lines, content_type="text/event-stream"):
        self._payload = b"".join(lines)
        self.headers = {"Content-Type": content_type}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)

    def read(self, _limit=None):
        return self._payload

    def __iter__(self):
        return iter(self._payload.splitlines(keepends=True))

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def close(self):
        pass


def test_google_live_partial_streams_sse_text(monkeypatch):
    captured = {}
    partials = []

    def fake_open(request, timeout, proxy_url="", **_kwargs):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        return _SSEResponse([
            b'data: {"candidates":[{"content":{"parts":[{"text":"hel"}]}}]}\n\n',
            b'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}]}\n\n',
        ])

    monkeypatch.setattr(http, "open_safely", fake_open)
    request = _google_request()
    assert speech.transcribe(
        request, b"RIFF-audio", final=False, context="Previous phrase.",
        on_partial=partials.append) == "hello"
    assert "streamGenerateContent?alt=sse" in captured["url"]
    assert "Previous phrase." in (
        captured["body"]["contents"][0]["parts"][0]["text"])
    assert partials == ["hel", "hello"]


def test_openai_live_partial_streams_transcript_deltas(monkeypatch):
    captured = {}
    partials = []

    def fake_open(request, timeout, proxy_url="", **_kwargs):
        captured["body"] = request.data
        return _SSEResponse([
            b'data: {"type":"transcript.text.delta","delta":"hello"}\n\n',
            b'data: {"type":"transcript.text.delta","delta":" world"}\n\n',
            b'data: {"type":"transcript.text.done","text":"hello world"}\n\n',
        ])

    monkeypatch.setattr(http, "open_safely", fake_open)
    request = SpeechRequest(
        provider="openai",
        model="gpt-4o-transcribe",
        api_key="secret",
        base_url="https://api.openai.com/v1",
    )
    assert speech.transcribe(
        request, b"RIFF-audio", final=False,
        on_partial=partials.append) == "hello world"
    assert b'name="stream"\r\n\r\ntrue' in captured["body"]
    assert partials == ["hello", "hello world", "hello world"]


def test_speech_worker_emits_cleaned_partial_updates(qtbot, monkeypatch):
    def fake_transcribe(*_args, **kwargs):
        kwargs["on_partial"](" uhm, hello ")
        return "uhm, hello world"

    monkeypatch.setattr(workers, "transcribe", fake_transcribe)
    request = _google_request()
    worker = speech.SpeechWorker(request, b"audio", "1")
    partials = []
    worker.signals.partial.connect(
        lambda request_id, text: partials.append((request_id, text)))
    worker.run()
    assert partials == [("1", "Hello")]


def test_google_live_partials_use_lower_output_cap_and_context(monkeypatch):
    captured = {}

    def fake_open(request, timeout, proxy_url=""):
        captured["body"] = json.loads(request.data.decode())
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    request = _google_request()
    assert speech.transcribe(
        request, b"RIFF-audio", final=False,
        context="Previous phrase.") == "hello"
    config = captured["body"]["generationConfig"]
    assert config["maxOutputTokens"] == 1024
    prompt = captured["body"]["contents"][0]["parts"][0]["text"]
    assert "Previous dictated text" in prompt
    assert "Previous phrase." in prompt

    assert speech.transcribe(request, b"RIFF-audio", final=True) == "hello"
    assert captured["body"]["generationConfig"]["maxOutputTokens"] == 4096


def test_google_thinking_config_falls_back_once_on_bad_request(monkeypatch):
    bodies = []

    def fake_open(request, timeout, proxy_url=""):
        body = json.loads(request.data.decode())
        bodies.append(body)
        if "thinkingConfig" in body["generationConfig"]:
            raise urllib.error.HTTPError(
                request.full_url, 400, "bad request", {}, io.BytesIO(b""))
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    assert speech.transcribe(_google_request(), b"RIFF-audio") == "hello"
    assert len(bodies) == 2
    assert "thinkingConfig" in bodies[0]["generationConfig"]
    assert "thinkingConfig" not in bodies[1]["generationConfig"]


def test_google_thinking_config_does_not_retry_unrelated_errors(monkeypatch):
    calls = []

    def fake_open(request, timeout, proxy_url=""):
        calls.append(True)
        raise urllib.error.HTTPError(
            request.full_url, 429, "rate", {}, io.BytesIO(b""))

    monkeypatch.setattr(http, "open_safely", fake_open)
    with pytest.raises(speech.SpeechError, match="rate limit"):
        speech.transcribe(_google_request(), b"RIFF-audio")
    assert len(calls) == 1


def test_google_retries_transient_unavailable_once(monkeypatch):
    calls = []

    def fake_open(request, timeout, proxy_url=""):
        calls.append(True)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                request.full_url, 503, "unavailable", {}, io.BytesIO(b""))
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    monkeypatch.setattr(batch, "_TRANSIENT_RETRY_DELAY_SECONDS", 0)
    assert speech.transcribe(_google_request(), b"RIFF-audio") == "hello"
    assert len(calls) == 2


def test_google_live_falls_back_when_stream_is_unavailable(monkeypatch):
    urls = []

    def fake_open(request, timeout, proxy_url="", **_kwargs):
        urls.append(request.full_url)
        if "streamGenerateContent" in request.full_url:
            raise urllib.error.HTTPError(
                request.full_url, 503, "unavailable", {}, io.BytesIO(b""))
        return _Response({"candidates": [{"content": {"parts": [
            {"text": "hello"},
        ]}}]})

    monkeypatch.setattr(http, "open_safely", fake_open)
    monkeypatch.setattr(batch, "_TRANSIENT_RETRY_DELAY_SECONDS", 0)
    assert speech.transcribe(
        _google_request(), b"RIFF-audio", final=False) == "hello"
    assert "streamGenerateContent" in urls[0]
    assert "generateContent" in urls[-1]
