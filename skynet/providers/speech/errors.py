"""Speech errors and user-facing error text."""

from __future__ import annotations


class SpeechError(RuntimeError):
    """A user-facing speech failure with no audio or credential payload."""


class _SpeechHTTPError(SpeechError):
    """SpeechError carrying the HTTP status for bounded fallback decisions."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = int(status)


class WhisperPrepareCancelled(Exception):
    """A local Whisper download or preparation was interrupted by the user."""



def _http_error_message(status: int) -> str:
    if status in (401, 403):
        return "The selected speech connection rejected its API key."
    if status == 429:
        return "The speech provider rate limit was reached. Try again shortly."
    if status == 413:
        return "The utterance is too long for the speech provider."
    if status == 404:
        return "The selected speech model or endpoint was not found."
    if status >= 500:
        return "The speech provider is temporarily unavailable."
    return "The speech provider rejected the request."


def _friendly_error(exc: Exception) -> str:
    if isinstance(exc, SpeechError):
        return str(exc)
    return "Speech transcription failed."
