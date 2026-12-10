"""Handlers: one per routing tier.

| Tier | Handler            | Used for                                   |
|------|--------------------|--------------------------------------------|
| T0   | RulesHandler       | greetings, thanks, goodbye, polite decline |
| T1   | ToolHandler        | order status, order history, live price    |
| T3   | RagHandler         | policy and how-to answers from documents   |
| T4   | ReasoningHandler   | hard or unclear cases, with the large model|
| T5   | HandoffHandler     | a human takes over                         |

A handler is a generator. It yields `("tool", {...})` when it calls a
commerce system and `("text", "...")` for pieces of the reply. It raises
`Escalate` when the request must move to a higher tier, and it does so
before any text has been shown.
"""

from __future__ import annotations

import re
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import timedelta
from typing import AsyncIterator, Callable

from .config import HISTORY_MESSAGES, PENDING_ACTION_MINUTES
from .db import Database
from .embeddings import Vector, embed
from .guardrails import GuardrailEvent
from .handoff import Handoffs
from .llm import LlmCall, ModelGateway
from .llm.prompts import answer_request, summary_request
from .rag import Chunk, KnowledgeBase
from .router import RouteDecision
from .telemetry import Trace
from .tools import ToolError, Tools, find_order_id, render_result
from .util import format_inr, iso, now, uuid7

FIXED_REPLIES = {
    "greeting": "Hello! I am the shop's support assistant. I can help with orders, returns, refunds, shipping and payments. What can I do for you?",
    "thanks": "You are welcome! Is there anything else I can help you with?",
    "goodbye": "Goodbye, and thank you for shopping with us. Come back any time you need help.",
    "out_of_scope": "I can only help with shopping support: orders, returns, refunds, shipping and payments. Is there something like that I can help you with?",
    "complaint": "I am sorry about this experience. Please tell me what went wrong and I will do my best to put it right.",
    "no_handoff": "I cannot connect you to an agent in this chat right now. Please use the Help page of the shop to reach our support team.",
}
DONT_KNOW = "I am not sure about that, and I do not want to guess. Would you like me to connect you with a support agent?"
HANDOFF_OPENED = {
    "cancel_order": "Cancellations are handled by our support team, so I am connecting you with an agent who can do this for you.",
    "dispute": "A payment problem needs a person to look at it. I am connecting you with a support agent now.",
    "user_request": "Of course. I am connecting you with a support agent.",
    "negative_sentiment": "I am sorry about this experience. I am connecting you with a support agent who can help.",
    "low_confidence": "I could not solve this for you, so I am connecting you with a support agent.",
    "policy_limit": "This request needs a person to approve it, so I am connecting you with a support agent.",
    "guardrail": "I am connecting you with a support agent who can help you with this.",
}
HANDOFF_WAITING = " You are number {position} in the queue. I have passed on a summary, so you will not need to repeat yourself."
STILL_WITH_AGENT = "Your message has been passed to the support agent."
CONFIRM_WITH_BUTTON = "To keep your money safe, I need you to press Confirm below. Then I will start the refund."


# The customer is talking about something of their own, so live order data will help.
_OWN_ORDER = re.compile(
    r"\bmy (order|orders|refund|return|parcel|parcels|package|delivery|shipment|item|items|purchase)\b"
    r"|\bi (ordered|bought|received|paid|returned)\b", re.IGNORECASE)


class Escalate(Exception):
    """Move this request to a higher tier."""

    def __init__(self, tier: str, reason_code: str | None = None) -> None:
        super().__init__(f"{tier} {reason_code or ''}".strip())
        self.tier = tier
        self.reason_code = reason_code


