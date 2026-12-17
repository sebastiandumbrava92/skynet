"""Scalar and transport primitives for configuration normalization."""

from __future__ import annotations

import math
import uuid
from urllib.parse import urlsplit


def _cfg_text(value, default=""):
    return value if isinstance(value, str) else default


def _cfg_choice(value, allowed, default):
    """Return a normalized choice from ``allowed`` or ``default``."""
    text = value.strip().casefold() if isinstance(value, str) else ""
    return text if text in allowed else default


def _cfg_http_url(value):
    """Return a conservative HTTP(S) base URL, or an empty string.

    Persisted connection URLs are used to build request URLs with urllib. Do
    not let a tampered or hand-edited configuration introduce local-file or
    custom-scheme access. Query strings and fragments are rejected because
    callers append API paths directly to the base URL.
    """
    text = _cfg_text(value).strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
        if parsed.scheme not in ("http", "https"):
            return ""
        if not parsed.hostname or parsed.username or parsed.password:
            return ""
        _ = parsed.port  # ValueError on malformed ports
        if parsed.query or parsed.fragment:
            return ""
    except ValueError:
        return ""
    return text


def _cfg_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in ("1", "true", "yes", "on"):
            return True
        if normalized in ("0", "false", "no", "off"):
            return False
    return default


def _cfg_finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _cfg_number(value, default, minimum=None, maximum=None):
    if not _cfg_finite_number(value):
        return default
    value = float(value)
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _cfg_integer(value, default, minimum=None, maximum=None):
    if isinstance(value, bool):
        return default
    if isinstance(value, float):
        if not math.isfinite(value):
            return default
        value = int(value)
    elif isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            return default
    elif not isinstance(value, int):
        return default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _cfg_unique_id(value, seen):
    candidate = _cfg_text(value)
    if not candidate or candidate in seen:
        candidate = str(uuid.uuid4())
    seen.add(candidate)
    return candidate


def _cfg_text_list(value, limit=None):
    if not isinstance(value, list):
        return []
    values = []
    for item in value:
        if not isinstance(item, str) or not item or item in values:
            continue
        values.append(item)
        if limit is not None and len(values) >= limit:
            break
    return values


def _cfg_saved_prompts(value):
    prompts = []
    for item in value if isinstance(value, list) else ():
        if not isinstance(item, str):
            continue
        text = item.strip()
        if not text or text in prompts:
            continue
        prompts.append(text)
        if len(prompts) >= 50:
            break
    return prompts


def _cfg_infer_location(url):
    try:
        host = (urlsplit(url).hostname or "").casefold()
    except ValueError:
        host = ""
    return "local" if host in ("localhost", "127.0.0.1", "::1") else "remote"


def is_loopback_url(value):
    """Return whether *value* addresses the local machine."""
    try:
        host = (urlsplit(_cfg_text(value)).hostname or "").casefold()
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "::1")


def is_insecure_key_transport(profile):
    """Return whether this profile would send an API key over remote HTTP."""
    if not isinstance(profile, dict):
        return False
    if not _cfg_text(profile.get("api_key")).strip():
        return False
    url = _cfg_http_url(profile.get("url"))
    if not url:
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme != "http":
        return False
    return not is_loopback_url(url)
