"""Handover to a human agent: the queue, claiming, replying and resolving.

Some requests are never handled by AI (cancellations, payment disputes,
upset customers, or simply "let me talk to a person"). The bot opens a
handover, writes a short summary so the customer does not have to repeat
the story, and stays silent until the agent gives the conversation back.
"""

from __future__ import annotations

from .db import Database
from .messages import add_message
from .telemetry import EventBus
from .util import iso, uuid7

PRIORITY = {"dispute": "urgent", "guardrail": "urgent", "cancel_order": "high", "negative_sentiment": "high"}
_ORDER = "CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, queued_at, id"


class HandoffConflict(Exception):
    """The handover is not in a state that allows this step."""


class Handoffs:
    def __init__(self, db: Database, bus: EventBus) -> None:
        self._db = db
        self._bus = bus

    # ----- reading -----------------------------------------------------------------

    def get(self, handoff_id: str) -> dict | None:
        row = self._db.one("SELECT * FROM handoffs WHERE id = ?", (handoff_id,))
        return self.to_api(row) if row else None

    def active_for(self, conversation_id: str) -> dict | None:
        row = self._db.one(
            "SELECT * FROM handoffs WHERE conversation_id = ? AND status IN ('queued', 'claimed') "
            "ORDER BY queued_at DESC LIMIT 1", (conversation_id,)
        )
        return self.to_api(row) if row else None

    def queue_position(self, row: dict) -> int | None:
        if row["status"] != "queued":
            return None
        ahead = [r["id"] for r in self._db.query(f"SELECT id FROM handoffs WHERE status = 'queued' ORDER BY {_ORDER}")]
        return ahead.index(row["id"]) + 1

    def list_for_agent(self, status: str = "queued", assigned_to: str | None = None) -> list[dict]:
        """The queue: most urgent first and, within one priority, longest-waiting first."""
        if assigned_to:
            rows = self._db.query(
                f"SELECT * FROM handoffs WHERE status = ? AND assigned_agent_id = ? ORDER BY {_ORDER}", (status, assigned_to))
        else:
            rows = self._db.query(f"SELECT * FROM handoffs WHERE status = ? ORDER BY {_ORDER}", (status,))
        return [self.to_api(row) for row in rows]

    def to_api(self, row: dict) -> dict:
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "reason_code": row["reason_code"],
            "priority": row["priority"],
            "status": row["status"],
            "queue_position": self.queue_position(row),
            "assigned_agent_id": row["assigned_agent_id"],
            "summary": row["summary"],
            "queued_at": row["queued_at"],
            "claimed_at": row["claimed_at"],
            "resolved_at": row["resolved_at"],
        }

    # ----- writing -------------------------------------------------------------------

    async def open_handoff(self, conversation_id: str, reason_code: str, summary: str, trace_id: str = "") -> tuple[dict, bool]:
        """Open a handover, or return the one that is already open. Returns (handoff, created)."""
        existing = self.active_for(conversation_id)
        if existing:
            return existing, False
        handoff_id = uuid7()
        moment = iso()
        self._db.insert(
            "handoffs",
            {"id": handoff_id, "conversation_id": conversation_id, "reason_code": reason_code,
             "priority": PRIORITY.get(reason_code, "normal"), "status": "queued", "assigned_agent_id": None,
             "summary": summary, "queued_at": moment, "created_at": moment},
        )
        self._db.execute("UPDATE conversations SET status = 'handed_off' WHERE id = ?", (conversation_id,))
        handoff = self.get(handoff_id)
        await self._bus.publish("handoff.requested", "conversation", conversation_id,
                                {"handoff_id": handoff_id, "reason_code": reason_code, "priority": handoff["priority"]},
                                trace_id)
        return handoff, True

    async def claim(self, handoff_id: str, agent_id: str) -> dict:
        # One statement moves the row only if it is still waiting, so two agents cannot both win.
        changed = self._db.execute(
            "UPDATE handoffs SET status = 'claimed', assigned_agent_id = ?, claimed_at = ? "
            "WHERE id = ? AND status = 'queued'", (agent_id, iso(), handoff_id),
        )
        if not changed:
            raise HandoffConflict("this handover was already taken or is closed")
        handoff = self.get(handoff_id)
        self._add_message(handoff["conversation_id"], "system", "A support agent has joined the chat.")
        await self._bus.publish("handoff.updated", "conversation", handoff["conversation_id"],
                                {"handoff_id": handoff_id, "status": "claimed"})
        return handoff

    async def agent_message(self, handoff_id: str, agent_id: str, content: str) -> dict:
        row = self._db.one("SELECT * FROM handoffs WHERE id = ?", (handoff_id,))
        if row["status"] != "claimed" or row["assigned_agent_id"] != agent_id:
            raise HandoffConflict("claim this handover before replying")
        return self._add_message(row["conversation_id"], "agent", content)

    async def resolve(self, handoff_id: str, agent_id: str, note: str | None, close_conversation: bool) -> dict:
        changed = self._db.execute(
            "UPDATE handoffs SET status = 'resolved', resolved_at = ?, resolution_note = ? "
            "WHERE id = ? AND status = 'claimed' AND assigned_agent_id = ?", (iso(), note, handoff_id, agent_id),
        )
        if not changed:
            raise HandoffConflict("only the agent who claimed this handover can resolve it")
        handoff = self.get(handoff_id)
        status = "closed" if close_conversation else "open"
        self._db.execute("UPDATE conversations SET status = ? WHERE id = ?", (status, handoff["conversation_id"]))
        closing = "The agent has closed this chat." if close_conversation else "The agent has finished. The assistant is back to help you."
        self._add_message(handoff["conversation_id"], "system", closing)
        await self._bus.publish("handoff.updated", "conversation", handoff["conversation_id"],
                                {"handoff_id": handoff_id, "status": "resolved"})
        return handoff

    def _add_message(self, conversation_id: str, role: str, content: str) -> dict:
        return add_message(self._db, conversation_id, role, content)
