"""Protocol-specific usage adapters, independent of Qt and network transport.

Workers emit the normalized keys returned here. Missing fields stay missing;
an explicit zero is a reported value. Context usage is a snapshot, while token
and cost counters accumulate over the model steps in a turn.
"""

import json
import logging
import math
import urllib.request
from datetime import date, datetime, timedelta
from typing import Protocol

from skynet.providers.transport import open_safely


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def _int(value, default=0):
    return value if _count(value) else default


def format_compact_count(value):
    """Format large counters without turning a status popover into a table."""
    if not _number(value):
        return "—"
    value = int(value)
    if value >= 1_000_000_000:
        scaled, unit = value / 1_000_000_000, "B"
    elif value >= 1_000_000:
        scaled, unit = value / 1_000_000, "M"
    elif value >= 10_000:
        scaled, unit = value / 1_000, "k"
    else:
        return f"{value:,}"
    return f"{scaled:.1f}".removesuffix(".0") + unit


def format_cost_usd(value):
    """Keep tiny per-turn costs visible while staying compact for budgets."""
    if not _number(value):
        return "—"
    value = float(value)
    if value == 0:
        return "$0.00"
    if value < 1:
        return f"${value:.4f}"
    return f"${value:,.2f}"


def _usage_messages(chat):
    messages = chat.get("messages")
    if getattr(messages, "_lazy_messages", False) and not messages.loaded:
        projection = chat.get("usage_messages")
        if isinstance(projection, list):
            return projection
    if not isinstance(messages, list):
        return []
    try:
        return list(messages)
    except (RuntimeError, OSError, ValueError):
        logging.getLogger(__name__).warning("Skipping unreadable usage for conversation %s", chat.get("id"))
        return []


def aggregate_chat_usage(chats, *, today=None, days=371):
    """Total locally saved metrics across conversations.

    Metrics are written per assistant turn. Imported OpenCode sessions carry
    the same normalized keys, so one pass works for every connection type.
    """
    summary = {
        "conversations": 0,
        "messages": 0,
        "prompts": 0,
        "turns": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cost_usd": 0.0,
        "cost_reported": False,
    }
    for chat in chats if isinstance(chats, list) else ():
        if not isinstance(chat, dict) or chat.get("archived"):
            continue
        summary["conversations"] += 1
        messages = _usage_messages(chat)
        summary["messages"] += len(messages)
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            if role == "user":
                summary["prompts"] += 1
            elif role == "assistant":
                summary["turns"] += 1
            metrics = message.get("metrics")
            if not isinstance(metrics, dict):
                continue
            for key in ("input_tokens", "output_tokens",
                        "cache_read_tokens", "cache_write_tokens"):
                summary[key] += _int(metrics.get(key))
            cost = metrics.get("cost_usd")
            if _number(cost):
                summary["cost_usd"] += float(cost)
                summary["cost_reported"] = True
    summary["activity"] = collect_usage_activity(chats, today=today, days=days)
    return summary


def _timestamp_seconds(value):
    """Return an epoch timestamp in seconds, accepting millisecond values."""
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0):
        return None
    value = float(value)
    if value > 100_000_000_000:
        value /= 1000.0
    return value


def _activity_bucket(day=None):
    bucket = {
        "messages": 0,
        "prompts": 0,
        "turns": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "tokens": 0,
        "cost_usd": 0.0,
        "cost_reported": False,
    }
    if day is not None:
        bucket["date"] = day.isoformat()
    return bucket


def _add_activity(bucket, role, metrics):
    bucket["messages"] += 1
    if role == "user":
        bucket["prompts"] += 1
    elif role == "assistant":
        bucket["turns"] += 1
    if not isinstance(metrics, dict):
        return
    values = {key: _int(metrics.get(key)) for key in (
        "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")}
    for key, value in values.items():
        bucket[key] += value
    bucket["tokens"] += sum(values.values())
    cost = metrics.get("cost_usd")
    if _number(cost):
        bucket["cost_usd"] += float(cost)
        bucket["cost_reported"] = True


