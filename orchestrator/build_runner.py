"""Build and test runner for the orchestrator SDLC."""

import json
import subprocess
from pathlib import Path

from orchestrator.models import NodeResult
from orchestrator.policy import check_command


async def run_tests(
    workdir: Path, skip_build: bool, node_id: str = "tests", attempt: int = 1
) -> NodeResult:
    """Run tests in the workspace.

    Args:
        workdir: The workspace directory containing the project.
        skip_build: If True, skip the build and write a skipped report.
        node_id: The node identifier (for log file naming).
        attempt: The attempt number (for log file naming).

    Returns:
        NodeResult with artifacts and summary.
    """
    if skip_build:
        # Write skipped test report
        report = {
            "ok": True,
            "skipped": True,
            "note": "build skipped",
            "test_file_count": 0,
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

    # Validate pom.xml has spring-boot-starter-test
    pom_path = workdir / "pom.xml"
    if not pom_path.exists():
        report = {
            "ok": False,
            "skipped": False,
            "error": "pom.xml not found",
            "test_file_count": 0,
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
            summary="Test runner error: pom.xml not found",
        )

    pom_content = pom_path.read_text(encoding="utf-8")
    if "spring-boot-starter-test" not in pom_content:
        report = {
            "ok": False,
            "skipped": False,
            "error": "pom.xml missing required dependency: spring-boot-starter-test",
            "test_file_count": 0,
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
            summary="Test runner error: pom.xml missing spring-boot-starter-test",
        )

    # Count test files
    test_file_count = _count_test_files(workdir)

    # Verify command is allowed
    cmd = ["mvn", "-q", "test"]
    cmd_str = " ".join(cmd)
    violation = check_command(cmd_str)
    if violation:
        report = {
            "ok": False,
            "skipped": False,
            "error": f"Command blocked by policy: {violation.detail}",
            "test_file_count": test_file_count,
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

    # Ensure logs directory exists
    logs_dir = workdir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    # Run mvn test
    try:
        result = subprocess.run(
            cmd,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=300,  # 5 minute timeout
        )

        # Write test output to logs/<node_id>-attempt-<attempt>.txt
        output_filename = f"{node_id}-attempt-{attempt}.txt"
        output_path = logs_dir / output_filename
        output_content = f"STDOUT:\n{result.stdout}\n\nSTDERR:\n{result.stderr}"
        output_path.write_text(output_content)

        # Prepare output excerpt (first 2000 chars) for test report on failure
        output_excerpt = output_content[:2000] if result.returncode != 0 else ""

        # Write test report
        ok = result.returncode == 0
        report = {
            "ok": ok,
            "skipped": False,
            "test_file_count": test_file_count,
        }
        if not ok:
            report["output_excerpt"] = output_excerpt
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
                    "path": output_filename,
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
        output_content = "Test execution timed out after 300 seconds"
        output_filename = f"{node_id}-attempt-{attempt}.txt"
        output_path = logs_dir / output_filename
        output_path.write_text(output_content)

        report = {
            "ok": False,
            "skipped": False,
            "error": "Test execution timed out after 300 seconds",
            "test_file_count": test_file_count,
            "output_excerpt": output_content[:2000],
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                },
                {
                    "path": output_filename,
                    "sha256": _sha256_file(output_path),
                    "produced_by": "tests",
                },
            ],
            tokens=0,
            cost_usd=0.0,
            summary="Test runner timed out",
        )

    except Exception as e:
        # Handle other exceptions (e.g., mvn not found)
        output_content = str(e)
        output_filename = f"{node_id}-attempt-{attempt}.txt"
        output_path = logs_dir / output_filename
        output_path.write_text(output_content)

        report = {
            "ok": False,
            "skipped": False,
            "error": str(e),
            "test_file_count": test_file_count,
            "output_excerpt": output_content[:2000],
        }
        report_path = workdir / "test_report.json"
        report_path.write_text(json.dumps(report, indent=2))

        return NodeResult(
            artifacts=[
                {
                    "path": "test_report.json",
                    "sha256": _sha256_file(report_path),
                    "produced_by": "tests",
                },
                {
                    "path": output_filename,
                    "sha256": _sha256_file(output_path),
                    "produced_by": "tests",
                },
            ],
            tokens=0,
            cost_usd=0.0,
            summary=f"Test runner error: {e}",
        )


def _count_test_files(workdir: Path) -> int:
    """Count Java test files under src/test/java."""
    test_dir = workdir / "src" / "test" / "java"
    if not test_dir.exists():
        return 0
    # Use a set to avoid double-counting files matching both patterns
    test_files = set()
    test_files.update(test_dir.rglob("*Test.java"))
    test_files.update(test_dir.rglob("*Tests.java"))
    return len(test_files)


def _sha256_file(path: Path) -> str:
    """Compute SHA256 hash of a file."""
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
