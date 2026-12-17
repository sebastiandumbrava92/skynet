"""Central redaction for diagnostics, exports, and provider errors.

The functions here are deliberately independent of Qt and of the application
window so every save, copy, export, and worker error path can share them.
"""

import json
import re
from collections import deque

_SECRET_KEY = re.compile(
    r'password|secret|api.?key|private.?key|authorization|credential|'
    r'token$|^key$|^auth$', re.IGNORECASE)


def redact(value, secrets=()):
    """Return a copy with credential fields and known secret values removed."""
    if isinstance(value, dict):
        return {
            str(key): '[redacted]' if _SECRET_KEY.search(str(key))
            else redact(item, secrets)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, deque)):
        return [redact(item, secrets) for item in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, '[redacted]')
        value = redact_text(value, limit=None)
        value = re.sub(r'(?i)(Bearer|Basic)\s+[A-Za-z0-9+/=_\-.]+', r'\1 [redacted]', value)
        return re.sub(
            r'(?i)((?:password|api_key|secret|token|key)=)[^&\s]+',
            r'\1[redacted]', value)
    return value


def redact_text(text, *, limit=1600, secrets=()):
    """Remove common credential shapes from free-form provider error text."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, '[redacted]')
    text = re.sub(
        r'(?i)(Bearer|Basic|Token|ApiKey)\s+[A-Za-z0-9+/=_\-.]+',
        r'\1 [redacted]', text)
    text = re.sub(
        r'(?i)(Authorization\s*:\s*)(?!\[redacted\])[^\r\n,;]+',
        r'\1[redacted]', text)
    text = re.sub(
        r'(?i)("(?:[A-Za-z0-9_.-]*(?:api[_-]?key|password|secret|token|authorization|credential|private[_-]?key)|key)"\s*:\s*")[^"]*(")',
        r'\1[redacted]\2', text)
    # Separate quoted-value patterns avoid a backreference inside the repeated
    # group, which backtracks quadratically on unterminated quoted secrets.
    key_prefix = (
        r'(?i)(?<![A-Za-z0-9_.-])'
        r'((?:[A-Za-z0-9_.-]*(?:api[_-]?key|password|secret|token|'
        r'private[_-]?key)|key)\s*[=:]\s*)')
    text = re.sub(
        key_prefix + r'"(?:\\.|[^"\\])*"',
        r'\1"[redacted]"', text)
    text = re.sub(
        key_prefix + r"'(?:\\.|[^'\\])*'",
        r"\1'[redacted]'", text)
    text = re.sub(
        r'(?i)((?:[A-Za-z0-9_.-]*(?:api[_-]?key|password|secret|token|private[_-]?key)|key)\s*[=:]\s*)[^&\s,}]+',
        r'\1[redacted]', text)
    text = re.sub(r'(https?://)[^/\s@]+@', r'\1[redacted]@', text)
    text = re.sub(
        r'(?i)(\b(?:api[ _-]?key|token|secret)\s+(?:is\s+)?)[A-Za-z0-9_./+\-=]{6,}',
        r'\1[redacted]', text)
    text = re.sub(r'\bsk-[A-Za-z0-9_-]+', '[redacted]', text)
    return text[:limit] if limit is not None else text


def provider_error_detail(exc, *, default='request failed', secrets=()):
    """Return a bounded, redacted error detail instead of a raw response body."""
    try:
        raw = exc.read(65536).decode('utf-8', 'replace')
    except (AttributeError, OSError, ValueError):
        raw = ''
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        payload = None
    if isinstance(payload, dict):
        error = payload.get('error', payload)
        if isinstance(error, dict):
            message = error.get('message') or error.get('name') or error.get('code')
            if message:
                raw = str(message)
        elif isinstance(error, str) and error:
            raw = error
    fallback = getattr(exc, 'reason', None) or default
    return (
        redact_text(raw, secrets=secrets)
        or redact_text(str(fallback), secrets=secrets)
    )