@dataclass
class PipelineContext:
    """Everything known about one request as it moves through the stages."""

    trace: Trace
    user: dict
    conversation: dict
    masked_text: str
    question_vector: Vector
    locale: str
    user_message_id: str
    reply_id: str
    large_model_allowed: bool = True
    unresolved_turns: int = 0
    history: list[dict] = field(default_factory=list)
    search_text: str = ""  # a better search phrase than the raw message, when a handler has one
    pending_action: dict | None = None  # a proposal that is still waiting for the customer's yes
    cache_outcome: str = "miss"
    cache_entry: dict | None = None
    decision: RouteDecision | None = None
    tier: str = ""
    chunks: list[Chunk] = field(default_factory=list)
    tool_records: list[dict] = field(default_factory=list)
    llm_calls: list[LlmCall] = field(default_factory=list)
    guardrail_events: list[GuardrailEvent] = field(default_factory=list)
    trusted_text: bool = False  # the reply is fixed text we wrote ourselves
    resolved: bool = True
    finish_reason: str = "stop"
    action: dict | None = None
    handoff: dict | None = None

    @property
    def customer_id(self) -> str:
        return self.user.get("commerce_customer_id") or ""

    @property
    def tool_results(self) -> list[dict]:
        return [r for r in self.tool_records if r["status"] == "ok" and r["result"] is not None]

    def support_text(self) -> str:
        """The facts a reply may rely on: retrieved chunks and tool results."""
        parts = [chunk.content for chunk in self.chunks]
        parts += [render_result(r["tool_name"], r["result"]) + " " + str(r["result"]) for r in self.tool_results]
        return "\n".join(parts)

    def passages(self) -> list[dict]:
        return [
            {"label": f"S{index}", "title": chunk.title, "section": chunk.section_path, "text": chunk.content,
             "score": chunk.score}
            for index, chunk in enumerate(self.chunks, start=1)
        ]


Part = tuple[str, object]


class _Base:
    def __init__(self, tools: Tools) -> None:
        self._tools = tools

    async def _call(self, ctx: PipelineContext, tool_name: str, arguments: dict) -> AsyncIterator[Part]:
        """Call one tool and announce it to the screen: started, then succeeded or failed."""
        yield "tool", {"tool_name": tool_name, "status": "started"}
        try:
            await self._tools.call_tool(ctx.customer_id, tool_name, arguments, ctx.tool_records)
            yield "tool", {"tool_name": tool_name, "status": "succeeded"}
        except ToolError:
            yield "tool", {"tool_name": tool_name, "status": "failed"}

    @staticmethod
    def _last(ctx: PipelineContext, tool_name: str) -> dict | None:
        for record in reversed(ctx.tool_records):
            if record["tool_name"] == tool_name:
                return record["result"] if record["status"] == "ok" else None
        return None


