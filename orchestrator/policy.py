"""Policy guardrails for the orchestrator."""

import re
from pathlib import Path

from pydantic import BaseModel


class PolicyViolation(BaseModel):
    """A policy violation with the rule that was broken and details."""

    rule: str
    detail: str


def check_path(rel_path: str, workdir: Path) -> PolicyViolation | None:
    """Check if a relative path is allowed.

    Blocks:
    - Absolute paths
    - Paths containing ".." (directory traversal)
    - Paths under .git/
    - Paths named .env or starting with .env

    Args:
        rel_path: The relative path to check
        workdir: The workspace root directory

    Returns:
        PolicyViolation if the path is not allowed, None otherwise
    """
    # Check for absolute path
    if Path(rel_path).is_absolute():
        return PolicyViolation(
            rule="absolute_path",
            detail=f"Absolute paths are not allowed: {rel_path}",
        )

    # Check for directory traversal
    if ".." in Path(rel_path).parts:
        return PolicyViolation(
            rule="directory_traversal",
            detail=f"Directory traversal not allowed: {rel_path}",
        )

    # Check for .git/
    if rel_path.startswith(".git/") or rel_path == ".git":
        return PolicyViolation(
            rule="git_directory",
            detail=f"Access to .git directory not allowed: {rel_path}",
        )

    # Check for .env files
    if rel_path == ".env" or rel_path.startswith(".env."):
        return PolicyViolation(
            rule="env_file",
            detail=f"Access to .env files not allowed: {rel_path}",
        )

    return None


def scan_secrets(text: str) -> PolicyViolation | None:
    """Scan text for potential secrets.

    Detects:
    - AWS access keys: AKIA followed by 16 alphanumeric chars
    - Anthropic API keys: sk-ant-...
    - Password assignments: password = 'abc123' (or with double quotes)

    Args:
        text: The text to scan

    Returns:
        PolicyViolation if a secret is found, None otherwise
    """
    # AWS access key pattern: AKIA + 16 alphanumeric
    aws_pattern = r"AKIA[0-9A-Z]{16}"
    if re.search(aws_pattern, text):
        return PolicyViolation(
            rule="aws_access_key",
            detail="AWS access key detected in content",
        )

    # Anthropic API key pattern: sk-ant-...
    anthropic_pattern = r"sk-ant-[a-zA-Z0-9\-_]+"
    if re.search(anthropic_pattern, text):
        return PolicyViolation(
            rule="anthropic_api_key",
            detail="Anthropic API key detected in content",
        )

    # Password assignment pattern
    password_pattern = r'password\s*=\s*["\'][^"\']+["\']'
    if re.search(password_pattern, text, re.IGNORECASE):
        return PolicyViolation(
            rule="password_assignment",
            detail="Password assignment detected in content",
        )

    return None


def check_command(cmd: str) -> PolicyViolation | None:
    """Check if a command is allowed.

    Blocks (denylist):
    - rm -rf
    - git push --force or git push -f
    - curl piped to sh or bash
    - sudo

    Args:
        cmd: The command to check

    Returns:
        PolicyViolation if the command is not allowed, None otherwise
    """
    # rm -rf
    if re.search(r"rm\s+-rf\b", cmd):
        return PolicyViolation(
            rule="rm_rf",
            detail="Command 'rm -rf' is not allowed",
        )

    # git push --force or git push -f (with optional remote/ref args in between)
    if re.search(r"git\s+push\s+(?:.*\s)?(--force|-f)(?:\s|$)", cmd):
        return PolicyViolation(
            rule="git_push_force",
            detail="Force push is not allowed",
        )

    # curl piped to sh or bash
    if re.search(r"curl\s+.*\|\s*(sh|bash)\b", cmd):
        return PolicyViolation(
            rule="curl_pipe_shell",
            detail="Piping curl to shell is not allowed",
        )

    # sudo
    if re.search(r"\bsudo\b", cmd):
        return PolicyViolation(
            rule="sudo",
            detail="sudo is not allowed",
        )

    return None


def scan_network(text: str) -> PolicyViolation | None:
    """Scan text for network-related imports/usage in generated code.

    Flags:
    - Python: import requests, urllib, http.client
    - Java: java.net.http, new Socket(
    - JavaScript/Go: fetch(, http.Get(
    - General: socket( (for C-style socket calls)

    Args:
        text: The text to scan

    Returns:
        PolicyViolation if network usage is detected, None otherwise
    """
    # Python patterns
    python_patterns = [
        r"\bimport\s+requests\b",
        r"\bfrom\s+requests\s+import\b",
        r"\bimport\s+urllib\b",
        r"\bfrom\s+urllib\s+import\b",
        r"\bimport\s+http\.client\b",
        r"\bfrom\s+http\.client\s+import\b",
    ]

    # Java patterns
    java_patterns = [
        r"\bjava\.net\.http\b",
        r"\bnew\s+Socket\s*\(",
    ]

    # JavaScript/Go/General patterns
    other_patterns = [
        r"\bfetch\s*\(",
        r"\bhttp\.Get\s*\(",
        r"\bsocket\s*\(",
    ]

    all_patterns = python_patterns + java_patterns + other_patterns

    for pattern in all_patterns:
        if re.search(pattern, text):
            return PolicyViolation(
                rule="network_usage",
                detail=f"Network usage detected in generated code: {pattern}",
            )

    return None


def check_cost(spent: float, cap: float) -> PolicyViolation | None:
    """Check if the spent cost exceeds the cap.

    Args:
        spent: The amount spent so far
        cap: The maximum allowed cost

    Returns:
        PolicyViolation if spent exceeds cap, None otherwise
    """
    if spent > cap:
        return PolicyViolation(
            rule="cost_cap_exceeded",
            detail=f"Cost cap exceeded: spent ${spent:.4f}, cap ${cap:.4f}",
        )
    return None
