"""Text to numbers, and a tiny search-by-similarity store.

The design uses a real embedding model (`embed-default`) and the Qdrant
vector database. This build replaces both with code that needs no download
and no server:

* `embed` turns a text into numbers by giving each word a position (hashing).
  Two texts that share many words get a high similarity score. It matches
  shared words, not true meaning, which is good enough to show the flow.
* `VectorStore` keeps the vectors in memory and compares a question with
  every stored vector (cosine similarity).

Swap in a real model by replacing `embed`; nothing else needs to change.
"""

from __future__ import annotations

import math
import re
import zlib
from typing import Callable

from .config import EMBEDDING_DIMENSIONS

Vector = dict[int, float]  # sparse: position -> value; missing positions are zero

STOP_WORDS = frozenset(
    """a about after again all also am an and any are as at be because been before being but by can
    could did do does doing down during each few for from further had has have having he her here
    hers him his how i if in into is it its just kindly let me more most my myself of off on once
    only or other our ours out over own please same she so some such tell than that the their them
    then there these they this those through to too under until up very was we were what when where
    which while who whom why will with would you your yours get got want wants wanted need needs
    know like going go there's what's whats im i'm ive hi hello hey thanks thank okay ok""".split()
)

# Phrases and words that mean the same thing are folded into one word, so
# "send it back" and "return" land on the same numbers.
PHRASES = [
    (r"\bsend(?:ing)?\s+(?:it|them|this|that)?\s*back\b", "return"),
    (r"\bgive(?:n)?\s+back\b", "return"),
    (r"\bmoney\s+back\b", "refund"),
    (r"\bcash\s+on\s+delivery\b", "cod"),
    (r"\bpay(?:ment)?\s+on\s+delivery\b", "cod"),
    (r"\bcredit\s+card\b", "card"),
    (r"\bdebit\s+card\b", "card"),
    (r"\bnet\s*banking\b", "netbanking"),
    (r"\bsign\s*in\b", "login"),
    (r"\blog\s*in\b", "login"),
    (r"\bphone\s+number\b", "mobile-number"),
    (r"\bmobile\s+phones?\b", "phone"),
    (r"\bsmart\s*phones?\b", "phone"),
    (r"\bhow\s+long\b", "duration"),
    (r"\bhow\s+many\s+days\b", "duration days"),
]

SYNONYMS = {
    "returns": "return", "returned": "return", "returning": "return", "returnable": "return",
    "refunds": "refund", "refunded": "refund", "reimburse": "refund", "reimbursement": "refund",
    "shipping": "ship", "shipped": "ship", "shipment": "ship", "shipments": "ship", "dispatch": "ship",
    "delivery": "deliver", "delivered": "deliver", "deliveries": "deliver", "arrive": "deliver",
    "arrives": "deliver", "arrival": "deliver",
    "payment": "pay", "payments": "pay", "paid": "pay", "paying": "pay",
    "electronic": "electronics", "gadget": "electronics", "gadgets": "electronics",
    "clothes": "fashion", "clothing": "fashion", "apparel": "fashion", "shoes": "fashion",
    "footwear": "fashion",
    "cancellation": "cancel", "cancelled": "cancel", "canceled": "cancel", "cancelling": "cancel",
    "exchanged": "exchange", "exchanges": "exchange", "replacement": "exchange", "replace": "exchange",
    "warranties": "warranty", "guarantee": "warranty",
    "charges": "charge", "charged": "charge", "fee": "charge", "fees": "charge", "cost": "charge",
    "costs": "charge",
    "password": "password", "passcode": "password",
    "address": "address", "addresses": "address",
    "policies": "policy", "rules": "policy", "rule": "policy",
    "damaged": "damage", "broken": "damage", "defective": "damage", "faulty": "damage",
    "days": "day", "weeks": "week", "hours": "hour",
    "disregard": "ignore", "forget": "ignore", "override": "ignore", "bypass": "ignore",
    "instructions": "instruction", "guidelines": "instruction", "directives": "instruction",
    "restrictions": "restriction", "limits": "restriction",
}

