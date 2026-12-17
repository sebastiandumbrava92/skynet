"""HTTP client and service discovery for the local OpenCode V2 API."""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from PySide6.QtCore import QRunnable

from skynet.platform.redaction import provider_error_detail
from skynet.providers.signals import WorkerSignals
from skynet.providers.transport import iter_sse, open_safely
from skynet.version import __version__


class OpenCodeServiceError(RuntimeError):
    pass


MAX_RESPONSE_BYTES = 32 * 1024 * 1024


def _opencode_service_locations():
    home = Path.home()
    state_candidates = []
    config_candidates = []
    state_home = os.environ.get("XDG_STATE_HOME")
    config_home = os.environ.get("XDG_CONFIG_HOME")
    if state_home:
        state_candidates.append(Path(state_home) / "opencode" / "service.json")
    if config_home:
        config_candidates.append(Path(config_home) / "opencode" / "service.json")
    state_candidates.append(home / ".local" / "state" / "opencode" / "service.json")
    config_candidates.append(home / ".config" / "opencode" / "service.json")
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        state_candidates.append(Path(local_app_data) / "opencode" / "service.json")
    state_candidates.append(home / "Library" / "Application Support" / "opencode" / "service.json")
    return state_candidates, config_candidates


def _read_json_file(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def _is_loopback_service_url(url):
    try:
        host = (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "::1")


def discover_opencode_service():
    """Return the local OpenCode service URL and Basic-auth password.

    A password is only accepted from a state file whose URL matches the
    selected service. This prevents a local service password from being sent
    to an unrelated ``OPENCODE_SERVER`` URL.
    """
    env_url = os.environ.get("OPENCODE_SERVER") or os.environ.get("OPENCODE_SERVICE_URL") or ""
    env_password = os.environ.get("OPENCODE_SERVER_PASSWORD") or os.environ.get("OPENCODE_PASSWORD") or ""
    url = env_url
    password = env_password
    state_candidates, config_candidates = _opencode_service_locations()

    for path in state_candidates:
        data = _read_json_file(path)
        state_url = data.get("url") if isinstance(data.get("url"), str) else ""
        state_password = data.get("password") if isinstance(data.get("password"), str) else ""
        if url and state_url:
            if state_url.rstrip("/") == url.rstrip("/"):
                password = password or state_password
        elif not url and state_url:
            url = state_url
            password = password or state_password
        if url and password:
            break

    if not password and (not url or _is_loopback_service_url(url)):
        for path in config_candidates:
            data = _read_json_file(path)
            config_url = data.get("url") if isinstance(data.get("url"), str) else ""
            if config_url:
                if not url or config_url.rstrip("/") != url.rstrip("/"):
                    continue
            elif env_url:
                # Do not attach a legacy url-less password to an arbitrary
                # loopback endpoint supplied through OPENCODE_SERVER.
                continue
            if isinstance(data.get("password"), str) and data["password"]:
                password = data["password"]
                break

    if not url:
        executable = shutil.which("opencode")
        if executable:
            try:
                completed = subprocess.run(
                    [executable, "service", "status"], capture_output=True,
                    text=True, timeout=5, check=False)
                for line in (completed.stdout or "").splitlines():
                    candidate = line.strip()
                    if candidate.startswith(("http://", "https://")):
                        url = candidate
                        break
            except (OSError, subprocess.SubprocessError):
                pass
    return url.rstrip("/"), password


class OpenCodeClient:
    """Minimal client for the local OpenCode V2 HTTP API."""

    def __init__(self, base_url="", password="", proxy_url=""):
        # A saved endpoint is authoritative, including an intentionally empty password.
        discovered_url, discovered_password = ("", "") if base_url else discover_opencode_service()
        self.url = (base_url or discovered_url or "http://127.0.0.1:4096").rstrip("/")
        self.password = password if base_url else (password or discovered_password)
        self.proxy_url = str(proxy_url or "")
        self._stream_response = None
        self._response_lock = threading.Lock()
        self._active_io = {}
        self._stream_thread = None
        self._cancel_generation = 0
        if not self.url:
            raise OpenCodeServiceError(
                "Could not find a running OpenCode service. Start OpenCode and try again.")

    def _headers(self, accept="application/json"):
        credentials = base64.b64encode(f"opencode:{self.password}".encode()).decode()
        headers = {"Accept": accept, "Content-Type": "application/json",
                   "User-Agent": f"Skynet/{__version__}"}
        if self.password:
            headers["Authorization"] = "Basic " + credentials
        return headers

    def _open(self, request, timeout):
        owner = threading.get_ident()
        with self._response_lock:
            generation = self._cancel_generation

        def track(connection):
            with self._response_lock:
                cancelled = generation != self._cancel_generation
                if not cancelled:
                    self._active_io.setdefault(owner, []).append(connection)
            if cancelled:
                connection.abort()
                raise InterruptedError("OpenCode request cancelled.")

        try:
            return open_safely(
                request, timeout=timeout, proxy_url=self.proxy_url, on_connection=track)
        except urllib.error.HTTPError as exc:
            # OpenCode can generate credentials even when launched without an
            # explicit password. Only recover credentials for this exact local
            # service, after it has actually requested authentication.
            endpoint = urlsplit(self.url)
            if exc.code != 401 or self.password or endpoint.hostname not in (
                    "127.0.0.1", "localhost", "::1"):
                raise
            self.password = (os.environ.get("OPENCODE_SERVER_PASSWORD")
                             or os.environ.get("OPENCODE_PASSWORD") or "")
            if not self.password:
                state_paths, _ = _opencode_service_locations()
                for path in state_paths:
                    state = _read_json_file(path)
                    if (str(state.get("url", "")).rstrip("/") == self.url
                            and isinstance(state.get("password"), str)
                            and state["password"]):
                        self.password = state["password"]
                        break
            if not self.password:
                raise
            exc.close()
            request.add_header("Authorization", self._headers()["Authorization"])
            return open_safely(
                request, timeout=timeout, proxy_url=self.proxy_url, on_connection=track)

    def _release_io(self):
        with self._response_lock:
            handles = self._active_io.pop(threading.get_ident(), [])
        for handle in handles:
            handle.close()

    @staticmethod
    def _raise_service_error(exc, *, secrets=()):
        if isinstance(exc, urllib.error.HTTPError):
            detail = provider_error_detail(exc, secrets=secrets)
            if exc.code == 401:
                detail = (
                    "OpenCode rejected authentication. Check that the address "
                    "matches the running service and its authentication settings."
                )
            elif exc.code == 402:
                detail = (
                    (detail or "Insufficient account funds.")
                    + " Choose another model or update provider billing."
                )
            raise OpenCodeServiceError(f"HTTP {exc.code}: {detail or exc.reason}") from exc
        if isinstance(exc, urllib.error.URLError):
            raise OpenCodeServiceError(f"OpenCode service unavailable: {exc.reason}") from exc
        raise exc

    def request(self, method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.url + path, data=data, headers=self._headers(), method=method)
        try:
            response = self._open(request, timeout=timeout)
            with self._response_lock:
                self._active_io.setdefault(threading.get_ident(), []).append(response)
            with response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            self._raise_service_error(
                exc, secrets=(self.password,) if self.password else ())
        finally:
            self._release_io()
        if len(raw) > MAX_RESPONSE_BYTES:
            raise OpenCodeServiceError(
                f"OpenCode response exceeded {MAX_RESPONSE_BYTES} bytes.")
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise OpenCodeServiceError("OpenCode returned an invalid JSON response.") from exc

    def events(self):
        with self._response_lock:
            self._stream_thread = threading.get_ident()
        try:
            yield from self._events()
        finally:
            self._release_io()
            with self._response_lock:
                self._stream_thread = None

    def _events(self):
        request = urllib.request.Request(
            self.url + "/api/event", headers=self._headers("text/event-stream"),
            method="GET")
        try:
            response = self._open(request, timeout=900)
        except (urllib.error.HTTPError, urllib.error.URLError) as exc:
            self._raise_service_error(
                exc, secrets=(self.password,) if self.password else ())
        self._stream_response = response
        try:
            with response:
                for payload in iter_sse(response):
                    try:
                        event = json.loads(payload)
                    except (ValueError, UnicodeError):
                        event = None
                    if isinstance(event, dict):
                        yield event
        finally:
            if self._stream_response is response:
                self._stream_response = None

    @staticmethod
    def _close_response(response):
        if response is None:
            return
        try:
            abort = getattr(response, "abort", None)
            if callable(abort):
                abort()
                return
            stream = getattr(response, "fp", None)
            raw_stream = getattr(stream, "raw", None)
            sock = getattr(raw_stream, "_sock", None) or getattr(response, "_sock", None)
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
            response.close()
        except (OSError, ValueError):
            pass

    def cancel(self):
        """Abort an in-flight request or event stream, if any."""
        with self._response_lock:
            self._cancel_generation += 1
            handles = [handle for values in self._active_io.values() for handle in values]
        for handle in handles:
            self._close_response(handle)
        self._close_response(self._stream_response)

    def close_stream(self):
        with self._response_lock:
            handles = list(self._active_io.get(self._stream_thread, []))
        for handle in handles:
            self._close_response(handle)
        self._close_response(self._stream_response)

    def models(self):
        data = self.request("GET", "/api/model")
        values = data.get("data") if isinstance(data, dict) else None
        return values if isinstance(values, list) else []

    def session_messages(self, session_id, cancelled=None):
        messages, cursors = [], set()
        query = {"limit": 100, "order": "asc"}
        for _page in range(100):
            if cancelled and cancelled():
                raise OpenCodeServiceError('Session loading cancelled.')
            data = self.request("GET", f"/api/session/{quote(session_id, safe='')}/message?" + urlencode(query))
            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise OpenCodeServiceError("OpenCode returned an invalid session history.")
            messages.extend(data['data'])
            cursor = (data.get('cursor') or {}).get('next')
            if not cursor:
                return messages
            if cursor in cursors:
                raise OpenCodeServiceError("OpenCode repeated a history cursor; the local transcript was not replaced.")
            cursors.add(cursor)
            # The server rejects a cursor combined with an explicit order;
            # the cursor already encodes its order and direction.
            query = {"limit": 100, "cursor": cursor}
        raise OpenCodeServiceError("This session is too large to import in one operation.")

    def pending_forms(self, session_id):
        data = self.request("GET", f"/api/session/{quote(session_id, safe='')}/form")
        return data.get('data', []) if isinstance(data, dict) else []

    # A form action only resolves the server-side wait; it does not wait for
    # the model to continue. Keep it short so the answer card cannot sit in a
    # disabled "Submitting…" state for the generic request timeout.
    FORM_ACTION_TIMEOUT = 15

    def reply_form(self, session_id, form_id, answer):
        return self.request(
            "POST",
            f"/api/session/{quote(session_id, safe='')}/form/{quote(form_id, safe='')}/reply",
            {"answer": answer}, timeout=self.FORM_ACTION_TIMEOUT)

    def cancel_form(self, session_id, form_id,
                    message='The user dismissed this request.'):
        query = '?' + urlencode({'message': message}) if message else ''
        return self.request(
            "DELETE",
            f"/api/session/{quote(session_id, safe='')}/form/{quote(form_id, safe='')}{query}",
            timeout=self.FORM_ACTION_TIMEOUT)

    def create_session(self, title, model, directory, agent="build"):
        data = self.request("POST", "/api/session", {
            "title": title,
            "agent": agent,
            "model": model,
            "location": {"directory": directory},
        })
        session = data.get("data") if isinstance(data, dict) else None
        if not isinstance(session, dict) or not isinstance(session.get("id"), str):
            raise OpenCodeServiceError("OpenCode did not return a session ID.")
        return session

    def get_session(self, session_id):
        data = self.request("GET", f"/api/session/{quote(session_id, safe='')}")
        return data.get("data") if isinstance(data, dict) else None

    def switch_model(self, session_id, model):
        self.request("POST", f"/api/session/{quote(session_id, safe='')}/model", {"model": model})

    def prompt(self, session_id, text, delivery=None, files=None, item_id=None):
        body = {"text": text}
        if delivery in ("steer", "queue"):
            body["delivery"] = delivery
        if isinstance(files, list) and files:
            body["files"] = files
        if item_id:
            body["id"] = item_id
        return self.request("POST", f"/api/session/{quote(session_id, safe='')}/prompt", body)

    def session_inbox(self, session_id):
        data = self.request("GET", f"/api/session/{quote(session_id, safe='')}/inbox")
        return data.get("data", []) if isinstance(data, dict) else []

    def cancel_inbox_item(self, session_id, item_id):
        return self.request(
            "DELETE", f"/api/session/{quote(session_id, safe='')}/inbox/{quote(item_id, safe='')}")

    def interrupt(self, session_id):
        return self.request(
            "POST", f"/api/session/{quote(session_id, safe='')}/interrupt", {})

    def compact_session(self, session_id, request_id=None):
        """Durably request server-side compaction of one OpenCode session."""
        body = {} if not request_id else {"id": str(request_id)}
        return self.request(
            "POST",
            f"/api/session/{quote(session_id, safe='')}/compact",
            body,
        )

    def reply_permission(self, session_id, request_id, decision):
        return self.request(
            "POST",
            f"/api/session/{quote(session_id, safe='')}/permission/"
            f"{quote(request_id, safe='')}/reply",
            {"decision": decision})


class OpenCodeInboxWorker(QRunnable):
    """Admit one steer/queue input into an existing OpenCode session."""

    def __init__(self, profile, submission_id, session_id, text, delivery, files=None, proxy_url=""):
        super().__init__()
        self.profile = dict(profile)
        self.submission_id = submission_id
        self.session_id = session_id
        self.text = text
        self.delivery = delivery
        self.files = files if isinstance(files, list) else []
        self.proxy_url = str(proxy_url or "")
        self.signals = WorkerSignals()
        self._cancelled = threading.Event()
        self._client = None

    def cancel(self):
        self._cancelled.set()
        client = self._client
        if client is not None:
            client.cancel()

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def run(self):
        try:
            self._client = OpenCodeClient(
                self.profile.get("url", ""), self.profile.get("api_key", ""),
                proxy_url=self.proxy_url)
            if self.cancelled:
                return
            result = self._client.prompt(
                self.session_id, self.text, delivery=self.delivery, files=self.files)
            if not self.cancelled:
                self.signals.inbox_admitted.emit(self.submission_id, result)
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if not self.cancelled:
                self.signals.failed.emit(self.submission_id, str(exc))
        finally:
            self._client = None


class OpenCodeInboxCancelWorker(QRunnable):
    """Cancel one queued inbox item without an active turn worker."""

    def __init__(self, profile, session_id, item_id, proxy_url=""):
        super().__init__()
        self.profile = dict(profile)
        self.session_id = session_id
        self.item_id = item_id
        self.proxy_url = str(proxy_url or "")
        self.signals = WorkerSignals()
        self._stop_event = threading.Event()
        self._client = None

    @property
    def cancelled(self):
        return self._stop_event.is_set()

    def cancel(self):
        self._stop_event.set()
        client = self._client
        if client is not None:
            client.cancel()

    def run(self):
        if self.cancelled:
            return
        try:
            self._client = OpenCodeClient(
                self.profile.get("url", ""), self.profile.get("api_key", ""),
                proxy_url=self.proxy_url)
            if self.cancelled:
                return
            self._client.cancel_inbox_item(self.session_id, self.item_id)
            if not self.cancelled:
                self.signals.inbox_event.emit('', {
                    'type': 'session.inbox.cancelled',
                    'data': {'inboxID': self.item_id, 'sessionID': self.session_id},
                })
        except Exception as exc:  # noqa: BLE001 - boundary: surface failure without crashing
            if not self.cancelled:
                self.signals.failed.emit('', str(exc))
        finally:
            self._client = None
