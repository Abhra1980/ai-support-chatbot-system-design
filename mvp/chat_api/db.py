"""The system of record.

The design uses PostgreSQL. This build uses SQLite, which ships with Python,
so the service starts with no database server. Table and column names follow
`docs/05-database-schema-dictionary.md`.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    messages_per_minute INTEGER NOT NULL,
    daily_token_limit INTEGER NOT NULL,
    monthly_token_limit INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    external_subject TEXT NOT NULL UNIQUE,
    commerce_customer_id TEXT,
    role TEXT NOT NULL,
    plan_id TEXT REFERENCES plans(id),
    locale TEXT NOT NULL DEFAULT 'en-IN',
    status TEXT NOT NULL DEFAULT 'active',
    display_name TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    channel TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    locale TEXT NOT NULL,
    started_at TEXT NOT NULL,
    last_message_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    intent TEXT,
    route_tier TEXT,
    cache_hit INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER,
    ttft_ms INTEGER,
    sources TEXT NOT NULL DEFAULT '[]',
    finish_reason TEXT,
    resolved INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);
CREATE TABLE IF NOT EXISTS routing_decisions (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    intent TEXT NOT NULL,
    confidence REAL NOT NULL,
    tier TEXT NOT NULL,
    decided_by TEXT NOT NULL,
    model_alias TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS guardrail_events (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    direction TEXT NOT NULL,
    layer TEXT NOT NULL,
    rule_code TEXT NOT NULL,
    verdict TEXT NOT NULL,
    score REAL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id TEXT PRIMARY KEY,
    message_id TEXT,
    purpose TEXT NOT NULL,
    model_alias TEXT NOT NULL,
    provider TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id TEXT PRIMARY KEY,
    message_id TEXT,
    tool_name TEXT NOT NULL,
    arguments TEXT NOT NULL,
    status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    amount_inr REAL,
    status TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    summary TEXT NOT NULL,
    reference TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handoffs (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    reason_code TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL,
    assigned_agent_id TEXT,
    summary TEXT,
    resolution_note TEXT,
    queued_at TEXT NOT NULL,
    claimed_at TEXT,
    resolved_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    locale TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    current_version_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS document_versions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    version_no INTEGER NOT NULL,
    storage_uri TEXT NOT NULL,
    checksum_sha256 TEXT NOT NULL,
    ingest_status TEXT NOT NULL DEFAULT 'pending',
    effective_from TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id),
    document_version_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    section_path TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    vector_point_id TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache_entries (
    id TEXT PRIMARY KEY,
    question_normalised TEXT NOT NULL,
    answer TEXT NOT NULL,
    intent TEXT NOT NULL,
    locale TEXT NOT NULL,
    vector_point_id TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    invalidated_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache_entry_sources (
    cache_entry_id TEXT NOT NULL REFERENCES cache_entries(id),
    document_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    PRIMARY KEY (cache_entry_id, chunk_id)
);
CREATE TABLE IF NOT EXISTS usage_daily (
    user_id TEXT NOT NULL,
    usage_date TEXT NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_inr REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, usage_date)
);
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    rating TEXT NOT NULL,
    reason_code TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (message_id, user_id)
);
CREATE TABLE IF NOT EXISTS feature_flags (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    description TEXT NOT NULL,
    updated_by TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox_events (
    id TEXT PRIMARY KEY,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    published_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
-- Demo helper, not part of the design: the stage-by-stage story of one reply.
CREATE TABLE IF NOT EXISTS message_traces (
    message_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    trace TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages (conversation_id, seq);
CREATE INDEX IF NOT EXISTS idx_conversations_user ON conversations (user_id, started_at);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks (document_id, is_active);
CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs (status, queued_at);
"""


class Database:
    """A thin wrapper around one SQLite connection.

    SQLite calls are quick and local, so they run directly. One lock keeps
    writes from different requests apart.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            if path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.executescript(SCHEMA)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run one write. Returns how many rows changed."""
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = (), default: Any = 0) -> Any:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return default if row is None or row[0] is None else row[0]

    def insert(self, table: str, row: dict) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values()]
        self.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", values)

    def transaction(self) -> "_Transaction":
        """Several writes that succeed or fail together."""
        return _Transaction(self)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Transaction:
    def __init__(self, db: Database) -> None:
        self._db = db

    def __enter__(self) -> Database:
        self._db._lock.acquire()
        self._db._conn.execute("BEGIN")
        return self._db

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self._db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self._db._lock.release()
