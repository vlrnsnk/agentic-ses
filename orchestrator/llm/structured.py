"""Structured output with schema validation and repair."""

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from orchestrator.llm.base import LLMClient, LLMResponse

T = TypeVar("T", bound=BaseModel)


class StructuredOutputError(Exception):
    """Raised when structured output validation fails after repair attempt."""

    def __init__(
        self,
        message: str,
        tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.tokens = tokens
        self.cost_usd = cost_usd


def _extract_json(text: str) -> str:
    """Extract JSON from text, handling fenced code blocks and surrounding prose."""
    # Strip markdown fences if present
    text = text.strip()

    # Try to find JSON in ```json ... ``` or ``` ... ``` fences
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        return fence_match.group(1)

    # Try to find first { to last }
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace : last_brace + 1]

    # Return original if no braces found (will fail validation)
    return text


async def complete_structured(
    client: LLMClient,
    model_cls: type[T],
    *,
    system: str,
    user: str,
    model: str,
    max_tokens: int = 16000,
    thinking: bool = False,
) -> tuple[T, int, float]:
    """Call LLM and parse/validate JSON output with one repair attempt.

    Args:
        client: The LLM client to use.
        model_cls: Pydantic model class to validate against.
        system: System prompt.
        user: User prompt.
        model: Model name to use.
        max_tokens: Maximum tokens for the completion.

    Returns:
        Tuple of (parsed_model, total_tokens, total_cost).

    Raises:
        StructuredOutputError: If validation fails after repair attempt.
    """
    total_input_tokens = 0
    total_output_tokens = 0
    total_cost = 0.0

    # First attempt
    response: LLMResponse = await client.complete(
        system=system,
        user=user,
        model=model,
        max_tokens=max_tokens,
        thinking=thinking,
    )
    total_input_tokens += response.input_tokens
    total_output_tokens += response.output_tokens
    total_cost += response.cost_usd

    # If output was truncated at max_tokens, don't attempt repair (truncated JSON is not repairable)
    if response.stop_reason == "max_tokens":
        raise StructuredOutputError(
            "output truncated at max_tokens; raise max_tokens or shorten the output",
            tokens=total_input_tokens + total_output_tokens,
            cost_usd=total_cost,
        )

    json_text = _extract_json(response.text)

    try:
        parsed = model_cls.model_validate_json(json_text)
        return parsed, total_input_tokens + total_output_tokens, total_cost
    except (ValidationError, json.JSONDecodeError) as e:
        # One repair attempt
        schema_json = model_cls.model_json_schema()
        repair_prompt = (
            f"Return only valid JSON matching this schema: {json.dumps(schema_json)}. "
            f"Previous output: {response.text}"
        )

        repair_response: LLMResponse = await client.complete(
            system=system,
            user=repair_prompt,
            model=model,
            max_tokens=max_tokens,
            thinking=thinking,
        )
        total_input_tokens += repair_response.input_tokens
        total_output_tokens += repair_response.output_tokens
        total_cost += repair_response.cost_usd

        repair_json = _extract_json(repair_response.text)

        try:
            parsed = model_cls.model_validate_json(repair_json)
            return parsed, total_input_tokens + total_output_tokens, total_cost
        except (ValidationError, json.JSONDecodeError):
            raise StructuredOutputError(
                f"Failed to get valid JSON after repair attempt. "
                f"Original error: {e}. Repair output: {repair_response.text}",
                tokens=total_input_tokens + total_output_tokens,
                cost_usd=total_cost,
            ) from None
