"""Optional provider that calls real Claude models through the official SDK.

Used only when `MVP_LLM_PROVIDER=anthropic`. The package is imported inside
the class, so the rest of the service runs without it.

The gateway owns retries, timeouts and failover, so the SDK's own retries
are switched off here. Each SDK error is translated into the gateway's
vocabulary (`ProviderError`), which decides whether a retry can help.
"""

from __future__ import annotations

from typing import AsyncIterator, Union

from .base import LlmRequest, ProviderError, ProviderRefusal, Usage

# Models on which the API can re-run a declined request on another model.
_SERVER_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1")
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

# These models think before they answer, and that thinking counts against
# `max_tokens`. The reply limit therefore gets extra room on top.
_THINKING_HEADROOM = 2048


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, timeout: float, refusal_fallback: bool = True) -> None:
        import anthropic  # imported here so the package stays optional

        self._sdk = anthropic
        self._client = anthropic.AsyncAnthropic(timeout=timeout, max_retries=0)
        self._refusal_fallback = refusal_fallback

    async def stream(self, model: str, request: LlmRequest) -> AsyncIterator[Union[str, Usage]]:
        sdk = self._sdk
        arguments = dict(
            model=model,
            max_tokens=request.max_tokens + _THINKING_HEADROOM,
            system=request.system,
            messages=[*request.history, {"role": "user", "content": request.user}],
            # Support replies are short and routine, so the lowest effort keeps them fast and cheap.
            output_config={"effort": "low"},
        )
        if self._refusal_fallback and model in _SERVER_FALLBACK_MODELS:
            manager = self._client.beta.messages.stream(**arguments, betas=[_FALLBACK_BETA], fallbacks="default")
        else:
            manager = self._client.messages.stream(**arguments)

        try:
            async with manager as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except sdk.APITimeoutError as error:
            raise ProviderError("timeout", str(error)) from error
        except sdk.RateLimitError as error:
            raise ProviderError("rate_limit", str(error)) from error
        except (sdk.AuthenticationError, sdk.PermissionDeniedError) as error:
            raise ProviderError("auth", str(error), retryable=False) from error
        except (sdk.BadRequestError, sdk.NotFoundError) as error:
            raise ProviderError("bad_request", str(error), retryable=False) from error
        except sdk.APIStatusError as error:
            if error.status_code >= 500:
                raise ProviderError("server", str(error)) from error
            raise ProviderError("bad_request", str(error), retryable=False) from error
        except sdk.APIConnectionError as error:
            raise ProviderError("connection", str(error)) from error

        if final.stop_reason == "refusal":
            raise ProviderRefusal("the model declined to answer")
        yield Usage(
            prompt_tokens=final.usage.input_tokens,
            completion_tokens=final.usage.output_tokens,
            finish_reason="length" if final.stop_reason == "max_tokens" else "stop",
        )
