"""Shared HTTP response helpers for speech providers."""

from __future__ import annotations

import http.client
import json
import logging
import socket
import time
import urllib.error
from contextlib import contextmanager

from skynet.domain.speech import SpeechRequest, log_speech_event
from skynet.providers.transport import pooled_open_safely as open_safely

from .errors import SpeechError, _http_error_message, _SpeechHTTPError

log = logging.getLogger(__name__)


def _open_response(
    http_request,
    request: SpeechRequest,
    timeout: float,
    *,
    on_connection=None,
):
    timeout = max(1.0, float(timeout))
    started_at = time.monotonic()
    if on_connection is None:
        response = open_safely(
            http_request,
            timeout=timeout,
            proxy_url=request.proxy_url,
        )
    else:
        try:
            response = open_safely(
                http_request,
                timeout=timeout,
                proxy_url=request.proxy_url,
                on_connection=on_connection,
            )
        except TypeError as exc:
            if "on_connection" not in str(exc):
                raise
            # Lightweight transports/mocks may only accept the original three args.
            response = open_safely(
                http_request,
                timeout=timeout,
                proxy_url=request.proxy_url,
            )
    log_speech_event(
        "http_response",
        started_at=started_at,
        provider=request.provider,
        mode="snapshot",
    )
    return response


def _response_content_type(response) -> str:
    getheader = getattr(response, "getheader", None)
    if callable(getheader):
        try:
            value = getheader("Content-Type", "")
            if value:
                return str(value).lower()
        except Exception:  # boundary: lightweight test doubles
            log.debug("Could not read response Content-Type header", exc_info=True)
    headers = getattr(response, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        try:
            return str(headers.get("Content-Type", "") or "").lower()
        except Exception:  # boundary: lightweight test doubles
            log.debug("Could not read response Content-Type mapping", exc_info=True)
    return ""


@contextmanager
def _open_stream_response(
    http_request,
    request: SpeechRequest,
    timeout: float,
    *,
    on_connection=None,
):
    try:
        response = _open_response(
            http_request, request, timeout, on_connection=on_connection)
    except urllib.error.HTTPError as exc:
        raise _SpeechHTTPError(_http_error_message(exc.code), exc.code) from exc
    except TimeoutError as exc:
        raise SpeechError("The speech provider did not respond in time.") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise SpeechError("The speech provider did not respond in time.") from exc
        raise SpeechError("The speech provider could not be reached.") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise SpeechError("The speech provider could not be reached.") from exc
    try:
        yield response
    finally:
        try:
            response.close()
        except Exception:  # boundary: lightweight test doubles
            log.debug("Could not close speech stream response", exc_info=True)


def _open_bytes(
    http_request,
    request: SpeechRequest,
    timeout: float,
    *,
    on_connection=None,
) -> bytes:
    try:
        with _open_response(
            http_request, request, timeout,
            on_connection=on_connection,
        ) as response:
            return response.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise _SpeechHTTPError(_http_error_message(exc.code), exc.code) from exc
    except TimeoutError as exc:
        raise SpeechError("The speech provider did not respond in time.") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise SpeechError("The speech provider did not respond in time.") from exc
        raise SpeechError("The speech provider could not be reached.") from exc
    except OSError as exc:
        raise SpeechError("The speech provider could not be reached.") from exc


def _open_json(
    http_request,
    request: SpeechRequest,
    timeout: float,
    *,
    on_connection=None,
):
    raw = _open_bytes(
        http_request, request, timeout, on_connection=on_connection)
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise SpeechError("The speech provider returned an unreadable response.") from exc

