"""Run state and lineage tracking."""

import json
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from orchestrator.models import Artifact, Status


class NodeState(BaseModel):
    """State of a single node during execution."""

    status: Status = Status.PENDING
    attempts: int = 0
    inputs: dict[str, str] = Field(default_factory=dict)  # artifact path -> sha used


class RunState(BaseModel):
    """Global run state."""

    run_id: str
    nodes: dict[str, NodeState] = Field(default_factory=dict)
    artifacts: dict[str, Artifact] = Field(default_factory=dict)
    lineage: list[dict[str, Any]] = Field(default_factory=list)
    cost_usd: float = 0.0
    safe_stop: str | None = None
    paused: str | None = None

    def save(self, path: Path) -> None:
        """Save state atomically using tmp + os.replace."""
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to temp file first
        with tempfile.NamedTemporaryFile(
            mode="w", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as tmp:
            tmp.write(self.model_dump_json(indent=2))
            tmp_path = Path(tmp.name)
        try:
            tmp_path.replace(path)
        except Exception:
            # Clean up temp file on failure
            if tmp_path.exists():
                tmp_path.unlink()
            raise

    @staticmethod
    def load(path: Path) -> "RunState":
        """Load state from JSON file."""
        data = json.loads(path.read_text())
        return RunState.model_validate(data)

    def producers_of(self, path: str) -> list[str]:
        """Return nodes that produced the given path."""
        producers = []
        for entry in self.lineage:
            if path in entry.get("produced", []):
                producers.append(entry["node"])
        return producers

    def consumers_of(self, path: str) -> list[str]:
        """Return nodes that consumed the given path."""
        consumers = []
        for entry in self.lineage:
            if path in entry.get("consumed", {}):
                consumers.append(entry["node"])
        return consumers


# For backward compatibility, also export the models directly
__all__ = ["NodeState", "RunState", "Status", "Artifact"]
