"""SQL statements and schema declarations for conversation history.

The statements live apart from :class:`~skynet.storage.history_store.HistoryStore`
so the read, write, and migration paths can share one definition without
keeping several hundred lines of SQL in the store facade.
"""

from __future__ import annotations

_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS conversations (
        id                    TEXT PRIMARY KEY,
        created               REAL NOT NULL DEFAULT 0,
        updated               REAL NOT NULL DEFAULT 0,
        last_user_submission  REAL NOT NULL DEFAULT 0,
        title                 TEXT NOT NULL DEFAULT '',
        favorite              INTEGER NOT NULL DEFAULT 0,
        archived              INTEGER NOT NULL DEFAULT 0,
        project_root          TEXT NOT NULL DEFAULT '',
        connection_id         TEXT NOT NULL DEFAULT '',
        connection_name       TEXT NOT NULL DEFAULT '',
        model                 TEXT NOT NULL DEFAULT '',
        opencode_session_id   TEXT,
        message_count         INTEGER NOT NULL DEFAULT 0,
        preview               TEXT NOT NULL DEFAULT '',
        content_chars         INTEGER NOT NULL DEFAULT 0,
        metadata              TEXT,
        payload_version       INTEGER NOT NULL DEFAULT 1,
        content_hash          TEXT NOT NULL,
        payload               TEXT NOT NULL,
        search_text           TEXT NOT NULL DEFAULT '',
        search_user           TEXT NOT NULL DEFAULT '',
        search_assistant      TEXT NOT NULL DEFAULT '',
        search_thinking       TEXT NOT NULL DEFAULT '',
        search_tools          TEXT NOT NULL DEFAULT '',
        search_files          TEXT NOT NULL DEFAULT '',
        search_meta           TEXT NOT NULL DEFAULT '',
        message_models        TEXT NOT NULL DEFAULT '[]'
    )
    """,
    "CREATE INDEX IF NOT EXISTS conversations_updated_idx ON conversations(updated DESC)",
    "CREATE INDEX IF NOT EXISTS conversations_project_idx ON conversations(project_root)",
    "CREATE INDEX IF NOT EXISTS conversations_session_idx ON conversations(opencode_session_id)",
    """
    CREATE TABLE IF NOT EXISTS conversation_messages (
        conversation_id TEXT NOT NULL,
        ordinal         INTEGER NOT NULL,
        message_id      TEXT NOT NULL DEFAULT '',
        role            TEXT NOT NULL DEFAULT '',
        created         REAL NOT NULL DEFAULT 0,
        content_hash    TEXT NOT NULL,
        payload         TEXT NOT NULL,
        PRIMARY KEY (conversation_id, ordinal),
        FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
    )
    """,
    ("CREATE INDEX IF NOT EXISTS conversation_messages_order_idx "
     "ON conversation_messages(conversation_id, ordinal DESC)"),
    """
    CREATE TABLE IF NOT EXISTS file_revision_blobs (
        sha256      TEXT PRIMARY KEY,
        zlib_data   BLOB NOT NULL,
        raw_bytes   INTEGER NOT NULL,
        created     REAL NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS file_revisions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id     TEXT NOT NULL,
        path        TEXT NOT NULL,
        event_id    TEXT NOT NULL,
        turn_key    TEXT NOT NULL DEFAULT '',
        message_index INTEGER,
        created     REAL NOT NULL DEFAULT 0,
        operation   TEXT NOT NULL DEFAULT '',
        additions   INTEGER,
        deletions   INTEGER,
        truncated   INTEGER NOT NULL DEFAULT 0,
        external    INTEGER NOT NULL DEFAULT 0,
        before_sha  TEXT,
        after_sha   TEXT,
        patch       TEXT NOT NULL DEFAULT '',
        UNIQUE(chat_id, event_id)
    )
    """,
    ("CREATE INDEX IF NOT EXISTS file_revisions_chat_path_idx "
     "ON file_revisions(chat_id, path, created DESC)"),
)

_SCHEMA_COLUMNS = (
    ("preview", "TEXT NOT NULL DEFAULT ''"),
    ("content_chars", "INTEGER NOT NULL DEFAULT 0"),
    ("metadata", "TEXT"),
    ("search_text", "TEXT NOT NULL DEFAULT ''"),
    ("search_user", "TEXT NOT NULL DEFAULT ''"),
    ("search_assistant", "TEXT NOT NULL DEFAULT ''"),
    ("search_thinking", "TEXT NOT NULL DEFAULT ''"),
    ("search_tools", "TEXT NOT NULL DEFAULT ''"),
    ("search_files", "TEXT NOT NULL DEFAULT ''"),
    ("search_meta", "TEXT NOT NULL DEFAULT ''"),
    ("message_models", "TEXT NOT NULL DEFAULT '[]'"),
)

_SEARCH_FIELD_COLUMNS = {
    "user": "search_user",
    "assistant": "search_assistant",
    "thinking": "search_thinking",
    "tools": "search_tools",
    "files": "search_files",
    "meta": "search_meta",
}

_SEARCH_FIELDS_UPDATE = """
UPDATE conversations
SET search_user = ?, search_assistant = ?, search_thinking = ?,
    search_tools = ?, search_files = ?, search_meta = ?
