"""Small helpers used by every module."""

from __future__ import annotations

import secrets
import time
import uuid
from datetime import datetime, timezone

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def uuid7() -> str:
    """A time-ordered ID (UUID version 7): newer IDs sort after older ones."""
    raw = bytearray(int(time.time() * 1000).to_bytes(6, "big") + secrets.token_bytes(10))
    raw[6] = (raw[6] & 0x0F) | 0x70
    raw[8] = (raw[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(raw)))


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None = None) -> str:
    return (moment or now()).strftime(TIME_FORMAT)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


def estimate_tokens(text: str) -> int:
    """A rough token count: about four characters per token."""
    return max(1, round(len(text) / 4)) if text else 0


def money(amount: float) -> str:
    """Money as text with two decimals, the way the API sends it."""
    return f"{float(amount):.2f}"


def format_inr(amount: float) -> str:
    """Rupees in the Indian style: 149900 becomes ₹1,49,900."""
    whole, fraction = f"{float(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"₹{whole}" if fraction == "00" else f"₹{whole}.{fraction}"


class Stopwatch:
    """Measures how long something took, in milliseconds."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    def ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)
