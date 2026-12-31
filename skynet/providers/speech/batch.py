"""Batch speech transcription routes and provider payload handling."""

from __future__ import annotations

import base64
import json
import logging
import re
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

from skynet.domain.speech import (
    SpeechRequest,
    bounded_dictation_context,
    clean_transcript,
    log_speech_event,
    speech_diagnostics_enabled,
    speech_prompt,
    wav_duration,
)
from skynet.providers.transport import iter_sse
from skynet.version import __version__

from .errors import SpeechError, _SpeechHTTPError
from .http import (
    _open_bytes,
    _open_json,
    _open_stream_response,
    _response_content_type,
)
from .local_models import (
    _LOCAL_DECODE_LOCK,
    _hold_model_active,
    _local_model,
    _release_model_active,
    _wav_to_float32,
)

log = logging.getLogger(__name__)


def _confident_segment_text(segment) -> str:
    """Return segment text unless decoder confidence flags a hallucination."""
    text = str(getattr(segment, "text", "") or "").strip()
    if not text:
        return ""
    try:
        no_speech = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
    except (TypeError, ValueError):
        no_speech = 0.0
    try:
        avg_logprob = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
    except (TypeError, ValueError):
        avg_logprob = 0.0
    try:
        compression = float(
            getattr(segment, "compression_ratio", 0.0) or 0.0)
    except (TypeError, ValueError):
        compression = 0.0
    if no_speech >= 0.8 and avg_logprob <= -0.5:
        return ""
    if avg_logprob <= -1.5:
        return ""
    if compression > 2.8:
        return ""
    return text


_PROMPT_ECHO_PUNCTUATION = re.compile(r"[^\w\s]+")


def _is_prompt_echo(text: str, prompt: str) -> bool:
    """Return whether the model recited the prompt instead of speech."""

    def words(value: str) -> str:
        return " ".join(
            _PROMPT_ECHO_PUNCTUATION.sub(" ", str(value or "")).casefold().split())

    spoken = words(text)
    return bool(spoken) and spoken == words(prompt)


def transcribe(
    request: SpeechRequest,
    audio: bytes,
    *,
    timeout: float = 30.0,
    status=None,
    progress=None,
    on_connection=None,
    on_partial=None,
    cancel_event=None,
    final: bool = True,
    context: str = "",
) -> str:
    """Route one WAV request to the selected provider."""
    if request.provider == "google":
        return _transcribe_google(
            request, audio, timeout, on_connection=on_connection,
            on_partial=on_partial, final=final, context=context,
            cancel_event=cancel_event)
    if request.provider == "openai":
        return _transcribe_openai(
            request, audio, timeout, on_connection=on_connection,
            on_partial=on_partial, final=final, context=context)
    if request.provider == "local":
        return _transcribe_local(
            request, audio, status=status, progress=progress,
            cancel_event=cancel_event, final=final, context=context)
    raise SpeechError("Unknown speech provider.")



def _google_endpoint(base_url: str, model: str, *, stream: bool = False) -> str:
    base = str(base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    base = base.removesuffix("/openai")
    if base.endswith("generativelanguage.googleapis.com"):
        base += "/v1beta"
    model = str(model or "").removeprefix("models/")
    method = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return f"{base}/models/{urllib.parse.quote(model, safe='')}:{method}"


def _google_generation_config(model: str, *, final: bool = True) -> dict:
    config: dict[str, Any] = {
        "temperature": 0,
        "maxOutputTokens": 4096 if final else 1024,
    }
    name = str(model or "").lower().removeprefix("models/")
    # Gemini 2.5 Flash models spend extra latency on hidden reasoning by
    # default. Transcription is a low-latency task, so disable that budget
    # where the model supports it. Pro models cannot disable thinking.
    if "2.5-flash" in name:
        config["thinkingConfig"] = {"thinkingBudget": 0}
    return config


def _google_body(prompt: str, audio: bytes, generation_config: dict) -> bytes:
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": "audio/wav",
                        "data": base64.b64encode(audio).decode("ascii"),
                    }
                },
            ],
        }],
        "generationConfig": generation_config,
    }
    return json.dumps(body).encode("utf-8")


