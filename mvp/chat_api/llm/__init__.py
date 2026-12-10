"""The `llm` module: the client side of the model gateway."""

from __future__ import annotations

from typing import Callable

from ..config import Settings
from .base import LlmCall, LlmRequest, Provider, ProviderError, ProviderRefusal, UpstreamUnavailable, Usage
from .gateway import CircuitBreaker, ModelGateway, Route, cost_inr
from .local_provider import LocalProvider

__all__ = [
    "CircuitBreaker",
    "LlmCall",
    "LlmRequest",
    "LocalProvider",
    "ModelGateway",
    "Provider",
    "ProviderError",
    "ProviderRefusal",
    "Route",
    "UpstreamUnavailable",
    "Usage",
    "build_gateway",
    "cost_inr",
]

FALLBACKS = {"small-fast": "small-fast-fallback", "large-smart": "large-smart-fallback"}


def build_gateway(settings: Settings, get_flag: Callable[[str], object]) -> ModelGateway:
    """Wire the aliases to providers.

    With the local provider, primary and backup are two copies of the same
    stand-in. With a real provider, the local stand-in is the backup, so a
    provider outage still produces an answer built from the documents.
    """
    providers: dict[str, Provider] = {"local": LocalProvider(delay=settings.local_stream_delay)}
    routes = {
        "small-fast": Route("local", "local-small"),
        "small-fast-fallback": Route("local", "local-small"),
        "large-smart": Route("local", "local-large"),
        "large-smart-fallback": Route("local", "local-large"),
    }
    if settings.llm_provider == "anthropic":
        from .anthropic_provider import AnthropicProvider

        try:
            providers["anthropic"] = AnthropicProvider(settings.provider_timeout, settings.refusal_fallback)
        except ImportError as error:
            raise RuntimeError(
                "MVP_LLM_PROVIDER=anthropic needs the anthropic package. Install it with: pip install anthropic"
            ) from error
        routes["small-fast"] = Route("anthropic", settings.small_model)
        routes["large-smart"] = Route("anthropic", settings.large_model)
    elif settings.llm_provider != "local":
        raise ValueError(f"unknown MVP_LLM_PROVIDER: {settings.llm_provider}")
    return ModelGateway(providers, routes, FALLBACKS, get_flag, settings.provider_timeout)