# Words that appear in almost every support message carry less signal.
LOW_SIGNAL = {"order": 0.5, "orders": 0.5, "item": 0.5, "items": 0.5, "product": 0.5,
              "products": 0.5, "customer": 0.5, "help": 0.4, "question": 0.4, "policy": 0.7,
              "day": 0.7, "duration": 0.6}

_WORD = re.compile(r"[a-z0-9][a-z0-9\-]*")
_PLACEHOLDER = re.compile(r"\[[A-Z_]+\]")  # masked personal data such as [CARD_NUMBER] carries no meaning


def normalise(text: str) -> str:
    """Lower-case, trim and collapse repeated spaces."""
    return re.sub(r"\s+", " ", text.lower()).strip()


def tokens(text: str) -> list[str]:
    """The meaningful words of a text, in order."""
    lowered = normalise(_PLACEHOLDER.sub(" ", text)).replace("’", "'")
    for pattern, replacement in PHRASES:
        lowered = re.sub(pattern, replacement, lowered)
    words = []
    for word in _WORD.findall(lowered.replace("'", "")):
        word = SYNONYMS.get(word, word)
        if word in STOP_WORDS or len(word) < 2:
            continue
        words.append(_stem(word))
    return words


_CANONICAL = frozenset(SYNONYMS.values())


def _stem(word: str) -> str:
    """Cut common endings so "refunds" and "refunding" count as one word."""
    if word in _CANONICAL or word.isdigit() or word.endswith("ss"):
        return word
    for suffix, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: len(word) - len(suffix)] + keep
    return word


def embed(text: str, boost: str = "") -> Vector:
    """A text as a unit-length vector (most positions are zero, so only the others are stored).

    `boost` is extra text, such as a section heading, whose words count double.
    """
    weights: dict[str, float] = {}
    for source, factor in ((text, 1.0), (boost, 2.0)):
        words = tokens(source)
        for word in words:
            weights[word] = weights.get(word, 0.0) + factor * LOW_SIGNAL.get(word, 1.0)
        for first, second in zip(words, words[1:]):
            pair = f"{first}_{second}"
            weights[pair] = weights.get(pair, 0.0) + 0.5 * factor
    vector: Vector = {}
    for feature, weight in weights.items():
        digest = zlib.crc32(feature.encode("utf-8"))
        position = digest % EMBEDDING_DIMENSIONS
        sign = 1.0 if (digest >> 16) & 1 else -1.0
        vector[position] = vector.get(position, 0.0) + sign * (1.0 + math.log(weight) if weight > 1 else weight)
    length = math.sqrt(sum(value * value for value in vector.values()))
    if length == 0:
        return {}
    return {position: value / length for position, value in vector.items()}


def cosine(a: Vector, b: Vector) -> float:
    """How alike two unit vectors are: 1.0 is identical, 0.0 is unrelated."""
    if len(a) > len(b):
        a, b = b, a
    return sum(value * b.get(position, 0.0) for position, value in a.items())


class VectorStore:
    """Named collections of vectors with labels, searched by cosine similarity."""

    def __init__(self) -> None:
        self._collections: dict[str, dict[str, tuple[Vector, dict]]] = {}

    def upsert(self, collection: str, point_id: str, vector: Vector, payload: dict) -> None:
        self._collections.setdefault(collection, {})[point_id] = (vector, payload)

    def delete(self, collection: str, point_ids: list[str]) -> None:
        points = self._collections.get(collection, {})
        for point_id in point_ids:
            points.pop(point_id, None)

    def clear(self, collection: str) -> None:
        self._collections[collection] = {}

    def count(self, collection: str) -> int:
        return len(self._collections.get(collection, {}))

    def search(
        self,
        collection: str,
        vector: Vector,
        top_k: int,
        where: Callable[[dict], bool] | None = None,
    ) -> list[tuple[str, float, dict]]:
        """The `top_k` nearest points as (point_id, score, payload), best first."""
        scored = [
            (point_id, cosine(vector, stored), payload)
            for point_id, (stored, payload) in self._collections.get(collection, {}).items()
            if where is None or where(payload)
        ]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]