def _google_payload_text(payload) -> tuple[str, str]:
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    texts = []
    for candidate in candidates if isinstance(candidates, list) else []:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        for part in parts if isinstance(parts, list) else []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                texts.append(part["text"])
    feedback = payload.get("promptFeedback") if isinstance(payload, dict) else None
    reason = feedback.get("blockReason") if isinstance(feedback, dict) else ""
    return "".join(texts), str(reason or "")


def _transcribe_google_stream(
    request: SpeechRequest,
    audio: bytes,
    timeout: float,
    prompt: str,
    generation_config: dict,
    *,
    on_connection=None,
    on_partial=None,
) -> str:
    url = _google_endpoint(request.base_url, request.model, stream=True)
    http_request = urllib.request.Request(
        url,
        data=_google_body(prompt, audio, generation_config),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": f"Skynet/{__version__}",
            "x-goog-api-key": request.api_key,
        },
    )
    with _open_stream_response(
            http_request, request, timeout,
            on_connection=on_connection) as response:
        content_type = _response_content_type(response)
        if "text/event-stream" not in content_type:
            raw = response.read(2 * 1024 * 1024)
            try:
                payload = json.loads(raw.decode("utf-8", "replace"))
            except json.JSONDecodeError as exc:
                raise SpeechError(
                    "The speech provider returned an unreadable response.") from exc
            text, reason = _google_payload_text(payload)
            text = text.strip()
            if not text:
                if reason:
                    raise SpeechError("The speech provider blocked this audio.")
                raise SpeechError("The speech provider returned no transcript.")
            if on_partial is not None:
                on_partial(text)
            return text
        accumulated = ""
        blocked_reason = ""
        for event in iter_sse(response):
            if event.strip() == "[DONE]":
                break
            try:
                payload = json.loads(event)
            except json.JSONDecodeError:
                continue
            chunks = payload if isinstance(payload, list) else [payload]
            for item in chunks:
                chunk, reason = _google_payload_text(item)
                if reason:
                    blocked_reason = reason
                if chunk:
                    accumulated += chunk
                    if on_partial is not None:
                        on_partial(accumulated)
        text = accumulated.strip()
        if not text:
            if blocked_reason:
                raise SpeechError("The speech provider blocked this audio.")
            raise SpeechError("The speech provider returned no transcript.")
        return text


_TRANSIENT_HTTP_STATUSES = frozenset({500, 502, 503, 504})
_TRANSIENT_RETRY_DELAY_SECONDS = 0.25


def _transient_retry_wait(cancel_event) -> bool:
    """Wait briefly before retrying a transient provider failure.

    Returns True when the request was cancelled during the wait.
    """
    if cancel_event is None:
        time.sleep(_TRANSIENT_RETRY_DELAY_SECONDS)
        return False
    return bool(cancel_event.wait(_TRANSIENT_RETRY_DELAY_SECONDS))


