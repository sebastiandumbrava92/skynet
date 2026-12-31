from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from pathlib import Path

from skynet.domain import Chat
from skynet.domain.chat_data import (
    SEARCH_FIELD_KEYS,
    chat_search_fields,
    compact_chat_for_storage,
    search_scopes,
    search_terms,
)
from skynet.storage.config_store import atomic_write_text
from skynet.storage.history_codec import (
    _CHAT_COLUMN_KEYS,
    _MESSAGE_CHAIN_KEY,
    _clear_chat_metadata,
    _model_list,
    _prepare_conversation,
)
from skynet.storage.history_limits import HistoryLimits
from skynet.storage.history_schema import (
    DEFERRED_MIGRATION_BYTES,
    ensure_schema,
    recover_database,
)
from skynet.storage.history_sql import (
    _FTS_REBUILD_SQL,
    _MESSAGE_SELECT,
    _SEARCH_FIELD_COLUMNS,
    _SEARCH_SCOPE_UPDATE,
    _SELECT_CHATS,
    _UPSERT,
)
from skynet.storage.history_writes import (
    _append_conversation,
    _sync_message_rows,
)
from skynet.storage.lazy_messages import LazyMessages
from skynet.storage.paged_messages import PagedMessages
from skynet.storage.paths import StorageError, StorageInfo, apply_private_mode
from skynet.storage.revisions import (
    delete_all_revisions,
    delete_chat_revisions,
    load_revisions,
    record_chat_revisions,
)

log = logging.getLogger(__name__)


class HistoryMaintenanceCancelled(Exception):
    """Raised between maintenance batches when shutdown cancels the job."""


def _like_pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _fts_match_expression(columns: list[str], terms: list[str], mode: str) -> str | None:
    """Build an FTS5 trigram MATCH expression when eligible, or None to use LIKE."""
    if not columns or not terms:
        return None
    if mode == "all":
        eligible = [term for term in terms if len(term) >= 3]
        if not eligible:
            return None
        col_prefix = (
            f"{columns[0]} : " if len(columns) == 1
            else "{" + " ".join(columns) + "} : "
        )
        return " AND ".join(f"{col_prefix}{_fts_phrase(term)}" for term in eligible)
    if any(len(term) < 3 for term in terms):
        return None
    col_prefix = (
        f"{columns[0]} : " if len(columns) == 1
        else "{" + " ".join(columns) + "} : "
    )
    joiner = " OR " if mode == "any" else " AND "
    return joiner.join(f"{col_prefix}{_fts_phrase(term)}" for term in terms)


class _CorruptHistory(sqlite3.DatabaseError):
    """A failed integrity check, as distinct from an unavailable database."""


