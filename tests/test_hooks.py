import json
import subprocess
from pathlib import Path


def test_block_dangerous_rm_rf():
    """Test that rm -rf commands are blocked with exit code 2."""
    result = subprocess.run(
        [".claude/hooks/block_dangerous.sh"],
        input=json.dumps({"tool_input": {"command": "rm -rf /"}}),
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2


def test_block_dangerous_git_push_force():
    """Test that git push --force is blocked with exit code 2."""
    result = subprocess.run(
        [".claude/hooks/block_dangerous.sh"],
        input=json.dumps({"tool_input": {"command": "git push --force"}}),
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2


def test_block_dangerous_cat_env():
    """Test that cat .env is blocked with exit code 2."""
    result = subprocess.run(
        [".claude/hooks/block_dangerous.sh"],
        input=json.dumps({"tool_input": {"command": "cat .env"}}),
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2


def test_allow_pytest():
    """Test that pytest -q is allowed with exit code 0."""
    result = subprocess.run(
        [".claude/hooks/block_dangerous.sh"],
        input=json.dumps({"tool_input": {"command": "pytest -q"}}),
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0


def test_settings_json_valid():
    """Test that settings.json parses as valid JSON and has required keys."""
    settings_path = Path(".claude/settings.json")
    content = settings_path.read_text()
    data = json.loads(content)
    assert "permissions" in data
    assert "hooks" in data
    assert "allow" in data["permissions"]
    assert "deny" in data["permissions"]
    assert "PreToolUse" in data["hooks"]
    assert "PostToolUse" in data["hooks"]