def _transcribe_google(
    request: SpeechRequest,
    audio: bytes,
    timeout: float,
    *,
    on_connection=None,
    on_partial=None,
    final: bool = True,
    context: str = "",
    cancel_event=None,
) -> str:
    prompt = speech_prompt(
        request.dynamic_correct, provider="google", context=context)
    url = _google_endpoint(request.base_url, request.model)
    generation_config = _google_generation_config(request.model, final=final)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": f"Skynet/{__version__}",
        "x-goog-api-key": request.api_key,
    }

    def send(config):
        http_request = urllib.request.Request(
            url,
            data=_google_body(prompt, audio, config),
            method="POST",
            headers=headers,
        )
        for attempt in range(2):
            try:
                return _open_json(
                    http_request, request, timeout,
                    on_connection=on_connection)
            except _SpeechHTTPError as exc:
                if (attempt == 0
                        and exc.status in _TRANSIENT_HTTP_STATUSES):
                    if _transient_retry_wait(cancel_event):
                        raise SpeechError(
                            "Speech transcription was cancelled.") from exc
                    continue
                raise

    if not final:
        try:
            return _transcribe_google_stream(
                request, audio, timeout, prompt, generation_config,
                on_connection=on_connection, on_partial=on_partial)
        except _SpeechHTTPError as exc:
            if exc.status == 400 and "thinkingConfig" in generation_config:
                generation_config = dict(generation_config)
                generation_config.pop("thinkingConfig", None)
                try:
                    return _transcribe_google_stream(
                        request, audio, timeout, prompt, generation_config,
                        on_connection=on_connection, on_partial=on_partial)
                except _SpeechHTTPError as fallback_exc:
                    if (fallback_exc.status not in (400, 404, 405)
                            and fallback_exc.status
                            not in _TRANSIENT_HTTP_STATUSES):
                        raise
            elif (exc.status not in (400, 404, 405)
                    and exc.status not in _TRANSIENT_HTTP_STATUSES):
                raise
            # Older compatible endpoints may not expose streamGenerateContent,
            # and transient stream failures can still succeed non-streaming.
    try:
        payload = send(generation_config)
    except _SpeechHTTPError as exc:
        if exc.status != 400 or "thinkingConfig" not in generation_config:
            raise
        fallback = dict(generation_config)
        fallback.pop("thinkingConfig", None)
        payload = send(fallback)
    text, reason = _google_payload_text(payload)
    text = text.strip()
    if not text:
        if reason:
            raise SpeechError("The speech provider blocked this audio.")
        raise SpeechError("The speech provider returned no transcript.")
    if on_partial is not None:
        on_partial(text)
    return text



def _openai_endpoint(base_url: str) -> str:
    base = str(base_url or "https://api.openai.com/v1").rstrip("/")
    return base + "/audio/transcriptions"


def _multipart(fields, audio: bytes) -> tuple[bytes, str]:
    boundary = "----SkynetSpeech" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields:
        if value is None or value == "":
            continue
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    chunks.append(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="speech.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n".encode("ascii")
    )
    chunks.append(audio)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), boundary


def _parse_openai_transcript(raw: bytes) -> str:
    try:
        payload = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        plain = raw.decode("utf-8", "replace").strip()
        if plain:
            return plain
        raise SpeechError("The speech provider returned no transcript.") from None
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise SpeechError("The speech provider returned no transcript.")
    return text.strip()


def _transcribe_openai(
    request: SpeechRequest,
    audio: bytes,
    timeout: float,
    *,
    on_connection=None,
    on_partial=None,
    final: bool = True,
    context: str = "",
) -> str:
    prompt = speech_prompt(
        request.dynamic_correct, provider="openai", context=context)
    streaming = (
        not final
        and str(request.model or "").strip().lower() != "whisper-1")
    fields = [
        ("model", request.model),
        ("response_format", "json"),
        ("prompt", prompt),
    ]
    if streaming:
        fields.append(("stream", "true"))
    body, boundary = _multipart(fields, audio)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Accept": "text/event-stream" if streaming else "application/json",
        "User-Agent": f"Skynet/{__version__}",
        "Authorization": "Bearer " + request.api_key,
    }
    url = _openai_endpoint(request.base_url)
    if streaming:
        http_request = urllib.request.Request(
            url, data=body, method="POST", headers=headers)
        try:
            with _open_stream_response(
                    http_request, request, timeout,
                    on_connection=on_connection) as response:
                content_type = _response_content_type(response)
                if "text/event-stream" not in content_type:
                    return _parse_openai_transcript(
                        response.read(2 * 1024 * 1024))
                accumulated = ""
                final_text = ""
                for event in iter_sse(response):
                    if event.strip() == "[DONE]":
                        break
                    try:
                        payload = json.loads(event)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    event_type = str(payload.get("type") or "")
                    if event_type == "transcript.text.delta":
                        delta = payload.get("delta")
                        if isinstance(delta, str) and delta:
                            accumulated += delta
                            if on_partial is not None:
                                on_partial(accumulated)
                    elif event_type == "transcript.text.done":
                        value = payload.get("text")
                        if isinstance(value, str) and value.strip():
                            final_text = value.strip()
                            if on_partial is not None:
                                on_partial(final_text)
                    elif event_type == "error":
                        raise SpeechError(
                            "The speech provider could not stream this transcript.")
                text = (final_text or accumulated).strip()
                if not text:
                    raise SpeechError(
                        "The speech provider returned no transcript.")
                return text
        except _SpeechHTTPError as exc:
            if exc.status not in (400, 404, 405):
                raise
            streaming = False
            headers["Accept"] = "application/json"
            fields = [field for field in fields if field[0] != "stream"]
            body, boundary = _multipart(fields, audio)
            headers["Content-Type"] = (
                f"multipart/form-data; boundary={boundary}")
    http_request = urllib.request.Request(
        url, data=body, method="POST", headers=headers)
    raw = _open_bytes(
        http_request, request, timeout, on_connection=on_connection)
    text = _parse_openai_transcript(raw)
    if on_partial is not None:
        on_partial(text)
    return text



