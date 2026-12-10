"""Shared test helpers. Every test gets its own in-memory database."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from chat_api.config import Settings
from chat_api.main import Services, create_app

API = "/api/v1"
PRIYA = "demo-customer-priya"
RAHUL = "demo-customer-rahul"
AGENT = "demo-agent"
KNOWLEDGE_ADMIN = "demo-knowledge-admin"
PLATFORM_ADMIN = "demo-platform-admin"


def settings() -> Settings:
    return Settings(db_path=":memory:", llm_provider="local", local_stream_delay=0.0, dev_tools=True)


def headers(token: str, **extra: str) -> dict[str, str]:
    """Sign-in plus a fresh Idempotency-Key, which every POST needs."""
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid.uuid4()), **extra}


class Chat:
    """A small driver for the customer side of the API."""

    def __init__(self, client: TestClient, token: str = PRIYA) -> None:
        self.client = client
        self.token = token
        self.conversation_id = client.post(f"{API}/conversations", headers=headers(token), json={}).json()["id"]

    @property
    def services(self) -> Services:
        return self.client.app.state.services

    def post(self, text: str, **extra_headers: str):
        self.services.limiter._sent.clear()  # the speed limit has its own test
        return self.client.post(f"{API}/conversations/{self.conversation_id}/messages",
                                headers=headers(self.token, **extra_headers), json={"content": text})

    def ask(self, text: str) -> dict:
        """Send a message and return the JSON reply."""
        response = self.post(text)
        assert response.status_code == 200, response.text
        return response.json()

    def stream(self, text: str) -> list[tuple[str, dict]]:
        """Send a message and return the streamed events as (name, data) pairs."""
        response = self.post(text, Accept="text/event-stream")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        return parse_events(response.text)

    def trace(self, response_or_trace_id) -> dict:
        trace_id = getattr(response_or_trace_id, "headers", {}).get("x-trace-id", response_or_trace_id)
        return self.client.get(f"{API}/dev/traces/{trace_id}", headers=headers(self.token)).json()


def parse_events(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if name:
            events.append((name, data))
    return events


@pytest.fixture
def client():
    with TestClient(create_app(settings())) as test_client:
        yield test_client


@pytest.fixture
def chat(client) -> Chat:
    return Chat(client)


@pytest.fixture
async def services() -> Services:
    """The parts of the service without the web layer, for unit tests."""
    built = Services(settings())
    await built.start()
    yield built
    built.stop()
