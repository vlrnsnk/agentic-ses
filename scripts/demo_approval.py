#!/usr/bin/env python3
"""Human-approval demonstration script.

Runs three approval cases for a release node with requires_approval=True:
(a) No approval file exists: release is rejected, run ends,
    audit has approval_requested and rejected
(b) approvals/release.json {"approved": true}: release approved and DONE,
    audit has approval_requested and approved
(c) approvals/release.json {"approved": false}: rejected, no retry

Writes audit.jsonl, metrics.md, and README.md to runs/approval-demo/<case>/.
"""

import asyncio
import shutil
from pathlib import Path

from orchestrator.approvals import FileApproval
from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.metrics import compute_metrics, render_table
from orchestrator.models import NodeResult, NodeSpec

REPO_ROOT = Path(__file__).parent.parent
OUTPUT_BASE = REPO_ROOT / "runs" / "approval-demo"


def make_release_specs() -> list[NodeSpec]:
    """Create specs with a release node that requires approval."""
    return [
        NodeSpec(id="requirements", depends_on=[], entry_gates=[], exit_gates=[]),
        NodeSpec(id="design", depends_on=["requirements"], entry_gates=[], exit_gates=[]),
        NodeSpec(id="implement", depends_on=["design"], entry_gates=[], exit_gates=[]),
        NodeSpec(id="tests", depends_on=["implement"], entry_gates=[], exit_gates=[]),
        NodeSpec(
            id="release",
            depends_on=["tests"],
            entry_gates=[],
            exit_gates=[],
            requires_approval=True,
        ),
    ]


