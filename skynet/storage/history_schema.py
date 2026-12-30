"""Schema upgrades, migration, and corrupt-database recovery for history."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import uuid
from pathlib import Path

from skynet.domain.chat_data import (
    SEARCH_FIELD_KEYS,
    chat_search_fields,
    compact_chat_for_storage,
)
from skynet.storage.history_codec import _CHAT_COLUMN_KEYS, _message_rows
from skynet.storage.history_sql import (
    _BACKFILL_SQL,
    _FTS_REBUILD_SQL,
    _FTS_SCHEMA_STATEMENTS,
    _MESSAGE_SELECT,
    _MESSAGE_UPSERT,
    _SCHEMA_COLUMNS,
    _SCHEMA_STATEMENTS,
    _SEARCH_BACKFILL_STATEMENTS,
    _SEARCH_FIELDS_UPDATE,
)
from skynet.storage.paths import StorageError, apply_private_mode

SCHEMA_VERSION = 7
# Large legacy profiles migrate on the next explicit maintenance pass rather
# than blocking startup for tens of seconds. Small profiles migrate in place.
DEFERRED_MIGRATION_BYTES = 64 * 1024 * 1024
# Trigram FTS5 expands text several-fold and indexes every search projection
# in one transaction. Skip inline FTS5 creation on profiles above this budget
# so startup stays fast and search falls back to LIKE queries.
DEFERRED_FTS_BYTES = 8 * 1024 * 1024

log = logging.getLogger(__name__)


def ensure_schema(connection, path: Path, deferred_bytes: int) -> None:
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if version > SCHEMA_VERSION:
        raise StorageError(
            "Conversation history was written by a newer version of Skynet "
            f"(database schema {version}, supported {SCHEMA_VERSION}). "
            "Upgrade Skynet before using this profile."
        )
    if version == SCHEMA_VERSION:
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in _SCHEMA_STATEMENTS:
            connection.execute(statement)
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(conversations)")
        }
        for name, declaration in _SCHEMA_COLUMNS:
            if name not in columns:
                connection.execute(
                    f"ALTER TABLE conversations ADD COLUMN {name} {declaration}"
                )
        if version < 2:
            connection.execute(_BACKFILL_SQL)
        if version < 3:
            for statement in _SEARCH_BACKFILL_STATEMENTS:
                connection.execute(statement)
        if version < 4:
            _backfill_search_fields(connection)
        if version < 5:
            pending = connection.execute(
                "SELECT COUNT(*), coalesce(sum(length(payload)), 0) "
                "FROM conversations WHERE payload_version < 2"
            ).fetchone()
            pending_bytes = int(pending[1] or 0) if pending is not None else 0
            if pending_bytes > deferred_bytes:
                log.info(
                    "Deferred message migration for %s conversations "
                    "(%s MB); run Compact and vacuum to migrate.",
                    pending[0] if pending is not None else 0,
                    round(pending_bytes / 1_000_000, 1),
                )
            else:
                _migrate_messages(connection)
        if version < 7:
            _ensure_search_fts(connection, min(deferred_bytes, DEFERRED_FTS_BYTES))
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
    except Exception:  # boundary: best-effort
        connection.rollback()
        raise
    log.info("Initialized conversation database schema %s at %s", SCHEMA_VERSION, path)


def _ensure_search_fts(connection, max_search_bytes: int = DEFERRED_FTS_BYTES) -> None:
    """Create and populate the trigram FTS5 index when SQLite supports it."""
    pending = connection.execute(
        "SELECT COUNT(*), coalesce(sum(length(search_text)), 0) "
        "FROM conversations"
    ).fetchone()
    row_count = int(pending[0] or 0) if pending is not None else 0
    search_bytes = int(pending[1] or 0) if pending is not None else 0
    if search_bytes > max_search_bytes:
        log.info(
            "Skipped trigram FTS5 index for %s conversations (%s MB of search "
            "text); falling back to LIKE search.",
            row_count,
            round(search_bytes / 1_000_000, 1),
        )
        return
    try:
        for statement in _FTS_SCHEMA_STATEMENTS:
            connection.execute(statement)
        if row_count > 0:
            connection.execute(_FTS_REBUILD_SQL)
    except sqlite3.OperationalError as exc:
        log.warning(
            "SQLite FTS5 trigram index is unavailable; falling back to LIKE search (%s)",
            exc,
        )


def _backfill_search_fields(connection) -> None:
    """Populate field-specific search projections for existing rows.

    Schema 4 adds one projection per advanced-search scope. Running the
    same Python extractor used for new writes keeps migration and live
    saves consistent without duplicating the rule in SQLite JSON SQL.
    """
    chat_ids = [
        str(row["id"])
        for row in connection.execute("SELECT id FROM conversations")
    ]
    updates = []
    migrated = 0
    for chat_id in chat_ids:
        row = connection.execute(
            "SELECT payload, payload_version FROM conversations WHERE id = ?",
            (chat_id,),
        ).fetchone()
        if row is None:
            continue
        try:
            chat = json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(chat, dict):
            continue
        try:
            if int(row["payload_version"] or 1) >= 2:
                # Do not call load_chat() here: this runs before the
                # thread-local connection has been published, and a second
                # connection would lock the migration transaction.
                message_rows = list(connection.execute(_MESSAGE_SELECT, (chat_id,)))
                messages = []
                for message_row in message_rows:
                    message = json.loads(message_row["payload"])
                    if isinstance(message, dict):
                        messages.append(message)
                chat["messages"] = messages
                compact_chat_for_storage({"messages": messages})
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            log.warning("Could not backfill search fields for %s: %s", chat_id, exc)
            continue
        fields = chat_search_fields(chat)
        updates.append(tuple(
            fields.get(key, "") for key in SEARCH_FIELD_KEYS
        ) + (chat_id,))
        migrated += 1
        if len(updates) >= 50:
            connection.executemany(_SEARCH_FIELDS_UPDATE, updates)
            updates.clear()
    if updates:
        connection.executemany(_SEARCH_FIELDS_UPDATE, updates)
    if migrated:
        log.info(
            "Backfilled advanced search fields for %s conversations", migrated)


def _migrate_messages(connection) -> None:
    """Move message payloads into the v5 message table in bounded batches.

    Rows committed before an interruption carry ``payload_version=2`` and
    are skipped on the next start. The schema version is only advanced after
    this pass returns.
    """
    cursor = connection.execute(
        "SELECT id, payload, payload_version FROM conversations")
    migrated = 0
    while True:
        rows = cursor.fetchmany(8)
        if not rows:
            break
        for row in rows:
            try:
                version = int(row["payload_version"] or 1)
            except (TypeError, ValueError):
                version = 1
            if version >= 2:
                continue
            try:
                chat = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                log.warning("Skipping unreadable history row %s during migration",
                            row["id"])
                continue
            if not isinstance(chat, dict):
                continue
            chat.setdefault("id", str(row["id"]))
            messages = chat.get("messages")
            if not isinstance(messages, list):
                log.warning("Skipping invalid messages for %s during migration",
                            row["id"])
                continue
            compact_chat_for_storage(chat)
            message_rows = _message_rows(chat)
            metadata = {
                key: value for key, value in chat.items()
                if key != "messages" and key not in _CHAT_COLUMN_KEYS
            }
            payload = json.dumps(
                metadata, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False)
            connection.execute(
                "DELETE FROM conversation_messages WHERE conversation_id = ?",
                (str(row["id"]),),
            )
            if message_rows:
                connection.executemany(_MESSAGE_UPSERT, message_rows)
            connection.execute(
                "UPDATE conversations SET payload = ?, payload_version = 2 "
                "WHERE id = ?",
                (payload, str(row["id"])),
            )
            migrated += 1
    if migrated:
        log.info("Migrated messages for %s conversations to schema 5", migrated)


def recover_database(path: Path, close, error: Exception) -> str:
    """Preserve the broken database and return the warning for this session."""
    close()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex
    stem = path.stem
    suffix = path.suffix
    preserved: list[str] = []
    for sidecar in ("", "-wal", "-shm", "-journal"):
        source = Path(str(path) + sidecar)
        if not source.exists():
            continue
        target = path.with_name(f"{stem}.corrupt-{stamp}{suffix}{sidecar}")
        try:
            os.replace(source, target)
            apply_private_mode(target, 0o600)
            preserved.append(str(target))
        except OSError as exc:
            log.error("Could not preserve corrupt history database %s: %s", source, exc)
            raise StorageError(
                f"Conversation history could not be read and could not be "
                f"preserved ({source}: {exc})."
            ) from error
    log.error("Recovered from corrupt conversation database: %s", error)
    return (
        "Conversation history could not be read. A new history database was "
        "started"
        + (f"; the previous files were preserved at {', '.join(preserved)}."
           if preserved else ".")
    )
