"""Workspace for the orchestrator - git-backed file operations with policy checks."""

import subprocess
from pathlib import Path

from orchestrator.hashing import sha256_text
from orchestrator.models import Artifact
from orchestrator.policy import (
    PolicyViolation,
    check_path,
    scan_network,
    scan_secrets,
)


class PolicyError(Exception):
    """Raised when policy check fails."""

    def __init__(self, violation: PolicyViolation):
        self.violation = violation
        super().__init__(str(violation))


class Workspace:
    """Git-backed workspace with policy-checked file operations."""

    def __init__(self, root: Path):
        self.root = root

    def init(self) -> None:
        """Initialize git repo with initial commit and local user config."""
        # Initialize git repository
        subprocess.run(
            ["git", "init"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        # Set local user config
        subprocess.run(
            ["git", "config", "user.name", "orchestrator"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "orchestrator@local"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        # Create .gitignore with logs/ and target/ directories (build outputs)
        gitignore_path = self.root / ".gitignore"
        gitignore_path.write_text("logs/\ntarget/\n")
        # Create initial commit with all existing files (including baseline if copied before init)
        subprocess.run(
            ["git", "add", "-A"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "Initial commit"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )

    def write(self, rel_path: str, content: str) -> Artifact:
        """Write file with policy checks. Returns Artifact with sha256."""
        # Check path policy
        violation = check_path(rel_path, self.root)
        if violation:
            raise PolicyError(violation)

        # Check content for secrets
        violation = scan_secrets(content)
        if violation:
            raise PolicyError(violation)

        # Check content for network usage
        violation = scan_network(content)
        if violation:
            raise PolicyError(violation)

        # Write the file
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

        # Compute SHA256
        sha = sha256_text(content)
        return Artifact(path=rel_path, sha256=sha, produced_by="")

    def checkpoint(self, label: str) -> str:
        """Create checkpoint (git commit), return commit SHA."""
        # Add all changes
        subprocess.run(
            ["git", "add", "-A"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        # Commit with label
        subprocess.run(
            ["git", "commit", "-m", f"Checkpoint: {label}"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        # Get the commit SHA
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def rollback(self, sha: str) -> None:
        """Rollback to checkpoint (git reset --hard + git clean -fd)."""
        subprocess.run(
            ["git", "reset", "--hard", sha],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "clean", "-fd"],
            cwd=self.root,
            check=True,
            capture_output=True,
        )