WHERE id = ?
"""

_SEARCH_SCOPE_UPDATE = """
UPDATE conversations
SET search_text = ?, search_user = ?, search_assistant = ?,
    search_thinking = ?, search_tools = ?, search_files = ?, search_meta = ?
WHERE id = ?
"""

_BACKFILL_SQL = """
UPDATE conversations
SET metadata = CASE
        WHEN json_valid(payload) THEN json_remove(payload, '$.messages')
        ELSE NULL
    END,
    preview = CASE
        WHEN json_valid(payload) THEN coalesce((
            SELECT value ->> 'content'
            FROM json_each(payload, '$.messages')
            WHERE value ->> 'role' = 'user'
              AND json_type(value, '$.content') = 'text'
            ORDER BY key DESC
            LIMIT 1
        ), '')
        ELSE ''
    END,
    content_chars = CASE
        WHEN json_valid(payload) THEN coalesce((
            SELECT sum(
                coalesce(length(m.value ->> 'content'), 0)
                + coalesce(length(m.value ->> 'thinking'), 0)
                + coalesce((
                    SELECT sum(
                        CASE WHEN step.value ->> 'kind' = 'thinking' THEN 0
                             ELSE coalesce(length(step.value ->> 'text'), 0)
                        END
                        + coalesce((
                            SELECT sum(coalesce(length(ev.value ->> 'output'), 0))
                            FROM json_each(step.value, '$.events') ev
                        ), 0)
                    )
                    FROM json_each(m.value, '$.execution_steps') step
                ), 0)
            )
            FROM json_each(payload, '$.messages') m
        ), 0)
        ELSE 0
    END
WHERE metadata IS NULL
"""

# Schema 3 adds derived search/model projections. They are rebuilt here once
# from the stored JSON so the History page and search never need to parse a
# transcript into Python objects.
_SEARCH_BACKFILL_STATEMENTS = (
    """
    UPDATE conversations
    SET search_text = lower(coalesce(
        coalesce(payload ->> '$.title', '') || ' ' ||
        coalesce(payload ->> '$.project_root', '') || ' ' ||
        coalesce(payload ->> '$.model', '') || ' ' ||
        coalesce((
            SELECT group_concat(value, ' ')
            FROM json_tree(payload, '$.messages') AS item
            WHERE item.type = 'text'
              AND item.key IN (
                  'content', 'thinking', 'text', 'output',
                  'command', 'query', 'file', 'path', 'model'
              )
              AND item.path NOT LIKE '%."context_files"%'
        ), ''),
        ''
    ))
    WHERE search_text = '' AND json_valid(payload)
    """,
    """
    UPDATE conversations
    SET message_models = coalesce((
        SELECT json_group_array(DISTINCT model)
        FROM (
            SELECT payload ->> '$.model' AS model
            UNION ALL
            SELECT message.value ->> 'model' AS model
            FROM json_each(payload, '$.messages') AS message
            WHERE json_type(message.value, '$.model') = 'text'
        )
        WHERE model IS NOT NULL AND model <> ''
    ), '[]')
    WHERE message_models = '[]' AND json_valid(payload)
    """,
)

_SELECT_CHATS = """
SELECT id, message_count, preview, content_chars, message_models, payload_version,
       coalesce(
           metadata,
           CASE WHEN json_valid(payload)
                THEN json_remove(payload, '$.messages')
           END
       ) AS metadata