class RulesHandler(_Base):
    """T0: fixed replies. No model, no cost."""

    async def handle(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        ctx.trusted_text = True
        intent = ctx.decision.intent
        if intent in ("cancel_order", "dispute", "human_request"):
            intent = "no_handoff"  # handover is switched off: tell the customer how to reach support
        if intent in ("out_of_scope", "no_handoff"):
            ctx.resolved = intent == "out_of_scope"
        yield "text", FIXED_REPLIES.get(intent, FIXED_REPLIES["out_of_scope"])


class ToolHandler(_Base):
    """T1: rules plus tools. The answer is built from live data, without a model."""

    async def handle(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        intent = ctx.decision.intent
        if intent == "order_history":
            async for part in self._call(ctx, "list_recent_orders", {"limit": 5}):
                yield part
            tool_name = "list_recent_orders"
        elif intent == "product_price":
            async for part in self._call(ctx, "get_product_price", {"query": ctx.masked_text}):
                yield part
            tool_name = "get_product_price"
        else:  # order_status
            order_id = find_order_id(ctx.masked_text)
            if not order_id:  # no order number: look at the most recent order
                async for part in self._call(ctx, "list_recent_orders", {"limit": 1}):
                    yield part
                recent = (self._last(ctx, "list_recent_orders") or {}).get("orders", [])
                order_id = recent[0]["order_id"] if recent else None
            if not order_id:
                yield "text", "I could not find any orders on your account."
                return
            async for part in self._call(ctx, "get_order_status", {"order_id": order_id}):
                yield part
            tool_name = "get_order_status"

        result = self._last(ctx, tool_name)
        if result is None:
            ctx.resolved = False
            yield "text", "I could not reach our order system just now. Please try again in a moment."
            return
        yield "text", render_result(tool_name, result)


class RagHandler(_Base):
    """T3: answer from company documents with the small model."""

    tier = "T3"
    alias = "small-fast"

    def __init__(self, tools: Tools, knowledge: KnowledgeBase, gateway: ModelGateway, db: Database,
                 get_flag: Callable[[str], object]) -> None:
        super().__init__(tools)
        self._knowledge = knowledge
        self._gateway = gateway
        self._db = db
        self._get_flag = get_flag

    async def handle(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        intent = ctx.decision.intent
        if intent == "refund_request" and ctx.pending_action and ctx.decision.decided_by == "rule":
            # The customer typed "yes" instead of pressing the button. Money moves only through
            # the confirm step, so point at it and show the same proposal again.
            action = ctx.pending_action
            ctx.action = {"action_id": action["id"], "action_type": action["action_type"],
                          "summary": action["summary"], "expires_at": action["expires_at"]}
            ctx.finish_reason, ctx.trusted_text = "action_required", True
            yield "text", CONFIRM_WITH_BUTTON
            return
        if intent in ("return_eligibility", "refund_request"):
            order_id = find_order_id(ctx.masked_text) or self._tools.latest_delivered_order_id(ctx.customer_id)
            if not order_id:
                yield "text", "I could not find a delivered order on your account. Which order do you mean?"
                ctx.resolved = False
                return
            async for part in self._call(ctx, "check_return_eligibility", {"order_id": order_id}):
                yield part
            eligibility = self._last(ctx, "check_return_eligibility")
            if eligibility is None:
                raise Escalate("T5", "low_confidence")
            if intent == "refund_request":
                async for part in self._propose_refund(ctx, eligibility):
                    yield part
                return
            if eligibility.get("found"):
                # Search with what the tool told us: the right policy is the one for this category.
                ctx.search_text = f"{eligibility['category']} return policy return window"

        async for part in self._answer(ctx):
            yield part

    async def _propose_refund(self, ctx: PipelineContext, eligibility: dict) -> AsyncIterator[Part]:
        """The bot may only propose a refund. Money moves when the customer confirms."""
        if not eligibility.get("found"):
            yield "text", render_result("check_return_eligibility", eligibility)
            ctx.resolved = False
            return
        if eligibility["reason"] in ("already_refunded", "not_delivered"):
            ctx.trusted_text = True  # nothing to decide: say how things stand, in words built from the tool result
            yield "text", render_result("check_return_eligibility", eligibility)
            return
        amount = float(eligibility["refundable_amount_inr"])  # always from the tool, never from model text
        if not eligibility["eligible"] or amount > float(self._get_flag("tools.refund.auto_max_inr")):
            raise Escalate("T5", "policy_limit")  # outside the window or above the limit: a person decides

        action_id = uuid7()
        summary = (
            f"Refund {format_inr(amount)} for order {eligibility['order_id']} ({eligibility['item']}) "
            "to your original payment method."
        )
        expires_at = iso(now() + timedelta(minutes=PENDING_ACTION_MINUTES))
        self._db.execute(  # a newer proposal replaces one that is still waiting
            "UPDATE pending_actions SET status = 'cancelled' WHERE conversation_id = ? AND status = 'awaiting_confirmation'",
            (ctx.conversation["id"],),
        )
        self._db.insert(
            "pending_actions",
            {"id": action_id, "conversation_id": ctx.conversation["id"], "action_type": "refund",
             "payload": {"order_id": eligibility["order_id"], "item": eligibility["item"]}, "amount_inr": amount,
             "status": "awaiting_confirmation", "expires_at": expires_at, "idempotency_key": uuid7(),
             "summary": summary, "reference": None, "created_at": iso()},
        )
        ctx.action = {"action_id": action_id, "action_type": "refund", "summary": summary, "expires_at": expires_at}
        ctx.finish_reason = "action_required"
        yield "text", render_result("check_return_eligibility", eligibility) + " Please confirm below and I will start the refund."

    async def _answer(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        vector = embed(ctx.search_text) if ctx.search_text else ctx.question_vector
        ctx.chunks = self._knowledge.retrieve(vector, ctx.locale)
        if not ctx.chunks and not ctx.tool_results:
            async for part in self._dont_know(ctx):
                yield part
            return

        request = answer_request(self.tier, ctx.masked_text, ctx.passages(), ctx.tool_results, ctx.history[-HISTORY_MESSAGES:])
        opening, checked = "", False
        async with aclosing(self._gateway.stream(self.alias, request, ctx.llm_calls)) as pieces:
            async for piece in pieces:
                if checked:
                    yield "text", piece
                    continue
                # Grounding check: read the opening before anything is shown.
                opening += piece
                if len(opening) < 160 and not opening.rstrip().endswith((".", "?", "!")):
                    continue
                self._check_grounding(ctx, opening)
                checked = True
                yield "text", opening
        if not checked:
            self._check_grounding(ctx, opening)
            yield "text", opening

    def _check_grounding(self, ctx: PipelineContext, opening: str) -> None:
        """A T3 answer must say where it comes from. If it cannot, a higher tier takes over."""
        no_answer = opening.strip().upper().startswith("NO_ANSWER") or not opening.strip()
        has_source = "[S" in opening or bool(ctx.tool_results)  # a tool result is a source too
        if no_answer or not has_source:
            if self.tier == "T3" and self._get_flag("router.large_model.enabled") and ctx.large_model_allowed:
                raise Escalate("T4")
            raise Escalate("T5" if ctx.unresolved_turns >= 1 else "DONT_KNOW", "low_confidence")

    async def _dont_know(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        if ctx.unresolved_turns >= 1:
            raise Escalate("T5", "low_confidence")  # two unresolved turns in a row: a person takes over
        ctx.resolved = False
        ctx.trusted_text = True
        yield "text", DONT_KNOW


class ReasoningHandler(RagHandler):
    """T4: the large model, for hard or unclear cases. It first gathers the facts."""

    tier = "T4"
    alias = "large-smart"

    async def handle(self, ctx: PipelineContext) -> AsyncIterator[Part]:
        order_id = find_order_id(ctx.masked_text)
        if order_id and not ctx.tool_records:
            for tool_name in ("get_order_status", "check_return_eligibility"):
                async for part in self._call(ctx, tool_name, {"order_id": order_id}):
                    yield part
        elif _OWN_ORDER.search(ctx.masked_text) and not ctx.tool_records:
            async for part in self._call(ctx, "list_recent_orders", {"limit": 3}):
                yield part
        async for part in self._answer(ctx):
            yield part


class HandoffHandler(_Base):
    """T5: open a handover and tell the customer what happens next."""

    def __init__(self, tools: Tools, handoffs: Handoffs, gateway: ModelGateway, db: Database) -> None:
        super().__init__(tools)
        self._handoffs = handoffs
        self._gateway = gateway
        self._db = db

    async def handle(self, ctx: PipelineContext, reason_code: str | None = None) -> AsyncIterator[Part]:
        reason = reason_code or ctx.decision.reason_code or "user_request"
        said = [
            row["content"]
            for row in self._db.query(
                "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user' ORDER BY seq DESC LIMIT 4",
                (ctx.conversation["id"],),
            )
        ][::-1]
        try:
            summary = await self._gateway.complete("small-fast", summary_request(reason, said), ctx.llm_calls)
        except Exception:  # noqa: BLE001 - a missing summary must never stop a handover
            summary = f"Reason: {reason}. The customer said: {' / '.join(said[-3:])}"

        handoff, created = await self._handoffs.open_handoff(ctx.conversation["id"], reason, summary.strip(), ctx.trace.trace_id)
        ctx.handoff = {
            "handoff_id": handoff["id"],
            "reason_code": handoff["reason_code"],
            "queue_position": handoff["queue_position"] or 0,
        }
        ctx.finish_reason = "handoff"
        ctx.trusted_text = True
        if not created:
            yield "text", STILL_WITH_AGENT
            return
        text = HANDOFF_OPENED.get(reason, HANDOFF_OPENED["user_request"])
        yield "text", text + HANDOFF_WAITING.format(position=handoff["queue_position"] or 1)
