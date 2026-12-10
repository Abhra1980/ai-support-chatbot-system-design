"""Shared types for everything that talks to an AI model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol, Union


@dataclass
class LlmRequest:
    """One request to a model.

    `system`, `history` and `user` are the prompt a real model reads.
    `context` holds the same facts as plain data, which is what the local
    stand-in model works from.
    """

    purpose: str  # classify | answer | judge | summarise
    system: str = ""
    user: str = ""
    history: list[dict] = field(default_factory=list)
    max_tokens: int = 600
    context: dict = field(default_factory=dict)


@dataclass
class Usage:
    """Sent by a provider as the last item of a stream."""

    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"  # stop | length


@dataclass
class LlmCall:
    """One model call, as saved in the `llm_calls` table."""

    purpose: str
    model_alias: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_inr: float
    latency_ms: int
    status: str  # ok | error | fallback
    error: str = ""
    finish_reason: str = "stop"


class ProviderError(Exception):
    """A provider failed in a way the gateway may recover from."""

    def __init__(self, kind: str, message: str = "", retryable: bool = True) -> None:
        super().__init__(message or kind)
        self.kind = kind  # timeout | rate_limit | server | connection | auth | bad_request | busy
        self.retryable = retryable


class ProviderRefusal(Exception):
    """The model declined to answer. Trying another provider would not help."""


class UpstreamUnavailable(Exception):
    """No provider could answer."""


class Provider(Protocol):
    name: str

    def stream(self, model: str, request: LlmRequest) -> AsyncIterator[Union[str, Usage]]:
        """Yield pieces of text, then one `Usage` at the end."""
        ...
