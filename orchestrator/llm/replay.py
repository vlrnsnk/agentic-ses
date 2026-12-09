"""Record/replay client for LLM calls."""

import json
from pathlib import Path

from orchestrator.hashing import sha256_text
from orchestrator.llm.base import LLMClient, LLMResponse


class FixtureMissing(Exception):
    """Raised when a replay fixture is missing."""

    def __init__(self, key: str, hint: str) -> None:
        self.key = key
        self.hint = hint
        super().__init__(f"Fixture missing for key '{key}': {hint}")


class RecordReplayClient:
    """Client that records or replays LLM calls to/from fixtures.

    Args:
        inner: The underlying LLMClient to delegate to in record/live mode.
        mode: One of "live", "record", or "replay".
        fixtures_dir: Directory where fixtures are stored/loaded.
    """

    def __init__(
        self,
        inner: LLMClient | None,
        mode: str,
        fixtures_dir: Path,
    ) -> None:
        if mode not in ("live", "record", "replay"):
            raise ValueError(f"Invalid mode: {mode}. Must be 'live', 'record', or 'replay'")
        self._inner = inner
        self._mode = mode
        self._fixtures_dir = Path(fixtures_dir)
        self._fixtures_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _make_key(model: str, system: str, user: str) -> str:
        """Generate a deterministic key from the call parameters."""
        return sha256_text(model + system + user)

    def _fixture_path(self, key: str) -> Path:
        """Get the path for a fixture file."""
        return self._fixtures_dir / f"{key}.json"

    async def complete(
        self,
        *,
        system: str,
        user: str,
        model: str,
        max_tokens: int = 16000,
        thinking: bool = False,
    ) -> LLMResponse:
        key = self._make_key(model, system, user)
        fixture_path = self._fixture_path(key)

        if self._mode == "replay":
            if not fixture_path.exists():
                raise FixtureMissing(
                    key,
                    f"Run with --mode record to generate fixtures in {self._fixtures_dir}",
                )
            data = json.loads(fixture_path.read_text())
            return LLMResponse(**data)

        if self._mode == "record":
            if self._inner is None:
                raise ValueError("Inner client required for record mode")
            response = await self._inner.complete(
                system=system, user=user, model=model, max_tokens=max_tokens, thinking=thinking
            )
            # Save fixture
            fixture_data = {
                "text": response.text,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "cost_usd": response.cost_usd,
            }
            fixture_path.write_text(json.dumps(fixture_data, sort_keys=True))
            return response

        # live mode - passthrough
        if self._inner is None:
            raise ValueError("Inner client required for live mode")
        return await self._inner.complete(
            system=system, user=user, model=model, max_tokens=max_tokens, thinking=thinking
        )
