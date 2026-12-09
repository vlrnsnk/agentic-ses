"""Tests for LLM clients."""

import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from orchestrator.llm.anthropic_client import AnthropicClient
from orchestrator.llm.base import LLMResponse
from orchestrator.llm.fake import FakeClient
from orchestrator.llm.structured import StructuredOutputError


class TestFakeClient:
    """Tests for FakeClient."""

    @pytest.mark.asyncio
    async def test_pops_responses_in_order(self):
        """FakeClient returns responses in order."""
        client = FakeClient(["response 1", "response 2", "response 3"])

        resp1 = await client.complete(system="sys", user="user1", model="test")
        resp2 = await client.complete(system="sys", user="user2", model="test")
        resp3 = await client.complete(system="sys", user="user3", model="test")

        assert resp1.text == "response 1"
        assert resp2.text == "response 2"
        assert resp3.text == "response 3"

    @pytest.mark.asyncio
    async def test_tokens_calculated_as_len_div_4(self):
        """Tokens = len(text) // 4."""
        client = FakeClient(["abcd"])  # 4 chars -> 1 token
        resp = await client.complete(system="", user="", model="test")
        assert resp.input_tokens == 1
        assert resp.output_tokens == 1

    @pytest.mark.asyncio
    async def test_cost_is_zero(self):
        """FakeClient cost is always zero."""
        client = FakeClient(["some response"])
        resp = await client.complete(system="", user="", model="test")
        assert resp.cost_usd == 0.0

    @pytest.mark.asyncio
    async def test_exhaustion_raises_error(self):
        """Exhausting responses raises an error."""
        client = FakeClient(["only one"])

        await client.complete(system="", user="", model="test")

        with pytest.raises(IndexError):
            await client.complete(system="", user="", model="test")


