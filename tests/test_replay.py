"""Tests for record/replay LLM client."""

import tempfile
from pathlib import Path

import pytest

from orchestrator.llm.fake import FakeClient
from orchestrator.llm.replay import FixtureMissing, RecordReplayClient


class TestRecordReplayClient:
    """Tests for RecordReplayClient."""

    @pytest.mark.asyncio
    async def test_replay_returns_identical_response(self):
        """Record then replay returns identical text, tokens, cost."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            inner = FakeClient(["Hello, world!"])

            # Record mode
            record_client = RecordReplayClient(inner, "record", fixtures_dir)
            resp1 = await record_client.complete(
                system="You are helpful", user="Say hello", model="claude-haiku-5-5"
            )

            # Replay mode
            replay_client = RecordReplayClient(None, "replay", fixtures_dir)
            resp2 = await replay_client.complete(
                system="You are helpful", user="Say hello", model="claude-haiku-5-5"
            )

            assert resp1.text == resp2.text
            assert resp1.input_tokens == resp2.input_tokens
            assert resp1.output_tokens == resp2.output_tokens
            assert resp1.cost_usd == resp2.cost_usd

    @pytest.mark.asyncio
    async def test_replay_missing_raises_fixture_missing(self):
        """Replay with missing fixture raises FixtureMissing with clear message."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            client = RecordReplayClient(None, "replay", fixtures_dir)

            with pytest.raises(FixtureMissing) as exc_info:
                await client.complete(system="sys", user="user", model="claude-haiku-5-5")

            assert exc_info.value.key is not None
            assert "Run with --mode record" in exc_info.value.hint
            assert str(fixtures_dir) in exc_info.value.hint

    @pytest.mark.asyncio
    async def test_live_mode_passthrough_never_writes(self):
        """Live mode never writes fixture files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            inner = FakeClient(["Live response"])

            client = RecordReplayClient(inner, "live", fixtures_dir)
            resp = await client.complete(system="sys", user="user", model="claude-haiku-5-5")

            assert resp.text == "Live response"
            # No fixture files should exist
            assert list(fixtures_dir.iterdir()) == []

    @pytest.mark.asyncio
    async def test_record_requires_inner_client(self):
        """Record mode requires an inner client."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            client = RecordReplayClient(None, "record", fixtures_dir)

            with pytest.raises(ValueError, match="Inner client required for record mode"):
                await client.complete(system="sys", user="user", model="test")

    @pytest.mark.asyncio
    async def test_live_requires_inner_client(self):
        """Live mode requires an inner client."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            client = RecordReplayClient(None, "live", fixtures_dir)

            with pytest.raises(ValueError, match="Inner client required for live mode"):
                await client.complete(system="sys", user="user", model="test")

    @pytest.mark.asyncio
    async def test_invalid_mode_raises(self):
        """Invalid mode raises ValueError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            with pytest.raises(ValueError, match="Invalid mode"):
                RecordReplayClient(None, "invalid", fixtures_dir)

    @pytest.mark.asyncio
    async def test_different_prompts_create_different_fixtures(self):
        """Different system/user prompts create separate fixture files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            inner = FakeClient(["Response 1", "Response 2"])

            client = RecordReplayClient(inner, "record", fixtures_dir)
            await client.complete(system="sys1", user="user1", model="model")
            await client.complete(system="sys2", user="user2", model="model")

            # Two fixture files should exist
            fixtures = list(fixtures_dir.iterdir())
            assert len(fixtures) == 2

    @pytest.mark.asyncio
    async def test_same_prompt_creates_one_fixture(self):
        """Same prompt creates only one fixture file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            inner = FakeClient(["Response 1", "Response 2"])

            client = RecordReplayClient(inner, "record", fixtures_dir)
            await client.complete(system="sys", user="user", model="model")
            await client.complete(system="sys", user="user", model="model")

            # Only one fixture file should exist
            fixtures = list(fixtures_dir.iterdir())
            assert len(fixtures) == 1

    @pytest.mark.asyncio
    async def test_fixture_contains_all_response_fields(self):
        """Fixture file contains text, input_tokens, output_tokens, cost_usd."""
        with tempfile.TemporaryDirectory() as tmpdir:
            fixtures_dir = Path(tmpdir)
            inner = FakeClient(["Test response"])

            client = RecordReplayClient(inner, "record", fixtures_dir)
            await client.complete(system="sys", user="user", model="claude-haiku-5-5")

            fixture_files = list(fixtures_dir.iterdir())
            assert len(fixture_files) == 1

            import json

            data = json.loads(fixture_files[0].read_text())
            assert "text" in data
            assert "input_tokens" in data
            assert "output_tokens" in data
            assert "cost_usd" in data
            assert data["text"] == "Test response"
