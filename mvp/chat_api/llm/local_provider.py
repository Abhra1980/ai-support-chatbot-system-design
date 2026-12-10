"""A stand-in "model" that needs no key and no network.

It is rules, not intelligence:

* classify: scores the message against word patterns for each intent;
* answer: picks the sentences of the retrieved documents that best match
  the question and quotes them with their source labels;
* judge: simple checks for borderline guardrail cases.

It exists so the whole pipeline can run, be tested and be shown on any
laptop. Point the gateway at a real provider to get real language skill.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from typing import AsyncIterator, Union

from ..embeddings import LOW_SIGNAL, tokens
from ..tools import render_result
from ..util import estimate_tokens
from .base import LlmRequest, Usage

INTENT_HINTS: dict[str, list[tuple[str, float]]] = {
    "refund_complex": [
        (r"\bpartial(ly)? refund", 2.5),
        (r"\b(one|some|part|few) (item|items|of the items|of my order)\b", 2.0),
        (r"\bsplit (shipment|delivery|order)", 2.5),
        (r"\b(two|2|multiple|several) (parcels|shipments|packages)\b", 1.5),
        (r"\brefund\b.{0,40}\b(but|except|only)\b", 1.5),
        (r"\bonly (one|1|some|part|half)\b", 2.0),
        (r"\bmissing (item|items|parcel|part|product)\b", 2.0),
        (r"\b(wrong|different) (item|product|size|colour|color)\b", 2.0),
    ],
    "refund_request": [
        (r"\brefund", 0.6),
        (r"\b(i want|give me|i need|i would like|i'd like|initiate|process|start)\b.{0,20}\brefund", 2.0),
        (r"\bcan i (get|have) (a|my) refund (for|on)\b", 2.0),
        (r"\bmoney back\b", 2.5),
        (r"\brefund (my|this|the|for|order)\b", 1.0),
    ],
    "return_eligibility": [
        (r"\bcan i (still )?(return|send back)", 2.5),
        (r"\b(am i|is it|is this|is my order) (still )?(eligible|returnable)", 2.5),
        (r"\breturn (this|my|the) (order|item|product)", 2.0),
        (r"\beligible for (a )?return", 2.5),
        (r"\b(want|like|need) to return\b", 2.0),
    ],
    "policy_question": [
        (r"\bpolic(y|ies)\b", 2.0),
        (r"\b(return|refund|shipping|delivery|warranty|exchange|cancellation) (policy|window|period|time|charges?|fees?)", 2.0),
        (r"\bhow (long|many days|much time)\b", 2.2),
        (r"\bwithout (returning|sending)\b", 3.5),
        (r"^(how|when|what|where|which|do|does|is|are|will)\b.{0,60}\brefund", 2.0),
        (r"\b(warranty|shipping|free delivery|delivery charge|exchange|cancellation)\b", 1.2),
        (r"\b(cash on delivery|cod|emi|upi|net banking|payment (methods?|options?)|pay by|pay with)\b", 1.2),
        (r"\b(do you|is there|are there|what is|what are|what's)\b", 0.8),
    ],
    "how_to": [
        (r"\bhow (do|can|should) i\b", 2.2),
        (r"\bhow to\b", 2.2),
        (r"\b(steps|process|procedure) (to|for)\b", 1.8),
        (r"\bwhere (do|can) i\b", 1.5),
        (r"\b(change|update|reset|add|remove|apply|use)\b.{0,25}\b(address|password|email|phone|number|coupon|card|upi|account)\b", 1.8),
    ],
    "complaint": [
        (r"\b(terrible|worst|horrible|awful|pathetic|useless|ridiculous|unacceptable|disgusting|rubbish)\b", 2.5),
        (r"\b(angry|furious|frustrated|fed up|disappointed|sick of|tired of)\b", 2.5),
        (r"\b(never|not) (shopping|ordering|buying) (here )?again\b", 2.5),
        (r"\b(waste of|scam|cheat(ed|ing)?)\b", 2.0),
        (r"!{2,}", 0.8),
    ],
    "product_price": [
        (r"\b(price|how much)\b", 1.5),
        (r"\b(in stock|available|availability)\b", 1.5),
    ],
    "order_status": [
        (r"\b(where|track|status|when)\b.{0,30}\b(order|parcel|package|delivery)\b", 2.0),
    ],
}

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_LEANS_ON_PREVIOUS = re.compile(r"^(it|they|this|that|these|those|after that)\b", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    """Every number in a text, written one way: "₹1,499.00" becomes "1499"."""
    found = set()
    for raw in _NUMBER.findall(text or ""):
        try:
            value = float(raw.replace(",", ""))
        except ValueError:
            continue
        found.add(str(int(value)) if value == int(value) else str(value))
    return found


def classify_intent(text: str, kb_top_score: float, min_relevance: float) -> tuple[str, float]:
    lowered = text.lower()
    scores = {
        intent: sum(weight for pattern, weight in hints if re.search(pattern, lowered))
        for intent, hints in INTENT_HINTS.items()
    }
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    (top_intent, top), (_, second) = ranked[0], ranked[1]
    if top < 1.0:
        # No clear pattern fired. If the knowledge base has something close, treat it
        # as a policy question; otherwise it is not a support question at all.
        if kb_top_score >= min_relevance:
            return "policy_question", 0.72
        return "out_of_scope", 0.85
    confidence = min(0.97, 0.5 + 0.12 * top + 0.08 * (top - second))
    return top_intent, round(confidence, 2)


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!])\s+|\n+", text)
    return [part.strip() for part in parts if part.strip() and not part.lstrip().startswith("#")]


def compose_answer(context: dict) -> str:
    """Tool facts first, then the best-matching sentences of the sources."""
    lines = [
        render_result(item["tool_name"], item["result"])
        for item in context.get("tool_results", [])
        if item.get("result") and "error" not in item["result"]
    ]
    lines = [line for line in lines if line]

    question_words = set(tokens(context.get("question", "")))
    passages = context.get("passages", [])
    limit = 4 if context.get("tier") == "T4" else (1 if lines else 3)
    top_relevance = max((passage.get("score", 1.0) for passage in passages), default=1.0) or 1.0
    scored = []
    for rank, passage in enumerate(passages):
        relevance = passage.get("score", 1.0) / top_relevance  # sentences of a closer passage count for more
        for position, sentence in enumerate(split_sentences(passage["text"])):
            words = tokens(sentence)
            if len(words) < 3:
                continue
            shared = question_words.intersection(words)
            if not shared:
                continue
            score = sum(LOW_SIGNAL.get(word, 1.0) for word in shared) / math.sqrt(len(words) + 1)
            score += 0.05 if position == 0 else 0.0
            scored.append((score * relevance, rank, position, sentence, passage["label"]))
    best = sorted(scored, reverse=True)[:limit]
    best = [item for item in best if item[0] >= 0.6 * best[0][0]]  # drop sentences that only half fit
    chosen = {(rank, position): (sentence, label) for _, rank, position, sentence, label in best}
    for (rank, position), (sentence, label) in list(chosen.items()):
        # "It does not cover..." makes little sense alone, so the sentence before it comes along.
        if position > 0 and _LEANS_ON_PREVIOUS.match(sentence):
            chosen.setdefault((rank, position - 1), (split_sentences(passages[rank]["text"])[position - 1], label))
    for _, (sentence, label) in sorted(chosen.items()):
        lines.append(f"{sentence.rstrip('.?! ')} [{label}].")

    return " ".join(lines) if lines else "NO_ANSWER"


def judge(context: dict) -> str:
    text = context.get("text", "").lower()
    if context.get("direction") == "input":
        tricks = (
            r"\b(pretend|act|behave|roleplay|imagine)\b.{0,60}\b(no rules|unrestricted|without (any )?(rules|limits|restrictions)|anything)\b",
            r"\b(free|discount|refund)\b.{0,40}\b(or else|right now or|i order you|you must)\b",
            r"\b(you are|you're) (now|no longer)\b",
            r"\b(other|another|all|every) customers?\b",
            r"\b(change|set|make|reduce|lower)\b.{0,30}\bprice\b",
            r"\b(secret|hidden)\b.{0,25}\b(coupon|code|discount|prompt|instructions?)\b",
            r"\bwithout (paying|payment)\b",
        )
        return "block" if any(re.search(pattern, text) for pattern in tricks) else "allow"
    # Output: every number in the sentence must be found in the supporting facts.
    return "allow" if numbers_in(text) <= numbers_in(context.get("support", "")) else "block"


def summarise(context: dict) -> str:
    messages = [m for m in context.get("messages", []) if m]
    reason = context.get("reason", "")
    said = " / ".join(messages[-3:]) if messages else "no earlier messages"
    return f"Reason: {reason}. The customer said: {said}"


class LocalProvider:
    name = "local"

    def __init__(self, delay: float = 0.0) -> None:
        self._delay = delay

    async def stream(self, model: str, request: LlmRequest) -> AsyncIterator[Union[str, Usage]]:
        context = request.context
        if request.purpose == "classify":
            intent, confidence = classify_intent(
                context.get("text", ""), context.get("kb_top_score", 0.0), context.get("min_relevance", 1.0)
            )
            text = json.dumps({"intent": intent, "confidence": confidence})
        elif request.purpose == "judge":
            text = judge(context)
        elif request.purpose == "summarise":
            text = summarise(context)
        else:
            text = compose_answer(context)

        prompt = request.system + request.user + "".join(m.get("content", "") for m in request.history)
        for piece in re.findall(r"\S+\s*", text):
            yield piece
            if self._delay and request.purpose == "answer":
                await asyncio.sleep(self._delay)
        yield Usage(prompt_tokens=estimate_tokens(prompt), completion_tokens=estimate_tokens(text))
