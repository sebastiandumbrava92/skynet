"""Google Live speech transport and worker."""

from __future__ import annotations

import base64
import json
import logging
import time
import urllib.parse
from queue import Empty
from typing import Any

from skynet.domain.speech import (
    GOOGLE_LIVE_AUDIO_CHUNK_BYTES,
    GOOGLE_LIVE_FINALIZE_TIMEOUT_SECONDS,
    GOOGLE_LIVE_MODEL,
    GOOGLE_LIVE_ROLLOVER_WAIT_SECONDS,
    GOOGLE_LIVE_SESSION_ROLLOVER_SECONDS,
    SpeechRequest,
    clean_transcript,
)

from .errors import SpeechError
from .live_base import (
    LiveSpeechWorkerBase,
    _websocket_connect,
    _websocket_origin,
    streaming_speech_available,
)

log = logging.getLogger(__name__)


def google_live_available() -> bool:
    return streaming_speech_available()



def _google_live_url(request: SpeechRequest) -> str:
    parsed = urllib.parse.urlsplit(
        str(request.base_url
            or "https://generativelanguage.googleapis.com/v1beta"))
    origin, _local = _websocket_origin(parsed, provider_label="Google")
    host = parsed.hostname or ""
    if host.endswith("generativelanguage.googleapis.com"):
        path = (
            "/ws/google.ai.generativelanguage.v1beta."
            "GenerativeService.BidiGenerateContent")
    else:
        base_path = parsed.path.rstrip("/")
        base_path = base_path.removesuffix("/openai")
        base_path = base_path.removesuffix("/v1beta")
        path = (
            base_path
            + "/ws/google.ai.generativelanguage.v1beta."
            "GenerativeService.BidiGenerateContent")
    return f"{origin}{path}"



def _connect_google_live(url: str, request: SpeechRequest, timeout: float):
    return _websocket_connect(
        url, request, timeout,
        additional_headers={"x-goog-api-key": request.api_key})



def _google_live_setup(request: SpeechRequest) -> dict:
    transcription = {
        "languageCodes": [],
        "mode": "VERBATIM",
    }
    return {
        "setup": {
            "model": f"models/{request.model or GOOGLE_LIVE_MODEL}",
            "generationConfig": {"responseModalities": ["TEXT"]},
            "inputAudioTranscription": transcription,
            "realtimeInputConfig": {
                "automaticActivityDetection": {
                    "silenceDurationMs": 600,
                    "prefixPaddingMs": 200,
                },
            },
        },
    }



