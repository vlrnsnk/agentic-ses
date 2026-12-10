"""Command-line interface for the orchestrator."""

import argparse
import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

from orchestrator.approvals import (
    ApprovalProvider,
    AutoApprove,
    CliApproval,
    FileApproval,
    ReplayApproval,
)
from orchestrator.build_runner import run_tests
from orchestrator.engine import Engine
from orchestrator.llm import AnthropicClient, FakeClient, LLMClient, RecordReplayClient
from orchestrator.metrics import compute_metrics, render_table
from orchestrator.models import NodeResult
from orchestrator.pipeline import build_pipeline


def _make_skip_build_test_handler() -> callable:
    """Create a test handler that skips the build (for testing)."""

    async def handler(ctx) -> NodeResult:
        return await run_tests(ctx.workdir, skip_build=True)

    return handler


async def _run_pipeline(
    requirement_file: Path,
    run_id: str,
    mode: str,
    approve: str,
    baseline_dir: Path | None,
    skip_build: bool,
    cost_cap: float,
    fixtures_dir: Path,
    workspaces_dir: Path,
) -> int:
    """Run the SDLC pipeline.

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    # Create workdir
    workdir = workspaces_dir / run_id
    workdir.mkdir(parents=True, exist_ok=True)

    # Copy requirement file to workdir/requirement.md
    requirement_content = requirement_file.read_text()
    (workdir / "requirement.md").write_text(requirement_content)

    # Auto-copy clarifications.json if it exists next to the requirement file
    clarifications_src = requirement_file.parent / "clarifications.json"
    if clarifications_src.exists():
        clarifications_content = clarifications_src.read_text()
        (workdir / "clarifications.json").write_text(clarifications_content)
        sys.stdout.write(f"using clarifications: {clarifications_src}\n")

    # Copy baseline into workspace if given
    if baseline_dir and baseline_dir.exists():
        for item in baseline_dir.iterdir():
            if item.is_file():
                shutil.copy2(item, workdir / item.name)
            else:
                shutil.copytree(item, workdir / item.name, dirs_exist_ok=True)

    # Determine if brownfield (has baseline)
    brownfield = baseline_dir is not None and baseline_dir.exists()

    # Create approval provider
    approvals: ApprovalProvider
    if approve == "auto":
        approvals = AutoApprove()
    elif approve == "cli":
        approvals = CliApproval()
    elif approve == "file":
        approvals = FileApproval(workdir / "approvals")
    elif approve == "replay":
        approvals = ReplayApproval({})  # Empty decisions - will use defaults
    else:
        approvals = AutoApprove()

    # Create LLM client based on mode
    llm: LLMClient
    if mode == "replay":
        # Use FakeClient with replay mode for testing
        fake_client = FakeClient(responses=[])
        llm = RecordReplayClient(fake_client, mode="replay", fixtures_dir=fixtures_dir)
    elif mode == "record":
        # Use real Anthropic client with recording
        anthropic_client = AnthropicClient()
        llm = RecordReplayClient(anthropic_client, mode="record", fixtures_dir=fixtures_dir)
    elif mode == "live":
        # Use real Anthropic client
        anthropic_client = AnthropicClient()
        llm = RecordReplayClient(anthropic_client, mode="live", fixtures_dir=fixtures_dir)
    else:
        # Default to fake for unknown modes
        fake_client = FakeClient(responses=[])
        llm = RecordReplayClient(fake_client, mode="live", fixtures_dir=fixtures_dir)

    # Build pipeline
    specs, handlers = build_pipeline(brownfield=brownfield, llm=llm, skip_build=skip_build)
    if skip_build:
        # Override tests handler to skip build
        test_handler = _make_skip_build_test_handler()
        handlers["tests"] = test_handler

    # Create and run engine
    engine = Engine(
        specs=specs,
        handlers=handlers,
        workdir=workdir,
        run_id=run_id,
        approvals=approvals,
        llm=llm,
        cost_cap_usd=cost_cap,
    )

    # Write changes.diff for brownfield runs on any terminal state
    def _write_diff_if_brownfield():
        if baseline_dir and baseline_dir.exists():
            _write_changes_diff(workdir)

    try:
        await engine.run()
    except Exception as e:
        sys.stderr.write(f"Pipeline error: {e}\n")
        _write_diff_if_brownfield()
        return 1

    # Print metrics
    audit_path = workdir / "audit.jsonl"
    if audit_path.exists():
        metrics = compute_metrics(audit_path)
        table = render_table(metrics)
        sys.stdout.write("\n" + table + "\n")

    # Write changes.diff for brownfield runs on any terminal state
    _write_diff_if_brownfield()

    # Check if safe-stop was triggered
    if engine._state.safe_stop:
        sys.stderr.write(f"\nSafe-stop triggered: {engine._state.safe_stop}\n")
        return 2

    # Check if any node failed
    for node_id, node_state in engine._state.nodes.items():
        if node_state.status.name == "FAILED":
            sys.stderr.write(f"\nNode {node_id} failed\n")
            return 3

    # Check if paused
    if engine._state.paused:
        sys.stderr.write(f"\nPipeline paused: {engine._state.paused}\n")
        return 4

    return 0


def _write_changes_diff(workdir: Path) -> None:
    """Write changes.diff as git diff from initial commit to HEAD, excluding logs/."""
    try:
        # Get the initial commit hash (first commit)
        result = subprocess.run(
            ["git", "rev-list", "--max-parents=0", "HEAD"],
            cwd=workdir,
            check=True,
            capture_output=True,
            text=True,
        )
        initial_commit = result.stdout.strip()
        if not initial_commit:
            return

        # Get git diff from initial commit to HEAD, excluding logs/
        result = subprocess.run(
            ["git", "diff", initial_commit, "HEAD", "--", ":(exclude)logs/"],
            cwd=workdir,
            check=True,
            capture_output=True,
            text=True,
        )
        diff_content = result.stdout

        # Write changes.diff
        diff_path = workdir / "changes.diff"
        diff_path.write_text(diff_content)
    except Exception:
        # Silently ignore if git diff fails (e.g., no commits, not a git repo)
        pass


def _metrics_command(run_id: str, workspaces_dir: Path) -> int:
    """Print metrics for a run.

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    workdir = workspaces_dir / run_id
    audit_path = workdir / "audit.jsonl"

    if not audit_path.exists():
        sys.stderr.write(f"No audit log found for run {run_id}\n")
        return 1

    metrics = compute_metrics(audit_path)
    table = render_table(metrics)
    sys.stdout.write(table + "\n")
    return 0


