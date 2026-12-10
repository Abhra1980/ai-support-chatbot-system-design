"""The model gateway: one switchboard in front of every AI model.

The rest of the service asks for a model by alias (`small-fast`,
`large-smart`) and never by provider. The gateway picks the provider,
retries once, switches to the backup alias when the primary fails, and
stops calling a provider that keeps failing (circuit breaker).

In the design this is a separate LiteLLM service. Here it is a class inside
`chat-api`, with the same behaviour.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass
from typing import AsyncIterator, Callable

from ..config import (
    BREAKER_FAILURES,
    BREAKER_OPEN_SECONDS,
    BREAKER_WINDOW_SECONDS,
    MODEL_SLOTS,
    PRICES_INR_PER_MILLION,
)
from ..util import Stopwatch, estimate_tokens
from .base import LlmCall, LlmRequest, Provider, ProviderError, ProviderRefusal, UpstreamUnavailable, Usage


@dataclass
class Route:
    provider: str
    model: str


class CircuitBreaker:
    """After 5 failures in 30 seconds, skip that alias for 60 seconds."""

    def __init__(
        self,
        failures: int = BREAKER_FAILURES,
        window: float = BREAKER_WINDOW_SECONDS,
        open_for: float = BREAKER_OPEN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failures, self._window, self._open_for, self._clock = failures, window, open_for, clock
        self._recent: dict[str, deque[float]] = {}
        self._open_until: dict[str, float] = {}

    def record_failure(self, key: str) -> None:
        current = self._clock()
        recent = self._recent.setdefault(key, deque())
        recent.append(current)
        while recent and current - recent[0] > self._window:
            recent.popleft()
        if len(recent) >= self._failures:
            self._open_until[key] = current + self._open_for
            recent.clear()

    def is_open(self, key: str) -> bool:
        return self._open_until.get(key, 0.0) > self._clock()

    def seconds_left(self, key: str) -> int:
        return max(0, round(self._open_until.get(key, 0.0) - self._clock()))


class _FailedBeforeOutput(Exception):
    def __init__(self, error: ProviderError) -> None:
        super().__init__(str(error))
        self.error = error


def cost_inr(alias: str, prompt_tokens: int, completion_tokens: int) -> float:
    price_in, price_out = PRICES_INR_PER_MILLION.get(alias, (0.0, 0.0))
    return round((prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000, 6)


class ModelGateway:
    def __init__(
        self,
        providers: dict[str, Provider],
        routes: dict[str, Route],
        fallbacks: dict[str, str],
        get_flag: Callable[[str], object],
        timeout: float,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self._providers = providers
        self._routes = routes
        self._fallbacks = fallbacks
        self._get_flag = get_flag
        self._timeout = timeout
        self.breaker = breaker or CircuitBreaker()
        self._slots = {alias: asyncio.Semaphore(MODEL_SLOTS.get(alias, 20)) for alias in routes}
        self._outage: set[str] = set()  # demo helper: aliases that pretend to be down

    # ----- public interface -------------------------------------------------

    async def stream(self, alias: str, request: LlmRequest, calls: list[LlmCall]) -> AsyncIterator[str]:
        """Yield the reply piece by piece. Every attempt is added to `calls`."""
        chain = [alias]
        backup = self._fallbacks.get(alias)
        if backup and self._get_flag("gateway.fallback.enabled"):
            chain.append(backup)

        last_error: ProviderError | None = None
        for position, current in enumerate(chain):
            is_last = position == len(chain) - 1
            if self.breaker.is_open(current) and not is_last:
                continue  # the primary is resting; go straight to the backup
            attempts = 2 if position == 0 else 1  # retry once, then switch
            for _ in range(attempts):
                status = "ok" if position == 0 else "fallback"
                try:
                    async with aclosing(self._attempt(current, request, calls, status)) as pieces:
                        async for piece in pieces:
                            yield piece
                    return
                except _FailedBeforeOutput as failure:
                    last_error = failure.error
                    if not failure.error.retryable:
                        break
        raise UpstreamUnavailable(str(last_error) if last_error else "no provider is available")

    async def complete(self, alias: str, request: LlmRequest, calls: list[LlmCall]) -> str:
        """The whole reply as one string."""
        parts = []
        async with aclosing(self.stream(alias, request, calls)) as pieces:
            async for piece in pieces:
                parts.append(piece)
        return "".join(parts)

    def describe(self) -> list[dict]:
        """What each alias points at, for the health check and the admin screen."""
        return [
            {
                "alias": alias,
                "provider": route.provider,
                "model": route.model,
                "fallback": self._fallbacks.get(alias),
                "circuit_open": self.breaker.is_open(alias),
                "simulated_outage": alias in self._outage,
            }
            for alias, route in self._routes.items()
        ]

    def set_outage(self, alias: str, down: bool) -> None:
        """Demo helper: make one alias fail, to watch the failover work."""
        if alias not in self._routes:
            raise KeyError(alias)
        (self._outage.add if down else self._outage.discard)(alias)

    # ----- one attempt against one alias -------------------------------------

    async def _attempt(
        self, alias: str, request: LlmRequest, calls: list[LlmCall], status: str
    ) -> AsyncIterator[str]:
        route = self._routes[alias]
        provider = self._providers[route.provider]
        watch = Stopwatch()
        parts: list[str] = []
        usage: Usage | None = None
        recorded = False

        def record(result: str, error: str = "") -> None:
            nonlocal recorded
            recorded = True
            text = "".join(parts)
            prompt_tokens = usage.prompt_tokens if usage else estimate_tokens(
                request.system + request.user + "".join(m.get("content", "") for m in request.history)
            )
            completion_tokens = usage.completion_tokens if usage else estimate_tokens(text)
            if result == "error" and not parts:
                prompt_tokens = completion_tokens = 0  # nothing was produced, nothing is charged
            calls.append(
                LlmCall(
                    purpose=request.purpose,
                    model_alias=alias,
                    provider=provider.name,
                    model=route.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_inr=cost_inr(alias, prompt_tokens, completion_tokens),
                    latency_ms=watch.ms(),
                    status=result,
                    error=error,
                    finish_reason=usage.finish_reason if usage else "stop",
                )
            )

        slot = self._slots[alias]
        max_wait = float(self._get_flag("gateway.overflow_queue.max_wait_ms")) / 1000.0
        try:
            await asyncio.wait_for(slot.acquire(), timeout=max_wait)
        except asyncio.TimeoutError:
            error = ProviderError("busy", "all model slots are in use", retryable=False)
            record("error", error.kind)
            raise _FailedBeforeOutput(error) from None

        try:
            if alias in self._outage:
                raise ProviderError("server", "simulated outage")
            async with aclosing(provider.stream(route.model, request)) as stream:
                iterator = stream.__aiter__()
                while True:
                    try:
                        item = await asyncio.wait_for(iterator.__anext__(), timeout=self._timeout)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        raise ProviderError("timeout", f"no answer within {self._timeout:g} s") from None
                    if isinstance(item, Usage):
                        usage = item
                    elif item:
                        parts.append(item)
                        yield item
            record(status)
        except ProviderRefusal:
            record(status, "refusal")
            raise
        except Exception as raised:  # noqa: BLE001 - any provider failure is handled the same way
            error = raised if isinstance(raised, ProviderError) else ProviderError("server", repr(raised))
            self.breaker.record_failure(alias)
            record("error", error.kind)
            if parts:
                # Text is already on the customer's screen, so we cannot switch quietly.
                raise UpstreamUnavailable(str(error)) from raised
            raise _FailedBeforeOutput(error) from raised
        finally:
            slot.release()
            if not recorded:
                record(status, "stopped early")  # the reader stopped; the tokens were still used
