"""Saving and reading conversation messages."""

from __future__ import annotations

import json

from .db import Database
from .util import iso, uuid7


def add_message(db: Database, conversation_id: str, role: str, content: str,
                message_id: str | None = None, **fields) -> dict:
    """Append one message to a conversation. `seq` counts up from 1 inside the conversation."""
    seq = db.scalar("SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = ?", (conversation_id,))
    row = {"id": message_id or uuid7(), "conversation_id": conversation_id, "seq": seq, "role": role,
           "content": content, "created_at": iso(), **fields}
    db.insert("messages", row)
    db.execute("UPDATE conversations SET last_message_at = ? WHERE id = ?", (row["created_at"], conversation_id))
    return db.one("SELECT * FROM messages WHERE id = ?", (row["id"],))


def message_out(row: dict) -> dict:
    """A database row as the Message object of the API."""
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "seq": row["seq"],
        "role": row["role"],
        "content": row["content"],
        "intent": row["intent"],
        "route_tier": row["route_tier"],
        "cache_hit": bool(row["cache_hit"]),
        "latency_ms": row["latency_ms"],
        "ttft_ms": row["ttft_ms"],
        "sources": json.loads(row["sources"] or "[]"),
        "created_at": row["created_at"],
    }
