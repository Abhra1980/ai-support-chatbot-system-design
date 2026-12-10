"""Server-Sent Events: the format in which a reply is streamed to the screen.

A stream is plain text. Each event is a few lines followed by an empty line:

    event: token
    id: 2
    data: {"text": "You can return most electronics within 10 days. "}
"""

from __future__ import annotations

import json

EVENTS = ("meta", "token", "tool", "action_required", "handoff", "done", "error")
RETRY_MS = 3000


class SseWriter:
    """Formats events and numbers them from 1."""

    def __init__(self) -> None:
        self._next_id = 1

    @staticmethod
    def preamble() -> str:
        return f"retry: {RETRY_MS}\n\n"

    def write(self, event: str, data: dict) -> str:
        if event not in EVENTS:
            raise ValueError(f"unknown event: {event}")
        text = f"event: {event}\nid: {self._next_id}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        self._next_id += 1
        return text
