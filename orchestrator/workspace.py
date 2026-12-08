"""Workspace stub for testing - minimal implementation."""

from pathlib import Path
from typing import Any

from orchestrator.models import Artifact


class PolicyError(Exception):
    """Raised when policy check fails."""

    def __init__(self, violation: Any):
        self.violation = violation
        super().__init__(str(violation))


class Workspace:
    """Minimal workspace stub for gate testing."""

    def __init__(self, root: Path):
        self.root = root

    def init(self) -> None:
        """Initialize git repo (stub)."""
        (self.root / ".git").mkdir(exist_ok=True)

    def write(self, rel_path: str, content: str) -> Artifact:
        """Write file (stub)."""
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        import hashlib

        sha = hashlib.sha256(content.encode()).hexdigest()
        return Artifact(path=rel_path, sha256=sha, produced_by="stub")

    def checkpoint(self, label: str) -> str:
        """Create checkpoint (stub)."""
        return "stub-sha"

    def rollback(self, sha: str) -> None:
        """Rollback to checkpoint (stub)."""
        pass
