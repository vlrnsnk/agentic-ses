"""Tests for orchestrator/workspace.py"""

import tempfile
from pathlib import Path

import pytest

from orchestrator.policy import PolicyViolation
from orchestrator.workspace import PolicyError, Workspace


def test_init_creates_git_repo():
    """Test that init creates a git repository with initial commit."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        # Check .git directory exists
        assert (root / ".git").exists()
        assert (root / ".git").is_dir()

        # Check that there's at least one commit
        import subprocess

        result = subprocess.run(
            ["git", "log", "--oneline", "-1"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0
        assert result.stdout.strip() != ""


def test_write_creates_nested_dirs():
    """Test that write creates nested directories."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        artifact = ws.write("src/main/java/com/example/App.java", "public class App {}")

        assert (root / "src/main/java/com/example/App.java").exists()
        assert artifact.path == "src/main/java/com/example/App.java"
        expected_sha = "b03184efeefc5cdbfcb72041236d9248275304ec465fb09402e8a91507c5dea7"
        assert artifact.sha256 == expected_sha  # sha256 of "public class App {}"


def test_write_directory_traversal_raises():
    """Test that writing to a path with directory traversal raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        with pytest.raises(PolicyError) as exc_info:
            ws.write("../outside.txt", "evil")

        assert isinstance(exc_info.value.violation, PolicyViolation)
        assert exc_info.value.violation.rule == "directory_traversal"


def test_write_secret_raises():
    """Test that writing content with a secret raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        # Test AWS access key
        with pytest.raises(PolicyError) as exc_info:
            ws.write("config.txt", "AKIAABCDEFGHIJKLMNOP")

        assert exc_info.value.violation.rule == "aws_access_key"

        # Test Anthropic API key
        with pytest.raises(PolicyError) as exc_info:
            ws.write("config.txt", "sk-ant-abcdef123456")

        assert exc_info.value.violation.rule == "anthropic_api_key"

        # Test password assignment
        with pytest.raises(PolicyError) as exc_info:
            ws.write("config.txt", "password = 'secret123'")

        assert exc_info.value.violation.rule == "password_assignment"


def test_write_network_usage_raises():
    """Test that writing content with network usage raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        # Test Python requests import
        with pytest.raises(PolicyError) as exc_info:
            ws.write("script.py", "import requests\nprint('hello')")

        assert exc_info.value.violation.rule == "network_usage"


def test_checkpoint_returns_sha():
    """Test that checkpoint returns a git commit SHA."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        ws.write("file1.txt", "content1")
        sha1 = ws.checkpoint("first")

        assert len(sha1) == 40  # git SHA is 40 hex chars
        assert all(c in "0123456789abcdef" for c in sha1)

        ws.write("file2.txt", "content2")
        sha2 = ws.checkpoint("second")

        assert sha2 != sha1
        assert len(sha2) == 40


def test_rollback_removes_files():
    """Test that rollback to an earlier checkpoint removes files written after it."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        ws.write("file1.txt", "content1")
        sha1 = ws.checkpoint("first")

        ws.write("file2.txt", "content2")
        ws.write("file3.txt", "content3")

        # Verify files exist
        assert (root / "file2.txt").exists()
        assert (root / "file3.txt").exists()

        # Rollback to first checkpoint
        ws.rollback(sha1)

        # file1 should still exist
        assert (root / "file1.txt").exists()
        # file2 and file3 should be gone
        assert not (root / "file2.txt").exists()
        assert not (root / "file3.txt").exists()


def test_write_returns_artifact_with_correct_sha():
    """Test that write returns an Artifact with the correct SHA256."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        content = "test content"
        artifact = ws.write("test.txt", content)

        assert artifact.path == "test.txt"
        assert artifact.produced_by == ""
        # Verify SHA matches
        import hashlib

        expected_sha = hashlib.sha256(content.encode()).hexdigest()
        assert artifact.sha256 == expected_sha


def test_write_absolute_path_raises():
    """Test that writing to an absolute path raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        with pytest.raises(PolicyError) as exc_info:
            ws.write("/etc/passwd", "evil")

        assert exc_info.value.violation.rule == "absolute_path"


def test_write_env_file_raises():
    """Test that writing to .env file raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        with pytest.raises(PolicyError) as exc_info:
            ws.write(".env", "SECRET=value")

        assert exc_info.value.violation.rule == "env_file"

        with pytest.raises(PolicyError) as exc_info:
            ws.write(".env.local", "SECRET=value")

        assert exc_info.value.violation.rule == "env_file"


def test_write_git_dir_raises():
    """Test that writing to .git directory raises PolicyError."""
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        with pytest.raises(PolicyError) as exc_info:
            ws.write(".git/config", "evil")

        assert exc_info.value.violation.rule == "git_directory"
