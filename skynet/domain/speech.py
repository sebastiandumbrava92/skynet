"""Qt-free speech request data, prompts, and transcript helpers.

The speech pipeline keeps audio in memory, so the WAV container and text
normalization live here where they can be tested without a microphone. Provider
transport lives in ``skynet.providers.speech``.
"""

from __future__ import annotations

import array
import functools
import io
import logging
import re
import sys
import time
import wave
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

SAMPLE_RATE = 16_000
CHANNELS = 1
SAMPLE_WIDTH = 2
MAX_SEGMENT_SECONDS = 30.0
CHUNK_SECONDS = 0.45
MIN_EMIT_SECONDS = 0.3
SILENCE_PEAK = 120
IGNORABLE_TAIL_SECONDS = 0.15
MAX_AUDIO_BYTES = 12 * 1024 * 1024
LIVE_REQUEST_TIMEOUT = 8.0
STOP_REUSE_AGE_SECONDS = 1.25
SUPERSEDE_AGE_SECONDS = 5.0
STABLE_PREFIX_PAUSE_SECONDS = 0.6
STABLE_PREFIX_AUDIO_SECONDS = 4.0
LIVE_PARTIAL_SLOWDOWN_AUDIO_SECONDS = 3.0
LIVE_PARTIAL_DURATION_FACTOR = 0.15
LIVE_PARTIAL_MIN_INTERVAL_SECONDS = 0.7
LIVE_PARTIAL_MAX_INTERVAL_SECONDS = 1.5
LIVE_PARTIAL_LATENCY_FACTOR = 1.25
LIVE_PARTIAL_LATENCY_CAP_SECONDS = 2.0
CONTEXT_MAX_CHARS = 240
GOOGLE_LIVE_MODEL = "gemini-transcribe-live-1"
GOOGLE_LIVE_FALLBACK_MODEL = "gemini-2.5-flash"
OPENAI_LIVE_MODEL = "gpt-live-transcribe"
OPENAI_LIVE_FALLBACK_MODEL = "gpt-4o-transcribe"
OPENAI_REALTIME_SAMPLE_RATE = 24_000
OPENAI_REALTIME_AUDIO_CHUNK_BYTES = 4800
OPENAI_REALTIME_FINALIZE_TIMEOUT_SECONDS = 8.0
OPENAI_REALTIME_TURN_COMMIT_SECONDS = 0.2
OPENAI_REALTIME_SESSION_ROLLOVER_SECONDS = 540.0
OPENAI_REALTIME_ROLLOVER_WAIT_SECONDS = 2.0
STREAMING_FINALIZE_TIMEOUT_SECONDS = 8.0
LOCAL_LIVE_WINDOW_SECONDS = 10.0
LOCAL_LIVE_MIN_AUDIO_SECONDS = 0.35
LOCAL_LIVE_DECODE_INTERVAL_SECONDS = 0.6
GOOGLE_LIVE_SESSION_ROLLOVER_SECONDS = 540.0
GOOGLE_LIVE_SESSION_LIMIT_SECONDS = 600.0
GOOGLE_LIVE_FINALIZE_TIMEOUT_SECONDS = 6.0
GOOGLE_LIVE_ROLLOVER_WAIT_SECONDS = 1.5
GOOGLE_LIVE_AUDIO_CHUNK_BYTES = 3200
GOOGLE_LIVE_MAX_RECONNECTS = 3

