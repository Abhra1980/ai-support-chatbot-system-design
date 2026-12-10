"""The router: find out what the customer wants, then pick the cheapest
handler that can do the job ("minimum sufficient intelligence").

Rules cost nothing, so they go first. Only when no rule matches is the small
model asked to sort the message (tier T2). T2 never answers; it only names
the intent, and the message then goes to T1, T3, T4 or T5.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Callable

from .embeddings import Vector, normalise
from .llm import LlmCall, ModelGateway
from .llm.prompts import INTENTS, classifier_request
from .rag import KnowledgeBase
from .tools import find_order_id

HUMAN_ONLY = {"cancel_order", "dispute", "human_request", "complaint"}
INTENT_TIER = {
    "greeting": "T0", "thanks": "T0", "goodbye": "T0", "out_of_scope": "T0",
    "order_status": "T1", "order_history": "T1", "product_price": "T1",
    "policy_question": "T3", "how_to": "T3", "return_eligibility": "T3", "refund_request": "T3",
    "refund_complex": "T4",
    "cancel_order": "T5", "dispute": "T5", "human_request": "T5", "complaint": "T5",
}
HANDOFF_REASON = {
    "cancel_order": "cancel_order",
    "dispute": "dispute",
    "human_request": "user_request",
    "complaint": "negative_sentiment",
}
MODEL_ALIAS = {"T3": "small-fast", "T4": "large-smart"}

_HUMAN_RULES = [
    ("human_request", re.compile(
        r"\b(talk|speak|chat|connect|transfer)\b.{0,25}\b(human|person|agent|someone|somebody|representative|executive)\b"
        r"|\b(human|live|real) (agent|support|person)\b|\bcustomer care\b")),
    ("cancel_order", re.compile(
        r"\bcancel\b.{0,30}\b(order|it|this|purchase)\b|\b(i|we) (want|need|would like|wish) to cancel\b|^cancel\b")),
    ("dispute", re.compile(
        r"\bcharged (twice|double|two times|2 times|again)\b|\bdouble (charge|charged|payment|debit)\b"
        r"|\bunauthori[sz]ed\b|\bdeducted twice\b|\bchargeback\b|\bfraud(ulent)?\b"
        r"|\b(money|amount) (was |got |is )?(deducted|debited)\b.{0,40}\b(but|not|twice|without)\b"
        r"|\bdid ?n[o']?t (make|place) (this|that) (order|payment)\b")),
]
_T0_RULES = [
    ("greeting", re.compile(r"^(hi+|hello|hey|namaste|good (morning|afternoon|evening))( there| team)?[\s!.,]*$")),
    ("thanks", re.compile(r"^(great[, ]*|ok[, ]*|okay[, ]*)?(thanks|thank you|thx|ty)( so much| a lot| very much)?[\s!.,]*$")),
    ("goodbye", re.compile(r"^(bye|goodbye|bye bye|see you|that'?s all|nothing else)( for now)?[\s!.,]*$")),
]
_YES = re.compile(r"^(yes|yeah|yep|sure|ok|okay|please do|yes please|please connect( me)?|connect me)[\s!.,]*$")
_ORDER_STATUS = re.compile(
    r"\bwhere(?:'s| is| are)?\b.{0,20}\b(order|parcel|package|delivery|item)\b|\btrack(ing)?\b"
    r"|\b(order|delivery|shipping) status\b|\bhas my order\b"
    r"|\bwhen (will|would|does|is|do)\b.{0,40}\b(arrive|deliver|delivered|come|reach|ship|shipped|get)\b")
_ORDER_HISTORY = re.compile(r"\b(my|recent|past|previous|last|all) orders\b|\border history\b")
_PRICE = re.compile(r"\b(price|how much)\b|\b(in stock|available|availability)\b")
_NOT_PRICE = re.compile(r"\b(shipping|delivery|refund|return|charge|charges|fee|fees|policy|cod)\b")
_NOT_STATUS = re.compile(r"\b(refund|return|cancel|exchange|charged|eligible|money back|send back)\b")


@dataclass
class IntentGuess:
    intent: str
    confidence: float
    decided_by: str  # rule | classifier


@dataclass
class RouteDecision:
    intent: str
    confidence: float
    tier: str
    decided_by: str  # rule | classifier | escalation
    model_alias: str | None
    reason_code: str | None = None


class Router:
    def __init__(self, get_flag: Callable[[str], object], gateway: ModelGateway, knowledge: KnowledgeBase) -> None:
        self._get_flag = get_flag
        self._gateway = gateway
        self._knowledge = knowledge

    async def detect_intent(
        self, masked_text: str, question_vector: Vector, locale: str, last_turn_unresolved: bool,
        calls: list[LlmCall], awaiting_confirmation: bool = False,
    ) -> IntentGuess:
        text = normalise(masked_text)
        if awaiting_confirmation and _YES.match(text):
            return IntentGuess("refund_request", 1.0, "rule")  # a typed "yes" to an open refund proposal
        rule = self._first_matching_rule(text, last_turn_unresolved)
        if rule:
            return IntentGuess(rule, 1.0, "rule")

        # Tier T2: no rule matched, so the small model sorts the message.
        request = classifier_request(
            masked_text, self._knowledge.top_score(question_vector, locale), float(self._get_flag("rag.min_relevance"))
        )
        reply = await self._gateway.complete("small-fast", request, calls)
        intent, confidence = self._read_classifier_reply(reply)
        return IntentGuess(intent, confidence, "classifier")

    @staticmethod
    def _first_matching_rule(text: str, last_turn_unresolved: bool) -> str | None:
        for intent, pattern in _HUMAN_RULES:
            if pattern.search(text):
                return intent
        if last_turn_unresolved and _YES.match(text):
            return "human_request"  # the bot offered a person and the customer said yes
        if len(text.split()) <= 6:
            for intent, pattern in _T0_RULES:
                if pattern.match(text):
                    return intent
        if _ORDER_HISTORY.search(text):
            return "order_history"
        if not _NOT_STATUS.search(text) and (_ORDER_STATUS.search(text) or find_order_id(text)):
            return "order_status"
        if _PRICE.search(text) and not _NOT_PRICE.search(text):
            return "product_price"
        return None

    @staticmethod
    def _read_classifier_reply(reply: str) -> tuple[str, float]:
        """A reply that cannot be read counts as out_of_scope with confidence 0."""
        match = re.search(r"\{.*?\}", reply, re.DOTALL)
        try:
            data = json.loads(match.group(0)) if match else {}
            intent, confidence = str(data["intent"]), float(data["confidence"])
        except (KeyError, TypeError, ValueError):
            return "out_of_scope", 0.0
        if intent not in INTENTS:
            return "out_of_scope", 0.0
        return intent, max(0.0, min(confidence, 1.0))

    def choose_tier(self, guess: IntentGuess, large_model_allowed: bool) -> RouteDecision:
        flag = self._get_flag
        tier, by, reason = INTENT_TIER[guess.intent], guess.decided_by, None

        if guess.intent in HUMAN_ONLY:  # never handled by AI, at any confidence
            tier, reason = "T5", HANDOFF_REASON[guess.intent]
        elif by == "classifier" and guess.confidence < float(flag("router.classifier.min_confidence")):
            tier, by = "T4", "escalation"  # not sure enough: let the large model look

        if guess.intent == "refund_request" and not flag("tools.refund.enabled"):
            tier, by, reason = "T5", "escalation", "policy_limit"

        if tier == "T4" and not (flag("router.large_model.enabled") and large_model_allowed):
            tier, by, reason = "T5", "escalation", "low_confidence"  # T4 is off: a person decides

        if guess.intent == "complaint" and not flag("handoff.sentiment_trigger.enabled"):
            tier = "T0"  # fixed apology that offers a handover
        if tier == "T5" and not flag("handoff.enabled"):
            tier = "T0"  # fixed reply: how to reach support

        return RouteDecision(guess.intent, guess.confidence, tier, by, MODEL_ALIAS.get(tier), reason)