def main() -> int:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="orchestrator",
        description="Agentic SDLC Orchestrator",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # run command
    run_parser = subparsers.add_parser("run", help="Run the SDLC pipeline")
    run_parser.add_argument(
        "--requirement",
        type=Path,
        required=True,
        help="Path to the requirement file",
    )
    run_parser.add_argument(
        "--run-id",
        type=str,
        required=True,
        help="Unique run identifier",
    )
    run_parser.add_argument(
        "--mode",
        choices=["live", "record", "replay"],
        default="live",
        help="LLM mode (default: live)",
    )
    run_parser.add_argument(
        "--approve",
        choices=["auto", "cli", "file", "replay"],
        default="auto",
        help="Approval mode (default: auto)",
    )
    run_parser.add_argument(
        "--baseline",
        type=Path,
        help="Baseline directory for brownfield projects",
    )
    run_parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip the build step (use placeholder test results)",
    )
    run_parser.add_argument(
        "--cost-cap",
        type=float,
        default=3.0,
        help="Maximum cost in USD (default: 3.0)",
    )
    run_parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path("fixtures"),
        help="Directory for LLM fixtures (default: fixtures)",
    )
    run_parser.add_argument(
        "--workspaces-dir",
        type=Path,
        default=Path("workspaces"),
        help="Directory for run workspaces (default: workspaces)",
    )

    # metrics command
    metrics_parser = subparsers.add_parser("metrics", help="Show metrics for a run")
    metrics_parser.add_argument(
        "run_id",
        type=str,
        help="Run ID to show metrics for",
    )
    metrics_parser.add_argument(
        "--workspaces-dir",
        type=Path,
        default=Path("workspaces"),
        help="Directory for run workspaces (default: workspaces)",
    )

    args = parser.parse_args()

    if args.command == "run":
        return asyncio.run(
            _run_pipeline(
                requirement_file=args.requirement,
                run_id=args.run_id,
                mode=args.mode,
                approve=args.approve,
                baseline_dir=args.baseline,
                skip_build=args.skip_build,
                cost_cap=args.cost_cap,
                fixtures_dir=args.fixtures_dir,
                workspaces_dir=args.workspaces_dir,
            )
        )
    elif args.command == "metrics":
        return _metrics_command(args.run_id, args.workspaces_dir)

    return 1


if __name__ == "__main__":
    sys.exit(main())
