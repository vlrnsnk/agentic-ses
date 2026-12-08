"""Fake LLM client for testing."""

from orchestrator.llm.base import LLMResponse


class FakeClient:
    """Fake client that returns pre-defined responses in order.

    Tokens are calculated as len(text) // 4.
    Cost is always 0.
    """

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self._index = 0

    async def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        max_tokens: int = 4000,
    ) -> LLMResponse:
        if self._index >= len(self._responses):
            raise IndexError("No more responses available")

        text = self._responses[self._index]
        self._index += 1

        # Tokens = len(text) // 4 (same for input and output for simplicity)
        tokens = len(text) // 4

        return LLMResponse(
            text=text,
            input_tokens=tokens,
            output_tokens=tokens,
            cost_usd=0.0,
        )
