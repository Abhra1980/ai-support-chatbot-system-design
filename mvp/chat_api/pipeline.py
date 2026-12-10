"""The request pipeline: what happens to one customer message.

    S3  Identity and quota     is any token budget left?
    S4  Input guardrails       block tricks, mask personal data
    S5  Semantic cache         was this general question answered before?
    S6  Router                 what does the customer want, and which tier fits?
    S7  Handler                one of T0, T1, T3, T4, T5
    S8  Model gateway          every model call goes through it (inside the handlers)
    S9  Output guardrails      check each sentence before it is shown
    S10 Streaming              release the reply piece by piece
    S11 Persist and observe    save the message, usage and trace; emit events

S1 (edge) and S2 (API gateway) sit in front of this service in the design.
In this build the speed limit of S2 is applied in the `api` module.

`prepare` runs S3 and S4 and may refuse the message with an HTTP error.
`run` yields the streaming events: meta, token, tool, action_required,
handoff, then done or error.
"""

from __future__ import annotations

import json
from contextlib import aclosing
from typing import AsyncIterator, Callable

from .cache import CACHEABLE_INTENTS, SemanticCache
from .db import Database
from .errors import QUOTA_MESSAGES, UNAVAILABLE_MESSAGE, ApiError
from .guardrails import SAFE_CLOSING, Guardrails, GuardrailEvent, StreamGuard, mask_personal_data
from .handlers import (
    DONT_KNOW,
    FIXED_REPLIES,
    Escalate,
    HandoffHandler,
    PipelineContext,
    RagHandler,
    ReasoningHandler,
    RulesHandler,
    ToolHandler,
)
from .handoff import Handoffs
from .llm import LlmCall, ProviderRefusal, UpstreamUnavailable
from .messages import add_message
from .quota import Quota
from .rag import KnowledgeBase
from .router import RouteDecision, Router
from .telemetry import EventBus, Trace, log
from .util import iso, uuid7

Event = tuple[str, dict]