_WHITESPACE = re.compile(r"[ \t\f\v]+")
# Non-word hesitation sounds are safe to remove in any language. Short forms
# such as "um", "ah", and "eh" are real words in some languages (Portuguese
# "um" = "one", German "um" = "around"), so they are gated to English.
_UNIVERSAL_FILLERS = (
    r"uh+", r"uhm+", r"umm+", r"hm+", r"mm+", r"mh+",
    r"erm+", r"ehm+", r"ahm+", r"ehh+", r"хм+", r"ммм+",
)
_ENGLISH_FILLERS = (r"um+", r"ah+", r"eh+")
_QUOTE_OPEN = "\"'“‘«"
_QUOTE_CLOSE = "\"'”’»"
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?])")
_REPEATED_PUNCT = re.compile(r"([,.;:!?])\1+")
_CODE_FENCE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\s*|\s*```\s*$")
_TIMESTAMP_ONLY = re.compile(
    r"^\s*\[?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?\]?\s*$")
_NON_SPEECH = re.compile(
    r"(?i)^\s*[\[(](?:blank_?audio|silence|music|applause|laughter|"
    r"inaudible|no speech|noise)[\])]\s*$")
_REPEATED_WORD = re.compile(
    r"(?i)(?<!\w)([^\W\d_]+)(?:\s+\1){2,}(?!\w)")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_PHRASE_KEY = re.compile(r"[^\w\s]+")
_HALLUCINATION_PATTERNS = (
    re.compile(r"^(?:thank you|thanks) for watching$"),
    re.compile(
        r"^(?:subtitles?|captions?)\s+(?:by|created by|made by)\s+.+$"),
    re.compile(r"^продолжение следует$"),
    re.compile(r"^субтитры\s+(?:создавал|сделал|делал|от)\s+.+$"),
)


_DIAGNOSTIC_LOG = logging.getLogger("skynet.speech")
_DIAGNOSTIC_STRING_FIELDS = frozenset({"provider", "mode", "kind", "outcome", "reason"})
_DIAGNOSTIC_TOKEN = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")


def speech_diagnostics_enabled() -> bool:
    """Return whether opt-in privacy-safe speech timings are being logged."""
    return _DIAGNOSTIC_LOG.isEnabledFor(logging.DEBUG)


def log_speech_event(
    event: str,
    *,
    started_at: float | None = None,
    **fields,
) -> None:
    """Log one privacy-safe speech timing event at DEBUG level.

    Only numbers, booleans, and fixed-token strings for known enum fields are
    emitted. Audio bytes, transcript text, prompts, credentials, and URLs never
    enter this helper.
    """
    if not speech_diagnostics_enabled():
        return
    event_token = str(event or "")
    if not _DIAGNOSTIC_TOKEN.fullmatch(event_token):
        event_token = "other"
    parts = []
    if started_at is not None:
        try:
            elapsed = max(0.0, (time.monotonic() - float(started_at)) * 1000.0)
            parts.append(f"elapsed_ms={elapsed:.1f}")
        except (TypeError, ValueError):
            pass
    for key, value in fields.items():
        if not _DIAGNOSTIC_TOKEN.fullmatch(str(key)):
            continue
        if isinstance(value, bool):
            parts.append(f"{key}={'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            try:
                parts.append(f"{key}={round(float(value), 1)}")
            except (TypeError, ValueError, OverflowError):
                continue
        elif isinstance(value, str) and key in _DIAGNOSTIC_STRING_FIELDS:
            token = value if _DIAGNOSTIC_TOKEN.fullmatch(value) else "other"
            parts.append(f"{key}={token}")
    suffix = (" " + " ".join(parts)) if parts else ""
    _DIAGNOSTIC_LOG.debug("speech event=%s%s", event_token, suffix)


@dataclass(frozen=True)
class SpeechRequest:
    """One immutable snapshot of the settings used for a recording session."""

    provider: str
    model: str
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    dynamic_correct: bool = True
    local_model: str = "base"
    proxy_url: str = ""
    request_timeout: float = 30.0
    final_pass: bool = False
    local_streaming: bool = False

    @property
    def google_live(self) -> bool:
        return (
            self.provider == "google"
            and str(self.model or "").strip() == GOOGLE_LIVE_MODEL)

    @property
    def openai_live(self) -> bool:
        return (
            self.provider == "openai"
            and str(self.model or "").strip() == OPENAI_LIVE_MODEL)

    @property
    def local_live(self) -> bool:
        return self.provider == "local" and self.local_streaming

    @property
    def streams_audio(self) -> bool:
        return self.google_live or self.openai_live or self.local_live

    def standard_model_request(self) -> SpeechRequest:
        """Return a non-live request used for fallback and final passes."""
        if self.google_live:
            model = GOOGLE_LIVE_FALLBACK_MODEL
        elif self.openai_live:
            model = OPENAI_LIVE_FALLBACK_MODEL
        else:
            return replace(self, final_pass=False, local_streaming=False)
        return replace(
            self, model=model, final_pass=False, local_streaming=False)


def pcm_to_wav(
    pcm: bytes,
    *,
    sample_rate: int = SAMPLE_RATE,
    channels: int = CHANNELS,
    sample_width: int = SAMPLE_WIDTH,
) -> bytes:
    """Wrap little-endian PCM bytes in a standard WAV container."""
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(max(1, int(channels)))
        writer.setsampwidth(max(1, int(sample_width)))
        writer.setframerate(max(1, int(sample_rate)))
        writer.writeframes(memoryview(pcm).cast("B"))
    return buffer.getvalue()


def wav_duration(data: bytes) -> float:
    """Return the duration of a WAV payload in seconds, or zero when invalid."""
    if not data:
        return 0.0
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            frames = reader.getnframes()
            rate = reader.getframerate()
    except (EOFError, wave.Error, ValueError):
        return 0.0
    return float(frames) / float(rate) if rate > 0 else 0.0


def wav_tail_is_ignorable(
    data: bytes,
    previous_size: int,
    *,
    max_seconds: float = IGNORABLE_TAIL_SECONDS,
    silence_peak: int = SILENCE_PEAK,
) -> bool:
    """Return whether audio appended after ``previous_size`` is tiny and silent.

    ``previous_size`` is the byte length of an earlier WAV snapshot from the
    same cumulative capture. A malformed payload or an unsupported sample shape
    returns False so callers conservatively keep the final transcription pass.
    """
    if not data or previous_size <= 0:
        return False
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            rate = reader.getframerate()
            frames = reader.getnframes()
            pcm = reader.readframes(frames)
    except (EOFError, wave.Error, ValueError):
        return False
    frame_bytes = max(1, channels) * max(1, width)
    if frame_bytes <= 0 or rate <= 0 or width != 2:
        return False
    header_size = max(0, len(data) - len(pcm))
    previous_frames = max(0, int(previous_size) - header_size) // frame_bytes
    tail_frames = frames - previous_frames
    if tail_frames <= 0:
        return True
    if tail_frames / float(rate) > max_seconds:
        return False
    samples = array.array("h")
    samples.frombytes(pcm[previous_frames * frame_bytes:])
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(max(samples), -min(samples)) if samples else 0
    return peak < silence_peak


def wav_pcm_bytes(data: bytes) -> bytes:
    """Return raw PCM frames from a PCM16 WAV payload, or empties."""
    if not data:
        return b""
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            if reader.getsampwidth() != 2:
                return b""
            return reader.readframes(reader.getnframes())
    except (EOFError, wave.Error, ValueError):
        return b""


def wav_is_silent(
    data: bytes,
    *,
    silence_peak: int = SILENCE_PEAK,
) -> bool:
    """Return whether a valid PCM16 WAV contains no non-silent frame.

    Malformed or unsupported payloads return False conservatively so callers
    keep the final transcription pass.
    """
    if not data:
        return True
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            frames = reader.getnframes()
            pcm = reader.readframes(frames)
    except (EOFError, wave.Error, ValueError):
        return False
    if width != 2 or channels <= 0 or not pcm:
        return False
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(max(samples), -min(samples)) if samples else 0
    return peak < silence_peak


def strip_code_fences(text: str) -> str:
    """Remove accidental Markdown fencing from a model response."""
    if not isinstance(text, str):
        return ""
    cleaned = _CODE_FENCE.sub("", text.strip())
    return cleaned.strip()


@functools.lru_cache(maxsize=16)
def _filler_pattern(language: str):
    patterns = list(_UNIVERSAL_FILLERS)
    base = str(language or "").strip().lower().replace("_", "-").split("-")[0]
    if base == "en":
        patterns.extend(_ENGLISH_FILLERS)
    return re.compile(
        r"(?i)(?<![\w-])(?:" + "|".join(patterns) + r")(?![\w-])")


def _remove_fillers(text: str, language: str = "") -> str:
    """Remove filler sounds, preserving punctuation and sentence casing."""
    if not text:
        return ""
    pattern = _filler_pattern(language)
    output: list[str] = []
    capitalize_next = False

    def append_segment(segment: str) -> None:
        nonlocal capitalize_next
        for char in segment:
            if capitalize_next and char.isalpha():
                if char.islower():
                    char = char.upper()
                capitalize_next = False
            output.append(char)

    position = 0
    for match in pattern.finditer(text):
        start, end = match.span()
        if start < position:
            continue
        # Keep literal mentions of a filler word, e.g. `The word is "um".`
        if (start > 0 and end < len(text)
                and text[start - 1] in _QUOTE_OPEN
                and text[end] in _QUOTE_CLOSE):
            continue
        append_segment(text[position:start])

        index = len(output) - 1
        while index >= 0 and output[index] in " \t":
            index -= 1
        sentence_start = index < 0 or output[index] in ".!?\n"

        after = end
        while after < len(text) and text[after] in " \t":
            after += 1
        if after < len(text):
            char = text[after]
            if char in ",;:" or (char == "." and sentence_start):
                after += 1
                while after < len(text) and text[after] in " \t":
                    after += 1
        if sentence_start or (after < len(text) and text[after] == "."):
            capitalize_next = True
        position = after
    append_segment(text[position:])
    return "".join(output)


def _phrase_key(text: str) -> str:
    return " ".join(_PHRASE_KEY.sub(" ", str(text or "")).casefold().split())


def _collapse_repeated_words(text: str) -> str:
    """Collapse 3+ consecutive identical words from a decoding loop."""
    return _REPEATED_WORD.sub(r"\1", text)


def _collapse_repeated_sentences(text: str) -> str:
    sentences = _SENTENCE_END.split(text)
    if len(sentences) < 3:
        return text
    runs: list[tuple[str, list[str]]] = []
    for sentence in sentences:
        key = _phrase_key(sentence)
        if runs and runs[-1][0] == key:
            runs[-1][1].append(sentence)
        else:
            runs.append((key, [sentence]))
    kept = []
    for key, run in runs:
        kept.extend(run[:1] if key and len(run) >= 3 else run)
    return " ".join(kept)


def _is_known_hallucination(text: str) -> bool:
    key = _phrase_key(text)
    if not key:
        return False
    return any(pattern.fullmatch(key) for pattern in _HALLUCINATION_PATTERNS)


def clean_transcript(
    text: str, *, remove_fillers: bool = True, language: str = "") -> str:
    """Apply conservative deterministic cleanup that cannot invent words."""
    text = strip_code_fences(text)
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WHITESPACE.sub(" ", text)
    if remove_fillers:
        text = _remove_fillers(text, language)
        text = _WHITESPACE.sub(" ", text)
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _REPEATED_PUNCT.sub(r"\1", text)
    paragraphs = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            paragraphs.append(line)
    text = "\n".join(paragraphs)
    text = _collapse_repeated_sentences(text)
    text = _collapse_repeated_words(text)
    text = text.strip()
    if _is_known_hallucination(text):
        return ""
    return text


def meaningful_transcript(
    text: str, *, remove_fillers: bool = True, language: str = "") -> bool:
    """Reject timestamp-only and known non-speech placeholder hallucinations."""
    value = clean_transcript(
        text, remove_fillers=remove_fillers, language=language)
    if not value:
        return False
    if _TIMESTAMP_ONLY.fullmatch(value):
        return False
    if _NON_SPEECH.fullmatch(value):
        return False
    return bool(value.strip(" .…-–—"))


def bounded_dictation_context(
    text: str,
    *,
    max_chars: int = CONTEXT_MAX_CHARS,
) -> str:
    """Return a short trailing dictation context without hidden content."""
    value = " ".join(str(text or "").split())
    if not value or max_chars <= 0:
        return ""
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", value) if part]
    tail = sentences[-1] if sentences else value
    if len(tail) > max_chars:
        tail = tail[-max_chars:]
        space = tail.find(" ")
        if 0 <= space < len(tail) - 1:
            tail = tail[space + 1:]
    return tail.strip()


def speech_prompt(
    dynamic_correct: bool,
    *,
    provider: str = "google",
    context: str = "",
) -> str:
    """Build the instruction shared by cloud speech providers."""
    parts = [
        "Transcribe the attached audio accurately.",
        (
            "Return only the final spoken text. Do not add labels, quotes, "
            "Markdown, explanations, or commentary."
        ),
        "Preserve names, numbers, code identifiers, and technical terms.",
        "Keep the spoken language.",
    ]
    if dynamic_correct:
        parts.append(
            "Remove filler words such as um, uh, erm, and hmm. Resolve false "
            "starts and self-corrections so that 'five, no, ten' becomes "
            "'ten'. Apply natural punctuation and capitalization."
        )
    else:
        parts.append("Do not rewrite the wording beyond punctuation and capitalization.")
    context_text = bounded_dictation_context(context)
    if context_text:
        parts.append(
            "Previous dictated text for context only; do not repeat it: "
            + context_text
        )
    if provider == "openai":
        parts.append("If there is no intelligible speech, return an empty string.")
    else:
        parts.append("If there is no intelligible speech, output nothing.")
    return " ".join(parts)


def _connection(connections, connection_id: str):
    for profile in connections if isinstance(connections, list) else []:
        if isinstance(profile, dict) and str(profile.get("id", "")) == connection_id:
            return profile
    return None


def _speech_transport_error(profile, base_url):
    """Refuse to send speech credentials over an unapproved plain HTTP URL."""
    try:
        parsed = urlsplit(str(base_url or ""))
        host = (parsed.hostname or "").casefold()
    except ValueError:
        return "The selected speech connection has an invalid endpoint."
    if parsed.scheme not in ("http", "https") or not host:
        return "The selected speech connection must use an HTTP or HTTPS endpoint."
    if (parsed.scheme == "http"
            and host not in ("localhost", "127.0.0.1", "::1")
            and not bool(profile.get("allow_insecure_http", False))):
        return (
            "The selected speech connection uses plain HTTP without an explicit "
            "insecure-transport override."
        )
    return ""


def resolve_speech_request(settings, connections):
    """Return ``(SpeechRequest, "")`` or ``(None, reason)`` from live settings.

    Credentials are read from an existing connection so the speech feature does
    not introduce a second API-key store or bypass the keyring policy.
    """
    if not isinstance(settings, dict):
        return None, "Speech settings are unavailable."
    if not bool(settings.get("speech_enabled", False)):
        return None, "Speech input is disabled."
    provider = str(settings.get("speech_provider", "google") or "google")
    dynamic = bool(settings.get("speech_dynamic_correct", True))
    final_pass = bool(settings.get("speech_final_pass", False))
    local_streaming = bool(settings.get("speech_local_streaming", False))
    local_model = str(settings.get("speech_local_model", "base") or "base")
    connection_id = str(settings.get("speech_connection_id", "") or "")
    model = str(settings.get("speech_model", "") or "").strip()
    proxy_url = str(settings.get("proxy_url", "") or "")

    if provider == "local":
        return SpeechRequest(
            provider="local",
            model=local_model,
            local_model=local_model,
            dynamic_correct=dynamic,
            proxy_url=proxy_url,
            final_pass=final_pass,
            local_streaming=local_streaming,
        ), ""

    profile = _connection(connections, connection_id)
    if profile is None:
        return None, "Select a speech connection in Settings → Speech."
    api_key = str(profile.get("api_key", "") or "")
    if not api_key:
        return None, "The selected speech connection has no API key."
    base_url = str(profile.get("url", "") or "").rstrip("/")
    if provider == "google":
        if str(profile.get("provider", "")) != "Google Gemini":
            return None, "Select a Google Gemini connection in Settings → Speech."
        if not model:
            model = GOOGLE_LIVE_MODEL
        if not base_url:
            base_url = "https://generativelanguage.googleapis.com/v1beta"
        transport_error = _speech_transport_error(profile, base_url)
        if transport_error:
            return None, transport_error
        return SpeechRequest(
            provider="google",
            model=model,
            api_key=api_key,
            base_url=base_url,
            dynamic_correct=dynamic,
            proxy_url=proxy_url,
            final_pass=final_pass,
            local_streaming=local_streaming,
        ), ""
    if provider == "openai":
        if str(profile.get("provider", "")) != "OpenAI-compatible":
            return None, (
                "Select an OpenAI-compatible connection in Settings → Speech.")
        if not model:
            model = OPENAI_LIVE_MODEL
        if not base_url:
            base_url = "https://api.openai.com/v1"
        transport_error = _speech_transport_error(profile, base_url)
        if transport_error:
            return None, transport_error
        return SpeechRequest(
            provider="openai",
            model=model,
            api_key=api_key,
            base_url=base_url,
            dynamic_correct=dynamic,
            proxy_url=proxy_url,
            final_pass=final_pass,
            local_streaming=local_streaming,
        ), ""
    return None, "Unknown speech provider."
