"""OpenAI Realtime speech transport and worker."""

from __future__ import annotations

import array
import base64
import json
import logging
import sys
import time
import urllib.parse
from queue import Empty
from threading import Event
from typing import Any

from skynet.domain.speech import (
    OPENAI_LIVE_MODEL,
    OPENAI_REALTIME_AUDIO_CHUNK_BYTES,
    OPENAI_REALTIME_FINALIZE_TIMEOUT_SECONDS,
    OPENAI_REALTIME_ROLLOVER_WAIT_SECONDS,
    OPENAI_REALTIME_SAMPLE_RATE,
    OPENAI_REALTIME_SESSION_ROLLOVER_SECONDS,
    SAMPLE_RATE,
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


def openai_live_available() -> bool:
    return streaming_speech_available()



def _openai_realtime_url(request: SpeechRequest) -> str:
    parsed = urllib.parse.urlsplit(
        str(request.base_url or "https://api.openai.com/v1"))
    origin, _local = _websocket_origin(parsed, provider_label="OpenAI")
    base_path = parsed.path.rstrip("/")
    if not base_path:
        base_path = "/v1"
    path = base_path + "/realtime"
    query_parts = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query_parts = [
        (key, value) for key, value in query_parts if key != "intent"]
    query_parts.append(("intent", "transcription"))
    return f"{origin}{path}?{urllib.parse.urlencode(query_parts)}"



def _connect_openai_realtime(url: str, request: SpeechRequest, timeout: float):
    return _websocket_connect(
        url, request, timeout,
        additional_headers={"Authorization": f"Bearer {request.api_key}"})



class _PCM16Resampler:
    """Stateful linear PCM16 resampler for 16kHz -> 24kHz Realtime audio."""

    def __init__(self, source_rate: int = SAMPLE_RATE,
                 target_rate: int = OPENAI_REALTIME_SAMPLE_RATE):
        self._step = float(source_rate) / float(max(1, target_rate))
        self._pending = array.array("h")
        self._position = 0.0

    def process(self, pcm: bytes) -> bytes:
        if not pcm:
            return b""
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if not pcm:
            return b""
        samples = array.array("h")
        samples.frombytes(pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        self._pending.extend(samples)
        pending = self._pending
        output = array.array("h")
        position = self._position
        while position + 1.0 < float(len(pending)):
            index = int(position)
            fraction = position - index
            value = (
                pending[index]
                + (pending[index + 1] - pending[index]) * fraction)
            output.append(max(-32768, min(32767, round(value))))
            position += self._step
        drop = int(position)
        if drop > 0:
            del pending[:drop]
            position -= drop
        self._position = position
        if sys.byteorder != "little":
            output.byteswap()
        return output.tobytes()



def _openai_realtime_setup(request: SpeechRequest) -> dict:
    transcription = {
        "model": str(request.model or OPENAI_LIVE_MODEL),
    }
    return {
        "type": "session.update",
        "session": {
            "type": "transcription",
            "audio": {
                "input": {
                    "format": {
                        "type": "audio/pcm",
                        "rate": OPENAI_REALTIME_SAMPLE_RATE,
                    },
                    "transcription": transcription,
                    "turn_detection": None,
                },
            },
        },
    }



class OpenAILiveSpeechWorker(LiveSpeechWorkerBase):
    """Stream microphone PCM to OpenAI Realtime transcription over WebSocket."""

    _provider_key = "openai"
    _unavailable_message = (
        "OpenAI realtime transcription requires the websockets package. "
        "Install the speech extra to use it.")
    _connect_error_message = (
        "OpenAI realtime transcription could not connect.")
    _lost_error_message = (
        "OpenAI realtime transcription connection was lost.")
    _debug_failure_message = "OpenAI realtime transcription failed"
    _close_label = "OpenAI"

    def __init__(
        self,
        request: SpeechRequest,
        session_id: str = "",
        *,
        timeout: float | None = None,
    ):
        super().__init__(request, session_id, timeout=timeout)
        self._commit_event = Event()

    def commit_audio(self) -> None:
        if self._cancel_event.is_set() or self._finish_event.is_set():
            return
        self._commit_event.set()

    def _clean(self, text: str) -> str:
        return clean_transcript(
            text,
            remove_fillers=self.request.dynamic_correct,
        )

    @staticmethod
    def _combined_text(state: dict) -> str:
        parts = list(state.get("finalized") or [])
        active = str(state.get("active_item_id") or "")
        delta = str((state.get("deltas") or {}).get(active, "") or "").strip()
        if delta:
            parts.append(delta)
        return " ".join(part for part in parts if part).strip()

    def _emit_partial(self, state: dict, last_emitted: list[str]) -> None:
        cleaned = self._clean(self._combined_text(state))
        self._emit_partial_cleaned(last_emitted, cleaned)

    def _handle_event(
            self, payload: dict, state: dict, last_emitted: list[str]) -> None:
        event_type = str(payload.get("type") or "")
        if event_type == "error":
            error = payload.get("error") or {}
            code = str(error.get("code") or "").lower()
            message = str(error.get("message") or "").lower()
            if ("invalid_api_key" in code or "api key" in message
                    or "authentication" in code or "unauthorized" in message):
                raise SpeechError(
                    "The selected speech connection rejected its API key.")
            if ("rate_limit" in code or "quota" in code
                    or "rate limit" in message or "quota" in message):
                raise SpeechError(
                    "The speech provider rate limit was reached. Try again shortly.")
            raise SpeechError("OpenAI realtime transcription failed.")
        if event_type == "input_audio_buffer.committed":
            item_id = str(payload.get("item_id") or "")
            state["pending_commit_acks"] = max(
                0, int(state.get("pending_commit_acks") or 0) - 1)
            if item_id:
                if item_id not in state["completed"]:
                    state["outstanding"].add(item_id)
                if not state["active_item_id"]:
                    state["active_item_id"] = item_id
                self._emit_partial(state, last_emitted)
            return
        if event_type == "conversation.item.input_audio_transcription.delta":
            item_id = str(payload.get("item_id") or "")
            delta = payload.get("delta")
            if not item_id or not isinstance(delta, str):
                return
            state["deltas"][item_id] = state["deltas"].get(item_id, "") + delta
            if not state["active_item_id"]:
                state["active_item_id"] = item_id
            if state["active_item_id"] == item_id:
                self._emit_partial(state, last_emitted)
            return
        if event_type == "conversation.item.input_audio_transcription.completed":
            item_id = str(payload.get("item_id") or "")
            transcript = payload.get("transcript")
            state["outstanding"].discard(item_id)
            finalized_items = state.setdefault("finalized_items", set())
            already_finalized = bool(
                item_id and (item_id in state["completed"]
                             or item_id in finalized_items))
            if item_id:
                state["completed"].add(item_id)
            if isinstance(transcript, str) and not already_finalized:
                text = transcript.strip()
                if text:
                    state["finalized"].append(text)
                    if item_id:
                        finalized_items.add(item_id)
            state["deltas"].pop(item_id, None)
            if state["active_item_id"] == item_id:
                state["active_item_id"] = ""
                for other, delta in state["deltas"].items():
                    if other not in state["completed"] and str(delta).strip():
                        state["active_item_id"] = other
                        break
            self._emit_partial(state, last_emitted)
            return
        if event_type == "conversation.item.input_audio_transcription.failed":
            raise SpeechError(
                "The speech provider could not transcribe this audio.")

    @staticmethod
    def _send_audio_event(connection, pcm: bytes) -> None:
        if not pcm:
            return
        connection.send(json.dumps(
            {
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            },
            separators=(",", ":"),
        ))

    @staticmethod
    def _send_commit_event(connection) -> None:
        connection.send(json.dumps(
            {"type": "input_audio_buffer.commit"},
            separators=(",", ":"),
        ))

    def _drain_audio(self, pending_audio: bytearray, resampler) -> None:
        while True:
            try:
                chunk = self._audio.get_nowait()
            except Empty:
                break
            pending_audio.extend(resampler.process(chunk))

    def _flush_pending_audio(
            self, connection, pending_audio: bytearray,
            state: dict[str, Any]) -> None:
        if pending_audio:
            self._send_audio_event(connection, bytes(pending_audio))
            pending_audio.clear()
            state["has_uncommitted_audio"] = True

    def _commit_audio(self, connection, state: dict[str, Any]) -> None:
        if state["has_uncommitted_audio"]:
            self._send_commit_event(connection)
            state["pending_commit_acks"] += 1
            state["has_uncommitted_audio"] = False

    @staticmethod
    def _finalize_active_item(state: dict[str, Any]) -> None:
        active = state["active_item_id"]
        if (active and active not in state["completed"]
                and active not in state.setdefault("finalized_items", set())):
            delta = str(state["deltas"].get(active, "") or "").strip()
            if delta:
                state["finalized"].append(delta)
                state["finalized_items"].add(active)
        state["deltas"].clear()
        state["active_item_id"] = ""

    def _send_openai_chunks(
            self, connection, state: dict[str, Any],
            pending_audio: bytearray) -> None:
        while len(pending_audio) >= OPENAI_REALTIME_AUDIO_CHUNK_BYTES:
            chunk = bytes(
                pending_audio[:OPENAI_REALTIME_AUDIO_CHUNK_BYTES])
            del pending_audio[:OPENAI_REALTIME_AUDIO_CHUNK_BYTES]
            self._send_audio_event(connection, chunk)
            state["has_uncommitted_audio"] = True

    def _advance_openai_session(
            self, connection, state: dict[str, Any], pending_audio: bytearray,
            resampler, now: float, session_started_at: float,
    ) -> tuple[bool, bool]:
        if state["rollover_pending"]:
            if state["pending_commit_acks"] == 0 and not state["outstanding"]:
                return False, True
            if (now - state["rollover_sent_at"]
                    >= OPENAI_REALTIME_ROLLOVER_WAIT_SECONDS):
                self._finalize_active_item(state)
                return False, True
        elif (not self._finish_event.is_set()
              and now - session_started_at
              >= OPENAI_REALTIME_SESSION_ROLLOVER_SECONDS):
            self._drain_audio(pending_audio, resampler)
            self._flush_pending_audio(connection, pending_audio, state)
            self._commit_audio(connection, state)
            state["rollover_pending"] = True
            state["rollover_sent_at"] = now
            self.signals.status.emit(
                self.session_id, "Refreshing live transcription session…")
            if state["pending_commit_acks"] == 0 and not state["outstanding"]:
                return False, True
        self._send_openai_chunks(connection, state, pending_audio)
        if self._commit_event.is_set() and not self._finish_event.is_set():
            self._commit_event.clear()
            self._drain_audio(pending_audio, resampler)
            self._flush_pending_audio(connection, pending_audio, state)
            self._commit_audio(connection, state)
        if self._finish_event.is_set() and not state["rollover_pending"]:
            self._drain_audio(pending_audio, resampler)
            self._flush_pending_audio(connection, pending_audio, state)
            if state["has_uncommitted_audio"] and not state["finish_pending"]:
                self._commit_audio(connection, state)
            if not state["finish_pending"]:
                state["finish_pending"] = True
                state["finish_sent_at"] = now
            if state["pending_commit_acks"] == 0 and not state["outstanding"]:
                return True, False
            if (now - state["finish_sent_at"]
                    >= OPENAI_REALTIME_FINALIZE_TIMEOUT_SECONDS):
                return True, False
        return False, False

    def _receive_openai_event(
            self, connection, state: dict[str, Any],
            last_emitted: list[str]) -> None:
        try:
            raw = connection.recv(
                timeout=0.2 if (
                    state["finish_pending"]
                    or state["rollover_pending"]) else 0.05)
        except TimeoutError:
            return
        if raw is None:
            return
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            payload = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return
        if not isinstance(payload, dict):
            return
        event_type = str(payload.get("type") or "")
        if event_type == "session.created":
            if not state["update_sent"]:
                connection.send(json.dumps(
                    _openai_realtime_setup(self.request),
                    separators=(",", ":")))
                state["update_sent"] = True
        elif event_type == "session.updated":
            state["session_ready"] = True
        else:
            self._handle_event(payload, state, last_emitted)

    def _openai_session_loop(
            self, connection, state: dict[str, Any],
            last_emitted: list[str], pending_audio: bytearray,
            resampler) -> tuple[bool, bool]:
        finish_requested_at = 0.0
        session_started_at = time.monotonic()
        while not self._cancel_event.is_set():
            now = time.monotonic()
            if not state["rollover_pending"]:
                self._drain_audio(pending_audio, resampler)
            if self._finish_event.is_set() and not finish_requested_at:
                finish_requested_at = now
            if (finish_requested_at
                    and not state["rollover_pending"]
                    and now - finish_requested_at
                    >= OPENAI_REALTIME_FINALIZE_TIMEOUT_SECONDS):
                return True, False
            if state["session_ready"]:
                finished, rolled = self._advance_openai_session(
                    connection, state, pending_audio, resampler,
                    now, session_started_at)
                if finished or rolled:
                    return finished, rolled
            elif now - session_started_at >= 5.0:
                raise SpeechError(
                    "OpenAI Realtime session did not become ready in time.")
            self._receive_openai_event(connection, state, last_emitted)
        return False, False

    @staticmethod
    def _reset_session_state(state: dict[str, Any]) -> None:
        state.update({
            "pending_commit_acks": 0,
            "outstanding": set(),
            "completed": set(),
            "session_ready": False,
            "update_sent": False,
            "has_uncommitted_audio": False,
            "finish_pending": False,
            "finish_sent_at": 0.0,
            "rollover_pending": False,
            "rollover_sent_at": 0.0,
        })

    def _session_result(
            self, connection, state: dict[str, Any],
            last_emitted: list[str], pending_audio: bytearray,
            resampler):
        finished_ok, rollover_complete = self._openai_session_loop(
            connection, state, last_emitted, pending_audio, resampler)
        if finished_ok:
            return "finished", False
        if self._cancel_event.is_set():
            return "stop", False
        if rollover_complete:
            return "continue", False
        return "stop", False

    def run(self) -> None:
        state: dict[str, Any] = {
            "finalized": [],
            "deltas": {},
            "active_item_id": "",
            "pending_commit_acks": 0,
            "outstanding": set(),
            "completed": set(),
            "session_ready": False,
            "update_sent": False,
            "has_uncommitted_audio": False,
            "finish_pending": False,
            "finish_sent_at": 0.0,
            "rollover_pending": False,
            "rollover_sent_at": 0.0,
        }
        pending_audio = bytearray()
        resampler = _PCM16Resampler()
        self._run_reconnecting_live(
            availability_check=streaming_speech_available,
            url_factory=lambda: _openai_realtime_url(self.request),
            connect=_connect_openai_realtime,
            state=state,
            reset_state=self._reset_session_state,
            on_session_error=self._finalize_active_item,
            run_session=lambda connection, current_state, last_emitted: (
                self._session_result(
                    connection, current_state, last_emitted,
                    pending_audio, resampler)),
            final_text=lambda current_state: self._clean(
                self._combined_text(current_state)),
        )