def _is_corruption(error: sqlite3.DatabaseError) -> bool:
    code = getattr(error, "sqlite_errorcode", 0) & 0xff
    return isinstance(error, _CorruptHistory) or code in (
        sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


class HistoryStore:
    """Own the conversation database.

    One connection is cached per thread. The GUI thread reads during startup;
    the save coordinator's writer thread owns the write connection. Connections
    are registered so coordinated shutdown can close every one, including ones
    opened by worker threads. They are still never shared for concurrent use;
    only ``close()`` reaches across threads, after the caller has stopped those
    workers.
    """

    def __init__(self, storage: StorageInfo):
        self.storage = storage
        self.load_warning = ""
        self._connections: dict[int, sqlite3.Connection] = {}
        self._connection_lock = threading.Lock()
        self._closed = False
        self._recovered = False

    @property
    def path(self) -> Path:
        return self.storage.db_path

    @property
    def _secure_delete_marker(self) -> Path:
        return self.path.with_name(self.path.name + ".secure-delete-pending")

    # -- connection and schema ------------------------------------------------

    def _precreate(self) -> None:
        if self.path.exists():
            return
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return
        else:
            os.close(fd)

    def _repair_modes(self) -> None:
        candidates = [Path(str(self.path) + suffix)
                      for suffix in ("", "-wal", "-shm")]
        candidates.append(self._secure_delete_marker)
        for candidate in candidates:
            if candidate.exists():
                apply_private_mode(candidate, 0o600)

    def connection(self) -> sqlite3.Connection:
        thread_id = threading.get_ident()
        with self._connection_lock:
            if self._closed:
                raise StorageError("Conversation history is closed.")
            connection = self._connections.get(thread_id)
            if connection is not None:
                return connection
            self.storage.home.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._precreate()
            # The registry closes every connection during coordinated shutdown,
            # which can run on the GUI thread after the owning workers stop.
            connection = sqlite3.connect(
                str(self.path), timeout=5.0, check_same_thread=False)
            connection.row_factory = sqlite3.Row
            try:
                connection.execute("PRAGMA busy_timeout = 5000")
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = FULL")
                connection.execute("PRAGMA foreign_keys = ON")
                # Deleted rows are not overwritten in free pages; this profile
                # favors write throughput over guaranteed erasure.
                connection.execute("PRAGMA secure_delete = OFF")
                # Only takes effect for a new database; harmless afterwards.
                connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
                self._ensure_schema(connection)
            except Exception:  # boundary: best-effort
                connection.close()
                raise
            self._connections[thread_id] = connection
            self._repair_modes()
            return connection

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        ensure_schema(connection, self.path, DEFERRED_MIGRATION_BYTES)

    # -- recovery -------------------------------------------------------------

    def _recover(self, error: Exception) -> None:
        self.load_warning = recover_database(self.path, self.close, error)
        # The recovery callback closes every connection before replacing the
        # database. The same store must be able to open the fresh file.
        with self._connection_lock:
            self._closed = False

    # -- reads ---------------------------------------------------------------

    def load_all(self) -> list[dict]:
        self.load_warning = ""
        try:
            connection = self.connection()
            try:
                db_size = self.path.stat().st_size if self.path.exists() else 0
            except OSError:
                db_size = 0
            if db_size <= DEFERRED_MIGRATION_BYTES:
                check = connection.execute("PRAGMA quick_check(1)").fetchone()
                if check is None or str(check[0]).lower() != "ok":
                    raise _CorruptHistory(
                        f"quick_check: {check[0] if check else 'no result'}"
                    )
            rows = list(connection.execute(_SELECT_CHATS))
        except sqlite3.DatabaseError as exc:
            if not _is_corruption(exc):
                raise StorageError(
                    f"Conversation history is temporarily unavailable ({exc}). "
                    "The database has been left unchanged; try opening the profile again."
                ) from exc
            self._recover(exc)
            try:
                connection = self.connection()
                rows = list(connection.execute(_SELECT_CHATS))
            except sqlite3.DatabaseError as second:
                self.load_warning = (
                    "Conversation history is unavailable and a fresh database could "
                    f"not be created ({second})."
                )
                log.error("Could not create a usable conversation database: %s", second)
                raise StorageError(self.load_warning) from second
        chats: list[dict] = []
        # Only metadata is selected. Materialize the cursor inside the recovery
        # boundary above so errors while stepping it also preserve the database.
        for row in rows:
            try:
                chat = json.loads(row["metadata"]) if row["metadata"] else None
            except (TypeError, json.JSONDecodeError):
                log.warning("Skipping unreadable conversation metadata %s", row["id"])
                continue
            if not isinstance(chat, dict):
                log.warning("Skipping unreadable conversation metadata %s", row["id"])
                continue
            chat.pop("messages", None)
            chat.pop(_MESSAGE_CHAIN_KEY, None)
            chat.setdefault("id", row["id"])
            try:
                chat["message_count"] = max(0, int(row["message_count"] or 0))
                chat["content_chars"] = max(0, int(row["content_chars"] or 0))
            except (TypeError, ValueError, OverflowError):
                log.warning("Skipping unreadable conversation metadata %s", row["id"])
                continue
            chat["preview"] = row["preview"] or ""
            models = _model_list(row["message_models"])
            if models:
                chat["message_models"] = models
            elif not isinstance(chat.get("message_models"), list):
                chat["message_models"] = []
            try:
                payload_version = int(row["payload_version"] or 1)
            except (TypeError, ValueError):
                payload_version = 1
            on_load = lambda target=chat: _clear_chat_metadata(target)
            if payload_version >= 2:
                chat["messages"] = PagedMessages(
                    chat["id"], chat["message_count"],
                    load_recent=lambda count, chat_id=chat["id"]:
                        self.load_recent(chat_id, count),
                    load_before=lambda before, count, chat_id=chat["id"]:
                        self.load_before(chat_id, before, count),
                    load_all=lambda chat_id=chat["id"]: self.load_chat(chat_id),
                    on_first_load=on_load,
                )
            else:
                chat["messages"] = LazyMessages(
                    self.load_chat, chat["id"], on_load=on_load)
            chats.append(chat)
        return chats

    def load_chat(self, chat_id: str) -> list[dict]:
        """Read one conversation's messages, compacting legacy duplication."""
        if not isinstance(chat_id, str) or not chat_id:
            return []
        try:
            connection = self.connection()
            row = connection.execute(
                "SELECT payload, payload_version FROM conversations WHERE id = ?",
                (chat_id,),
            ).fetchone()
        except sqlite3.DatabaseError as exc:
            raise StorageError(
                f"Could not read conversation {chat_id}: {exc}. Try opening it again."
            ) from exc
        if row is None:
            raise StorageError(f"Conversation {chat_id} is no longer available on disk.")
        try:
            version = int(row["payload_version"] or 1)
        except (TypeError, ValueError):
            version = 1
        if version >= 2:
            try:
                message_rows = list(connection.execute(_MESSAGE_SELECT, (chat_id,)))
            except sqlite3.DatabaseError as exc:
                raise StorageError(
                    f"Could not read conversation {chat_id}: {exc}. Try opening it again."
                ) from exc
            if message_rows:
                messages = []
                for message_row in message_rows:
                    try:
                        message = json.loads(message_row["payload"])
                    except (TypeError, json.JSONDecodeError) as exc:
                        raise StorageError(
                            f"Conversation {chat_id} has an unreadable message."
                        ) from exc
                    if isinstance(message, dict):
                        messages.append(message)
                # v2 message rows are written already compacted; avoid
                # rescanning every tool event on each read.
                return messages
            # A partially migrated row may still carry messages in its payload.
            try:
                chat = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                chat = {}
            legacy_messages = chat.get("messages") if isinstance(chat, dict) else None
            if isinstance(legacy_messages, list):
                compact_chat_for_storage(chat)
                return legacy_messages
            return []
        try:
            chat = json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise StorageError(f"Conversation {chat_id} has an unreadable payload.") from exc
        if not isinstance(chat, dict):
            raise StorageError(f"Conversation {chat_id} has an invalid payload.")
        legacy_messages = chat.get("messages")
        if not isinstance(legacy_messages, list):
            raise StorageError(f"Conversation {chat_id} has invalid messages.")
        compact_chat_for_storage(chat)
        return legacy_messages

    def load_file_revisions(self, chat_id: str) -> list[dict]:
        """Return stored exact file revisions for one conversation."""
        if not isinstance(chat_id, str) or not chat_id:
            return []
        try:
            return load_revisions(self.connection(), chat_id)
        except sqlite3.DatabaseError as exc:
            log.warning("Could not read file revisions for %s: %s", chat_id, exc)
            return []

    def load_recent(self, chat_id: str, count: int) -> list[dict]:
        """Load the newest ``count`` messages without decoding older pages."""
        count = max(0, int(count))
        if not count:
            return []
        if not isinstance(chat_id, str) or not chat_id:
            return []
        try:
            connection = self.connection()
            row = connection.execute(
                "SELECT payload_version FROM conversations WHERE id = ?",
                (chat_id,),
            ).fetchone()
            if row is None:
                return []
            version = int(row["payload_version"] or 1)
            if version >= 2:
                rows = list(connection.execute(
                    "SELECT payload FROM conversation_messages "
                    "WHERE conversation_id = ? ORDER BY ordinal DESC LIMIT ?",
                    (chat_id, count),
                ))
                if rows:
                    messages = []
                    for message_row in reversed(rows):
                        message = json.loads(message_row["payload"])
                        if isinstance(message, dict):
                            messages.append(message)
                    return messages
        except (sqlite3.DatabaseError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError(
                f"Could not read conversation {chat_id}: {exc}. Try opening it again."
            ) from exc
        messages = self.load_chat(chat_id)
        return messages[-count:]

    def load_before(self, chat_id: str, before_ordinal: int, count: int) -> list[dict]:
        """Load up to ``count`` messages immediately before an ordinal."""
        count = max(0, int(count))
        before_ordinal = max(0, int(before_ordinal))
        if not count or not before_ordinal:
            return []
        if not isinstance(chat_id, str) or not chat_id:
            return []
        try:
            connection = self.connection()
            row = connection.execute(
                "SELECT payload_version FROM conversations WHERE id = ?",
                (chat_id,),
            ).fetchone()
            if row is None:
                return []
            version = int(row["payload_version"] or 1)
            if version >= 2:
                rows = list(connection.execute(
                    "SELECT payload FROM conversation_messages "
                    "WHERE conversation_id = ? AND ordinal < ? "
                    "ORDER BY ordinal DESC LIMIT ?",
                    (chat_id, before_ordinal, count),
                ))
                if rows:
                    messages = []
                    for message_row in reversed(rows):
                        message = json.loads(message_row["payload"])
                        if isinstance(message, dict):
                            messages.append(message)
                    return messages
        except (sqlite3.DatabaseError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError(
                f"Could not read conversation {chat_id}: {exc}. Try opening it again."
            ) from exc
        messages = self.load_chat(chat_id)
        return messages[max(0, before_ordinal - count):before_ordinal]

    def search_chat_ids(self, query: str, *, fields=None,
                        mode: str = "phrase") -> set[str]:
        """Return conversations matching a casefolded query.

        With no ``fields`` this uses the combined projection. Advanced History
        searches pass one or more :data:`SEARCH_FIELD_KEYS` and a match mode so
        only the selected content scopes are considered. Everything runs
        against persisted projections rather than conversation payloads.
        """
        text = query.casefold().strip() if isinstance(query, str) else ""
        if not text:
            return set()
        if fields is None and mode == "phrase":
            where_sql = "search_text LIKE ? ESCAPE '\\'"
            parameters = [_like_pattern(text)]
            fts_expr = _fts_match_expression(["search_text"], [text], "phrase")
        else:
            selected = [_SEARCH_FIELD_COLUMNS[key] for key in search_scopes(fields)]
            if not selected:
                return set()
            terms = search_terms(text, mode)
            if not terms:
                return set()
            groups = []
            parameters = []
            for term in terms:
                groups.append("(" + " OR ".join(
                    f"{column} LIKE ? ESCAPE '\\'" for column in selected
                ) + ")")
                parameters.extend([_like_pattern(term)] * len(selected))
            joiner = " AND " if mode == "all" else " OR "
            where_sql = joiner.join(groups)
            fts_expr = _fts_match_expression(selected, terms, mode)
        try:
            connection = self.connection()
            if fts_expr is not None:
                fts_sql = (
                    "SELECT id FROM conversations "
                    "WHERE rowid IN ("
                    "SELECT rowid FROM conversation_search_fts "
                    "WHERE conversation_search_fts MATCH ?"
                    f") AND ({where_sql})"
                )
                try:
                    rows = connection.execute(fts_sql, [fts_expr, *parameters])
                    return {str(row["id"]) for row in rows}
                except sqlite3.OperationalError:
                    pass
            rows = connection.execute(
                f"SELECT id FROM conversations WHERE {where_sql}", parameters)
            return {str(row["id"]) for row in rows}
        except (sqlite3.Error, StorageError) as exc:
            log.warning("Could not search conversation index: %s", exc)
            return set()

    def search_fields_for_chat(self, chat_id: str) -> dict[str, str]:
        """Read scoped result previews without opening a conversation payload."""
        if not isinstance(chat_id, str) or not chat_id:
            return {}
        columns = ', '.join(_SEARCH_FIELD_COLUMNS.values())
        try:
            row = self.connection().execute(
                f"SELECT {columns} FROM conversations WHERE id = ?", (chat_id,)).fetchone()
        except (sqlite3.Error, StorageError) as exc:
            log.warning("Could not read conversation search fields: %s", exc)
            return {}
        return {key: str(row[column] or '') for key, column in _SEARCH_FIELD_COLUMNS.items()} if row else {}

    def search_fields_for_chats(self, chat_ids) -> dict[str, dict[str, str]]:
        """Read scoped result previews for many conversations in batches."""
        ids = []
        seen = set()
        for chat_id in chat_ids if chat_ids is not None else ():
            if (isinstance(chat_id, str) and chat_id
                    and chat_id not in seen):
                seen.add(chat_id)
                ids.append(chat_id)
        if not ids:
            return {}
        columns = ', '.join(_SEARCH_FIELD_COLUMNS.values())
        result: dict[str, dict[str, str]] = {}
        try:
            connection = self.connection()
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                placeholders = ','.join('?' for _ in chunk)
                rows = connection.execute(
                    f"SELECT id, {columns} FROM conversations "
                    f"WHERE id IN ({placeholders})",
                    chunk,
                )
                for row in rows:
                    result[str(row["id"])] = {
                        key: str(row[column] or '')
                        for key, column in _SEARCH_FIELD_COLUMNS.items()
                    }
        except (sqlite3.Error, StorageError) as exc:
            log.warning(
                "Could not read conversation search fields: %s", exc)
        return result

    def search_text_for_chat(self, chat_id: str) -> str:
        """Return the persisted search projection for one conversation."""
        if not isinstance(chat_id, str) or not chat_id:
            return ""
        try:
            row = self.connection().execute(
                "SELECT search_text FROM conversations WHERE id = ?",
                (chat_id,),
            ).fetchone()
        except (sqlite3.Error, StorageError) as exc:
            log.warning("Could not read conversation search text: %s", exc)
            return ""
        return str(row["search_text"] or "") if row is not None else ""

    # -- writes --------------------------------------------------------------

    def _full_write_candidates(self, connection, chats, deleted, limits,
                               normalized, append_changes,
                               failed_ids: set[str] | None = None):
        """Try incremental appends and return chats that need a full write."""
        full_writes: list[tuple[dict, bool]] = []
        for chat in chats:
            if not isinstance(chat, dict):
                continue
            chat_id = chat.get("id")
            if not isinstance(chat_id, str) or not chat_id or chat_id in deleted:
                continue
            change = (append_changes or {}).get(chat_id)
            if not isinstance(change, dict):
                full_writes.append((chat, normalized))
                continue
            try:
                if _append_conversation(connection, chat, change, limits):
                    # Commit each append independently before any full-write
                    # revision transaction begins below.
                    connection.commit()
                    continue
            except (TypeError, ValueError, sqlite3.DatabaseError) as exc:
                connection.rollback()
                log.warning("Append write fell back for %s: %s", chat_id, exc)
            try:
                full_writes.append(
                    (self._fallback_chat(chat, chat_id, change), False))
            except (StorageError, TypeError, ValueError) as exc:
                if failed_ids is not None:
                    failed_ids.add(chat_id)
                log.warning("Could not fall back to full write for %s: %s",
                            chat_id, exc)
        return full_writes

    def _fallback_chat(self, chat, chat_id, change):
        fallback_chat = dict(chat)
        try:
            messages = self.load_chat(chat_id)
        except StorageError:
            in_memory = chat.get("messages")
            if isinstance(in_memory, list):
                messages = list(in_memory)
            elif int(change.get("base_count", -1)) == 0:
                messages = []
            else:
                raise
        for ordinal, message in change.get("messages") or ():
            if not isinstance(message, dict):
                continue
            if int(ordinal) == len(messages):
                messages.append(message)
        fallback_chat["messages"] = messages
        return fallback_chat

    @staticmethod
    def _existing_hashes(connection, full_writes):
        existing: dict[str, str] = {}
        candidate_ids = [str(item[0]["id"]) for item in full_writes]
        for start in range(0, len(candidate_ids), 500):
            chunk = candidate_ids[start:start + 500]
            placeholders = ",".join("?" for _ in chunk)
            for row in connection.execute(
                f"SELECT id, content_hash FROM conversations WHERE id IN ({placeholders})",
                chunk,
            ):
                existing[row["id"]] = row["content_hash"]
        return existing

    def sync(self, chats: list[dict], deleted_chat_ids=None, *,
             secure_delete: bool = False,
             limits: HistoryLimits | None = None,
             normalized: bool = False,
             append_changes: dict | None = None,
             failed_ids: set[str] | None = None) -> bool:
        """Write the supplied changed conversations and explicit deletions.

        The caller supplies only dirty chats. Omitted conversations are left
        untouched so a second writer cannot delete rows it never knew about.
        When ``secure_delete`` is set, a delete also vacuums the database so
        the removed rows are not left behind in free pages. A persisted
        pending marker lets a failed or interrupted erase be retried later.
        Returns ``True`` when no secure erase remains pending.
        ``limits`` applies persisted-history detail and search-scope policy.
        ``normalized`` means the caller already produced disposable,
        schema-normalized chats, so no second full copy is needed.
        """
        limits = limits or HistoryLimits()
        if not isinstance(chats, list):
            chats = []
        deleted = {
            chat_id for chat_id in (deleted_chat_ids or ())
            if isinstance(chat_id, str) and chat_id
        }
        pending_erase = bool(secure_delete or self.has_pending_secure_delete())
        if not chats and not deleted:
            if not pending_erase:
                return True
            self.connection()
            return self._complete_secure_delete()
        connection = self.connection()
        full_writes = self._full_write_candidates(
            connection, chats, deleted, limits, normalized, append_changes,
            failed_ids=failed_ids)
        if not full_writes and not deleted:
            if not pending_erase:
                return True
            return self._complete_secure_delete()

        if pending_erase:
            self._mark_secure_delete_pending()
        existing = self._existing_hashes(connection, full_writes)

        secure_pragma = False
        if secure_delete and deleted:
            try:
                connection.execute("PRAGMA secure_delete = ON")
                secure_pragma = True
            except sqlite3.DatabaseError as exc:
                log.warning("Could not enable secure_delete for deletion: %s", exc)
        try:
            with connection:
                changed: list[tuple] = []
                message_changes: list[tuple[str, list[tuple]]] = []
                for chat, is_normalized in full_writes:
                    chat_id = chat["id"]
                    raw_messages = chat.get("messages")
                    raw_project_root = chat.get("project_root", "")
                    try:
                        # Capture exact snapshots before normalization strips the
                        # transient revision_snapshot key from shared message dicts.
                        record_chat_revisions(
                            connection, chat_id, raw_messages,
                            project_root=raw_project_root)
                        if is_normalized:
                            conversation = chat
                            for key in _CHAT_COLUMN_KEYS:
                                conversation.pop(key, None)
                        else:
                            source = {
                                key: value for key, value in chat.items()
                                if key not in _CHAT_COLUMN_KEYS
                            }
                            conversation = Chat.from_dict(source).to_dict()
                        row, message_rows, digest = _prepare_conversation(
                            conversation, limits)
                    except (TypeError, ValueError) as exc:
                        if failed_ids is not None:
                            failed_ids.add(chat_id)
                        log.warning("Skipping unserializable conversation %s: %s", chat_id, exc)
                        continue
                    if existing.get(chat_id) == digest:
                        continue
                    changed.append(row)
                    message_changes.append((chat_id, message_rows))
                if changed:
                    connection.executemany(_UPSERT, changed)
                for chat_id, message_rows in message_changes:
                    _sync_message_rows(connection, chat_id, message_rows)
                if deleted:
                    for chat_id in deleted:
                        delete_chat_revisions(connection, chat_id)
                    connection.executemany(
                        "DELETE FROM conversation_messages WHERE conversation_id = ?",
                        [(chat_id,) for chat_id in deleted],
                    )
                    connection.executemany(
                        "DELETE FROM conversations WHERE id = ?",
                        [(chat_id,) for chat_id in deleted],
                    )
        finally:
            if secure_pragma:
                try:
                    connection.execute("PRAGMA secure_delete = OFF")
                except sqlite3.DatabaseError as exc:
                    log.warning("Could not restore secure_delete pragma: %s", exc)
        if pending_erase:
            return self._complete_secure_delete()
        return True

    def compact_all(self, limits: HistoryLimits | None = None, *,
                    cancelled=None) -> int:
        """Rewrite every stored conversation through the current limits.

        Rows whose compacted payload is byte-identical are left untouched.
        Returns the number of rewritten rows. Cancellation is checked only
        between committed batches, never in the middle of a transaction or a
        VACUUM.
        """
        limits = limits or HistoryLimits()
        connection = self.connection()
        changed: list[tuple] = []
        message_changes: list[tuple[str, list[tuple]]] = []
        revisions_touched = 0
        rewritten = 0
        cursor = connection.execute(
            "SELECT id, payload, payload_version, content_hash FROM conversations")
        while True:
            if cancelled is not None and cancelled():
                raise HistoryMaintenanceCancelled()
            rows = cursor.fetchmany(8)
            if not rows:
                break
            for row in rows:
                chat_id = str(row["id"])
                try:
                    chat = json.loads(row["payload"])
                except (TypeError, json.JSONDecodeError):
                    log.warning("Skipping unreadable history row %s", chat_id)
                    continue
                if not isinstance(chat, dict):
                    continue
                try:
                    chat["id"] = chat_id
                    chat["messages"] = self.load_chat(chat_id)
                    revisions_touched += record_chat_revisions(
                        connection, chat_id, chat.get("messages"),
                        project_root=chat.get("project_root", ""))
                    normalized = Chat.from_dict(chat).to_dict()
                    prepared, message_rows, digest = _prepare_conversation(
                        normalized, limits)
                except (TypeError, ValueError, StorageError) as exc:
                    log.warning("Skipping unserializable history row %s: %s",
                                chat_id, exc)
                    continue
                legacy = int(row["payload_version"] or 1) < 2
                if not legacy and row["content_hash"] == digest:
                    continue
                changed.append(prepared)
                message_changes.append((chat_id, message_rows))
                rewritten += 1
            if changed or revisions_touched:
                with connection:
                    if changed:
                        connection.executemany(_UPSERT, changed)
                    for chat_id, message_rows in message_changes:
                        _sync_message_rows(connection, chat_id, message_rows)
                changed.clear()
                message_changes.clear()
                revisions_touched = 0
        return rewritten

    def rebuild_search_index(self, scope: str = "all", *, cancelled=None) -> int:
        """Recompute every persisted search projection with one scope."""
        connection = self.connection()
        updated = 0
        cursor = connection.execute(
            "SELECT id, payload, payload_version FROM conversations")
        while True:
            if cancelled is not None and cancelled():
                raise HistoryMaintenanceCancelled()
            rows = cursor.fetchmany(8)
            if not rows:
                break
            changes = []
            for row in rows:
                try:
                    chat = json.loads(row["payload"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(chat, dict):
                    continue
                try:
                    chat["id"] = str(row["id"])
                    chat["messages"] = self.load_chat(str(row["id"]))
                except StorageError as exc:
                    log.warning("Skipping search rebuild for %s: %s", row["id"], exc)
                    continue
                fields = chat_search_fields(chat, scope=scope)
                changes.append((
                    fields["all"],
                    *(fields.get(key, "") for key in SEARCH_FIELD_KEYS),
                    str(row["id"]),
                ))
            if changes:
                with connection:
                    connection.executemany(_SEARCH_SCOPE_UPDATE, changes)
                updated += len(changes)
        return updated

    def maintenance_stats(self) -> dict:
        """Return lightweight history maintenance counters."""
        connection = self.connection()
        conversations = int(
            connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
        legacy = int(connection.execute(
            "SELECT COUNT(*) FROM conversations WHERE payload_version < 2"
        ).fetchone()[0])
        size = 0
        wal_size = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                part = Path(str(self.path) + suffix).stat().st_size
            except OSError:
                continue
            if suffix == "-wal":
                wal_size = part
            size += part
        return {
            "path": str(self.path),
            "bytes": size,
            "wal_bytes": wal_size,
            "conversations": conversations,
            "legacy_conversations": legacy,
        }

    def _mark_secure_delete_pending(self) -> None:
        try:
            atomic_write_text(self._secure_delete_marker, "pending\n")
        except OSError as exc:
            log.warning("Could not record pending secure delete: %s", exc)

    def _clear_secure_delete_pending(self) -> None:
        try:
            self._secure_delete_marker.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Could not clear pending secure delete marker: %s", exc)

    def has_pending_secure_delete(self) -> bool:
        """Return whether a secure erase still needs to be retried."""
        try:
            return self._secure_delete_marker.exists()
        except OSError:
            return False

    def _complete_secure_delete(self) -> bool:
        if self.vacuum():
            self._clear_secure_delete_pending()
            return True
        self._mark_secure_delete_pending()
        return False

    def retry_secure_delete_pending(self) -> bool:
        """Retry an incomplete secure erase, returning True when none remains."""
        if not self.has_pending_secure_delete():
            return True
        return self._complete_secure_delete()

    def vacuum(self) -> bool:
        """Rewrite the database so deleted rows are not left in free pages.

        This is best-effort and deliberately runs outside the delete
        transaction. A failure is logged but never re-raises, so it cannot
        undo a deletion that already committed. Returns ``False`` unless both
        the rewrite and the WAL truncation finish, because otherwise deleted
        page images can remain in the database or WAL files.
        """
        try:
            connection = self.connection()
            # Rebuild FTS5 before VACUUM so deleted trigram segments are purged
            # and VACUUM rewrites clean pages for secure_delete.
            try:
                with connection:
                    connection.execute(_FTS_REBUILD_SQL)
            except sqlite3.OperationalError:
                pass
            # Deleted content can remain inside allocated pages even when no
            # whole pages are free. Always rewrite for an explicit erasure.
            connection.execute("VACUUM")
        except sqlite3.DatabaseError as exc:
            log.warning("Could not vacuum conversation database: %s", exc)
            return False
        try:
            # VACUUM writes through the WAL; discard old frames so the
            # pre-compaction page images do not stay in history.db-wal.
            result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if result is None or int(result[0]):
                log.warning(
                    "Conversation database WAL checkpoint is busy; "
                    "secure erase is incomplete")
                return False
        except sqlite3.DatabaseError as exc:
            log.warning("Could not checkpoint conversation database: %s", exc)
            return False
        return True

    def clear(self) -> int:
        """Remove every saved conversation and reclaim space."""
        connection = self.connection()
        count = int(
            connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        )
        self._mark_secure_delete_pending()
        if not count:
            # Earlier per-row deletes may have left payload bytes in free
            # pages; compact them even though there is no row to remove now.
            with connection:
                delete_all_revisions(connection)
            self._complete_secure_delete()
            return 0
        with connection:
            connection.execute("DELETE FROM conversation_messages")
            connection.execute("DELETE FROM conversations")
            delete_all_revisions(connection)
        self._complete_secure_delete()
        return count

    # -- lifecycle and diagnostics -------------------------------------------

    def release_thread(self) -> None:
        """Close only this thread's connection without closing the store."""
        thread_id = threading.get_ident()
        with self._connection_lock:
            connection = self._connections.pop(thread_id, None)
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass

    def close(self) -> None:
        """Close every registered connection and reject later access.

        Callers must stop workers before calling this. The registry exists so
        shutdown does not leave pool or writer connections holding database and
        WAL handles after the profile is closed.
        """
        with self._connection_lock:
            self._closed = True
            connections = list(self._connections.values())
            self._connections.clear()
        for connection in connections:
            try:
                connection.close()
            except sqlite3.Error:
                pass

    def diagnostics(self) -> dict:
        try:
            connection = self.connection()
            schema = int(connection.execute("PRAGMA user_version").fetchone()[0])
            journal = str(connection.execute("PRAGMA journal_mode").fetchone()[0])
            pages = int(connection.execute("PRAGMA page_count").fetchone()[0])
            page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
            conversations = int(
                connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            )
            messages = int(
                connection.execute("SELECT COUNT(*) FROM conversation_messages").fetchone()[0]
            )
            legacy_conversations = int(
                connection.execute(
                    "SELECT COUNT(*) FROM conversations WHERE payload_version < 2"
                ).fetchone()[0]
            )
            return {
                "path": str(self.path),
                "schema_version": schema,
                "journal_mode": journal,
                "conversations": conversations,
                "messages": messages,
                "legacy_conversations": legacy_conversations,
                "size_bytes": pages * page_size,
                "warning": self.load_warning,
            }
        except (sqlite3.Error, StorageError) as exc:
            return {"path": str(self.path), "error": str(exc)}
