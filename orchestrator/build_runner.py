"""Build and test runner for the orchestrator SDLC."""

import json
import subprocess
from pathlib import Path

from orchestrator.models import NodeResult
from orchestrator.policy import check_command


async def run_tests(workdir: Path, skip_build: bool) -> NodeResult:
    """Run tests in the workspace.

    Args:
        workdir: The workspace directory containing the project.
        skip_build: If True, skip the build and write a skipped report.

    Returns:
        NodeResult with artifacts and summary.
    """
    if skip_build:
        # Write skipped test report
        report = {
            "ok": True,
            "skipped": True,
            "note": "build skipped",
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        artifact_path = "test_report.json"
        return NodeResult(
            artifacts=[
                {
                    "path": artifact_path,
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                }
            ],
            tokens=0,
            cost_usd=0.0,
            summary="Test runner skipped (build skipped)",
        )

    # Verify command is allowed
    cmd = ["mvn", "-q", "test"]
    cmd_str = " ".join(cmd)
    violation = check_command(cmd_str)
    if violation:
        report = {
            "ok": False,
            "skipped": False,
            "error": f"Command blocked by policy: {violation.detail}",
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                }
            ],
            tokens=0,
            cost_usd=0.0,
            summary=f"Test runner blocked: {violation.detail}",
        )

    # Run mvn test
    try:
        result = subprocess.run(
            cmd,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout
        )

        # Write test output to file
        output_path = workdir / "test_output.txt"
        output_content = f"STDOUT:\n{result.stdout}\n\nSTDERR:\n{result.stderr}"
        output_path.write_text(output_content)

        # Write test report
        ok = result.returncode == 0
        report = {
            "ok": ok,
            "skipped": False,
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        summary = "Tests passed" if ok else f"Tests failed (exit code {result.returncode})"

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                },
                {
                    "path": "test_output.txt",
                    "sha256": _sha256_file(output_path),
                    "produced_by": "tests",
                },
            ],
            tokens=0,
            cost_usd=0.0,
            summary=summary,
        )

    except subprocess.TimeoutExpired:
        # Handle timeout
        report = {
            "ok": False,
            "skipped": False,
            "error": "Test execution timed out after 300 seconds",
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                }
            ],
            tokens=0,
            cost_usd=0.0,
            summary="Test runner timed out",
        )

    except Exception as e:
        # Handle other exceptions (e.g., mvn not found)
        report = {
            "ok": False,
            "skipped": False,
            "error": str(e),
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                }
            ],
            tokens=0,
            cost_usd=0.0,
            summary=f"Test runner error: {e}",
        )


def _sha256_file(path: Path) -> str:
    """Compute SHA256 hash of a file."""
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
