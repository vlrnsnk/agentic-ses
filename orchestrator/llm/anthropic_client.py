"""Anthropic LLM client."""

import os
from typing import Final

from anthropic import (
    AsyncAnthropic,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    PermissionDeniedError,
)

from orchestrator.llm.base import LLMResponse
from orchestrator.llm.structured import StructuredOutputError


class NonRetryableLLMError(Exception):
    """Raised when an LLM API error is non-retryable (4xx except 429).

    Attributes:
        message: Human-readable error message.
        status: HTTP status code.
        retryable: Always False for this exception.
    """

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = False


# Source: https://www.anthropic.com/claude-haiku-5-5 (checked 2026-12-08)
# Prices per million tokens for prompts up to 100K tokens. Above 100K the rate
# is (0.50, 2.50); our prompts are far below that, so we use the lower tier.
# Sonnet pricing checked 2026-12-09 at anthropic.com/claude-haiku-5-5 pricing table
PRICING: Final[dict[str, tuple[float, float]]] = {
    "claude-haiku-5-5": (0.10, 0.50),  # (input_per_mtok, output_per_mtok)
    "claude-sonnet-5-5": (2.00, 10.00),  # per million tokens
}

# Sonnet 5.5 rejects thinking={"type":"disabled"} with a 400 and requires
# thinking={"type":"between_tools"} to turn thinking off. Haiku 5.5 accepts "disabled".
THINKING_OFF: Final[dict[str, dict[str, str]]] = {
    "claude-sonnet-5-5": {"type": "between_tools"},
}


class AnthropicClient:
    """Anthropic API client for LLM completions."""

    def __init__(self) -> None:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY environment variable not set")
        self._client = AsyncAnthropic(api_key=api_key)

    async def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        max_tokens: int = 16000,
        thinking: bool = False,
    ) -> LLMResponse:
        kwargs = {
            "model": model,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens,
        }
        if not thinking:
            kwargs["thinking"] = THINKING_OFF.get(model, {"type": "disabled"})
        try:
            response = await self._client.messages.create(**kwargs)
        except (BadRequestError, AuthenticationError, PermissionDeniedError, NotFoundError) as e:
            # These are non-retryable 4xx errors (except 429 which is rate limit)
            status = getattr(e, "status_code", 400)
            raise NonRetryableLLMError(str(e), status) from e

        # Calculate cost from usage (even if no text content)
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens

        pricing = PRICING.get(model, (0.0, 0.0))
        input_cost = (input_tokens / 1_000_000) * pricing[0]
        output_cost = (output_tokens / 1_000_000) * pricing[1]
        cost_usd = input_cost + output_cost
        total_tokens = input_tokens + output_tokens

        # Extract text from response - only from text blocks (ignore thinking blocks)
        text_blocks = [
            block for block in response.content if getattr(block, "type", None) == "text"
        ]
        if not text_blocks:
            # Raise StructuredOutputError with usage info so failed calls are billed
            raise StructuredOutputError(
                "model returned no text content",
                tokens=total_tokens,
                cost_usd=cost_usd,
            )
        text = "".join(block.text for block in text_blocks)

        return LLMResponse(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            stop_reason=response.stop_reason or "",
        )
