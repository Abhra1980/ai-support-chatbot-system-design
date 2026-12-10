"""Stage S8: retry, failover, the circuit breaker and the time limit."""

import asyncio

import pytest

from chat_api.llm import CircuitBreaker, LlmRequest, ModelGateway, ProviderError, Route, UpstreamUnavailable, Usage


class FakeProvider:
    """A provider that fails a set number of times, then answers."""

    def __init__(self, name: str, failures: int = 0, text: str = "hello there", stall: float = 0.0,
                 fail_after_first_piece: bool = False) -> None:
        self.name, self.failures, self.text, self.stall = name, failures, text, stall
        self.fail_after_first_piece = fail_after_first_piece
        self.calls = 0

    async def stream(self, model, request):
        self.calls += 1
        if self.stall:
            await asyncio.sleep(self.stall)
        if self.calls <= self.failures:
            raise ProviderError("server", "the provider is down")
        for index, word in enumerate(self.text.split()):
            yield word + " "
            if self.fail_after_first_piece and index == 0:
                raise ProviderError("connection", "the line dropped")
        yield Usage(prompt_tokens=10, completion_tokens=2)


def gateway(primary, backup, flags=None, timeout=1.0, breaker=None) -> ModelGateway:
    values = {"gateway.fallback.enabled": True, "gateway.overflow_queue.max_wait_ms": 1000, **(flags or {})}
    return ModelGateway(
        {"primary": primary, "backup": backup},
        {"small-fast": Route("primary", "model-a"), "small-fast-fallback": Route("backup", "model-b")},
        {"small-fast": "small-fast-fallback"}, values.__getitem__, timeout, breaker)


REQUEST = LlmRequest(purpose="answer", user="hi")


async def test_a_healthy_provider_is_called_once():
    primary, backup, calls = FakeProvider("primary"), FakeProvider("backup"), []
    assert await gateway(primary, backup).complete("small-fast", REQUEST, calls) == "hello there "
    assert [(c.model_alias, c.status) for c in calls] == [("small-fast", "ok")]
    assert calls[0].prompt_tokens == 10 and calls[0].cost_inr > 0 and backup.calls == 0


async def test_one_failure_is_retried_on_the_same_provider():
    primary, backup, calls = FakeProvider("primary", failures=1), FakeProvider("backup"), []
    await gateway(primary, backup).complete("small-fast", REQUEST, calls)
    assert [(c.model_alias, c.status) for c in calls] == [("small-fast", "error"), ("small-fast", "ok")]
    assert backup.calls == 0


async def test_two_failures_switch_to_the_backup():
    primary, backup, calls = FakeProvider("primary", failures=9), FakeProvider("backup", text="from backup"), []
    assert await gateway(primary, backup).complete("small-fast", REQUEST, calls) == "from backup "
    assert [(c.model_alias, c.status) for c in calls] == [
        ("small-fast", "error"), ("small-fast", "error"), ("small-fast-fallback", "fallback")]


async def test_when_everything_fails_the_caller_is_told():
    primary, backup = FakeProvider("primary", failures=9), FakeProvider("backup", failures=9)
    with pytest.raises(UpstreamUnavailable):
        await gateway(primary, backup).complete("small-fast", REQUEST, [])


async def test_failover_can_be_switched_off():
    primary, backup = FakeProvider("primary", failures=9), FakeProvider("backup")
    with pytest.raises(UpstreamUnavailable):
        await gateway(primary, backup, {"gateway.fallback.enabled": False}).complete("small-fast", REQUEST, [])
    assert backup.calls == 0


async def test_the_breaker_opens_after_five_failures_and_skips_the_primary():
    clock = [0.0]
    breaker = CircuitBreaker(failures=5, window=30.0, open_for=60.0, clock=lambda: clock[0])
    primary, backup = FakeProvider("primary", failures=99), FakeProvider("backup")
    model_gateway = gateway(primary, backup, breaker=breaker)

    for _ in range(3):  # each request fails twice on the primary, then uses the backup
        await model_gateway.complete("small-fast", REQUEST, [])
    assert breaker.is_open("small-fast") and primary.calls == 6

    calls = []
    await model_gateway.complete("small-fast", REQUEST, calls)
    assert primary.calls == 6  # the primary is resting, so it was not even tried
    assert [(c.model_alias, c.status) for c in calls] == [("small-fast-fallback", "fallback")]

    clock[0] = 61.0  # a minute later the primary gets another chance
    assert not breaker.is_open("small-fast")
    await model_gateway.complete("small-fast", REQUEST, [])
    assert primary.calls == 8


async def test_a_slow_provider_is_cut_off_at_the_time_limit():
    primary, backup, calls = FakeProvider("primary", stall=0.5), FakeProvider("backup", text="quick"), []
    assert await gateway(primary, backup, timeout=0.05).complete("small-fast", REQUEST, calls) == "quick "
    assert [c.error for c in calls][:2] == ["timeout", "timeout"]


async def test_no_silent_switch_after_text_has_been_shown():
    primary, backup = FakeProvider("primary", fail_after_first_piece=True), FakeProvider("backup")
    seen = []
    with pytest.raises(UpstreamUnavailable):
        async for piece in gateway(primary, backup).stream("small-fast", REQUEST, []):
            seen.append(piece)
    assert seen == ["hello "] and backup.calls == 0  # the customer already saw text, so we stop honestly