class TestAnthropicClient:
    """Tests for AnthropicClient with mocked SDK."""

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_returns_parsed_response(self, mock_anthropic_class):
        """AnthropicClient returns LLMResponse with correct fields."""
        # Setup mock
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Hello, world!")]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(system="sys", user="user", model="claude-haiku-5-5")

        assert isinstance(resp, LLMResponse)
        assert resp.text == "Hello, world!"
        assert resp.input_tokens == 10
        assert resp.output_tokens == 5
        assert resp.cost_usd > 0  # cost computed from pricing
        assert resp.stop_reason == "end_turn"
        # Default call should pass thinking={"type": "disabled"} for haiku
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert call_kwargs.get("thinking") == {"type": "disabled"}

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_thinking_true_does_not_pass_thinking(self, mock_anthropic_class):
        """When thinking=True, thinking parameter is not passed to the API."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Hello, world!")]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(
            system="sys", user="user", model="claude-haiku-5-5", thinking=True
        )

        assert resp.text == "Hello, world!"
        # thinking=True should NOT pass thinking parameter
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert "thinking" not in call_kwargs

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_cost_computed_from_pricing(self, mock_anthropic_class):
        """Cost is computed using PRICING dict for haiku."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Test response")]
        mock_message.usage = MagicMock(input_tokens=1_000_000, output_tokens=1_000_000)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(system="", user="", model="claude-haiku-5-5")

        # With 1M input + 1M output tokens at haiku 5.5 prices (<=100K tier)
        # Input: $0.10/MTok, Output: $0.50/MTok
        # Total = 0.10 + 0.50 = 0.60
        expected_cost = 0.60
        assert abs(resp.cost_usd - expected_cost) < 0.01
        assert resp.stop_reason == "end_turn"

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_cost_computed_from_pricing_sonnet(self, mock_anthropic_class):
        """Cost is computed using PRICING dict for sonnet (1M in + 1M out = $12.0)."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Test response")]
        mock_message.usage = MagicMock(input_tokens=1_000_000, output_tokens=1_000_000)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(system="", user="", model="claude-sonnet-5-5")

        # With 1M input + 1M output tokens at sonnet 5.5 prices
        # Input: $2.00/MTok, Output: $10.00/MTok
        # Total = 2.00 + 10.00 = 12.00
        expected_cost = 12.0
        assert abs(resp.cost_usd - expected_cost) < 0.01
        assert resp.stop_reason == "end_turn"

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_api_key_raises(self):
        """Missing ANTHROPIC_API_KEY raises an error."""
        with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
            AnthropicClient()

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_with_thinking_block_first(self, mock_anthropic_class):
        """Thinking block followed by text block returns only the text."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        thinking_block = MagicMock(type="thinking")
        text_block = MagicMock(type="text", text="Hello, world!")
        mock_message = MagicMock()
        mock_message.content = [thinking_block, text_block]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(system="sys", user="user", model="claude-haiku-5-5")

        assert resp.text == "Hello, world!"
        assert resp.stop_reason == "end_turn"

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_with_multiple_text_blocks(self, mock_anthropic_class):
        """Multiple text blocks are joined together."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        text_block1 = MagicMock(type="text", text="Hello, ")
        text_block2 = MagicMock(type="text", text="world!")
        mock_message = MagicMock()
        mock_message.content = [text_block1, text_block2]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(system="sys", user="user", model="claude-haiku-5-5")

        assert resp.text == "Hello, world!"
        assert resp.stop_reason == "end_turn"

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_with_only_thinking_block_raises(self, mock_anthropic_class):
        """Only thinking blocks raises StructuredOutputError with usage info."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        thinking_block = MagicMock(type="thinking")
        mock_message = MagicMock()
        mock_message.content = [thinking_block]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        with pytest.raises(
            StructuredOutputError, match="model returned no text content"
        ) as exc_info:
            await client.complete(system="sys", user="user", model="claude-haiku-5-5")

        # Error should carry usage info
        error = exc_info.value
        assert error.tokens == 15  # 10 input + 5 output
        assert error.cost_usd > 0  # Should have cost based on pricing

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_sonnet_thinking_false_passes_between_tools(self, mock_anthropic_class):
        """Sonnet 5.5 with thinking=False passes thinking={'type': 'between_tools'}."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Hello, world!")]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(
            system="sys", user="user", model="claude-sonnet-5-5", thinking=False
        )

        assert resp.text == "Hello, world!"
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert call_kwargs.get("thinking") == {"type": "between_tools"}

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_haiku_thinking_false_passes_disabled(self, mock_anthropic_class):
        """Haiku 5.5 with thinking=False passes thinking={'type': 'disabled'}."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Hello, world!")]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()
        resp = await client.complete(
            system="sys", user="user", model="claude-haiku-5-5", thinking=False
        )

        assert resp.text == "Hello, world!"
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert call_kwargs.get("thinking") == {"type": "disabled"}

    @patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"})
    @patch("orchestrator.llm.anthropic_client.AsyncAnthropic")
    @pytest.mark.asyncio
    async def test_complete_thinking_true_omits_parameter(self, mock_anthropic_class):
        """When thinking=True, thinking param is not passed for either model."""
        mock_client = AsyncMock()
        mock_anthropic_class.return_value = mock_client

        mock_message = MagicMock()
        mock_message.content = [MagicMock(type="text", text="Hello, world!")]
        mock_message.usage = MagicMock(input_tokens=10, output_tokens=5)
        mock_message.stop_reason = "end_turn"
        mock_client.messages.create = AsyncMock(return_value=mock_message)

        client = AnthropicClient()

        # Test sonnet
        await client.complete(system="sys", user="user", model="claude-sonnet-5-5", thinking=True)
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert "thinking" not in call_kwargs

        # Reset mock for haiku test
        mock_client.messages.create.reset_mock()

        # Test haiku
        await client.complete(system="sys", user="user", model="claude-haiku-5-5", thinking=True)
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert "thinking" not in call_kwargs