FROM conversations
ORDER BY updated DESC, id
"""

_UPSERT = """
INSERT INTO conversations (
    id, created, updated, last_user_submission, title, favorite, archived,
    project_root, connection_id, connection_name, model, opencode_session_id,
    message_count, preview, content_chars, metadata, payload_version,
    content_hash, payload, search_text, search_user, search_assistant,
    search_thinking, search_tools, search_files, search_meta, message_models
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    created = excluded.created,
    updated = excluded.updated,
    last_user_submission = excluded.last_user_submission,
    title = excluded.title,
    favorite = excluded.favorite,
    archived = excluded.archived,
    project_root = excluded.project_root,
    connection_id = excluded.connection_id,
    connection_name = excluded.connection_name,
    model = excluded.model,
    opencode_session_id = excluded.opencode_session_id,
    message_count = excluded.message_count,
    preview = excluded.preview,
    content_chars = excluded.content_chars,
    metadata = excluded.metadata,
    payload_version = excluded.payload_version,
    content_hash = excluded.content_hash,
    payload = excluded.payload,
    search_text = excluded.search_text,
    search_user = excluded.search_user,
    search_assistant = excluded.search_assistant,
    search_thinking = excluded.search_thinking,
    search_tools = excluded.search_tools,
    search_files = excluded.search_files,
    search_meta = excluded.search_meta,
    message_models = excluded.message_models
"""

_MESSAGE_UPSERT = """
INSERT INTO conversation_messages (
    conversation_id, ordinal, message_id, role, created, content_hash, payload
) VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(conversation_id, ordinal) DO UPDATE SET
    message_id = excluded.message_id,
    role = excluded.role,
    created = excluded.created,
    content_hash = excluded.content_hash,
    payload = excluded.payload
"""

_MESSAGE_SELECT = """
SELECT ordinal, payload
FROM conversation_messages
WHERE conversation_id = ?
ORDER BY ordinal
"""

_APPEND_UPDATE = """
UPDATE conversations SET
    updated = ?, last_user_submission = ?, title = ?, favorite = ?,
    archived = ?, project_root = ?, connection_id = ?, connection_name = ?,
    model = ?, opencode_session_id = ?, message_count = ?, preview = ?,
    content_chars = ?, metadata = ?, payload_version = 2, content_hash = ?,
    payload = ?, search_text = ?, search_user = ?, search_assistant = ?,
    search_thinking = ?, search_tools = ?, search_files = ?, search_meta = ?,
    message_models = ?
WHERE id = ?
"""

_FTS_SCHEMA_STATEMENTS = (
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS conversation_search_fts USING fts5(
        search_text,
        search_user,
        search_assistant,
        search_thinking,
        search_tools,
        search_files,
        search_meta,
        content='conversations',
        content_rowid='rowid',
        tokenize='trigram'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS conversations_fts_ai
    AFTER INSERT ON conversations BEGIN
        INSERT INTO conversation_search_fts(
            rowid, search_text, search_user, search_assistant,
            search_thinking, search_tools, search_files, search_meta
        ) VALUES (
            new.rowid, new.search_text, new.search_user, new.search_assistant,
            new.search_thinking, new.search_tools, new.search_files, new.search_meta
        );
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS conversations_fts_ad
    AFTER DELETE ON conversations BEGIN
        INSERT INTO conversation_search_fts(
            conversation_search_fts, rowid, search_text, search_user,
            search_assistant, search_thinking, search_tools, search_files, search_meta
        ) VALUES (
            'delete', old.rowid, old.search_text, old.search_user,
            old.search_assistant, old.search_thinking, old.search_tools,
            old.search_files, old.search_meta
        );
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS conversations_fts_au
    AFTER UPDATE OF search_text, search_user, search_assistant,
        search_thinking, search_tools, search_files, search_meta
    ON conversations BEGIN
        INSERT INTO conversation_search_fts(
            conversation_search_fts, rowid, search_text, search_user,
            search_assistant, search_thinking, search_tools, search_files, search_meta
        ) VALUES (
            'delete', old.rowid, old.search_text, old.search_user,
            old.search_assistant, old.search_thinking, old.search_tools,
            old.search_files, old.search_meta
        );
        INSERT INTO conversation_search_fts(
            rowid, search_text, search_user, search_assistant,
            search_thinking, search_tools, search_files, search_meta
        ) VALUES (
            new.rowid, new.search_text, new.search_user, new.search_assistant,
            new.search_thinking, new.search_tools, new.search_files, new.search_meta
        );
    END
    """,
)

_FTS_REBUILD_SQL = (
    "INSERT INTO conversation_search_fts(conversation_search_fts) VALUES('rebuild')"
)
