"""Approval providers for human-in-the-loop checkpoints."""

import json
from pathlib import Path
from typing import Protocol


class ApprovalProvider(Protocol):
    """Protocol for approval providers."""

    def request(self, node_id: str, summary: str) -> bool:
        """Request approval for a node.

        Args:
            node_id: The ID of the node requiring approval.
            summary: A summary of what the node did.

        Returns:
            True if approved, False otherwise.
        """
        ...


class AutoApprove:
    """Approval provider that always approves."""

    def request(self, node_id: str, summary: str) -> bool:
        return True


class CliApproval:
    """Approval provider that prompts the user via stdin."""

    def __init__(self, input_func: callable = input):
        """Initialize with an optional input function for testing."""
        self._input_func = input_func

    def request(self, node_id: str, summary: str) -> bool:
        prompt = f"Approve node '{node_id}'? {summary} [y/N]: "
        response = self._input_func(prompt).strip().lower()
        return response == "y"


class FileApproval:
    """Approval provider that reads decisions from JSON files."""

    def __init__(self, dir: Path):
        """Initialize with the directory containing approval files."""
        self._dir = dir

    def request(self, node_id: str, summary: str) -> bool:
        approval_file = self._dir / f"{node_id}.json"
        if not approval_file.exists():
            return False
        try:
            with approval_file.open() as f:
                data = json.load(f)
            return bool(data.get("approved", False))
        except (json.JSONDecodeError, OSError):
            return False


class ReplayApproval:
    """Approval provider that replays pre-recorded decisions."""

    def __init__(self, decisions: dict[str, bool]):
        """Initialize with a dict of node_id -> approval decisions."""
        self._decisions = decisions

    def request(self, node_id: str, summary: str) -> bool:
        return self._decisions.get(node_id, False)
