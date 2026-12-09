"""LLM client base types."""

from typing import Protocol

from pydantic import BaseModel


class LLMResponse(BaseModel):
    """Response from an LLM completion."""

    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    stop_reason: str = ""


class LLMClient(Protocol):
    """Protocol for LLM clients."""

    async def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        max_tokens: int = 16000,
        thinking: bool = False,
    ) -> LLMResponse: ...