def collect_usage_activity(chats, *, today=None, days=371):
    """Bucket locally saved messages by day and by weekday/hour.

    Only conversations stored by Skynet are read. A message without its own
    timestamp falls back to the conversation's last activity so older saved
    history still contributes to the heatmaps. Timestamps are interpreted in
    the local timezone, matching the rest of the interface.
    """
    if isinstance(today, datetime):
        today = today.date()
    if not isinstance(today, date):
        today = date.today()
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        days = 371
    days = min(days, 3660)
    start = today - timedelta(days=days - 1)
    day_index = {}
    ordered_days = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        bucket = _activity_bucket(day)
        day_index[day] = bucket
        ordered_days.append(bucket)
    hourly = [[_activity_bucket() for _hour in range(24)] for _weekday in range(7)]
    day_chats = {}
    for chat_index, chat in enumerate(chats if isinstance(chats, list) else ()):
        if not isinstance(chat, dict) or chat.get("archived"):
            continue
        chat_stamp = (_timestamp_seconds(chat.get("last_user_submission"))
                      or _timestamp_seconds(chat.get("updated")))
        messages = _usage_messages(chat)
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = message.get("role")
            if role not in ("user", "assistant"):
                continue
            stamp = _timestamp_seconds(message.get("created")) or chat_stamp
            if stamp is None:
                continue
            try:
                moment = datetime.fromtimestamp(stamp)
            except (OverflowError, OSError, ValueError):
                continue
            bucket = day_index.get(moment.date())
            if bucket is None:
                continue
            metrics = message.get("metrics")
            _add_activity(bucket, role, metrics)
            _add_activity(hourly[moment.weekday()][moment.hour], role, metrics)
            day_chats.setdefault(moment.date(), set()).add(chat_index)
    active_days = 0
    longest_streak = 0
    current_streak = 0
    for day in ordered_days:
        day["conversations"] = len(day_chats.get(date.fromisoformat(day["date"]), ()))
        if day["messages"]:
            active_days += 1
            current_streak += 1
            longest_streak = max(longest_streak, current_streak)
        else:
            current_streak = 0
    return {
        "start": start.isoformat(),
        "end": today.isoformat(),
        "days": ordered_days,
        "hours": hourly,
        "active_days": active_days,
        "longest_streak": longest_streak,
    }


def _counts(source, fields):
    return {target: source[key] for key, target in fields if _count(source.get(key))}


class UsageAdapter(Protocol):
    def parse(self, payload, *, context_usage=False) -> dict:
        """Normalize one protocol event without changing its source data."""
        ...


class OllamaUsageAdapter:
    def parse(self, payload, *, context_usage=False):
        if not isinstance(payload, dict):
            return {}
        values = _counts(payload, (
            ('prompt_eval_count', 'input_tokens'),
            ('eval_count', 'output_tokens'),
            ('prompt_eval_cached_count', 'cache_read_tokens'),
        ))
        # The prompt includes the conversation sent to this model round.
        # Keep context as a snapshot; summing round totals counts history again.
        if 'input_tokens' in values and 'output_tokens' in values:
            values['context_tokens'] = values['input_tokens'] + values['output_tokens']
        duration = payload.get('eval_duration')
        if _number(duration) and duration > 0:
            values['generation_seconds'] = duration / 1_000_000_000
        return values


class OpenAIUsageAdapter:
    def parse(self, payload, *, context_usage=False):
        usage = payload.get('usage') if isinstance(payload, dict) else None
        if not isinstance(usage, dict):
            return {}
        values = _counts(usage, (
            ('prompt_tokens', 'input_tokens'),
            ('completion_tokens', 'output_tokens'),
        ))
        details = usage.get('prompt_tokens_details')
        cached = details.get('cached_tokens') if isinstance(details, dict) else None
        if not _count(cached):
            cached = usage.get('prompt_cache_hit_tokens')
        if _count(cached):
            values['cache_read_tokens'] = cached
        cost = usage.get('cost')
        if _number(cost):
            values['cost_usd'] = float(cost)
        return values


class OpenCodeUsageAdapter:
    def parse(self, payload, *, context_usage=False):
        if not isinstance(payload, dict):
            return {}
        values = {}
        tokens = payload.get('tokens')
        if isinstance(tokens, dict):
            values.update(_counts(tokens, (
                ('input', 'input_tokens'), ('output', 'output_tokens'),
            )))
            cache = tokens.get('cache')
            if isinstance(cache, dict):
                values.update(_counts(cache, (
                    ('read', 'cache_read_tokens'), ('write', 'cache_write_tokens'),
                )))
            if context_usage:
                parts = [tokens.get(key, 0) for key in ('input', 'output', 'reasoning')]
                if isinstance(cache, dict):
                    parts.extend(cache.get(key, 0) for key in ('read', 'write'))
                if all(_count(value) for value in parts):
                    values['context_tokens'] = sum(parts)
        cost = payload.get('cost')
        if _number(cost):
            values['cost_usd'] = float(cost)
        return values


def usage_adapter_for(profile) -> UsageAdapter:
    """Choose by wire protocol, regardless of local or hosted connection."""
    provider = profile.get('provider') if isinstance(profile, dict) else None
    if provider == 'Ollama':
        return OllamaUsageAdapter()
    if provider == 'OpenCode Local':
        return OpenCodeUsageAdapter()
    return OpenAIUsageAdapter()


