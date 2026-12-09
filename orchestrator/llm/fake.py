"""Fake LLM client for testing."""

from orchestrator.llm.base import LLMResponse


class FakeClient:
    """Fake client that returns pre-defined responses in order.

    Tokens are calculated as len(text) // 4.
    Cost is always 0.

    Responses can be strings (stop_reason="") or tuples of (text, stop_reason).
    """

    def __init__(self, responses: list[str | tuple[str, str]]) -> None:
        self._responses = list(responses)
        self._index = 0

    async def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        max_tokens: int = 16000,
        thinking: bool = False,
    ) -> LLMResponse:
        if self._index >= len(self._responses):
            raise IndexError("No more responses available")

        response = self._responses[self._index]
        self._index += 1

        if isinstance(response, tuple):
            text, stop_reason = response
        else:
            text = response
            stop_reason = ""

        # Tokens = len(text) // 4 (same for input and output for simplicity)
        tokens = len(text) // 4

        return LLMResponse(
            text=text,
            input_tokens=tokens,
            output_tokens=tokens,
            cost_usd=0.0,
            stop_reason=stop_reason,
        )