def _transcribe_local(
    request: SpeechRequest,
    audio: bytes,
    status=None,
    progress=None,
    cancel_event=None,
    *,
    final: bool = True,
    context: str = "",
) -> str:
    model_name = str(request.local_model or "base")
    _hold_model_active(model_name)
    try:
        model = _local_model(
            request.local_model, status=status, progress=progress,
            cancel_event=cancel_event)
        def cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()
        if cancelled():
            return ""
        context_prompt = bounded_dictation_context(context)
        is_final = bool(final)
        options: dict[str, Any] = {
            # Live previews skip VAD/parameter processing per snapshot; the
            # final pass keeps it for accuracy.
            "vad_filter": is_final,
            "condition_on_previous_text": False,
            "without_timestamps": True,
            "initial_prompt": context_prompt or None,
        }
        if is_final:
            options["vad_parameters"] = {
                "min_silence_duration_ms": 500,
                "speech_pad_ms": 200,
            }
        else:
            # Live partial snapshots only need a fast, stable decode; the
            # final pass uses Whisper's normal beam search for accuracy.
            options["beam_size"] = 1
            options["best_of"] = 1
        try:
            decode_started = time.monotonic()
            with _LOCAL_DECODE_LOCK.guard(cancel_event):
                if cancelled():
                    return ""
                segments, info = model.transcribe(  # type: ignore[attr-defined]
                    _wav_to_float32(audio),
                    **options,
                )
                parts = []
                iterator = iter(segments)
                while not cancelled():
                    try:
                        segment = next(iterator)
                    except StopIteration:
                        break
                    segment_text = _confident_segment_text(segment)
                    if segment_text:
                        parts.append(segment_text)
            if speech_diagnostics_enabled():
                log_speech_event(
                    "local_decode",
                    started_at=decode_started,
                    audio_seconds=wav_duration(audio),
                    kind="final" if is_final else "live",
                )
            if cancelled():
                return ""
            text = " ".join(parts)
        except SpeechError:
            raise
        except Exception as exc:  # boundary: optional model runtime
            if cancelled():
                return ""
            log.debug("Local Whisper failed", exc_info=True)
            raise SpeechError(
                "Local Whisper could not transcribe this audio. Check the selected model."
            ) from exc
    finally:
        _release_model_active(model_name)
    if context_prompt and _is_prompt_echo(text, context_prompt):
        text = ""
    detected_language = str(getattr(info, "language", "") or "")
    cleaned = clean_transcript(
        text, remove_fillers=request.dynamic_correct,
        language=detected_language)
    if not cleaned:
        # A silent or partial live chunk is normal while the user starts
        # speaking. Treat it like the cloud providers' empty result so the
        # composer stays unchanged instead of showing an error toast.
        return ""
    return cleaned

