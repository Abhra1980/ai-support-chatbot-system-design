"""The knowledge pipeline: documents in, searchable chunks out, and retrieval.

RAG (retrieval-augmented generation) means: look up documents first, then
answer from them.

When a document changes, only the chunks whose text really changed are
embedded again, and the cache entries built from that document are cleared.
In the design this work is done by `ingestion-worker` after a Kafka event;
here the same steps run inside the service, triggered by the same events.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Callable

from .config import CHUNK_OVERLAP, CHUNK_TOKENS
from .db import Database
from .embeddings import Vector, VectorStore, embed
from .telemetry import EventBus, log
from .util import iso, uuid7

COLLECTION = "kb_chunks"
_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")


@dataclass
class Chunk:
    id: str
    document_id: str
    title: str
    section_path: str
    content: str
    score: float


def split_into_chunks(title: str, content: str) -> list[tuple[str, str]]:
    """Cut a Markdown document into (section_path, text) pieces.

    The text is first split at its headings, because a section is a natural
    unit of meaning. A section longer than the chunk size is then cut into
    windows of 500 words that overlap by 50.
    """
    sections: list[tuple[str, list[str]]] = []
    trail: list[str] = []
    current: list[str] = []

    def close() -> None:
        body = "\n".join(current).strip()
        if body:
            sections.append((" > ".join([title, *trail[1:]]) if trail else title, body.split()))
        current.clear()

    for line in content.splitlines():
        heading = _HEADING.match(line.strip())
        if heading:
            close()
            level = len(heading.group(1))
            del trail[level - 1 :]
            while len(trail) < level - 1:
                trail.append("")
            trail.append(heading.group(2).strip())
        else:
            current.append(line)
    close()

    chunks: list[tuple[str, str]] = []
    step = CHUNK_TOKENS - CHUNK_OVERLAP
    for path, words in sections:
        path = " > ".join(part for part in path.split(" > ") if part)
        for start in range(0, len(words), step):
            window = words[start : start + CHUNK_TOKENS]
            chunks.append((path, " ".join(window)))
            if start + CHUNK_TOKENS >= len(words):
                break
    return chunks


def _hash(section_path: str, text: str) -> str:
    return hashlib.sha256(f"{section_path}\n{text}".encode("utf-8")).hexdigest()


class KnowledgeBase:
    def __init__(self, db: Database, vectors: VectorStore, bus: EventBus, get_flag: Callable[[str], object]) -> None:
        self._db = db
        self._vectors = vectors
        self._bus = bus
        self._get_flag = get_flag
        bus.subscribe("kb.document.changed", self._on_document_changed)

    # ----- writing ---------------------------------------------------------------

    async def create_document(self, title: str, doc_type: str, locale: str, content: str, trace_id: str = "") -> dict:
        document_id = uuid7()
        self._db.insert(
            "documents",
            {"id": document_id, "title": title, "doc_type": doc_type, "locale": locale,
             "status": "draft", "current_version_id": None, "created_at": iso()},
        )
        await self.add_version(document_id, content, trace_id)
        return self.get_document(document_id)

    async def add_version(self, document_id: str, content: str, trace_id: str = "", force: bool = False) -> dict:
        """Save a new version, then announce the change."""
        version_no = self._db.scalar(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM document_versions WHERE document_id = ?", (document_id,)
        )
        version_id = uuid7()
        with self._db.transaction():  # the version row and its event are written together
            self._db.insert(
                "document_versions",
                {"id": version_id, "document_id": document_id, "version_no": version_no,
                 "storage_uri": f"inline://kb-documents/{document_id}/v{version_no}",
                 "checksum_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                 "ingest_status": "pending", "effective_from": iso(), "content": content, "created_at": iso()},
            )
        await self._bus.publish(
            "kb.document.changed", "document", document_id,
            {"document_id": document_id, "document_version_id": version_id, "change_type": "new_version",
             "force_reindex": force},
            trace_id,
        )
        return self._db.one("SELECT * FROM document_versions WHERE id = ?", (version_id,))

    async def reindex(self, document_id: str, trace_id: str = "") -> None:
        document = self._db.one("SELECT * FROM documents WHERE id = ?", (document_id,))
        await self._bus.publish(
            "kb.document.changed", "document", document_id,
            {"document_id": document_id, "document_version_id": document["current_version_id"],
             "change_type": "reindex", "force_reindex": True},
            trace_id,
        )

    async def archive(self, document_id: str, trace_id: str = "") -> None:
        rows = self._db.query("SELECT vector_point_id FROM chunks WHERE document_id = ? AND is_active = 1", (document_id,))
        self._vectors.delete(COLLECTION, [row["vector_point_id"] for row in rows])
        self._db.execute("UPDATE chunks SET is_active = 0 WHERE document_id = ?", (document_id,))
        self._db.execute("UPDATE documents SET status = 'archived' WHERE id = ?", (document_id,))
        await self._bus.publish("cache.invalidate", "cache", document_id,
                                {"target": "document", "document_id": document_id, "reason": "document_changed"}, trace_id)

    async def _on_document_changed(self, event: dict) -> None:
        """What `ingestion-worker` does: re-index, then announce the result."""
        data = event["data"]
        stats = self.ingest(data["document_id"], data["document_version_id"], force=data.get("force_reindex", False))
        trace_id = event.get("trace_id", "")
        await self._bus.publish("kb.index.completed", "document", data["document_id"],
                                {"document_id": data["document_id"], **stats}, trace_id)
        await self._bus.publish("cache.invalidate", "cache", data["document_id"],
                                {"target": "document", "document_id": data["document_id"], "reason": "document_changed"},
                                trace_id)

    def ingest(self, document_id: str, version_id: str, force: bool = False) -> dict:
        """Compare the new text with the stored chunks and embed only what changed."""
        document = self._db.one("SELECT * FROM documents WHERE id = ?", (document_id,))
        version = self._db.one("SELECT * FROM document_versions WHERE id = ?", (version_id,))
        self._db.execute("UPDATE document_versions SET ingest_status = 'processing' WHERE id = ?", (version_id,))

        active = {
            row["content_hash"]: row
            for row in self._db.query("SELECT * FROM chunks WHERE document_id = ? AND is_active = 1", (document_id,))
        }
        embedded = kept = 0
        seen: set[str] = set()
        for index, (section_path, text) in enumerate(split_into_chunks(document["title"], version["content"])):
            digest = _hash(section_path, text)
            seen.add(digest)
            existing = active.get(digest)
            if existing and not force:
                self._db.execute("UPDATE chunks SET chunk_index = ? WHERE id = ?", (index, existing["id"]))
                kept += 1
                continue
            if existing:  # forced: drop the old copy and build it again
                self._vectors.delete(COLLECTION, [existing["vector_point_id"]])
                self._db.execute("UPDATE chunks SET is_active = 0 WHERE id = ?", (existing["id"],))
            chunk_id = uuid7()
            self._db.insert(
                "chunks",
                {"id": chunk_id, "document_id": document_id, "document_version_id": version_id,
                 "chunk_index": index, "section_path": section_path, "content": text, "content_hash": digest,
                 "vector_point_id": chunk_id, "is_active": 1, "created_at": iso()},
            )
            self._index_chunk(chunk_id, document, version_id, section_path, text)
            embedded += 1

        removed = [row for digest, row in active.items() if digest not in seen]
        self._vectors.delete(COLLECTION, [row["vector_point_id"] for row in removed])
        for row in removed:
            self._db.execute("UPDATE chunks SET is_active = 0 WHERE id = ?", (row["id"],))

        self._db.execute("UPDATE document_versions SET ingest_status = 'indexed' WHERE id = ?", (version_id,))
        self._db.execute(
            "UPDATE documents SET current_version_id = ?, status = 'active' WHERE id = ? AND status != 'archived'",
            (version_id, document_id),
        )
        stats = {"chunks_embedded": embedded, "chunks_unchanged": kept, "chunks_removed": len(removed)}
        log("kb.indexed", document_id=document_id, **stats)
        return stats

    def _index_chunk(self, chunk_id: str, document: dict, version_id: str, section_path: str, text: str) -> None:
        self._vectors.upsert(
            COLLECTION, chunk_id, embed(text, boost=section_path),
            {"chunk_id": chunk_id, "document_id": document["id"], "document_version_id": version_id,
             "doc_type": document["doc_type"], "locale": document["locale"], "section_path": section_path,
             "is_active": True},
        )

    def rebuild_index(self) -> int:
        """Fill the in-memory vector store from the database when the service starts."""
        self._vectors.clear(COLLECTION)
        rows = self._db.query(
            "SELECT c.*, d.doc_type, d.locale, d.title FROM chunks c JOIN documents d ON d.id = c.document_id "
            "WHERE c.is_active = 1 AND d.status = 'active'"
        )
        for row in rows:
            self._index_chunk(row["id"], {"id": row["document_id"], "doc_type": row["doc_type"], "locale": row["locale"]},
                              row["document_version_id"], row["section_path"], row["content"])
        return len(rows)

    # ----- reading ---------------------------------------------------------------

    def retrieve(self, question_vector: Vector, locale: str) -> list[Chunk]:
        """The best chunks for a question, or an empty list if nothing is relevant enough."""
        top_k = int(self._get_flag("rag.top_k"))
        minimum = float(self._get_flag("rag.min_relevance"))
        hits = self._vectors.search(
            COLLECTION, question_vector, top_k, where=lambda p: p["is_active"] and p["locale"] == locale
        )
        chunks = []
        for point_id, score, _ in hits:
            if score < minimum:
                continue
            row = self._db.one(
                "SELECT c.*, d.title FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = ?", (point_id,)
            )
            if row and row["is_active"]:
                chunks.append(Chunk(row["id"], row["document_id"], row["title"], row["section_path"], row["content"], round(score, 3)))
        return chunks

    def top_score(self, question_vector: Vector, locale: str) -> float:
        hits = self._vectors.search(COLLECTION, question_vector, 1, where=lambda p: p["is_active"] and p["locale"] == locale)
        return hits[0][1] if hits else 0.0

    def get_document(self, document_id: str) -> dict | None:
        document = self._db.one("SELECT * FROM documents WHERE id = ?", (document_id,))
        if not document:
            return None
        versions = self._db.query(
            "SELECT id, version_no, storage_uri, checksum_sha256, ingest_status, effective_from, created_at "
            "FROM document_versions WHERE document_id = ? ORDER BY version_no DESC", (document_id,)
        )
        document["versions"] = versions
        document["chunk_count"] = self._db.scalar(
            "SELECT COUNT(*) FROM chunks WHERE document_id = ? AND is_active = 1", (document_id,)
        )
        return document

    def list_documents(self, status: str | None = "active") -> list[dict]:
        if status:
            rows = self._db.query("SELECT id FROM documents WHERE status = ? ORDER BY title", (status,))
        else:
            rows = self._db.query("SELECT id FROM documents ORDER BY title")
        return [self.get_document(row["id"]) for row in rows]

    def current_content(self, document_id: str) -> str:
        return self._db.scalar(
            "SELECT v.content FROM document_versions v JOIN documents d ON d.current_version_id = v.id WHERE d.id = ?",
            (document_id,), default="",
        )
