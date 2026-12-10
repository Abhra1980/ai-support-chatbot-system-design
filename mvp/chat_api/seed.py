"""Demo data: one plan, five demo users and the knowledge documents in `data/kb`."""

from __future__ import annotations

import json
from pathlib import Path

from .auth import DEMO_USERS
from .db import Database
from .rag import KnowledgeBase
from .util import iso, uuid7

STANDARD_PLAN = {"code": "standard", "messages_per_minute": 10, "daily_token_limit": 20000,
                 "monthly_token_limit": 300000}


def seed_reference_data(db: Database) -> None:
    """Plans and users. Safe to run on every start."""
    if not db.one("SELECT id FROM plans WHERE code = ?", (STANDARD_PLAN["code"],)):
        db.insert("plans", {"id": uuid7(), **STANDARD_PLAN, "created_at": iso()})
    plan_id = db.scalar("SELECT id FROM plans WHERE code = ?", (STANDARD_PLAN["code"],))
    for _token, subject, role, name, customer_id in DEMO_USERS:
        if db.one("SELECT id FROM users WHERE external_subject = ?", (subject,)):
            continue
        db.insert("users", {
            "id": uuid7(), "external_subject": subject, "commerce_customer_id": customer_id, "role": role,
            "plan_id": plan_id if role == "customer" else None, "locale": "en-IN", "status": "active",
            "display_name": name, "created_at": iso(),
        })


async def seed_knowledge(db: Database, knowledge: KnowledgeBase, data_dir: Path) -> int:
    """Load the starter documents the first time the service runs."""
    if db.scalar("SELECT COUNT(*) FROM documents"):
        return 0
    entries = json.loads((data_dir / "kb" / "index.json").read_text(encoding="utf-8"))
    for entry in entries:
        content = (data_dir / "kb" / entry["file"]).read_text(encoding="utf-8")
        await knowledge.create_document(entry["title"], entry["doc_type"], entry["locale"], content)
    return len(entries)