def merge_usage(total, values, *, round_values=None):
    """Merge a normalized update into turn totals.

    Streaming APIs repeat cumulative counts within each model round. Passing
    that round's values counts only the delta, so repeated final chunks do not
    inflate totals. OpenCode events instead provide per-step increments.
    """
    for key, value in values.items():
        if key == 'context_tokens':
            total[key] = value
        else:
            previous = round_values.get(key, 0) if round_values is not None else 0
            total[key] = total.get(key, 0) + value - previous
        if round_values is not None:
            round_values[key] = value


_OPENCODE_GO_USAGE_URL = 'https://opencode.ai/zen/go/v1/usage'
_OPENCODE_DB_PATH = '~/.local/share/opencode/opencode.db'
_MAX_QUOTA_RESPONSE_BYTES = 1024 * 1024


def _opencode_db_candidates():
    """Return plausible OpenCode credential-store paths for this platform."""
    import os
    import sys
    from pathlib import Path

    home = Path.home()
    candidates = []
    if sys.platform == 'win32':
        local_app_data = os.environ.get('LOCALAPPDATA')
        if local_app_data:
            candidates.append(Path(local_app_data) / 'opencode' / 'opencode.db')
    elif sys.platform == 'darwin':
        candidates.append(
            home / 'Library' / 'Application Support' / 'opencode' / 'opencode.db')
    data_home = os.environ.get('XDG_DATA_HOME')
    if data_home:
        candidates.append(Path(data_home) / 'opencode' / 'opencode.db')
    candidates.append(Path(_OPENCODE_DB_PATH).expanduser())
    if sys.platform == 'darwin':
        candidates.append(home / '.local' / 'share' / 'opencode' / 'opencode.db')
    unique = []
    for path in candidates:
        if path not in unique:
            unique.append(path)
    return unique


class AccountQuotaAdapter:
    """Base adapter for fetching account-level subscription quota."""

    def fetch(self, profile, proxy_url: str = "") -> dict | None:
        return None


class OpenCodeQuotaAdapter(AccountQuotaAdapter):
    """Fetch OpenCode Go rolling and monthly quota from OpenCode."""

    def _resolve_api_key(self, profile) -> str:
        if isinstance(profile, dict):
            key = str(profile.get('api_key') or '').strip()
            if key:
                return key
        import sqlite3
        db_path = next(
            (path for path in _opencode_db_candidates() if path.is_file()),
            None,
        )
        if db_path is None:
            return ''
        try:
            uri = db_path.resolve().as_uri() + '?mode=ro'
            conn = sqlite3.connect(uri, uri=True, timeout=1.0)
            try:
                row = conn.execute(
                    "SELECT value FROM credential WHERE integration_id = 'opencode-go' AND active = 1 LIMIT 1"
                ).fetchone()
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - boundary: unreadable credential store
            return ''
        if not row or not row[0]:
            return ''
        raw = str(row[0]).strip()
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return str(
                    parsed.get('key') or parsed.get('token') or parsed.get('apiKey') or ''
                ).strip()
        except Exception:  # noqa: BLE001,S110 - boundary: malformed credential payload
            pass
        return raw

    def fetch(self, profile, proxy_url: str = "") -> dict | None:
        key = self._resolve_api_key(profile)
        if not key:
            return None
        req = urllib.request.Request(
            _OPENCODE_GO_USAGE_URL,
            headers={'Authorization': f'Bearer {key}', 'User-Agent': 'Skynet/1.0'},
        )
        try:
            with open_safely(req, timeout=5, proxy_url=str(proxy_url or '')) as resp:
                try:
                    raw = resp.read(_MAX_QUOTA_RESPONSE_BYTES + 1)
                except TypeError:  # minimal test doubles may omit the limit parameter
                    raw = resp.read()
            if len(raw) > _MAX_QUOTA_RESPONSE_BYTES:
                return None
            payload = json.loads(raw.decode('utf-8'))
        except Exception:  # noqa: BLE001 - boundary: quota lookup is optional
            return None
        usage = payload.get('usage') if isinstance(payload, dict) else None
        if not isinstance(usage, dict):
            return None
        result = {}
        for src_key, dst_key in (
            ('rolling', 'rolling_5h'), ('weekly', 'weekly'), ('monthly', 'monthly')
        ):
            entry = usage.get(src_key)
            if isinstance(entry, dict) and entry.get('percent') is not None:
                result[dst_key] = {
                    'percent': entry.get('percent'),
                    'status': str(entry.get('status') or ''),
                    'resets_at': str(entry.get('resetsAt') or ''),
                }
        return result or None


def quota_adapter_for(profile) -> AccountQuotaAdapter | None:
    """Return an account-quota adapter when the provider supports it."""
    provider = profile.get('provider') if isinstance(profile, dict) else None
    if provider in ('OpenCode Local', 'OpenCode API'):
        return OpenCodeQuotaAdapter()
    return None
