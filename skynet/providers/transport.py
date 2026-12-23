"""HTTP transport helpers: redirect policy and stream framing.

This adapter is independent of Qt and of the application window. Workers own
orchestration; these functions own wire-level framing and safe opening.
"""

import http.client
import ipaddress
import json
import logging
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

log = logging.getLogger(__name__)

_LOCAL_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
})
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal")
_CREDENTIAL_HEADERS = frozenset({
    "authorization",
    "proxy-authorization",
    "cookie",
    "cookie2",
    "x-api-key",
    "api-key",
    "x-goog-api-key",
    "x-auth-token",
})


_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def _is_restricted_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return _is_restricted_ip(addr.ipv4_mapped)
        if addr.is_site_local:
            return True
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK:
        return True
    return (
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_unspecified
        or addr.is_reserved
        or addr.is_multicast
    )


def _parse_literal_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    core = host.partition("%")[0]
    try:
        return ipaddress.ip_address(core)
    except ValueError:
        pass
    if all(ch.isdigit() or ch in ".xXabcdefABCDEF" for ch in core):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(core))
        except OSError:
            return None
    return None


def _is_restricted_literal_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    host = hostname.strip().rstrip(".").lower()
    if not host:
        return False
    if host in _LOCAL_HOSTNAMES or host.endswith(_LOCAL_SUFFIXES):
        return True
    addr = _parse_literal_ip(host)
    return _is_restricted_ip(addr) if addr is not None else False


def _verify_redirect_peer(request) -> None:
    if not getattr(request, "_skynet_forbid_private_peer", False):
        return
    parsed = urlsplit(request.full_url)
    host = parsed.hostname
    if not host:
        return
    if _is_restricted_literal_host(host):
        raise urllib.error.URLError("Refusing redirect to private or local address")
    try:
        infos = socket.getaddrinfo(host, parsed.port or 80, type=socket.SOCK_STREAM)
    except OSError as exc:
        # Fail closed: a transient lookup failure must not skip the check and
        # let the subsequent connection resolve the host unchecked.
        raise urllib.error.URLError(
            "Could not verify redirect target address") from exc
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        addr = _parse_literal_ip(str(sockaddr[0]))
        if addr is not None and _is_restricted_ip(addr):
            raise urllib.error.URLError("Refusing redirect to private or local address")