class GoogleLiveSpeechWorker(LiveSpeechWorkerBase):
    """Stream microphone PCM to Google Live Transcription over WebSocket."""

    _provider_key = "google"
    _unavailable_message = (
        "Google live transcription requires the websockets package. "
        "Install the speech extra to use it.")
    _connect_error_message = (
        "Google live transcription could not connect.")
    _lost_error_message = (
        "Google live transcription connection was lost.")
    _debug_failure_message = "Google live transcription failed"
    _close_label = "Google"

    def _clean(self, text: str, state: dict) -> str:
        language = str(state.get("detected_language") or "")
        return clean_transcript(
            text,
            remove_fillers=self.request.dynamic_correct,
            language=language,
        )

    @staticmethod
    def _combined_text(state: dict) -> str:
        parts = list(state.get("finalized") or [])
        interim = str(state.get("interim") or "").strip()
        if interim:
            parts.append(interim)
        return " ".join(part for part in parts if part).strip()

    def _emit_partial(self, state: dict, last_emitted: list[str]) -> None:
        cleaned = self._clean(self._combined_text(state), state)
        self._emit_partial_cleaned(last_emitted, cleaned)

    def _handle_message(self, raw, state: dict, last_emitted: list[str]) -> bool:
        """Apply one Live API message; return True for a finalized transcript."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            payload = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        if "setupComplete" in payload or "setup_complete" in payload:
            state["setup_complete"] = True
            return False
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "")
            if "API key" in message or "PERMISSION" in message:
                raise SpeechError(
                    "The selected speech connection rejected its API key.")
            if "quota" in message.lower() or "rate" in message.lower():
                raise SpeechError(
                    "The speech provider rate limit was reached. Try again shortly.")
            raise SpeechError("Google live transcription failed.")
        server = payload.get("serverContent") or payload.get("server_content")
        if not isinstance(server, dict):
            return False
        if server.get("turnComplete") or server.get("turn_complete"):
            state["turn_complete"] = True
        finalized_event = False
        interim = server.get("interimInputTranscription")
        if interim is None:
            interim = server.get("interim_input_transcription")
        if isinstance(interim, dict):
            text = interim.get("text")
            if isinstance(text, str):
                state["interim"] = text
                self._emit_partial(state, last_emitted)
        final = server.get("inputTranscription")
        if final is None:
            final = server.get("input_transcription")
        if isinstance(final, dict):
            text = final.get("text")
            if isinstance(text, str):
                text = text.strip()
                finalized = state["finalized"]
                if text and (not finalized or finalized[-1] != text):
                    finalized.append(text)
                state["interim"] = ""
                self._emit_partial(state, last_emitted)
                finalized_event = bool(text)
            language = (
                final.get("languageCode") or final.get("language_code"))
            if isinstance(language, str) and language.strip():
                state["detected_language"] = language.strip()
        return finalized_event

    @staticmethod
    def _send_audio(connection, pcm: bytes) -> None:
        if not pcm:
            return
        message = {
            "realtimeInput": {
                "audio": {
                    "data": base64.b64encode(pcm).decode("ascii"),
                    "mimeType": "audio/pcm;rate=16000",
                },
            },
        }
        connection.send(json.dumps(message, separators=(",", ":")))

    def _send_stream_end(self, connection) -> None:
        connection.send(json.dumps(
            {"realtimeInput": {"audioStreamEnd": True}},
            separators=(",", ":")))

    def _flush_pending(self, connection, pending: bytearray) -> None:
        if pending:
            self._send_audio(connection, bytes(pending))
            pending.clear()

    def _drain_pending(self, pending_audio: bytearray) -> None:
        while True:
            try:
                pending_audio.extend(self._audio.get_nowait())
            except Empty:
                break

    def _send_google_chunks(
            self, connection, pending_audio: bytearray) -> None:
        while len(pending_audio) >= GOOGLE_LIVE_AUDIO_CHUNK_BYTES:
            chunk = bytes(
                pending_audio[:GOOGLE_LIVE_AUDIO_CHUNK_BYTES])
            del pending_audio[:GOOGLE_LIVE_AUDIO_CHUNK_BYTES]
            self._send_audio(connection, chunk)

    def _start_google_ending(
            self, connection, pending_audio: bytearray,
            now: float) -> tuple[bool, float]:
        self._drain_pending(pending_audio)
        self._flush_pending(connection, pending_audio)
        try:
            self._send_stream_end(connection)
        except Exception:  # boundary: closing transport
            log.debug("Could not send Google stream end", exc_info=True)
        rollover = not self._finish_event.is_set()
        wait = (
            GOOGLE_LIVE_ROLLOVER_WAIT_SECONDS if rollover
            else GOOGLE_LIVE_FINALIZE_TIMEOUT_SECONDS)
        if rollover:
            self.signals.status.emit(
                self.session_id, "Refreshing live transcription session…")
        return rollover, now + wait

    def _receive_google_message(
            self, connection, state: dict[str, Any],
            last_emitted: list[str], session_ending: bool) -> bool:
        try:
            raw = connection.recv(
                timeout=0.2 if session_ending else 0.05)
        except TimeoutError:
            return False
        if raw is None:
            return False
        finalized = self._handle_message(raw, state, last_emitted)
        if finalized:
            state["final_seen"] = True
            state.pop("final_deadline", None)
        return bool(session_ending and state.get("turn_complete"))

    def _google_session_loop(
            self, connection, state: dict[str, Any],
            last_emitted: list[str], pending_audio: bytearray,
    ) -> tuple[bool, bool]:
        state["setup_complete"] = False
        connection.send(json.dumps(
            _google_live_setup(self.request),
            separators=(",", ":")))
        started_at = time.monotonic()
        setup_deadline = started_at + max(
            1.0, min(float(self.timeout or 10.0), 5.0))
        session_ending = False
        rollover = False
        ending_at = 0.0
        while not self._cancel_event.is_set():
            now = time.monotonic()
            if not state.get("setup_complete"):
                # The Live API requires waiting for setupComplete before
                # realtimeInput frames; keep early audio queued in the meantime.
                if now >= setup_deadline:
                    raise SpeechError(
                        "Google live transcription did not start in time.")
                self._receive_google_message(
                    connection, state, last_emitted, False)
                continue
            if not session_ending and (
                    self._finish_event.is_set()
                    or now - started_at
                    >= GOOGLE_LIVE_SESSION_ROLLOVER_SECONDS):
                state.pop("turn_complete", None)
                state.pop("final_seen", None)
                state.pop("final_deadline", None)
                rollover, ending_at = self._start_google_ending(
                    connection, pending_audio, now)
                session_ending = True
            if not session_ending:
                self._drain_pending(pending_audio)
                self._send_google_chunks(connection, pending_audio)
            if self._receive_google_message(
                    connection, state, last_emitted, session_ending):
                return True, rollover
            if session_ending:
                now = time.monotonic()
                if state.get("final_seen"):
                    deadline = state.setdefault(
                        "final_deadline", now + 0.2)
                    if now >= deadline:
                        return True, rollover
                if now >= ending_at:
                    return True, rollover
        return False, rollover

    def _handle_google_session_complete(
            self, state: dict[str, Any]) -> bool:
        if self._finish_event.is_set():
            return True
        # Rollover: preserve unfinalized text and reconnect.
        if state["interim"].strip():
            state["finalized"].append(state["interim"].strip())
            state["interim"] = ""
        return False

    def _session_result(
            self, connection, state: dict[str, Any],
            last_emitted: list[str], pending_audio: bytearray):
        session_complete, rollover = self._google_session_loop(
            connection, state, last_emitted, pending_audio)
        if session_complete:
            if self._handle_google_session_complete(state):
                return "finished", False
            return "continue", True
        if self._cancel_event.is_set():
            return "stop", False
        if rollover:
            return "continue", False
        if self._finish_event.is_set():
            return "finished", False
        return "stop", False

    def run(self) -> None:
        state: dict[str, Any] = {
            "finalized": [],
            "interim": "",
            "detected_language": "",
            "setup_complete": False,
        }
        pending_audio = bytearray()
        self._run_reconnecting_live(
            availability_check=google_live_available,
            url_factory=lambda: _google_live_url(self.request),
            connect=_connect_google_live,
            state=state,
            run_session=lambda connection, current_state, last_emitted: (
                self._session_result(
                    connection, current_state, last_emitted, pending_audio)),
            final_text=lambda current_state: self._clean(
                self._combined_text(current_state), current_state),
        )
