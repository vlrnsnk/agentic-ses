"""Tests for structured LLM output."""

import pytest
from pydantic import BaseModel

from orchestrator.llm.fake import FakeClient
from orchestrator.llm.structured import StructuredOutputError, complete_structured


class SimpleOutput(BaseModel):
    name: str
    value: int


class NestedOutput(BaseModel):
    items: list[SimpleOutput]
    count: int


@pytest.mark.asyncio
async def test_truncated_at_max_tokens_raises_without_repair():
    """Test that stop_reason='max_tokens' raises error without repair attempt."""
    # Response truncated at max_tokens - should NOT attempt repair
    client = FakeClient([('{"name": "truncated', "max_tokens")])

    with pytest.raises(StructuredOutputError, match="output truncated at max_tokens"):
        await complete_structured(
            client=client,
            model_cls=SimpleOutput,
            system="",
            user="",
            model="fake",
        )

    # Verify only one call was made (no repair)
    assert client._index == 1


@pytest.mark.asyncio
async def test_normal_response_still_works():
    """Test that normal responses (stop_reason='') still work correctly."""
    client = FakeClient([('{"name": "normal", "value": 42}', "")])

    result, tokens, cost = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "normal"
    assert result.value == 42
    assert cost == 0.0
    assert tokens > 0
    # Verify only one call was made
    assert client._index == 1


@pytest.mark.asyncio
async def test_stop_reason_end_turn_works():
    """Test that stop_reason='end_turn' (normal completion) allows repair if needed."""
    # First response malformed with end_turn, second valid - repair should happen
    client = FakeClient(
        [
            ('{"name": "bad", "value": "not an int"}', "end_turn"),  # Invalid but not truncated
            ('{"name": "fixed", "value": 123}', "end_turn"),  # Valid after repair
        ]
    )

    result, tokens, cost = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "fixed"
    assert result.value == 123
    # Two calls made: initial + repair
    assert client._index == 2


@pytest.mark.asyncio
async def test_clean_json():
    """Test parsing clean JSON without fences."""
    client = FakeClient(['{"name": "test", "value": 42}'])

    result, tokens, cost = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="You are a helpful assistant.",
        user="Return JSON.",
        model="fake",
    )

    assert result.name == "test"
    assert result.value == 42
    assert cost == 0.0
    assert tokens > 0


@pytest.mark.asyncio
async def test_fenced_json():
    """Test parsing JSON wrapped in markdown code fences."""
    client = FakeClient(['```json\n{"name": "fenced", "value": 100}\n```'])

    result, _, _ = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "fenced"
    assert result.value == 100


@pytest.mark.asyncio
async def test_json_with_prose():
    """Test parsing JSON with surrounding prose."""
    client = FakeClient(['Here is the result: {"name": "prose", "value": 7} and that is all.'])

    result, _, _ = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "prose"
    assert result.value == 7


@pytest.mark.asyncio
async def test_malformed_then_repaired():
    """Test that malformed JSON triggers a repair call and succeeds."""
    # First response is malformed, second is valid
    client = FakeClient(
        [
            '{"name": "bad", "value": "not an int"}',  # Invalid: value should be int
            '{"name": "fixed", "value": 123}',  # Valid after repair
        ]
    )

    result, tokens, cost = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "fixed"
    assert result.value == 123
    # Two calls made: initial + repair
    assert tokens > 0
    assert cost == 0.0


@pytest.mark.asyncio
async def test_malformed_twice_raises():
    """Test that two consecutive malformed responses raise StructuredOutputError."""
    client = FakeClient(
        [
            '{"name": "bad1", "value": "oops"}',  # First attempt: invalid
            '{"name": "bad2", "value": "still bad"}',  # Repair attempt: still invalid
        ]
    )

    with pytest.raises(StructuredOutputError):
        await complete_structured(
            client=client,
            model_cls=SimpleOutput,
            system="",
            user="",
            model="fake",
        )


@pytest.mark.asyncio
async def test_nested_model():
    """Test with a nested Pydantic model."""
    client = FakeClient(
        ['{"items": [{"name": "a", "value": 1}, {"name": "b", "value": 2}], "count": 2}']
    )

    result, _, _ = await complete_structured(
        client=client,
        model_cls=NestedOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.count == 2
    assert len(result.items) == 2
    assert result.items[0].name == "a"
    assert result.items[1].value == 2


@pytest.mark.asyncio
async def test_fenced_with_language_hint():
    """Test parsing JSON in fences with explicit 'json' language hint."""
    client = FakeClient(['```json\n{"name": "explicit", "value": 999}\n```'])

    result, _, _ = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "explicit"
    assert result.value == 999


@pytest.mark.asyncio
async def test_fenced_without_language_hint():
    """Test parsing JSON in fences without language hint."""
    client = FakeClient(['```\n{"name": "no-hint", "value": 888}\n```'])

    result, _, _ = await complete_structured(
        client=client,
        model_cls=SimpleOutput,
        system="",
        user="",
        model="fake",
    )

    assert result.name == "no-hint"
    assert result.value == 888


@pytest.mark.asyncio
async def test_structured_output_error_carries_tokens_and_cost():
    """Test that StructuredOutputError includes tokens and cost_usd from all calls."""
    # First response malformed, second also malformed -> error raised with total tokens/cost
    client = FakeClient(
        [
            '{"name": "bad1", "value": "oops"}',
            # First attempt: invalid (~50 chars = 12 tokens)
            '{"name": "bad2", "value": "still bad"}',
            # Repair attempt: still invalid (~55 chars = 13 tokens)
        ]
    )

    with pytest.raises(StructuredOutputError) as exc_info:
        await complete_structured(
            client=client,
            model_cls=SimpleOutput,
            system="",
            user="",
            model="fake",
        )

    error = exc_info.value
    assert hasattr(error, "tokens")
    assert hasattr(error, "cost_usd")
    # Total tokens from both calls (FakeClient uses len(text)//4 for both input and output)
    # First call: ~50 chars -> 12 tokens each -> 24 total
    # Second call: ~55 chars -> 13 tokens each -> 26 total
    # Total: ~50 tokens
    assert error.tokens > 0
    assert error.cost_usd == 0.0  # FakeClient cost is always 0


@pytest.mark.asyncio
async def test_max_tokens_error_carries_tokens_and_cost():
    """Test that max_tokens error includes tokens and cost_usd."""
    client = FakeClient([('{"name": "truncated', "max_tokens")])

    with pytest.raises(StructuredOutputError) as exc_info:
        await complete_structured(
            client=client,
            model_cls=SimpleOutput,
            system="",
            user="",
            model="fake",
        )

    error = exc_info.value
    assert hasattr(error, "tokens")
    assert hasattr(error, "cost_usd")
    assert error.tokens > 0
    assert error.cost_usd == 0.0
