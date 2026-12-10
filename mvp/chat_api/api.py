"""The HTTP API: every endpoint under `/api/v1`.

The order of the checks for one request follows the design:

    token -> speed limit -> role -> ownership -> idempotency key -> token budget -> the real work

Paths, fields and status codes follow `docs/06-api-specification.md`.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from contextlib import aclosing
from datetime import date, timedelta
from typing import TYPE_CHECKING, AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .auth import DEMO_USERS
from .cache import CACHEABLE_INTENTS
from .config import CHANNELS, LOCALES, MESSAGE_MAX_CHARS
from .errors import RATE_LIMIT_MESSAGE, UNAVAILABLE_MESSAGE, ApiError, not_found
from .guardrails import mask_personal_data
from .handoff import HandoffConflict
from .llm import LlmCall
from .llm.prompts import summary_request
from .messages import add_message, message_out
from .streaming import RETRY_MS, SseWriter
from .telemetry import Trace, log
from .tools import ToolError, render_result
from .util import is_uuid, iso, money, now, uuid7

if TYPE_CHECKING:
    from .main import Services

HEARTBEAT_SECONDS = 15.0
REPLY_LOCK_SECONDS = 120.0
IDEMPOTENCY_SECONDS = 24 * 3600
DOC_TYPES = ("policy", "faq", "guide")
DOC_STATUSES = ("draft", "active", "archived")
HANDOFF_STATUSES = ("queued", "claimed", "resolved", "abandoned")
FEEDBACK_REASONS = ("incorrect", "not_helpful", "too_slow", "other")
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


# ----- small helpers -------------------------------------------------------------------------

def _invalid(detail: str) -> ApiError:
    return ApiError(400, "validation_error", detail)


def _conflict(detail: str) -> ApiError:
    return ApiError(409, "conflict", detail)


def _encode_cursor(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


def _decode_cursor(text: str | None, key: str) -> int:
    if not text:
        return 0
    try:
        value = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(value)
        return value
    except Exception:  # noqa: BLE001 - whatever is wrong with it, the answer is the same
        raise _invalid("The cursor is not valid.") from None


def _limit(request: Request) -> int:
    raw = request.query_params.get("limit", "20")
    if not raw.isdigit() or not 1 <= int(raw) <= 100:
        raise _invalid("limit must be a number from 1 to 100.")
    return int(raw)


def _page(items: list, request: Request) -> dict:
    """One page of a list, with a bookmark for the next page."""
    limit = _limit(request)
    offset = _decode_cursor(request.query_params.get("cursor"), "offset")
    more = offset + limit < len(items)
    return {
        "data": items[offset : offset + limit],
        "next_cursor": _encode_cursor({"offset": offset + limit}) if more else None,
        "has_more": more,
    }


def _choice(value: str | None, allowed: tuple[str, ...], name: str, default: str | None = None) -> str | None:
    if value is None or value == "":
        return default
    if value not in allowed:
        raise _invalid(f"{name} must be one of: {', '.join(allowed)}.")
    return value


async def _body(request: Request, required: bool = True) -> dict:
    raw = await request.body()
    if not raw.strip():
        if required:
            raise _invalid("A JSON body is needed.")
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise _invalid("The body is not valid JSON.") from None
    if not isinstance(data, dict):
        raise _invalid("The body must be a JSON object.")
    return data


def _text(body: dict, field: str, max_chars: int, required: bool = True, min_chars: int = 1) -> str | None:
    value = body.get(field)
    if value is None:
        if required:
            raise _invalid(f"{field} is needed.")
        return None
    if not isinstance(value, str) or not min_chars <= len(value.strip()) or len(value) > max_chars:
        raise _invalid(f"{field} must be text of {min_chars} to {max_chars:,} characters.")
    return value.strip()


def _uuid(value: str, what: str) -> str:
    if not is_uuid(value):
        raise not_found(what)
    return value


class IdempotencyStore:
    """Remembers the reply to each POST for 24 hours, so a retry never runs twice."""

    def __init__(self) -> None:
        self._saved: dict[tuple[str, str], dict] = {}

    def begin(self, user_id: str, key: str, fingerprint: str) -> dict | None:
        """Return the remembered reply, or None if this is the first time we see the key."""
        current = time.time()
        for old in [k for k, v in self._saved.items() if current - v["at"] > IDEMPOTENCY_SECONDS]:
            del self._saved[old]
        entry = self._saved.get((user_id, key))
        if entry is None:
            self._saved[(user_id, key)] = {"fingerprint": fingerprint, "reply": None, "at": current}
            return None
        if entry["fingerprint"] != fingerprint:
            raise _conflict("This Idempotency-Key was already used for a different request.")
        if entry["reply"] is None:
            raise _conflict("The first request with this Idempotency-Key is still running.")
        return entry["reply"]

    def finish(self, user_id: str, key: str, reply: dict) -> None:
        entry = self._saved.get((user_id, key))
        if entry:
            entry["reply"] = reply

    def forget(self, user_id: str, key: str) -> None:
        self._saved.pop((user_id, key), None)

    def forget_if_open(self, user_id: str, key: str) -> None:
        """Drop a key whose request ended without a complete reply, so a retry can run."""
        entry = self._saved.get((user_id, key))
        if entry and entry["reply"] is None:
            del self._saved[(user_id, key)]


# ----- the router ---------------------------------------------------------------------------

def build_router(services: "Services") -> APIRouter:  # noqa: C901 - one function holds all routes on purpose
    router = APIRouter()
    db = services.db
    idempotency = IdempotencyStore()
    replying: dict[str, float] = {}  # conversation ID -> when its current reply started

    # ----- shared steps ---------------------------------------------------------------------

    def signed_in(request: Request, role: str | None = None) -> dict:
        user = services.auth.authenticate(request.headers.get("Authorization"))
        if role:
            services.auth.require(user, role)
        return user

    def audit(user: dict, action: str, target_type: str, target_id: str, detail: str | None = None) -> None:
        db.insert("audit_log", {"id": uuid7(), "actor_id": user["id"], "actor_role": user["role"], "action": action,
                                "target_type": target_type, "target_id": target_id, "detail": detail,
                                "created_at": iso()})

    def idempotency_key(request: Request) -> str:
        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not 8 <= len(key) <= 128:
            raise _invalid("Every POST needs an Idempotency-Key header of 8 to 128 characters.")
        return key

    async def run_once(request: Request, user: dict, body: dict,
                       work: Callable[[], Awaitable[tuple[int, dict]]]) -> Response:
        """Run a POST once per Idempotency-Key and replay the saved reply on a retry."""
        key = idempotency_key(request)
        fingerprint = hashlib.sha256(
            f"{request.method} {request.url.path} {json.dumps(body, sort_keys=True)}".encode()).hexdigest()
        saved = idempotency.begin(user["id"], key, fingerprint)
        if saved:
            return JSONResponse(saved["body"], status_code=saved["status"], headers={"Idempotency-Replayed": "true"})
        try:
            status, payload = await work()
        except BaseException:
            idempotency.forget(user["id"], key)  # nothing is remembered for a failed attempt
            raise
        idempotency.finish(user["id"], key, {"status": status, "body": payload})
        return JSONResponse(payload, status_code=status)

    def expire_actions() -> None:
        db.execute("UPDATE pending_actions SET status = 'expired' "
                   "WHERE status = 'awaiting_confirmation' AND expires_at <= ?", (iso(),))

    def action_out(row: dict) -> dict:
        return {
            "id": row["id"], "conversation_id": row["conversation_id"], "action_type": row["action_type"],
            "summary": row["summary"],
            "amount_inr": money(row["amount_inr"]) if row["amount_inr"] is not None else None,
            "status": row["status"], "expires_at": row["expires_at"], "reference": row["reference"],
            "created_at": row["created_at"],
        }

    def conversation_out(row: dict) -> dict:
        expire_actions()
        action = db.one("SELECT * FROM pending_actions WHERE conversation_id = ? AND status = 'awaiting_confirmation' "
                        "ORDER BY created_at DESC LIMIT 1", (row["id"],))
        return {
            "id": row["id"], "user_id": row["user_id"], "channel": row["channel"], "status": row["status"],
            "locale": row["locale"], "started_at": row["started_at"], "last_message_at": row["last_message_at"],
            "pending_action": action_out(action) if action else None,
            "active_handoff": services.handoffs.active_for(row["id"]),
        }

    def own_conversation(user: dict, conversation_id: str) -> dict:
        """A conversation of someone else looks exactly like one that does not exist."""
        row = db.one("SELECT * FROM conversations WHERE id = ? AND user_id = ?",
                     (_uuid(conversation_id, "conversation"), user["id"]))
        if not row:
            raise not_found("conversation")
        return row

    def own_action(user: dict, conversation_id: str, action_id: str) -> tuple[dict, dict]:
        conversation = own_conversation(user, conversation_id)
        action = db.one("SELECT * FROM pending_actions WHERE id = ? AND conversation_id = ?",
                        (_uuid(action_id, "action"), conversation["id"]))
        if not action:
            raise not_found("action")
        return conversation, action

    # ----- customer: conversations ------------------------------------------------------------

    @router.post("/conversations", status_code=201)
    async def start_conversation(request: Request) -> Response:
        user = signed_in(request, "customer")
        body = await _body(request, required=False)
        channel = _choice(body.get("channel"), CHANNELS, "channel", "web")
        locale = _choice(body.get("locale"), LOCALES, "locale", user["locale"])

        async def work() -> tuple[int, dict]:
            moment = iso()
            conversation_id = uuid7()
            db.insert("conversations", {"id": conversation_id, "user_id": user["id"], "channel": channel,
                                        "status": "open", "locale": locale, "started_at": moment,
                                        "last_message_at": None, "created_at": moment})
            return 201, conversation_out(db.one("SELECT * FROM conversations WHERE id = ?", (conversation_id,)))

        return await run_once(request, user, body, work)

    @router.get("/conversations")
    async def list_conversations(request: Request) -> dict:
        user = signed_in(request, "customer")
        status = _choice(request.query_params.get("status"), ("open", "handed_off", "closed"), "status")
        rows = db.query("SELECT * FROM conversations WHERE user_id = ? ORDER BY started_at DESC, id DESC", (user["id"],))
        page = _page([row for row in rows if not status or row["status"] == status], request)
        page["data"] = [conversation_out(row) for row in page["data"]]
        return page

    @router.get("/conversations/{conversation_id}")
    async def read_conversation(conversation_id: str, request: Request) -> dict:
        return conversation_out(own_conversation(signed_in(request, "customer"), conversation_id))

    @router.get("/conversations/{conversation_id}/messages")
    async def read_messages(conversation_id: str, request: Request) -> dict:
        conversation = own_conversation(signed_in(request, "customer"), conversation_id)
        limit = _limit(request)
        after = _decode_cursor(request.query_params.get("cursor"), "seq")
        rows = db.query("SELECT * FROM messages WHERE conversation_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                        (conversation["id"], after, limit + 1))
        shown = rows[:limit]
        # This list always returns a bookmark, so a chat window can ask "anything new since then?"
        return {
            "data": [message_out(row) for row in shown],
            "next_cursor": _encode_cursor({"seq": shown[-1]["seq"] if shown else after}),
            "has_more": len(rows) > limit,
        }

    # ----- customer: send a message (the request pipeline) ---------------------------------------

    @router.post("/conversations/{conversation_id}/messages")
    async def send_message(conversation_id: str, request: Request) -> Response:
        user = signed_in(request)

        # S2: the speed limit. It is checked before anything else is looked at.
        plan = services.quota.plan_of(user) if user["plan_id"] else None
        limit = plan["messages_per_minute"] if plan else 10
        allowed, remaining, reset = services.limiter.check(user["id"], limit)
        headers = {"RateLimit-Limit": str(limit), "RateLimit-Remaining": str(remaining), "RateLimit-Reset": str(reset)}
        if not allowed:
            raise ApiError(429, "rate_limited", RATE_LIMIT_MESSAGE.format(seconds=reset),
                           {**headers, "Retry-After": str(reset)})

        services.auth.require(user, "customer")
        conversation = own_conversation(user, conversation_id)
        body = await _body(request)
        content = _text(body, "content", MESSAGE_MAX_CHARS)
        wants_stream = "text/event-stream" in request.headers.get("Accept", "")

        key = idempotency_key(request)
        fingerprint = hashlib.sha256(f"POST {request.url.path} {content}".encode()).hexdigest()
        saved = idempotency.begin(user["id"], key, fingerprint)
        if saved:
            return _replay(saved, wants_stream, headers)

        trace = Trace(request.state.trace_id)
        trace.note("S2", "API gateway", messages_this_minute=limit - remaining, limit_per_minute=limit)
        headers["X-Trace-Id"] = trace.trace_id
        current = time.monotonic()
        try:
            if conversation["status"] == "closed":
                raise _conflict("This conversation is closed. Start a new one.")
            if current - replying.get(conversation["id"], -REPLY_LOCK_SECONDS) < REPLY_LOCK_SECONDS:
                raise _conflict("A reply in this conversation is still being written.")
        except ApiError:
            idempotency.forget(user["id"], key)
            raise

        replying[conversation["id"]] = current
        release_here = True
        try:
            ctx = await services.pipeline.prepare(user, conversation, content, trace)  # S3 and S4
            events = services.pipeline.run(ctx)  # S5 to S11
            if not services.flags.get_flag("streaming.enabled"):
                events = _in_one_piece(events)

            if not wants_stream:
                collected = [event async for event in events]
                payload = _as_json_reply(collected)
                idempotency.finish(user["id"], key, {"status": 200, "body": payload, "events": collected})
                return JSONResponse(payload, headers=headers)

            # Take the first event before answering 200, so an early failure is a normal HTTP error.
            first = await events.__anext__()
            release_here = False
            return StreamingResponse(
                _stream(first, events, lambda sent: idempotency.finish(
                    user["id"], key, {"status": 200, "events": sent, "body": _as_json_reply(sent)}),
                    lambda: (replying.pop(conversation["id"], None), idempotency.forget_if_open(user["id"], key))),
                media_type="text/event-stream", headers={**SSE_HEADERS, **headers})
        except ApiError as error:
            error.headers = {**headers, **error.headers}
            if error.code == "input_blocked":  # the message was saved, so a retry must get the same answer
                idempotency.finish(user["id"], key, {"status": error.status, "problem": error.body(trace.trace_id)})
            else:
                idempotency.forget(user["id"], key)
            raise
        except BaseException:
            idempotency.forget(user["id"], key)
            raise
        finally:
            if release_here:
                replying.pop(conversation["id"], None)

    def _as_json_reply(events: list[tuple[str, dict]]) -> dict:
        """The non-streaming form of a reply: one JSON object."""
        by_name = {name: data for name, data in events}
        if "error" in by_name or "done" not in by_name:
            raise ApiError(503, "upstream_unavailable", by_name.get("error", {}).get("message", UNAVAILABLE_MESSAGE))
        row = db.one("SELECT * FROM messages WHERE id = ?", (by_name["meta"]["message_id"],))
        return {
            "message": message_out(row) if row else None,
            "finish_reason": by_name["done"]["finish_reason"],
            "usage": by_name["done"]["usage"],
            "action_required": by_name.get("action_required"),
            "handoff": by_name.get("handoff"),
        }

    def _replay(saved: dict, wants_stream: bool, headers: dict) -> Response:
        headers = {**headers, "Idempotency-Replayed": "true"}
        if "problem" in saved:
            return JSONResponse(saved["problem"], status_code=saved["status"], headers=headers,
                                media_type="application/problem+json")
        if not wants_stream:
            return JSONResponse(saved["body"], status_code=saved["status"], headers=headers)

        async def again() -> AsyncIterator[str]:
            writer = SseWriter()
            yield writer.preamble()
            for name, data in saved["events"]:
                yield writer.write(name, data)

        return StreamingResponse(again(), media_type="text/event-stream", headers={**SSE_HEADERS, **headers})

    async def _stream(first: tuple[str, dict], events: AsyncIterator[tuple[str, dict]],
                      on_complete: Callable[[list], None], on_close: Callable[[], object]) -> AsyncIterator[str]:
        """Stage S10: write events to the open connection, with a heartbeat while it is quiet."""
        writer = SseWriter()
        sent: list[tuple[str, dict]] = [first]
        waiting: asyncio.Future | None = None
        try:
            yield writer.preamble()
            yield writer.write(*first)
            while True:
                waiting = waiting or asyncio.ensure_future(events.__anext__())
                finished, _ = await asyncio.wait({waiting}, timeout=HEARTBEAT_SECONDS)
                if not finished:
                    yield ": ping\n\n"
                    continue
                task, waiting = waiting, None
                try:
                    event = task.result()
                except StopAsyncIteration:
                    break
                except Exception as error:  # noqa: BLE001 - the stream is open, so the failure is sent as an event
                    log("stream.failed", error=repr(error))
                    event = ("error", {"code": "upstream_unavailable", "message": UNAVAILABLE_MESSAGE})
                    yield writer.write(*event)
                    return
                sent.append(event)
                yield writer.write(*event)
            if sent[-1][0] == "done":
                on_complete(sent)
        finally:
            if waiting and not waiting.done():
                waiting.cancel()
            await events.aclose()
            on_close()

    async def _in_one_piece(events: AsyncIterator[tuple[str, dict]]) -> AsyncIterator[tuple[str, dict]]:
        """Used when `streaming.enabled` is off: the whole answer arrives as one `token` event."""
        before, after, text = [], [], ""
        async with aclosing(events) as stream:
            async for name, data in stream:
                if name == "token":
                    text += data["text"]
                elif name in ("meta", "tool"):
                    before.append((name, data))
                else:
                    after.append((name, data))
        for event in before:
            yield event
        if text:
            yield "token", {"text": text}
        for event in after:
            yield event

    # ----- customer: handover, actions, feedback, usage -------------------------------------------

    @router.post("/conversations/{conversation_id}/handoff")
    async def ask_for_human(conversation_id: str, request: Request) -> Response:
        user = signed_in(request, "customer")
        conversation = own_conversation(user, conversation_id)
        body = await _body(request, required=False)
        note = _text(body, "note", 500, required=False)

        async def work() -> tuple[int, dict]:
            if conversation["status"] == "closed":
                raise _conflict("This conversation is closed.")
            existing = services.handoffs.active_for(conversation["id"])
            if existing:
                return 200, existing
            said = [row["content"] for row in db.query(
                "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user' ORDER BY seq DESC LIMIT 4",
                (conversation["id"],))][::-1]
            if note:
                said.append(mask_personal_data(note)[0])
            calls: list[LlmCall] = []
            try:
                summary = await services.gateway.complete("small-fast", summary_request("user_request", said), calls)
            except Exception:  # noqa: BLE001 - a missing summary must never stop a handover
                summary = "The customer asked for a person. " + " / ".join(said[-3:])
            handoff, _ = await services.handoffs.open_handoff(
                conversation["id"], "user_request", summary.strip(), request.state.trace_id)
            add_message(db, conversation["id"], "assistant",
                        f"I am connecting you with a support agent. You are number {handoff['queue_position'] or 1} in the queue.",
                        intent="human_request", route_tier="T5", finish_reason="handoff")
            return 201, handoff

        return await run_once(request, user, body, work)

    @router.post("/conversations/{conversation_id}/actions/{action_id}/confirm")
    async def confirm_action(conversation_id: str, action_id: str, request: Request) -> Response:
        user = signed_in(request, "customer")
        conversation, action = own_action(user, conversation_id, action_id)

        async def work() -> tuple[int, dict]:
            expire_actions()
            # One statement takes the action, so a double click cannot confirm it twice.
            taken = db.execute("UPDATE pending_actions SET status = 'confirmed' "
                               "WHERE id = ? AND status = 'awaiting_confirmation'", (action["id"],))
            if not taken:
                raise _conflict("This action was already confirmed, was cancelled, or has expired.")
            payload = json.loads(action["payload"])
            records: list[dict] = []
            try:
                # The amount comes from the saved proposal and the key from the action row:
                # the same key can never pay twice.
                result = await services.tools.call_tool(
                    user["commerce_customer_id"] or "", "create_refund_request",
                    {"order_id": payload["order_id"], "amount_inr": action["amount_inr"],
                     "idempotency_key": action["idempotency_key"]}, records)
                status, reference = "executed", result["reference"]
                text, resolved = render_result("create_refund_request", result), 1
            except ToolError:
                status, reference, resolved = "failed", None, 0
                text = "I could not complete this refund. Would you like me to connect you with a support agent?"
            db.execute("UPDATE pending_actions SET status = ?, reference = ? WHERE id = ?",
                       (status, reference, action["id"]))
            message = add_message(db, conversation["id"], "assistant", text, intent="refund_request",
                                  route_tier="T3", resolved=resolved, finish_reason="stop")
            for record in records:
                db.insert("tool_calls", {"id": record["id"], "message_id": message["id"],
                                         "tool_name": record["tool_name"], "arguments": record["arguments"],
                                         "status": record["status"], "latency_ms": record["latency_ms"],
                                         "created_at": iso()})
            saved = db.one("SELECT * FROM pending_actions WHERE id = ?", (action["id"],))
            return 200, {"action": action_out(saved), "message": message_out(message)}

        return await run_once(request, user, {}, work)

    @router.post("/conversations/{conversation_id}/actions/{action_id}/cancel")
    async def cancel_action(conversation_id: str, action_id: str, request: Request) -> Response:
        user = signed_in(request, "customer")
        conversation, action = own_action(user, conversation_id, action_id)

        async def work() -> tuple[int, dict]:
            expire_actions()
            changed = db.execute("UPDATE pending_actions SET status = 'cancelled' "
                                 "WHERE id = ? AND status = 'awaiting_confirmation'", (action["id"],))
            if not changed:
                raise _conflict("This action is no longer waiting for an answer.")
            message = add_message(db, conversation["id"], "assistant",
                                  "No problem. I have not started the refund. Is there anything else I can help you with?",
                                  intent="refund_request", route_tier="T0", finish_reason="stop")
            saved = db.one("SELECT * FROM pending_actions WHERE id = ?", (action["id"],))
            return 200, {"action": action_out(saved), "message": message_out(message)}

        return await run_once(request, user, {}, work)

    @router.post("/messages/{message_id}/feedback")
    async def rate_message(message_id: str, request: Request) -> Response:
        user = signed_in(request, "customer")
        message = db.one(
            "SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "WHERE m.id = ? AND c.user_id = ?", (_uuid(message_id, "message"), user["id"]))
        if not message:
            raise not_found("message")
        body = await _body(request)
        rating = _choice(body.get("rating"), ("up", "down"), "rating")
        reason = _choice(body.get("reason_code"), FEEDBACK_REASONS, "reason_code")
        if not rating:
            raise _invalid("rating is needed.")
        if message["role"] != "assistant":
            raise _invalid("Only replies from the assistant can be rated.")

        async def work() -> tuple[int, dict]:
            existing = db.one("SELECT id FROM feedback WHERE message_id = ? AND user_id = ?", (message["id"], user["id"]))
            if existing:
                db.execute("UPDATE feedback SET rating = ?, reason_code = ? WHERE id = ?", (rating, reason, existing["id"]))
            else:
                db.insert("feedback", {"id": uuid7(), "message_id": message["id"], "user_id": user["id"],
                                       "rating": rating, "reason_code": reason, "created_at": iso()})
            saved = db.one("SELECT id, message_id, user_id, rating, reason_code, created_at FROM feedback "
                           "WHERE message_id = ? AND user_id = ?", (message["id"], user["id"]))
            return (200 if existing else 201), saved

        return await run_once(request, user, body, work)

    @router.get("/me/usage")
    async def my_usage(request: Request) -> dict:
        return services.quota.usage(signed_in(request, "customer"))

    # ----- agent ------------------------------------------------------------------------------

    def handoff_or_404(handoff_id: str) -> dict:
        handoff = services.handoffs.get(_uuid(handoff_id, "handover"))
        if not handoff:
            raise not_found("handover")
        return handoff

    def claimed_by(agent: dict, handoff: dict) -> None:
        if handoff["status"] == "claimed" and handoff["assigned_agent_id"] != agent["id"]:
            raise ApiError(403, "forbidden", "Another agent has claimed this handover.")

    @router.get("/agent/handoffs")
    async def list_handoffs(request: Request) -> dict:
        agent = signed_in(request, "agent")
        status = _choice(request.query_params.get("status"), HANDOFF_STATUSES, "status", "queued")
        mine = _choice(request.query_params.get("assigned_to"), ("me",), "assigned_to")
        return _page(services.handoffs.list_for_agent(status, agent["id"] if mine else None), request)

    @router.post("/agent/handoffs/{handoff_id}/claim")
    async def claim_handoff(handoff_id: str, request: Request) -> Response:
        agent = signed_in(request, "agent")
        handoff = handoff_or_404(handoff_id)

        async def work() -> tuple[int, dict]:
            try:
                claimed = await services.handoffs.claim(handoff["id"], agent["id"])
            except HandoffConflict as error:
                raise _conflict("Another agent already claimed this handover, or it is no longer waiting.") from error
            audit(agent, "handoff.claim", "handoff", handoff["id"])
            return 200, claimed

        return await run_once(request, agent, {}, work)

    @router.post("/agent/handoffs/{handoff_id}/messages")
    async def agent_reply(handoff_id: str, request: Request) -> Response:
        agent = signed_in(request, "agent")
        handoff = handoff_or_404(handoff_id)
        claimed_by(agent, handoff)
        body = await _body(request)
        content = _text(body, "content", MESSAGE_MAX_CHARS)

        async def work() -> tuple[int, dict]:
            try:
                # Agent messages pass the same personal-data masking as every other message.
                message = await services.handoffs.agent_message(handoff["id"], agent["id"], mask_personal_data(content)[0])
            except HandoffConflict as error:
                raise _conflict("Claim this handover before replying.") from error
            return 201, message_out(message)

        return await run_once(request, agent, body, work)

    @router.post("/agent/handoffs/{handoff_id}/resolve")
    async def resolve_handoff(handoff_id: str, request: Request) -> Response:
        agent = signed_in(request, "agent")
        handoff = handoff_or_404(handoff_id)
        claimed_by(agent, handoff)
        body = await _body(request, required=False)
        note = _text(body, "resolution_note", 1000, required=False)
        close = body.get("close_conversation", False)
        if not isinstance(close, bool):
            raise _invalid("close_conversation must be true or false.")

        async def work() -> tuple[int, dict]:
            try:
                resolved = await services.handoffs.resolve(handoff["id"], agent["id"], note, close)
            except HandoffConflict as error:
                raise _conflict("Only a claimed handover can be resolved.") from error
            audit(agent, "handoff.resolve", "handoff", handoff["id"], note)
            return 200, resolved

        return await run_once(request, agent, body, work)

    @router.get("/agent/handoffs/{handoff_id}/events")
    async def handoff_events(handoff_id: str, request: Request) -> Response:
        """The conversation so far, then every new message, for the agent who claimed it."""
        agent = signed_in(request, "agent")
        handoff = handoff_or_404(handoff_id)
        if handoff["assigned_agent_id"] != agent["id"]:
            raise ApiError(403, "forbidden", "Claim this handover to read the conversation.")

        def envelope(event_type: str, occurred_at: str, data: dict) -> dict:
            return {"event_id": uuid7(), "event_type": event_type, "occurred_at": occurred_at,
                    "trace_id": request.state.trace_id, "data": data}

        async def follow() -> AsyncIterator[str]:
            number, last_seq, last_status, quiet = 0, 0, "claimed", 0.0
            yield f"retry: {RETRY_MS}\n\n"
            while True:
                rows = db.query("SELECT * FROM messages WHERE conversation_id = ? AND seq > ? ORDER BY seq",
                                (handoff["conversation_id"], last_seq))
                for row in rows:
                    number, last_seq, quiet = number + 1, row["seq"], 0.0
                    data = envelope("message.created", row["created_at"], message_out(row))
                    yield f"event: message.created\nid: {number}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                current = services.handoffs.get(handoff["id"])
                if current["status"] != last_status:
                    number, last_status = number + 1, current["status"]
                    data = envelope("handoff.updated", iso(), current)
                    yield f"event: handoff.updated\nid: {number}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                    if current["status"] in ("resolved", "abandoned"):
                        return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(1.0)
                quiet += 1.0
                if quiet >= HEARTBEAT_SECONDS:
                    quiet = 0.0
                    yield ": ping\n\n"

        return StreamingResponse(follow(), media_type="text/event-stream", headers=SSE_HEADERS)

    # ----- knowledge admin: documents -------------------------------------------------------------

    def document_out(document: dict, detail: bool = False) -> dict:
        shaped = {key: document[key] for key in
                  ("id", "title", "doc_type", "locale", "status", "current_version_id", "created_at")}
        if detail:
            shaped["versions"] = document["versions"]
        return shaped

    def document_or_404(document_id: str) -> dict:
        document = services.knowledge.get_document(_uuid(document_id, "document"))
        if not document:
            raise not_found("document")
        return document

    def document_fields(body: dict, new: bool) -> tuple[str | None, str]:
        title = _text(body, "title", 200, required=new, min_chars=3)
        content = _text(body, "content", 200_000)
        return title, content

    @router.get("/admin/documents")
    async def list_documents(request: Request) -> dict:
        signed_in(request, "knowledge_admin")
        params = request.query_params
        doc_type = _choice(params.get("doc_type"), DOC_TYPES, "doc_type")
        locale = _choice(params.get("locale"), LOCALES, "locale")
        status = _choice(params.get("status"), DOC_STATUSES, "status", "active")
        search = (params.get("q") or "").lower()
        documents = [
            document_out(document) for document in services.knowledge.list_documents(status)
            if (not doc_type or document["doc_type"] == doc_type)
            and (not locale or document["locale"] == locale)
            and search in document["title"].lower()
        ]
        return _page(documents, request)

    @router.post("/admin/documents")
    async def create_document(request: Request) -> Response:
        admin = signed_in(request, "knowledge_admin")
        body = await _body(request)
        title, content = document_fields(body, new=True)
        doc_type = _choice(body.get("doc_type"), DOC_TYPES, "doc_type")
        locale = _choice(body.get("locale"), LOCALES, "locale")
        if not doc_type or not locale:
            raise _invalid("doc_type and locale are needed.")

        async def work() -> tuple[int, dict]:
            document = await services.knowledge.create_document(title, doc_type, locale, content, request.state.trace_id)
            audit(admin, "document.create", "document", document["id"], title)
            return 201, document_out(document, detail=True)

        return await run_once(request, admin, body, work)

    @router.get("/admin/documents/{document_id}")
    async def read_document(document_id: str, request: Request) -> dict:
        signed_in(request, "knowledge_admin")
        return document_out(document_or_404(document_id), detail=True)

    @router.put("/admin/documents/{document_id}")
    async def update_document(document_id: str, request: Request) -> dict:
        admin = signed_in(request, "knowledge_admin")
        document = document_or_404(document_id)
        title, content = document_fields(await _body(request), new=False)
        if document["status"] == "archived":
            raise _conflict("This document is archived.")
        renamed = bool(title) and title != document["title"]
        if renamed:
            db.execute("UPDATE documents SET title = ? WHERE id = ?", (title, document["id"]))
        newest = document["versions"][0]
        if hashlib.sha256(content.encode("utf-8")).hexdigest() != newest["checksum_sha256"]:
            await services.knowledge.add_version(document["id"], content, request.state.trace_id)
            audit(admin, "document.new_version", "document", document["id"])
        elif renamed:  # same text under a new name: index it again so headings match
            await services.knowledge.reindex(document["id"], request.state.trace_id)
        return document_out(document_or_404(document_id), detail=True)

    @router.delete("/admin/documents/{document_id}")
    async def archive_document(document_id: str, request: Request) -> dict:
        admin = signed_in(request, "knowledge_admin")
        document = document_or_404(document_id)
        if document["status"] != "archived":
            await services.knowledge.archive(document["id"], request.state.trace_id)
            audit(admin, "document.archive", "document", document["id"])
        return document_out(document_or_404(document_id))

    @router.post("/admin/documents/{document_id}/reindex")
    async def reindex_document(document_id: str, request: Request) -> Response:
        admin = signed_in(request, "knowledge_admin")
        document = document_or_404(document_id)
        body = await _body(request, required=False)
        reason = _text(body, "reason", 500, required=False)

        async def work() -> tuple[int, dict]:
            if document["status"] == "archived" or not document["current_version_id"]:
                raise _conflict("This document is archived or has not been indexed yet.")
            await services.knowledge.reindex(document["id"], request.state.trace_id)
            audit(admin, "document.reindex", "document", document["id"], reason)
            fresh = document_or_404(document_id)
            current = next(v for v in fresh["versions"] if v["id"] == fresh["current_version_id"])
            return 202, {"document_id": fresh["id"], **current}

        return await run_once(request, admin, body, work)

    # ----- platform admin: cache, flags, usage -----------------------------------------------------

    @router.get("/admin/cache/stats")
    async def cache_stats(request: Request) -> dict:
        signed_in(request, "platform_admin")
        window = _choice(request.query_params.get("window"), ("1h", "24h", "7d"), "window", "24h")
        return services.cache.stats(window)

    @router.post("/admin/cache/invalidate")
    async def invalidate_cache(request: Request) -> Response:
        admin = signed_in(request, "platform_admin")
        body = await _body(request)
        target = _choice(body.get("target"), ("document", "scope", "all"), "target")
        reason = _text(body, "reason", 500)
        if not target:
            raise _invalid("target is needed.")
        data: dict = {"target": target, "reason": "admin"}
        live = "invalidated_at IS NULL"
        if target == "document":
            document = document_or_404(str(body.get("document_id") or ""))
            data["document_id"] = document["id"]
            matched = db.scalar(
                f"SELECT COUNT(DISTINCT e.id) FROM cache_entries e JOIN cache_entry_sources s ON s.cache_entry_id = e.id "
                f"WHERE s.document_id = ? AND e.{live}", (document["id"],))
        elif target == "scope":
            data["locale"] = _choice(body.get("locale"), LOCALES, "locale")
            data["intent"] = _choice(body.get("intent"), CACHEABLE_INTENTS, "intent")
            if not data["locale"] or not data["intent"]:
                raise _invalid("locale and intent are needed when target is scope.")
            matched = db.scalar(f"SELECT COUNT(*) FROM cache_entries WHERE locale = ? AND intent = ? AND {live}",
                                (data["locale"], data["intent"]))
        else:
            matched = db.scalar(f"SELECT COUNT(*) FROM cache_entries WHERE {live}")

        async def work() -> tuple[int, dict]:
            event = await services.bus.publish("cache.invalidate", "cache", data.get("document_id", target),
                                               data, request.state.trace_id)
            audit(admin, "cache.invalidate", "cache", data.get("document_id", target), reason)
            return 202, {"event_id": event["event_id"], "target": target, "status": "queued", "matched_entries": matched}

        return await run_once(request, admin, body, work)

    @router.get("/admin/flags")
    async def list_flags(request: Request) -> dict:
        signed_in(request, "platform_admin")
        return {"data": sorted(services.flags.describe_all(), key=lambda flag: flag["key"])}

    @router.put("/admin/flags/{key}")
    async def change_flag(key: str, request: Request) -> dict:
        admin = signed_in(request, "platform_admin")
        body = await _body(request)
        reason = _text(body, "reason", 500, required=False)
        if "value" not in body:
            raise _invalid("value is needed.")
        value = body["value"]
        is_share = key.endswith((".threshold", ".min_confidence", ".min_relevance", ".online_sample_rate"))
        if not isinstance(value, bool) and isinstance(value, (int, float)):
            if value < 0 or (is_share and value > 1):
                raise _invalid("The value is outside the allowed range.")
        try:
            flag = services.flags.set_flag(key, value, admin["id"])
        except KeyError:
            raise not_found("flag") from None
        except ValueError as error:
            raise _invalid(f"The value is the wrong kind: {error}.") from None
        audit(admin, "flag.change", "feature_flag", key, f"{json.dumps(value)} {reason or ''}".strip())
        return flag

    @router.get("/admin/usage")
    async def usage_summary(request: Request) -> dict:
        signed_in(request, "platform_admin")
        try:
            last = date.fromisoformat(request.query_params.get("to") or now().date().isoformat())
            first = date.fromisoformat(request.query_params.get("from") or (last - timedelta(days=6)).isoformat())
        except ValueError:
            raise _invalid("from and to must be dates such as 2025-03-10.") from None
        if first > last or (last - first).days > 92:
            raise _invalid("The range must run forwards and cover at most 92 days.")
        return services.quota.summary(first.isoformat(), last.isoformat())

    # ----- health ---------------------------------------------------------------------------------

    @router.get("/healthz")
    async def alive() -> dict:
        return {"status": "ok"}

    @router.get("/readyz")
    async def ready() -> Response:
        checks = {}
        try:
            db.scalar("SELECT 1")
            checks["database"] = "ok"
        except Exception:  # noqa: BLE001 - any failure means "not ready"
            checks["database"] = "fail"
        checks["vector-store"] = "ok" if services.ready and services.vectors.count("kb_chunks") > 0 else "fail"
        checks["event-bus"] = "ok" if services.ready else "fail"
        checks["model-gateway"] = "ok" if services.gateway.describe() else "fail"
        is_ready = all(value == "ok" for value in checks.values())
        return JSONResponse({"status": "ready" if is_ready else "not_ready", "checks": checks},
                            status_code=200 if is_ready else 503)

    # ----- demo helpers (not part of the design) -----------------------------------------------------

    if services.settings.dev_tools:

        @router.get("/dev/users")
        async def demo_users() -> dict:
            """The demo sign-ins, so the screens can offer a "sign in as" list."""
            return {"data": [{"token": token, "role": role, "display_name": name}
                             for token, _subject, role, name, _customer in DEMO_USERS]}

        @router.get("/dev/traces/{trace_id}")
        async def read_trace(trace_id: str, request: Request) -> dict:
            """The stage-by-stage story of one request."""
            signed_in(request)
            row = db.one("SELECT trace FROM message_traces WHERE trace_id = ? ORDER BY created_at DESC LIMIT 1",
                         (trace_id,))
            if not row:
                raise not_found("trace")
            return json.loads(row["trace"])

        @router.get("/dev/documents/{document_id}/content")
        async def document_text(document_id: str, request: Request) -> dict:
            """The current text of a document, so the admin screen can edit it."""
            signed_in(request, "knowledge_admin")
            document = document_or_404(document_id)
            return {"document_id": document["id"], "content": services.knowledge.current_content(document["id"])}

        @router.get("/dev/gateway")
        async def gateway_state(request: Request) -> dict:
            signed_in(request, "platform_admin")
            return {"provider": services.settings.llm_provider, "aliases": services.gateway.describe()}

        @router.post("/dev/outage")
        async def simulate_outage(request: Request) -> dict:
            """Pretend a model provider is down, to watch failover and the circuit breaker."""
            admin = signed_in(request, "platform_admin")
            body = await _body(request)
            alias, down = body.get("alias"), body.get("down")
            known = [entry["alias"] for entry in services.gateway.describe()]
            if alias not in known or not isinstance(down, bool):
                raise _invalid(f"alias must be one of {', '.join(known)} and down must be true or false.")
            services.gateway.set_outage(alias, down)
            audit(admin, "dev.outage", "model_alias", alias, str(down))
            return {"provider": services.settings.llm_provider, "aliases": services.gateway.describe()}

    return router
