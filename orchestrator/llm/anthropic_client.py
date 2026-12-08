"""Anthropic LLM client."""

import os
from typing import Final

from anthropic import AsyncAnthropic

from orchestrator.llm.base import LLMResponse

# TODO: Verify pricing on https://www.anthropic.com/pricing (checked 2026-12-07)
# Prices per million tokens for claude-haiku-5-5
PRICING: Final[dict[str, tuple[float, float]]] = {
    "claude-haiku-5-5": (0.25, 1.25),  # (input_per_mtok, output_per_mtok)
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
        max_tokens: int = 4000,
    ) -> LLMResponse:
        response = await self._client.messages.create(
            model=model,
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=max_tokens,
        )

        # Extract text from response
        text = "".join(block.text for block in response.content)

        # Calculate cost from usage
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens

        pricing = PRICING.get(model, (0.0, 0.0))
        input_cost = (input_tokens / 1_000_000) * pricing[0]
        output_cost = (output_tokens / 1_000_000) * pricing[1]
        cost_usd = input_cost + output_cost

        return LLMResponse(
            text=text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
        )
