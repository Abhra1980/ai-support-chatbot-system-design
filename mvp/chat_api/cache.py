"""The semantic cache: a store of earlier answers, matched by meaning.

A general question that was answered before gets the saved answer back, so
no model is called. Strict rules decide what may be cached:

* never anything personal ("my order") or live ("price", "stock");
* only the two cacheable intents, and only answers that used no tool and
  passed the output guardrails cleanly;
* every entry remembers which document chunks it was built from, so a
  document change clears exactly the answers that depend on it.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Callable

from .db import Database
from .embeddings import Vector, VectorStore, embed, normalise
from .guardrails import mask_personal_data
from .rag import Chunk
from .telemetry import EventBus, log
from .util import iso, now, uuid7

COLLECTION = "semantic_cache"
CACHEABLE_INTENTS = ("policy_question", "how_to")

_PERSONAL_OR_LIVE = re.compile(
    r"\bmy (order|orders|refund|return|payment|account|parcel|package|delivery|item|purchase|money|card|address|number)\b"
    r"|\b(this|that|last|latest|recent) (order|item|product|purchase|payment)\b"
    r"|\bod\d{4,}\b"
    r"|\b(price|prices|stock|available|availability|how much|track|tracking)\b"
    r"|\bi (ordered|bought|paid|received|purchased)\b"
    r"|\bwhere is\b",
    re.IGNORECASE,
)


def is_personal_or_live(text: str) -> bool:
    """True for questions that must never be answered from the cache."""
    return bool(_PERSONAL_OR_LIVE.search(text))


class SemanticCache:
    def __init__(self, db: Database, vectors: VectorStore, bus: EventBus, get_flag: Callable[[str], object]) -> None:
        self._db = db
        self._vectors = vectors
        self._get_flag = get_flag
        self._counters: dict[tuple[str, str], dict[str, int]] = {}
        bus.subscribe("cache.invalidate", self._on_invalidate)

    # ----- lookup (stage S5) ---------------------------------------------------------

    def lookup(self, masked_text: str, question_vector: Vector, locale: str) -> tuple[dict | None, str]:
        """Return (hit, outcome). Outcome is one of: disabled, bypassed, miss, hit."""
        if not self._get_flag("cache.semantic.enabled"):
            return None, "disabled"
        if is_personal_or_live(masked_text):
            return None, "bypassed"
        current = iso()
        nearest = self._vectors.search(
            COLLECTION, question_vector, 1,
            where=lambda p: p["locale"] == locale and p["intent"] in CACHEABLE_INTENTS and p["expires_at"] > current,
        )
        if not nearest or nearest[0][1] < float(self._get_flag("cache.semantic.threshold")):
            return None, "miss"
        _, score, payload = nearest[0]
        # The database is the truth: a vector may still exist for an entry that was just cleared.
        entry = self._db.one("SELECT * FROM cache_entries WHERE id = ?", (payload["cache_entry_id"],))
        if not entry or entry["invalidated_at"] or entry["expires_at"] <= current:
            return None, "miss"
        self._db.execute("UPDATE cache_entries SET hit_count = hit_count + 1 WHERE id = ?", (entry["id"],))
        sources = self._db.query(
            "SELECT s.chunk_id, s.document_id, d.title, c.content FROM cache_entry_sources s "
            "JOIN documents d ON d.id = s.document_id JOIN chunks c ON c.id = s.chunk_id WHERE s.cache_entry_id = ?",
            (entry["id"],),
        )
        return {**entry, "score": round(score, 3), "source_rows": sources}, "hit"

    def record_lookup(self, locale: str, intent: str, hit: bool) -> None:
        counter = self._counters.setdefault((locale, intent), {"lookups": 0, "hits": 0})
        counter["lookups"] += 1
        counter["hits"] += int(hit)

    # ----- store (stage S11) -----------------------------------------------------------

    def store(self, masked_text: str, question_vector: Vector, answer: str, intent: str, locale: str, chunks: list[Chunk]) -> str | None:
        if not self._get_flag("cache.semantic.enabled") or intent not in CACHEABLE_INTENTS:
            return None
        if is_personal_or_live(masked_text) or mask_personal_data(answer)[1] or mask_personal_data(masked_text)[0] != masked_text:
            return None
        entry_id = uuid7()
        expires_at = iso(now() + timedelta(seconds=int(self._get_flag("cache.semantic.ttl_seconds"))))
        with self._db.transaction():
            self._db.insert(
                "cache_entries",
                {"id": entry_id, "question_normalised": normalise(masked_text), "answer": answer, "intent": intent,
                 "locale": locale, "vector_point_id": entry_id, "hit_count": 0, "expires_at": expires_at,
                 "invalidated_at": None, "created_at": iso()},
            )
            for chunk in chunks:
                self._db.execute(
                    "INSERT OR IGNORE INTO cache_entry_sources (cache_entry_id, document_id, chunk_id) VALUES (?, ?, ?)",
                    (entry_id, chunk.document_id, chunk.id),
                )
        self._vectors.upsert(
            COLLECTION, entry_id, question_vector,
            {"cache_entry_id": entry_id, "intent": intent, "locale": locale, "expires_at": expires_at},
        )
        return entry_id

    # ----- invalidation ------------------------------------------------------------------

    def _on_invalidate(self, event: dict) -> None:
        """What `async-worker` does when a `cache.invalidate` event arrives."""
        data = event["data"]
        if data.get("target") == "document":
            cleared = self.invalidate_by_document(data["document_id"])
        elif data.get("target") == "scope":
            cleared = self.invalidate_scope(data["locale"], data["intent"])
        else:
            cleared = self.invalidate_all()
        log("cache.invalidated", target=data.get("target"), cleared=cleared, trace_id=event.get("trace_id", ""))

    def invalidate_by_document(self, document_id: str) -> int:
        rows = self._db.query(
            "SELECT DISTINCT e.id FROM cache_entries e JOIN cache_entry_sources s ON s.cache_entry_id = e.id "
            "WHERE s.document_id = ? AND e.invalidated_at IS NULL", (document_id,)
        )
        return self._invalidate([row["id"] for row in rows])

    def invalidate_scope(self, locale: str, intent: str) -> int:
        rows = self._db.query(
            "SELECT id FROM cache_entries WHERE locale = ? AND intent = ? AND invalidated_at IS NULL", (locale, intent)
        )
        return self._invalidate([row["id"] for row in rows])

    def invalidate_all(self) -> int:
        rows = self._db.query("SELECT id FROM cache_entries WHERE invalidated_at IS NULL")
        return self._invalidate([row["id"] for row in rows])

    def _invalidate(self, entry_ids: list[str]) -> int:
        for entry_id in entry_ids:
            self._db.execute("UPDATE cache_entries SET invalidated_at = ? WHERE id = ?", (iso(), entry_id))
        self._vectors.delete(COLLECTION, entry_ids)
        return len(entry_ids)

    # ----- start-up and reporting -----------------------------------------------------------

    def rebuild_index(self) -> int:
        self._vectors.clear(COLLECTION)
        rows = self._db.query(
            "SELECT * FROM cache_entries WHERE invalidated_at IS NULL AND expires_at > ?", (iso(),)
        )
        for row in rows:
            self._vectors.upsert(
                COLLECTION, row["id"], embed(row["question_normalised"]),
                {"cache_entry_id": row["id"], "intent": row["intent"], "locale": row["locale"], "expires_at": row["expires_at"]},
            )
        return len(rows)

    def stats(self, window: str = "24h") -> dict:
        current = iso()
        active = "invalidated_at IS NULL AND expires_at > ?"
        scopes = []
        for row in self._db.query(
            f"SELECT locale, intent, COUNT(*) AS entries FROM cache_entries WHERE {active} GROUP BY locale, intent", (current,)
        ):
            counter = self._counters.get((row["locale"], row["intent"]), {"lookups": 0, "hits": 0})
            scopes.append({"locale": row["locale"], "intent": row["intent"], "entries_active": row["entries"],
                           "lookups": counter["lookups"], "hits": counter["hits"],
                           "hit_rate": round(counter["hits"] / counter["lookups"], 2) if counter["lookups"] else 0.0})
        lookups = sum(c["lookups"] for c in self._counters.values())
        hits = sum(c["hits"] for c in self._counters.values())
        return {
            "enabled": bool(self._get_flag("cache.semantic.enabled")),
            "threshold": float(self._get_flag("cache.semantic.threshold")),
            "ttl_seconds": int(self._get_flag("cache.semantic.ttl_seconds")),
            "window": window,
            "entries_active": self._db.scalar(f"SELECT COUNT(*) FROM cache_entries WHERE {active}", (current,)),
            "lookups": lookups,
            "hits": hits,
            "hit_rate": round(hits / lookups, 2) if lookups else 0.0,
            "invalidated": self._db.scalar("SELECT COUNT(*) FROM cache_entries WHERE invalidated_at IS NOT NULL"),
            "expired": self._db.scalar(
                "SELECT COUNT(*) FROM cache_entries WHERE invalidated_at IS NULL AND expires_at <= ?", (current,)),
            "by_scope": scopes,
            "generated_at": current,
        }