def _verify_connected_socket(sock, request) -> None:
    """Verify the actual connected peer after DNS resolution, pinning the check."""
    if not getattr(request, "_skynet_forbid_private_peer", False):
        return
    if sock is None:
        return
    try:
        peer = sock.getpeername()
    except OSError as exc:
        raise urllib.error.URLError(
            "Could not verify connected peer address") from exc
    if not peer:
        return
    addr = _parse_literal_ip(str(peer[0]))
    if addr is not None and _is_restricted_ip(addr):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        raise urllib.error.URLError(
            "Refusing connection to private or local address")


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects without leaking credentials or allowing public-to-local SSRF."""

    @staticmethod
    def _origin(url):
        try:
            parsed = urlsplit(url)
            return parsed.scheme, parsed.hostname, parsed.port
        except ValueError:
            return None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        old_origin = self._origin(req.full_url)
        new_origin = self._origin(redirected.full_url)
        if not new_origin or new_origin[0] not in ("http", "https"):
            raise urllib.error.HTTPError(
                redirected.full_url, code, "Refusing redirect to unsupported scheme", headers, fp)
        if old_origin and old_origin[0] == "https" and new_origin[0] == "http":
            raise urllib.error.HTTPError(
                redirected.full_url, code, "Refusing HTTPS-to-HTTP redirect", headers, fp)
        old_restricted = bool(
            old_origin and _is_restricted_literal_host(old_origin[1]))
        old_public = not old_restricted
        forbid_private = bool(getattr(req, "_skynet_forbid_private_peer", False))
        new_restricted = _is_restricted_literal_host(new_origin[1])
        if forbid_private or old_public:
            if new_restricted:
                raise urllib.error.HTTPError(
                    redirected.full_url,
                    code,
                    "Refusing redirect to private or local address",
                    headers,
                    fp,
                )
            if forbid_private or old_origin != new_origin:
                redirected._skynet_forbid_private_peer = True
        elif new_restricted and (
                not old_restricted or new_origin[1] != old_origin[1]):
            # A local service must not bounce the client to a different
            # restricted host (for example a cloud metadata endpoint).
            raise urllib.error.HTTPError(
                redirected.full_url,
                code,
                "Refusing redirect to private or local address",
                headers,
                fp,
            )
        if old_origin != new_origin:
            for store in (
                    getattr(redirected, "headers", None),
                    getattr(redirected, "unredirected_hdrs", None)):
                if not isinstance(store, dict):
                    continue
                for header in list(store):
                    if str(header).lower() in _CREDENTIAL_HEADERS:
                        store.pop(header, None)
        return redirected


class _SafePeerHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    """Enforce DNS-resolved peer checks on cross-origin redirects when direct."""

    @staticmethod
    def _guarded_connection(klass, host, request, **kwargs):
        connection = klass(host, **kwargs)
        original_connect = connection.connect

        def guarded_connect():
            original_connect()
            _verify_connected_socket(connection.sock, request)

        connection.connect = guarded_connect
        return connection

    def http_open(self, request):
        _verify_redirect_peer(request)
        return self.do_open(
            lambda host, **kwargs: self._guarded_connection(
                _HTTPConnection, host, request, **kwargs),
            request)

    def https_open(self, request):
        _verify_redirect_peer(request)
        return self.do_open(
            lambda host, **kwargs: self._guarded_connection(
                _HTTPSConnection, host, request, **kwargs),
            request)


def _validated_url(url):
    """Return the parsed URL, rejecting anything other than HTTP(S)."""
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        valid = parsed.scheme in ("http", "https") and bool(hostname)
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"Unsupported URL: {url!r}")
    return parsed


def _build_safe_opener(*handlers, proxy_url=""):
    """Build an opener without urllib's local-file, FTP, or data handlers."""
    opener = urllib.request.OpenerDirector()
    if proxy_url:
        opener.add_handler(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    else:
        opener.add_handler(urllib.request.ProxyHandler())
    for klass in (
            urllib.request.UnknownHandler,
            urllib.request.HTTPDefaultErrorHandler,
            urllib.request.HTTPErrorProcessor):
        opener.add_handler(klass())
    for handler in handlers:
        opener.add_handler(handler)
    return opener


_OPENERS: dict[str, urllib.request.OpenerDirector] = {}
_OPENERS_LOCK = threading.Lock()


def _opener(proxy_url=""):
    key = str(proxy_url or "")
    with _OPENERS_LOCK:
        opener = _OPENERS.get(key)
        if opener is None:
            handlers: list[urllib.request.BaseHandler] = [
                SafeRedirectHandler(), _SafePeerHandler()]
            opener = _build_safe_opener(*handlers, proxy_url=key)
            _OPENERS[key] = opener
        return opener


class _AbortableConnection:
    _aborted = False

    def connect(self):
        if self._aborted:
            raise OSError("Connection aborted")
        super().connect()  # type: ignore[misc]
        if self._aborted:
            self.abort()
            raise OSError("Connection aborted")

    def abort(self):
        self._aborted = True
        sock = getattr(self, "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.close()


class _HTTPConnection(_AbortableConnection, http.client.HTTPConnection):
    pass


class _HTTPSConnection(_AbortableConnection, http.client.HTTPSConnection):
    pass


class _ConnectionTrackingHandler(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
    """Expose each connection, including proxy and redirect hops, before I/O."""

    def __init__(self, on_connection, *, check_peer=True):
        super().__init__()
        self.on_connection = on_connection
        self.check_peer = check_peer

    def _connection(self, cls, host, request=None, **kwargs):
        connection = cls(host, **kwargs)
        if request is not None:
            original_connect = connection.connect

            def guarded_connect():
                original_connect()
                _verify_connected_socket(connection.sock, request)

            connection.connect = guarded_connect
        self.on_connection(connection)
        return connection

    def http_open(self, request):
        if self.check_peer:
            _verify_redirect_peer(request)
        return self.do_open(
            lambda host, **kw: self._connection(
                _HTTPConnection, host, request=request, **kw), request)

    def https_open(self, request):
        if self.check_peer:
            _verify_redirect_peer(request)
        return self.do_open(
            lambda host, **kw: self._connection(
                _HTTPSConnection, host, request=request, **kw), request)


def open_safely(request, timeout, proxy_url="", *, on_connection=None):
    """Open an HTTP request through the credential-safe redirect policy."""
    _validated_url(request.full_url)
    if on_connection is not None:
        handlers: list[urllib.request.BaseHandler] = [
            SafeRedirectHandler(),
            _ConnectionTrackingHandler(on_connection, check_peer=True),
        ]
        return _build_safe_opener(*handlers, proxy_url=str(proxy_url or "")).open(
            request, timeout=timeout)
    return _opener(proxy_url).open(request, timeout=timeout)


# Keep-alive pool for repeated cloud speech partial requests. Each partial
# reuses the existing TLS connection instead of paying a full handshake per
# update. Proxied requests fall back to the shared urllib opener.
_IDLE_CONNECTIONS: dict[tuple, list[tuple[object, float]]] = {}
_IDLE_CONNECTIONS_LOCK = threading.Lock()
_IDLE_CONNECTION_TTL_SECONDS = 30.0
_MAX_IDLE_CONNECTIONS_PER_HOST = 2
_POOLED_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def _pool_key(parsed):
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return (scheme, str(parsed.hostname or "").lower(), port)


def _new_pooled_connection(parsed, timeout):
    if parsed.scheme.lower() == "https":
        return _HTTPSConnection(
            parsed.hostname, parsed.port, timeout=timeout,
            context=ssl.create_default_context())
    return _HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)


def _acquire_pooled_connection(key, parsed, timeout):
    now = time.monotonic()
    stale = []
    connection = None
    reused = False
    with _IDLE_CONNECTIONS_LOCK:
        entries = _IDLE_CONNECTIONS.get(key)
        while entries:
            candidate, last_used = entries.pop()
            if now - last_used > _IDLE_CONNECTION_TTL_SECONDS:
                stale.append(candidate)
                continue
            connection = candidate
            reused = True
            break
        if entries is not None and not entries:
            _IDLE_CONNECTIONS.pop(key, None)
    for old in stale:
        try:
            old.close()
        except OSError:
            pass
    if connection is not None:
        try:
            if connection.sock is None:
                raise OSError("connection is closed")
            connection.timeout = timeout
            connection.sock.settimeout(timeout)
            return connection, reused
        except OSError:
            try:
                connection.close()
            except OSError:
                pass
    return _new_pooled_connection(parsed, timeout), False


def _release_pooled_connection(key, connection, reusable):
    if connection is None:
        return
    if reusable:
        try:
            if connection.sock is not None:
                with _IDLE_CONNECTIONS_LOCK:
                    entries = _IDLE_CONNECTIONS.setdefault(key, [])
                    entries.append((connection, time.monotonic()))
                    while len(entries) > _MAX_IDLE_CONNECTIONS_PER_HOST:
                        old, _stamp = entries.pop(0)
                        try:
                            old.close()
                        except OSError:
                            pass
                return
        except OSError:
            pass
    try:
        connection.close()
    except OSError:
        pass


class _PooledHTTPResponse:
    """Expose an HTTPResponse and return its connection when drained."""

    def __init__(self, response, connection, key, url):
        self._response = response
        self._connection = connection
        self._key = key
        self._url = url
        self._released = False
        self.status = getattr(response, "status", 200)
        self.code = self.status
        self.reason = getattr(response, "reason", "")
        self.headers = getattr(response, "headers", None)
        self.msg = self.headers

    @property
    def fp(self):
        return getattr(self._response, "fp", None)

    @property
    def _sock(self):
        return getattr(self._response, "_sock", None)

    def geturl(self):
        return self._url

    def info(self):
        return self.headers

    def getheader(self, name, default=None):
        if self.headers is not None and hasattr(self.headers, "get"):
            return self.headers.get(name, default)
        return default

    def _finished(self):
        try:
            if getattr(self._response, "isclosed", lambda: False)():
                return True
            length = getattr(self._response, "length", None)
            if length == 0:
                return True
        except Exception:  # boundary: transport object variants
            log.debug("Could not inspect pooled HTTP response state", exc_info=True)
            return False
        return False

    def _release(self):
        if self._released:
            return
        self._released = True
        reusable = (
            self._finished()
            and not getattr(self._response, "will_close", False)
            and self._connection is not None
            and getattr(self._connection, "sock", None) is not None)
        try:
            self._response.close()
        except Exception:  # boundary: transport cleanup
            log.debug("Could not close pooled HTTP response", exc_info=True)
            reusable = False
        connection, self._connection = self._connection, None
        _release_pooled_connection(self._key, connection, reusable)

    def read(self, amt=None):
        try:
            data = self._response.read(amt)
        except Exception:  # boundary: transport cleanup
            self.close()
            raise
        if self._finished():
            self._release()
        return data

    def readline(self, limit=-1):
        try:
            data = self._response.readline(limit)
        except Exception:  # boundary: transport cleanup
            self.close()
            raise
        if not data or self._finished():
            self._release()
        return data

    def close(self):
        if not self._released:
            self._released = True
            if self._connection is not None:
                try:
                    self._connection.close()
                except OSError:
                    pass
                self._connection = None
        try:
            self._response.close()
        except Exception:  # boundary: transport cleanup
            log.debug("Could not close pooled HTTP response", exc_info=True)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
        return False

    def __iter__(self):
        return self

    def __next__(self):
        try:
            line = self._response.readline()
        except Exception:  # boundary: transport cleanup
            self.close()
            raise
        if not line:
            self._release()
            raise StopIteration
        if self._finished():
            self._release()
        return line

    def __getattr__(self, name):
        return getattr(self._response, name)


def _redirect_request_pooled(request, status, new_url):
    old_origin = SafeRedirectHandler._origin(request.full_url)
    new_origin = SafeRedirectHandler._origin(new_url)
    if not new_origin or new_origin[0] not in ("http", "https"):
        raise ValueError("Refusing redirect to unsupported scheme")
    if old_origin and old_origin[0] == "https" and new_origin[0] == "http":
        raise ValueError("Refusing HTTPS-to-HTTP redirect")
    old_restricted = bool(
        old_origin and _is_restricted_literal_host(old_origin[1]))
    old_public = not old_restricted
    forbid_private = bool(
        getattr(request, "_skynet_forbid_private_peer", False))
    new_restricted = _is_restricted_literal_host(new_origin[1])
    if forbid_private or old_public:
        if new_restricted:
            raise ValueError("Refusing redirect to private or local address")
        if old_origin != new_origin:
            forbid_private = True
    elif new_restricted and (
            not old_restricted or new_origin[1] != old_origin[1]):
        raise ValueError("Refusing redirect to private or local address")
    headers = {}
    for name, value in request.header_items():
        headers[name] = value
    if old_origin != new_origin:
        for name in list(headers):
            if str(name).lower() in _CREDENTIAL_HEADERS:
                headers.pop(name, None)
    method = request.get_method()
    data = request.data
    if status == 303 or (status in (301, 302) and method.upper() == "POST"):
        method = "GET"
        data = None
        for name in list(headers):
            if str(name).lower() in (
                    "content-type", "content-length", "transfer-encoding"):
                headers.pop(name, None)
    redirected = urllib.request.Request(
        new_url, data=data, headers=headers, method=method)
    redirected._skynet_forbid_private_peer = forbid_private
    return redirected


def pooled_open_safely(request, timeout, proxy_url="", *, on_connection=None):
    """Open a request with credential-safe redirects and keep-alive pooling."""
    proxies = urllib.request.getproxies()
    has_proxy = bool(proxy_url) or any(
        value for scheme, value in proxies.items()
        if str(scheme).lower() != "no" and value
    )
    if has_proxy:
        return open_safely(
            request, timeout, proxy_url=proxy_url, on_connection=on_connection)
    current = request
    for _redirect_count in range(6):
        parsed = urlsplit(current.full_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"Unsupported URL: {current.full_url!r}")
        _verify_redirect_peer(current)
        key = _pool_key(parsed)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        method = current.get_method()
        headers = dict(current.header_items())
        headers.setdefault("Connection", "keep-alive")
        body = current.data
        response = None
        connection = None
        reused = False
        for attempt in range(2):
            connection, reused = _acquire_pooled_connection(
                key, parsed, timeout)
            if on_connection is not None:
                try:
                    on_connection(connection)
                except Exception:  # boundary: transport cleanup
                    _release_pooled_connection(key, connection, False)
                    raise
            try:
                if getattr(current, "_skynet_forbid_private_peer", False):
                    if connection.sock is None:
                        connection.connect()
                    _verify_connected_socket(connection.sock, current)
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                break
            except (http.client.RemoteDisconnected,
                    http.client.BadStatusLine,
                    ConnectionResetError,
                    BrokenPipeError,
                    ConnectionAbortedError) as exc:
                _release_pooled_connection(key, connection, False)
                connection = None
                if reused and attempt == 0:
                    continue
                raise urllib.error.URLError(str(exc)) from exc
            except Exception:  # boundary: transport cleanup
                _release_pooled_connection(key, connection, False)
                connection = None
                raise
        if response is None or connection is None:
            raise urllib.error.URLError("The server closed the connection.")
        status = int(getattr(response, "status", 200) or 200)
        response_headers = getattr(response, "headers", None)
        response_reason = getattr(response, "reason", "")
        if status in _POOLED_REDIRECT_STATUSES:
            location = response.getheader("Location")
            try:
                response.close()
            except Exception:  # boundary: transport cleanup
                log.debug("Could not close redirected response", exc_info=True)
            _release_pooled_connection(key, connection, False)
            if not location:
                raise urllib.error.HTTPError(
                    current.full_url, status, "Redirect without Location",
                    response_headers, None)
            new_url = urljoin(current.full_url, location)
            try:
                current = _redirect_request_pooled(
                    current, status, new_url)
            except ValueError as exc:
                raise urllib.error.HTTPError(
                    new_url, status, str(exc), response_headers, None) from exc
            continue
        if status >= 400:
            try:
                response.close()
            except Exception:  # boundary: transport cleanup
                log.debug("Could not close error response", exc_info=True)
            _release_pooled_connection(key, connection, False)
            raise urllib.error.HTTPError(
                current.full_url, status, response_reason,
                response_headers, None)
        return _PooledHTTPResponse(
            response, connection, key, current.full_url)
    raise urllib.error.HTTPError(
        current.full_url, 310, "Too many redirects", None, None)


class AbortableStream:
    """An HTTP request whose socket exists before response headers arrive.

    ``urllib`` returns a response object only after the server sends its status
    line and headers. Streaming servers that stay silent while they load a
    model or ingest a prompt (Ollama is one) therefore leave the caller blocked
    in ``getresponse()`` with no handle to close. This class keeps the
    connection itself so another thread can shut the socket down and make the
    server observe a client disconnect.
    """

    REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

    def __init__(self, url, headers, body=None, timeout=180, method="POST"):
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError(f"Unsupported streaming URL: {url!r}")
        self.url = url
        self.method = method
        self._body = body
        self._headers = dict(headers)
        self._lock = threading.Lock()
        self._closed = False
        self._connection = self._make_connection(parsed, timeout)

    @staticmethod
    def _make_connection(parsed, timeout):
        if parsed.scheme == "https":
            return _HTTPSConnection(
                parsed.hostname, parsed.port, timeout=timeout,
                context=ssl.create_default_context())
        return _HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)

    def open(self):
        """Send the request and block until headers arrive, or abort."""
        with self._lock:
            connection = self._connection
            if self._closed or connection is None:
                raise InterruptedError("Stream connection was aborted")
            if getattr(connection, "_aborted", False):
                raise InterruptedError("Stream connection was aborted")
        parsed = urlsplit(self.url)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        headers = dict(self._headers)
        headers.setdefault("Connection", "close")
        connection.request(self.method, path, body=self._body, headers=headers)
        with self._lock:
            if self._closed:
                raise InterruptedError("Stream connection was aborted")
        return connection.getresponse()

    def abort(self):
        """Shut down the socket, waking a thread blocked in open()."""
        with self._lock:
            self._closed = True
            connection = self._connection
        if connection is None:
            return
        if hasattr(connection, "abort"):
            connection.abort()
            return
        sock = connection.sock
        try:
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            connection.close()
        except OSError:
            pass

    def close(self):
        with self._lock:
            self._closed = True
            connection, self._connection = self._connection, None
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass


_MAX_STREAM_LINE_BYTES = 16 * 1024 * 1024
_MAX_SSE_EVENT_BYTES = 16 * 1024 * 1024


def _iter_bounded_lines(response, max_line_bytes=_MAX_STREAM_LINE_BYTES):
    readline = getattr(response, "readline", None)
    if not callable(readline):
        for raw_line in response:
            if len(raw_line) > max_line_bytes:
                raise ValueError("Stream line exceeded maximum allowed size.")
            yield raw_line
        return
    while True:
        try:
            raw_line = readline(max_line_bytes + 1)
        except TypeError:
            for raw_line in response:
                if len(raw_line) > max_line_bytes:
                    raise ValueError("Stream line exceeded maximum allowed size.") from None
                yield raw_line
            return
        if not raw_line:
            return
        if len(raw_line) > max_line_bytes:
            raise ValueError("Stream line exceeded maximum allowed size.")
        yield raw_line


def iter_sse(response):
    """Yield one payload per server-sent event.

    Per the SSE format, consecutive ``data:`` fields belonging to the same event
    are joined with newlines and dispatched at the blank line that terminates
    the event. Comment, ``event:``, ``id:``, and ``retry:`` fields are ignored.
    """
    data_lines: list[str] = []
    event_bytes = 0
    for raw_line in _iter_bounded_lines(response):
        line = raw_line.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines).strip()
                data_lines.clear()
                event_bytes = 0
                if payload:
                    yield payload
            continue
        if line.startswith(":"):
            continue
        field, separator, value = line.partition(":")
        if field != "data":
            continue
        if separator and value.startswith(" "):
            value = value[1:]
        event_bytes += len(value) + 1
        if event_bytes > _MAX_SSE_EVENT_BYTES:
            raise ValueError("SSE event exceeded maximum allowed size.")
        data_lines.append(value)
    if data_lines:
        payload = "\n".join(data_lines).strip()
        if payload:
            yield payload


def iter_ndjson(response):
    """Yield parsed objects from a newline-delimited JSON response."""
    for line in _iter_bounded_lines(response):
        if not line.strip():
            continue
        yield json.loads(line.decode("utf-8"))