class Pipeline:
    def __init__(
        self,
        db: Database,
        get_flag: Callable[[str], object],
        quota: Quota,
        guardrails: Guardrails,
        cache: SemanticCache,
        router: Router,
        knowledge: KnowledgeBase,
        handoffs: Handoffs,
        bus: EventBus,
        rules: RulesHandler,
        tools: ToolHandler,
        rag: RagHandler,
        reasoning: ReasoningHandler,
        handoff: HandoffHandler,
    ) -> None:
        self._db = db
        self._get_flag = get_flag
        self._quota = quota
        self._guardrails = guardrails
        self._cache = cache
        self._router = router
        self._knowledge = knowledge
        self._handoffs = handoffs
        self._bus = bus
        self._handlers = {"T0": rules, "T1": tools, "T3": rag, "T4": reasoning}
        self._handoff_handler = handoff

    # ----- S3 and S4 ---------------------------------------------------------------------

    async def prepare(self, user: dict, conversation: dict, content: str, trace: Trace) -> PipelineContext:
        handed_off = conversation["status"] == "handed_off"

        with trace.stage("S3", "Identity and quota") as detail:
            budget = self._quota.check_budget(user)
            detail.update(plan=budget.plan["code"], daily_used=budget.daily_used,
                          daily_limit=budget.plan["daily_token_limit"], large_model_allowed=budget.large_model_allowed)
            if budget.exceeded and not handed_off:
                detail["outcome"] = f"{budget.exceeded} budget used up"
        if budget.exceeded and not handed_off:
            self._save_trace(trace.trace_id, trace)  # no message was saved, so the trace is filed under its own ID
            raise ApiError(429, "quota_exceeded", QUOTA_MESSAGES[budget.exceeded])

        calls: list[LlmCall] = []
        with trace.stage("S4", "Input guardrails") as detail:
            if handed_off:  # a person is answering: only hide personal data
                masked, found = mask_personal_data(content)
                events = [GuardrailEvent("input", "L1", code, "mask") for code in found]
                verdict, refusal, vector, layers = ("mask" if found else "allow"), "", {}, ["L1"]
            else:
                checked = await self._guardrails.check_input(content, calls)
                masked, events, verdict = checked.masked_text, checked.events, checked.verdict
                refusal, vector, layers = checked.message, checked.question_vector, checked.layers_run
            detail.update(verdict=verdict, layers=layers,
                          rules=[e.rule_code for e in events], score=next((e.score for e in events if e.score), None))

        user_message_id = self._save_message(conversation["id"], "user", masked)
        self._save_guardrail_events(user_message_id, events)

        ctx = PipelineContext(
            trace=trace, user=user, conversation=conversation, masked_text=masked, question_vector=vector,
            locale=conversation["locale"], user_message_id=user_message_id, reply_id=uuid7(),
            large_model_allowed=budget.large_model_allowed, llm_calls=calls,
        )
        ctx.unresolved_turns, ctx.history = self._recent_turns(conversation["id"], user_message_id)
        ctx.pending_action = self._db.one(
            "SELECT * FROM pending_actions WHERE conversation_id = ? AND status = 'awaiting_confirmation' "
            "AND expires_at > ? ORDER BY created_at DESC LIMIT 1", (conversation["id"], iso()))

        if verdict == "block":
            self._save_llm_calls(user_message_id, calls)
            self._save_trace(user_message_id, trace)
            log("message.blocked", trace_id=trace.trace_id, rules=[e.rule_code for e in events])
            raise ApiError(422, "input_blocked", refusal)
        if verdict == "escalate":
            ctx.decision = RouteDecision("complaint", 1.0, "T5", "rule", None, "guardrail")
        return ctx

    # ----- S5 to S11 -----------------------------------------------------------------------

    async def run(self, ctx: PipelineContext) -> AsyncIterator[Event]:
        if ctx.conversation["status"] == "handed_off":
            async for event in self._pass_to_agent(ctx):
                yield event
            return

        state = {"reply": "", "ttft_ms": None, "guard": None, "meta_sent": False, "saved": False, "failed": False,
                 "pieces": 0}
        try:
            async with aclosing(self._events(ctx, state)) as events:
                async for event in events:
                    yield event
        except UpstreamUnavailable as error:
            ctx.resolved, ctx.finish_reason, state["failed"] = False, "error", True
            log("upstream.unavailable", trace_id=ctx.trace.trace_id, error=str(error))
            await self._persist(ctx, state)
            if not state["meta_sent"]:
                raise ApiError(503, "upstream_unavailable", UNAVAILABLE_MESSAGE) from error
            yield "error", {"code": "upstream_unavailable", "message": UNAVAILABLE_MESSAGE}
            return
        finally:
            if not state["saved"] and not state["failed"]:
                await self._persist(ctx, state)  # the reader left early: still save what was written

    async def _events(self, ctx: PipelineContext, state: dict) -> AsyncIterator[Event]:
        trace = ctx.trace

        if ctx.decision is None:  # not already decided by an input guardrail
            with trace.stage("S5", "Semantic cache") as detail:
                entry, outcome = self._cache.lookup(ctx.masked_text, ctx.question_vector, ctx.locale)
                ctx.cache_outcome, ctx.cache_entry = outcome, entry
                detail.update(outcome=outcome, score=entry["score"] if entry else None)

        if ctx.cache_entry:
            # A hit skips S6 to S8. We report the tier the intent belongs to.
            ctx.tier = "T3"
            ctx.decision = RouteDecision(ctx.cache_entry["intent"], 1.0, "T3", "rule", None)
        elif ctx.decision is None:
            with trace.stage("S6", "Router") as detail:
                guess = await self._router.detect_intent(
                    ctx.masked_text, ctx.question_vector, ctx.locale, ctx.unresolved_turns >= 1, ctx.llm_calls,
                    awaiting_confirmation=bool(ctx.pending_action))
                ctx.decision = self._router.choose_tier(guess, ctx.large_model_allowed)
                detail.update(intent=guess.intent, confidence=guess.confidence, decided_by=ctx.decision.decided_by,
                              tier=ctx.decision.tier, model_alias=ctx.decision.model_alias)
        ctx.tier = ctx.tier or ctx.decision.tier

        def meta() -> Event:
            state["meta_sent"] = True
            return "meta", {"message_id": ctx.reply_id, "route_tier": ctx.tier, "cache_hit": bool(ctx.cache_entry)}

        handler_span = {"stage": "S7", "name": "Handler", "ms": 0.0, "detail": {}}
        trace.spans.append(handler_span)
        started = trace.total_ms()
        guard: StreamGuard | None = None
        try:
            async with aclosing(self._produce(ctx)) as parts:
                async for kind, value in parts:
                    if not state["meta_sent"]:
                        yield meta()
                    if kind == "tool":
                        yield "tool", value
                        continue
                    if guard is None:
                        guard = state["guard"] = self._new_guard(ctx)
                    for sentence in await guard.feed(value):
                        if state["ttft_ms"] is None:
                            state["ttft_ms"] = trace.total_ms()
                        state["reply"] += sentence
                        state["pieces"] += 1
                        yield "token", {"text": sentence}
                    if guard.blocked:
                        break
            if guard and not guard.blocked:
                for sentence in await guard.finish():
                    if state["ttft_ms"] is None:
                        state["ttft_ms"] = trace.total_ms()
                    state["reply"] += sentence
                    state["pieces"] += 1
                    yield "token", {"text": sentence}
        except ProviderRefusal:
            # The model declined. Say so honestly instead of leaving the customer with nothing.
            ctx.resolved, ctx.trusted_text = False, True
            closing = SAFE_CLOSING if state["reply"] else DONT_KNOW
            state["reply"] += closing
            if not state["meta_sent"]:
                yield meta()
            yield "token", {"text": closing}

        handler_span["ms"] = float(trace.total_ms() - started)
        handler_span["detail"].update(
            tier=ctx.tier, chunks=[{"section": c.section_path, "score": c.score} for c in ctx.chunks],
            tools=[{"tool_name": r["tool_name"], "status": r["status"]} for r in ctx.tool_records],
        )
        trace.note("S8", "Model gateway", calls=[
            {"purpose": c.purpose, "alias": c.model_alias, "provider": c.provider, "model": c.model, "status": c.status,
             "tokens": c.prompt_tokens + c.completion_tokens, "cost_inr": c.cost_inr, "ms": c.latency_ms, "error": c.error}
            for c in ctx.llm_calls])

        if guard and guard.blocked:
            ctx.resolved, ctx.finish_reason, ctx.action = False, "content_filtered", None
            if ctx.unresolved_turns >= 1 and self._get_flag("handoff.enabled") and not ctx.handoff:
                # Two unresolved turns in a row: a person takes over.
                async with aclosing(self._handoff_handler.handle(ctx, "low_confidence")) as parts:
                    async for _, text in parts:
                        state["reply"] += " " + text
                        yield "token", {"text": " " + text}
        trace.note("S9", "Output guardrails",
                   verdict="block" if guard and guard.blocked else "allow",
                   rules=[e.rule_code for e in guard.events] if guard else [])

        trace.note("S10", "Streaming", first_text_ms=state["ttft_ms"], pieces=state["pieces"])

        if not state["meta_sent"]:
            yield meta()
        if ctx.action:
            yield "action_required", ctx.action
        if ctx.handoff:
            yield "handoff", ctx.handoff

        usage = await self._persist(ctx, state)
        yield "done", {"finish_reason": ctx.finish_reason, "usage": usage}

    def _new_guard(self, ctx: PipelineContext) -> StreamGuard:
        if ctx.cache_entry:
            support = "\n".join(row["content"] for row in ctx.cache_entry["source_rows"])
            return self._guardrails.stream_guard(support, 0, False, ctx.llm_calls)
        return self._guardrails.stream_guard(ctx.support_text(), len(ctx.chunks), ctx.trusted_text, ctx.llm_calls)

    async def _produce(self, ctx: PipelineContext) -> AsyncIterator[tuple[str, object]]:
        """Stage S7: run the handler for the tier, following escalations upward."""
        if ctx.cache_entry:
            yield "text", ctx.cache_entry["answer"]
            return

        tier, reason = ctx.decision.tier, ctx.decision.reason_code
        for _ in range(4):  # T3 -> T4 -> T5 is the longest possible path
            ctx.tier = tier
            try:
                if tier == "T5":
                    stream = self._handoff_handler.handle(ctx, reason)
                else:
                    stream = self._handlers[tier].handle(ctx)
                async with aclosing(stream) as parts:
                    async for part in parts:
                        yield part
                return
            except Escalate as step:
                ctx.trace.note("S7", "Escalation", from_tier=tier, to=step.tier, reason=step.reason_code)
                ctx.decision.decided_by = "escalation"
                if step.tier == "T5" and not self._get_flag("handoff.enabled"):
                    ctx.resolved, ctx.trusted_text = False, True
                    yield "text", FIXED_REPLIES["no_handoff"]
                    return
                if step.tier == "DONT_KNOW":
                    ctx.resolved, ctx.trusted_text = False, True
                    yield "text", DONT_KNOW
                    return
                tier, reason = step.tier, step.reason_code
                ctx.decision.tier = tier
                ctx.decision.model_alias = {"T3": "small-fast", "T4": "large-smart"}.get(tier)
                ctx.decision.reason_code = reason

    async def _pass_to_agent(self, ctx: PipelineContext) -> AsyncIterator[Event]:
        """The conversation is with a person: save the message and stay silent."""
        ctx.tier = "T5"
        handoff = self._handoffs.active_for(ctx.conversation["id"])
        yield "meta", {"message_id": ctx.user_message_id, "route_tier": "T5", "cache_hit": False}
        if handoff:
            ctx.handoff = {"handoff_id": handoff["id"], "reason_code": handoff["reason_code"],
                           "queue_position": handoff["queue_position"] or 0}
            yield "handoff", ctx.handoff
        ctx.finish_reason = "handoff"
        self._save_trace(ctx.user_message_id, ctx.trace)
        yield "done", {"finish_reason": "handoff", "usage": _usage(0, 0)}

    # ----- S11 -------------------------------------------------------------------------------

    async def _persist(self, ctx: PipelineContext, state: dict) -> dict:
        state["saved"] = True
        guard: StreamGuard | None = state["guard"]
        reply = state["reply"].strip()
        decision = ctx.decision
        with ctx.trace.stage("S11", "Persist and observe") as detail:
            sources = self._sources(ctx, guard)
            if reply:
                self._save_message(
                    ctx.conversation["id"], "assistant", reply, message_id=ctx.reply_id,
                    intent=decision.intent if decision else None, route_tier=ctx.tier or None,
                    cache_hit=int(bool(ctx.cache_entry)), latency_ms=ctx.trace.total_ms(), ttft_ms=state["ttft_ms"],
                    sources=sources, finish_reason=ctx.finish_reason, resolved=int(ctx.resolved),
                )
            if decision and not ctx.cache_entry:
                self._db.insert("routing_decisions", {
                    "id": uuid7(), "message_id": ctx.reply_id, "intent": decision.intent,
                    "confidence": decision.confidence, "tier": decision.tier, "decided_by": decision.decided_by,
                    "model_alias": decision.model_alias, "created_at": iso()})
            self._save_guardrail_events(ctx.reply_id, guard.events if guard else [])
            self._save_llm_calls(ctx.reply_id, ctx.llm_calls)
            for record in ctx.tool_records:
                self._db.insert("tool_calls", {
                    "id": record["id"], "message_id": ctx.reply_id, "tool_name": record["tool_name"],
                    "arguments": record["arguments"], "status": record["status"],
                    "latency_ms": record["latency_ms"], "created_at": iso()})

            prompt_tokens = sum(call.prompt_tokens for call in ctx.llm_calls)
            completion_tokens = sum(call.completion_tokens for call in ctx.llm_calls)
            cost = sum(call.cost_inr for call in ctx.llm_calls)
            self._quota.record_usage(ctx.user["id"], prompt_tokens, completion_tokens, cost)

            cached = None
            if decision and decision.intent in CACHEABLE_INTENTS and ctx.cache_outcome in ("hit", "miss"):
                self._cache.record_lookup(ctx.locale, decision.intent, bool(ctx.cache_entry))
            if self._may_cache(ctx, guard, reply):
                used = [ctx.chunks[number - 1] for number in sorted(guard.used_sources)]
                cached = self._cache.store(ctx.masked_text, ctx.question_vector, reply, decision.intent, ctx.locale, used)
            detail.update(tokens=prompt_tokens + completion_tokens, cost_inr=round(cost, 6),
                          resolved=ctx.resolved, finish_reason=ctx.finish_reason, stored_in_cache=bool(cached))

        self._save_trace(ctx.reply_id, ctx.trace)
        await self._bus.publish("chat.message.completed", "conversation", ctx.conversation["id"], {
            "message_id": ctx.reply_id, "user_id": ctx.user["id"], "route_tier": ctx.tier,
            "intent": decision.intent if decision else None, "cache_hit": bool(ctx.cache_entry),
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "cost_inr": round(cost, 6),
            "latency_ms": ctx.trace.total_ms(), "resolved": ctx.resolved}, ctx.trace.trace_id)
        log("message.completed", trace_id=ctx.trace.trace_id, tier=ctx.tier, intent=decision.intent if decision else None,
            cache_hit=bool(ctx.cache_entry), latency_ms=ctx.trace.total_ms(), ttft_ms=state["ttft_ms"],
            tokens=prompt_tokens + completion_tokens, cost_inr=round(cost, 6), finish_reason=ctx.finish_reason)
        return _usage(prompt_tokens, completion_tokens)

    @staticmethod
    def _may_cache(ctx: PipelineContext, guard: StreamGuard | None, reply: str) -> bool:
        """All of the storing rules must hold."""
        return bool(
            reply and guard and not ctx.cache_entry and ctx.decision
            and ctx.decision.intent in CACHEABLE_INTENTS
            and not ctx.tool_records
            and guard.all_plain_allow and not guard.blocked
            and guard.used_sources
            and ctx.resolved and ctx.finish_reason == "stop"
        )

    @staticmethod
    def _sources(ctx: PipelineContext, guard: StreamGuard | None) -> list[dict]:
        if ctx.cache_entry:
            rows = ctx.cache_entry["source_rows"]
            pairs = [(row["document_id"], row["title"]) for row in rows]
        elif guard:
            pairs = [(ctx.chunks[n - 1].document_id, ctx.chunks[n - 1].title) for n in sorted(guard.used_sources)]
        else:
            pairs = []
        unique = list(dict.fromkeys(pairs))
        return [{"document_id": document_id, "title": title} for document_id, title in unique]

    # ----- small database helpers ----------------------------------------------------------------

    def _save_message(self, conversation_id: str, role: str, content: str, message_id: str | None = None, **fields) -> str:
        return add_message(self._db, conversation_id, role, content, message_id, **fields)["id"]

    def _save_guardrail_events(self, message_id: str, events: list[GuardrailEvent]) -> None:
        for event in events:
            self._db.insert("guardrail_events", {
                "id": uuid7(), "message_id": message_id, "direction": event.direction, "layer": event.layer,
                "rule_code": event.rule_code, "verdict": event.verdict, "score": event.score, "created_at": iso()})

    def _save_llm_calls(self, message_id: str, calls: list[LlmCall]) -> None:
        for call in calls:
            self._db.insert("llm_calls", {
                "id": uuid7(), "message_id": message_id, "purpose": call.purpose, "model_alias": call.model_alias,
                "provider": call.provider, "prompt_tokens": call.prompt_tokens,
                "completion_tokens": call.completion_tokens, "cost_inr": call.cost_inr,
                "latency_ms": call.latency_ms, "status": call.status, "created_at": iso()})

    def _save_trace(self, message_id: str, trace: Trace) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO message_traces (message_id, trace_id, trace, created_at) VALUES (?, ?, ?, ?)",
            (message_id, trace.trace_id, _json(trace.to_dict()), iso()))

    def _recent_turns(self, conversation_id: str, current_message_id: str) -> tuple[int, list[dict]]:
        """How many of the latest bot turns in a row were unresolved, and the recent history."""
        rows = self._db.query(
            "SELECT id, role, content, resolved FROM messages WHERE conversation_id = ? AND role IN ('user', 'assistant') "
            "ORDER BY seq DESC LIMIT 13", (conversation_id,))
        unresolved = 0
        for row in rows:
            if row["role"] != "assistant":
                continue
            if row["resolved"]:
                break
            unresolved += 1
        history: list[dict] = []
        for row in reversed([r for r in rows if r["id"] != current_message_id]):
            if history and history[-1]["role"] == row["role"]:
                history[-1]["content"] += "\n" + row["content"]  # keep the turns alternating
            else:
                history.append({"role": row["role"], "content": row["content"]})
        while history and history[0]["role"] != "user":
            history.pop(0)
        while history and history[-1]["role"] != "assistant":
            history.pop()
        return unresolved, history


def _usage(prompt_tokens: int, completion_tokens: int) -> dict:
    return {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens}


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