def make_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create dummy handlers that write small files and track call counts."""

    def make_handler(node_id: str, content: str):
        async def handler(ctx):
            call_counts[node_id] = call_counts.get(node_id, 0) + 1
            artifact = ctx.workspace.write(f"{node_id}_output.txt", content)
            return NodeResult(
                artifacts=[artifact],
                tokens=10,
                cost_usd=0.001,
                summary=f"Executed {node_id}",
            )

        return handler

    handlers = {}
    node_contents = {
        "requirements": "requirements content",
        "design": "design content",
        "implement": "implement content",
        "tests": "tests content",
        "release": "release content",
    }
    for node_id, content in node_contents.items():
        handlers[node_id] = make_handler(node_id, content)
    return handlers


async def run_case(
    case_name: str,
    setup_approvals: callable,
    run_id: str,
) -> dict:
    """Run a single approval case."""
    case_dir = OUTPUT_BASE / case_name
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)

    # Set up approvals directory
    approvals_dir = case_dir / "approvals"
    setup_approvals(approvals_dir)

    specs = make_release_specs()
    call_counts: dict[str, int] = {}
    handlers = make_handlers(call_counts)

    engine = Engine(
        specs=specs,
        handlers=handlers,
        workdir=case_dir,
        run_id=run_id,
        approvals=FileApproval(approvals_dir),
    )

    final_state = await engine.run()

    # Remove .git directory created by Workspace.init() so outputs can be
    # committed cleanly
    git_dir = case_dir / ".git"
    if git_dir.exists():
        shutil.rmtree(git_dir)

    # Verify audit chain
    audit_path = case_dir / "audit.jsonl"
    audit = AuditLog(audit_path)
    audit_verified = audit.verify()

    # Compute metrics
    metrics = compute_metrics(audit_path)
    metrics_table = render_table(metrics)

    # Write metrics.md
    metrics_md = case_dir / "metrics.md"
    metrics_md.write_text(metrics_table + "\n")

    return {
        "case_name": case_name,
        "case_dir": case_dir,
        "final_state": final_state,
        "call_counts": call_counts,
        "audit_verified": audit_verified,
        "metrics": metrics,
        "metrics_table": metrics_table,
    }


def write_readme(case_name: str, case_dir: Path, result: dict):
    """Write README.md for a case."""
    final_state = result["final_state"]
    call_counts = result["call_counts"]
    metrics_table = result["metrics_table"]
    audit_verified = result["audit_verified"]

    release_status = "N/A"
    if hasattr(final_state, "nodes") and "release" in final_state.nodes:
        release_status = final_state.nodes["release"].status.name

    safe_stop = final_state.safe_stop if hasattr(final_state, "safe_stop") else None

    if case_name == "case_a_no_approval_file":
        readme_content = (
            "# Approval Demo - Case A: No Approval File\n\n"
            "This demonstrates the behavior when a node with "
            "`requires_approval=True` has no corresponding approval file.\n\n"
            "## Setup\n\n"
            "- Pipeline: requirements → design → implement → tests → release\n"
            "- Release node has `requires_approval=True`\n"
            "- No `approvals/release.json` file exists\n\n"
            "## Expected Behavior\n\n"
            "1. Pipeline runs through requirements, design, implement, "
            "tests (all DONE)\n"
            "2. Release node runs, passes exit gates, then hits approval "
            "checkpoint\n"
            "3. Audit: 'approval_requested' decision for release\n"
            "4. FileApproval.request('release', summary) looks for "
            "approvals/release.json\n"
            "5. File doesn't exist → returns False\n"
            "6. Audit: 'rejected' decision for release\n"
            "7. Release node status = FAILED\n"
            "8. Pipeline stops (no retry on rejection)\n\n"
            "## Results\n\n"
            f"- Handler call counts: {call_counts}\n"
            f"- Release node status: {release_status}\n"
            f"- safe_stop triggered: {safe_stop is not None}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            "## Audit Decision Sequence (for release)\n\n"
            "Expected: started → approval_requested → rejected\n\n"
            "## Metrics\n\n"
            f"{metrics_table}\n\n"
            "## Files\n\n"
            "- `audit.jsonl` - Complete audit trail with hash chain\n"
            "- `metrics.md` - Reliability metrics table\n"
            "- `state.json` - Final run state\n"
            "- `approvals/` - Empty (no approval file created)\n"
        )
    elif case_name == "case_b_approved_true":
        readme_content = (
            "# Approval Demo - Case B: Approved (approved=true)\n\n"
            "This demonstrates the behavior when a node with "
            "`requires_approval=True` has an approval file with "
            "`approved: true`.\n\n"
            "## Setup\n\n"
            "- Pipeline: requirements → design → implement → tests → release\n"
            "- Release node has `requires_approval=True`\n"
            '- `approvals/release.json` exists with `{"approved": true}`\n\n'
            "## Expected Behavior\n\n"
            "1. Pipeline runs through requirements, design, implement, "
            "tests (all DONE)\n"
            "2. Release node runs, passes exit gates, then hits approval "
            "checkpoint\n"
            "3. Audit: 'approval_requested' decision for release\n"
            "4. FileApproval.request('release', summary) reads "
            "approvals/release.json\n"
            "5. File exists with approved=true → returns True\n"
            "6. Audit: 'approved' decision for release\n"
            "7. Release node status = DONE\n"
            "8. Pipeline completes successfully\n\n"
            "## Results\n\n"
            f"- Handler call counts: {call_counts}\n"
            f"- Release node status: {release_status}\n"
            f"- safe_stop triggered: {safe_stop is not None}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            "## Audit Decision Sequence (for release)\n\n"
            "Expected: started → approval_requested → approved → passed\n\n"
            "## Metrics\n\n"
            f"{metrics_table}\n\n"
            "## Files\n\n"
            "- `audit.jsonl` - Complete audit trail with hash chain\n"
            "- `metrics.md` - Reliability metrics table\n"
            "- `state.json` - Final run state\n"
            '- `approvals/release.json` - `{"approved": true}`\n'
        )
    elif case_name == "case_c_approved_false":
        readme_content = (
            "# Approval Demo - Case C: Rejected (approved=false)\n\n"
            "This demonstrates the behavior when a node with "
            "`requires_approval=True` has an approval file with "
            "`approved: false`.\n\n"
            "## Setup\n\n"
            "- Pipeline: requirements → design → implement → tests → release\n"
            "- Release node has `requires_approval=True`\n"
            '- `approvals/release.json` exists with `{"approved": false}`\n\n'
            "## Expected Behavior\n\n"
            "1. Pipeline runs through requirements, design, implement, "
            "tests (all DONE)\n"
            "2. Release node runs, passes exit gates, then hits approval "
            "checkpoint\n"
            "3. Audit: 'approval_requested' decision for release\n"
            "4. FileApproval.request('release', summary) reads "
            "approvals/release.json\n"
            "5. File exists with approved=false → returns False\n"
            "6. Audit: 'rejected' decision for release\n"
            "7. Release node status = FAILED\n"
            "8. Pipeline stops (no retry on rejection)\n\n"
            "## Results\n\n"
            f"- Handler call counts: {call_counts}\n"
            f"- Release node status: {release_status}\n"
            f"- safe_stop triggered: {safe_stop is not None}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            "## Audit Decision Sequence (for release)\n\n"
            "Expected: started → approval_requested → rejected\n\n"
            "## Metrics\n\n"
            f"{metrics_table}\n\n"
            "## Files\n\n"
            "- `audit.jsonl` - Complete audit trail with hash chain\n"
            "- `metrics.md` - Reliability metrics table\n"
            "- `state.json` - Final run state\n"
            '- `approvals/release.json` - `{"approved": false}`\n'
        )
    else:
        readme_content = f"# {case_name}\n\nNo description available.\n"

    readme_md = case_dir / "README.md"
    readme_md.write_text(readme_content)


async def main():
    """Run all three approval cases."""
    OUTPUT_BASE.mkdir(parents=True, exist_ok=True)

    results = []

    # Case A: No approval file exists
    def setup_case_a(approvals_dir: Path):
        approvals_dir.mkdir(parents=True, exist_ok=True)
        # No approval file created

    result_a = await run_case(
        "case_a_no_approval_file",
        setup_case_a,
        "approval-case-a",
    )
    write_readme("case_a_no_approval_file", result_a["case_dir"], result_a)
    results.append(result_a)

    # Case B: approvals/release.json {"approved": true}
    def setup_case_b(approvals_dir: Path):
        approvals_dir.mkdir(parents=True, exist_ok=True)
        (approvals_dir / "release.json").write_text('{"approved": true}\n')

    result_b = await run_case(
        "case_b_approved_true",
        setup_case_b,
        "approval-case-b",
    )
    write_readme("case_b_approved_true", result_b["case_dir"], result_b)
    results.append(result_b)

    # Case C: approvals/release.json {"approved": false}
    def setup_case_c(approvals_dir: Path):
        approvals_dir.mkdir(parents=True, exist_ok=True)
        (approvals_dir / "release.json").write_text('{"approved": false}\n')

    result_c = await run_case(
        "case_c_approved_false",
        setup_case_c,
        "approval-case-c",
    )
    write_readme("case_c_approved_false", result_c["case_dir"], result_c)
    results.append(result_c)

    # Write summary README at the base directory
    summary_content = (
        "# Human-Approval Demonstration\n\n"
        "This directory contains the output of three approval cases that test "
        "the orchestrator's human-approval checkpoint mechanism using "
        "`FileApproval` provider.\n\n"
        "## Cases\n\n"
        "### Case A: No Approval File (`case_a_no_approval_file/`)\n"
        "- Release node has `requires_approval=True`\n"
        "- No `approvals/release.json` file exists\n"
        "- Expected: approval_requested → rejected, release FAILED, "
        "pipeline stops\n"
        "- Audit sequence: started → approval_requested → rejected\n\n"
        "### Case B: Approved (`case_b_approved_true/`)\n"
        "- Release node has `requires_approval=True`\n"
        '- `approvals/release.json` exists with `{"approved": true}`\n'
        "- Expected: approval_requested → approved → passed, release DONE\n"
        "- Audit sequence: started → approval_requested → approved → passed\n\n"
        "### Case C: Rejected (`case_c_approved_false/`)\n"
        "- Release node has `requires_approval=True`\n"
        '- `approvals/release.json` exists with `{"approved": false}`\n'
        "- Expected: approval_requested → rejected, release FAILED, "
        "pipeline stops\n"
        "- Audit sequence: started → approval_requested → rejected\n\n"
        "## Verification\n\n"
        "Each case directory contains:\n"
        "- `audit.jsonl` - Complete audit trail with hash chain\n"
        "- `metrics.md` - Reliability metrics table\n"
        "- `state.json` - Final run state\n"
        "- `approvals/release.json` - Approval decision file (cases B & C)\n"
        "- `README.md` - Case-specific documentation\n\n"
        "All audit chains should verify successfully (tamper-evident).\n\n"
        "## Metrics Summary\n\n"
    )

    for result in results:
        case_name = result["case_name"]
        metrics = result["metrics"]
        summary_content += (
            f"### {case_name}\n"
            f"- Success Rate: {metrics['success_rate'] * 100:.1f}%\n"
            f"- Retries: {metrics['retries']}\n"
            f"- Rollbacks: {metrics['rollbacks']}\n"
            f"- Safe Stops: {metrics['safe_stops']}\n"
            f"- MTTR: {metrics['mttr_seconds']:.1f}s\n"
            f"- E2E: {metrics['e2e_seconds']:.1f}s\n"
            f"- Total Cost: ${metrics['total_cost_usd']:.4f}\n"
            f"- Total Tokens: {metrics['total_tokens']}\n\n"
        )

    summary_content += (
        "## How --approve file Works\n\n"
        "The `--approve file` CLI option creates a `FileApproval` provider "
        "that reads approval decisions from JSON files in the `approvals/` "
        "directory within the run workspace.\n\n"
        "```python\n"
        'approvals = FileApproval(workdir / "approvals")\n'
        "```\n\n"
        "When a node with `requires_approval=True` reaches its approval "
        "checkpoint, the engine calls:\n\n"
        "```python\n"
        "approved = self._approvals.request(node_id, result.summary)\n"
        "```\n\n"
        "The `FileApproval.request()` method:\n\n"
        "1. Looks for `approvals/<node_id>.json` "
        "(e.g., `approvals/release.json`)\n"
        "2. If file doesn't exist → returns `False` (rejected)\n"
        "3. If file exists → parses JSON and returns "
        '`bool(data.get("approved", False))`\n'
        "4. On JSON decode error or OS error → returns `False`\n\n"
        "## Manual Steps for a Reviewer\n\n"
        "To manually approve or reject a release node in a real run:\n\n"
        "1. **Run the pipeline with `--approve file`**:\n"
        "   ```bash\n"
        "   orchestrator run --requirement requirement.md "
        "--run-id my-release --approve file\n"
        "   ```\n"
        "   The pipeline will execute up to the release node and pause at "
        "the approval checkpoint.\n\n"
        "2. **Review the release artifacts**:\n"
        "   Check the workspace at `workspaces/my-release/` for the release "
        "artifacts.\n\n"
        "3. **Create the approval decision file**:\n"
        "   ```bash\n"
        "   mkdir -p workspaces/my-release/approvals\n"
        "   echo '{\"approved\": true}' > "
        "workspaces/my-release/approvals/release.json\n"
        "   ```\n"
        "   Or to reject:\n"
        "   ```bash\n"
        "   echo '{\"approved\": false}' > "
        "workspaces/my-release/approvals/release.json\n"
        "   ```\n\n"
        "4. **Resume the pipeline**:\n"
        "   Run the same command again (same `--run-id`):\n"
        "   ```bash\n"
        "   orchestrator run --requirement requirement.md "
        "--run-id my-release --approve file\n"
        "   ```\n"
        "   The engine will load the existing state, detect the paused "
        "release node, read the approval file, and either approve "
        "(continue to DONE) or reject (FAILED).\n\n"
        "5. **Verify the audit trail**:\n"
        "   Check `workspaces/my-release/audit.jsonl` for the "
        "`approval_requested` and `approved`/`rejected` decisions with "
        "hash chain integrity.\n\n"
        "## Running the Tests\n\n"
        "The unit tests for these cases are in "
        "`tests/test_demo_approval.py`:\n\n"
        "```bash\n"
        "pytest -q tests/test_demo_approval.py\n"
        "```\n"
    )

    summary_md = OUTPUT_BASE / "README.md"
    summary_md.write_text(summary_content)


if __name__ == "__main__":
    asyncio.run(main())
