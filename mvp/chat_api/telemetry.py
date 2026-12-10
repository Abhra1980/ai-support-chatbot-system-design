"""Telemetry: traces, structured logs and events.

* `Trace` follows one request through the pipeline stages, so we can see
  where the time went and which path the message took.
* `EventBus` is the stand-in for Kafka: events are written to the
  `outbox_events` table and handed to the subscribers in this process.
* Log lines are JSON and never contain unmasked customer text.
"""

from __future__ import annotations

import inspect
import json
import logging
import time
from contextlib import contextmanager
from typing import Awaitable, Callable, Iterator, Union

from .db import Database
from .util import iso, uuid7

logger = logging.getLogger("chat_api")

TOPICS = (
    "kb.document.changed",
    "kb.index.completed",
    "cache.invalidate",
    "chat.message.completed",
    "handoff.requested",
    "handoff.updated",
    "jobs.async",
)


def log(event: str, **fields) -> None:
    logger.info(json.dumps({"ts": iso(), "event": event, **fields}, ensure_ascii=False, default=str))


class Trace:
    """The story of one request: one span per pipeline stage."""

    def __init__(self, trace_id: str | None = None) -> None:
        self.trace_id = trace_id or uuid7()
        self.spans: list[dict] = []
        self._started = time.perf_counter()

    @contextmanager
    def stage(self, stage: str, name: str) -> Iterator[dict]:
        """Time one stage. Fill the yielded dict with what happened."""
        detail: dict = {}
        started = time.perf_counter()
        try:
            yield detail
        finally:
            self.spans.append(
                {"stage": stage, "name": name, "ms": round((time.perf_counter() - started) * 1000, 1), "detail": detail}
            )

    def note(self, stage: str, name: str, **detail) -> None:
        self.spans.append({"stage": stage, "name": name, "ms": 0.0, "detail": detail})

    def total_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)

    def to_dict(self) -> dict:
        return {"trace_id": self.trace_id, "total_ms": self.total_ms(), "spans": self.spans}


Subscriber = Callable[[dict], Union[None, Awaitable[None]]]


class EventBus:
    """Publish and subscribe inside one process, with a record of every event."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._subscribers: dict[str, list[Subscriber]] = {topic: [] for topic in TOPICS}

    def subscribe(self, topic: str, handler: Subscriber) -> None:
        self._subscribers[topic].append(handler)

    async def publish(self, topic: str, aggregate_type: str, aggregate_id: str, data: dict, trace_id: str = "") -> dict:
        event = {
            "event_id": uuid7(),
            "event_type": topic,
            "occurred_at": iso(),
            "trace_id": trace_id,
            "data": data,
        }
        self._db.insert(
            "outbox_events",
            {
                "id": event["event_id"],
                "aggregate_type": aggregate_type,
                "aggregate_id": aggregate_id,
                "event_type": topic,
                "payload": event,
                "published_at": event["occurred_at"],
                "created_at": event["occurred_at"],
            },
        )
        for handler in self._subscribers.get(topic, []):
            try:
                outcome = handler(event)
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception as error:  # noqa: BLE001 - one failing subscriber must not stop the others
                log("event.subscriber_failed", topic=topic, error=repr(error), trace_id=trace_id)
        return event
