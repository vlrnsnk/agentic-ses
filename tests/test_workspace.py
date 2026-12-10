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

        # Check .gitignore exists and contains logs/ and target/
        gitignore = root / ".gitignore"
        assert gitignore.exists()
        gitignore_content = gitignore.read_text()
        assert "logs/" in gitignore_content
        assert "target/" in gitignore_content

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


def test_rollback_preserves_gitignored_logs():
    """Test that files in gitignored logs/ directory survive rollback.

    The .gitignore contains 'logs/' so git clean -fd does not remove them.
    Normal untracked files created AFTER checkpoint should be removed by rollback.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        ws = Workspace(root)
        ws.init()

        # Write an initial file to have something to checkpoint
        ws.write("initial.txt", "initial")
        sha = ws.checkpoint("initial")

        # Write a file to logs/ directory (gitignored) AFTER checkpoint
        logs_dir = root / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        (logs_dir / "build.log").write_text("build output")

        # Write a normal untracked file AFTER checkpoint
        (root / "normal_file.txt").write_text("normal content")

        # Write a tracked file via ws.write AFTER checkpoint
        ws.write("new_file.txt", "new content")

        # Write another logs file AFTER checkpoint
        (logs_dir / "another.log").write_text("more build output")

        # Verify files exist before rollback
        assert (root / "normal_file.txt").exists()
        assert (logs_dir / "build.log").exists()
        assert (logs_dir / "another.log").exists()
        assert (root / "new_file.txt").exists()

        # Rollback to checkpoint
        ws.rollback(sha)

        # normal_file.txt was untracked and not ignored, created after checkpoint -> should be gone
        assert not (root / "normal_file.txt").exists(), (
            "Normal untracked file created after checkpoint should be removed by rollback"
        )

        # new_file.txt was tracked after checkpoint -> should be gone
        assert not (root / "new_file.txt").exists(), (
            "Tracked file created after checkpoint should be removed by rollback"
        )

        # initial.txt should still exist (from checkpoint)
        assert (root / "initial.txt").exists()

        # Files in logs/ should survive because they're gitignored
        assert (logs_dir / "build.log").exists(), "logs/ file should survive rollback"
        assert (logs_dir / "another.log").exists(), (
            "logs/ file created after checkpoint should survive rollback"
        )
        assert (logs_dir / "build.log").read_text() == "build output"
        assert (logs_dir / "another.log").read_text() == "more build output"

        # Verify .gitignore exists and contains logs/ and target/
        gitignore = root / ".gitignore"
        assert gitignore.exists()
        gitignore_content = gitignore.read_text()
        assert "logs/" in gitignore_content
        assert "target/" in gitignore_content
