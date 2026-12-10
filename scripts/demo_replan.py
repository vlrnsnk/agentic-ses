#!/usr/bin/env python3
"""Re-plan demonstration script.

Runs a diamond-shaped pipeline to completion, modifies design output,
runs again, and verifies only downstream nodes re-ran.
Writes audit log, metrics, and README to runs/replan/.
"""

import asyncio
import shutil
from pathlib import Path

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.metrics import compute_metrics, render_table
from orchestrator.models import NodeResult, NodeSpec, Status

ALL_NODES = [
    "requirements",
    "design",
    "implement",
    "test_plan",
    "docs",
    "tests",
    "security",
]

DOWNSTREAM_OF_DESIGN = [
    "implement",
    "test_plan",
    "docs",
    "tests",
    "security",
]


def make_diamond_specs() -> list[NodeSpec]:
    """Create a diamond graph."""
    return [
        NodeSpec(id="requirements", depends_on=[], entry_gates=[], exit_gates=[]),
        NodeSpec(id="design", depends_on=["requirements"], entry_gates=[], exit_gates=[]),
        NodeSpec(id="implement", depends_on=["design"], entry_gates=[], exit_gates=[]),
        NodeSpec(id="test_plan", depends_on=["design"], entry_gates=[], exit_gates=[]),
        NodeSpec(id="docs", depends_on=["design"], entry_gates=[], exit_gates=[]),
        NodeSpec(
            id="tests",
            depends_on=["implement", "test_plan"],
            entry_gates=[],
            exit_gates=[],
        ),
        NodeSpec(
            id="security",
            depends_on=["implement", "tests", "docs"],
            entry_gates=[],
            exit_gates=[],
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
        "design": "openapi.yaml content",
        "implement": "implement content",
        "test_plan": "test plan content",
        "docs": "docs content",
        "tests": "tests content",
        "security": "security content",
    }
    for node_id, content in node_contents.items():
        handlers[node_id] = make_handler(node_id, content)
    return handlers


async def run_demo() -> dict:
    """Run the replan demonstration."""
    # Setup run directory
    repo_root = Path(__file__).parent.parent
    run_dir = repo_root / "runs" / "replan"
    run_dir.mkdir(parents=True, exist_ok=True)

    # Clean any previous run
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    specs = make_diamond_specs()
    call_counts: dict[str, int] = {}

    # ============================================================
    # FIRST RUN - Complete pipeline
    # ============================================================
    print("=== FIRST RUN ===")  # noqa: T201
    handlers1 = make_handlers(call_counts)
    engine1 = Engine(
        specs=specs,
        handlers=handlers1,
        workdir=run_dir,
        run_id="demo-replan",
        approvals=None,
    )

    final_state1 = await engine1.run()

    # Verify all nodes DONE
    for node_id in ALL_NODES:
        assert final_state1.nodes[node_id].status == Status.DONE, (
            f"{node_id} not DONE after first run"
        )

    first_run_counts = dict(call_counts)
    print(f"First run call counts: {first_run_counts}")  # noqa: T201

    # ============================================================
    # MODIFY DESIGN OUTPUT
    # ============================================================
    print("\n=== MODIFYING DESIGN OUTPUT ===")  # noqa: T201
    design_output = run_dir / "design_output.txt"
    design_output.write_text("MODIFIED openapi.yaml content\n")
    print(f"Modified {design_output}")  # noqa: T201

    # ============================================================
    # SECOND RUN - Replan should trigger
    # ============================================================
    print("\n=== SECOND RUN (after design change) ===")  # noqa: T201
    handlers2 = make_handlers(call_counts)
    engine2 = Engine(
        specs=specs,
        handlers=handlers2,
        workdir=run_dir,
        run_id="demo-replan",  # Same run_id to load existing state
        approvals=None,
    )

    final_state2 = await engine2.run()

    # Verify all nodes DONE
    for node_id in ALL_NODES:
        assert final_state2.nodes[node_id].status == Status.DONE, (
            f"{node_id} not DONE after second run"
        )

    print(f"Second run call counts: {call_counts}")  # noqa: T201

    # ============================================================
    # VERIFY REPLAN BEHAVIOR
    # ============================================================
    print("\n=== VERIFICATION ===")  # noqa: T201

    # Requirements should NOT re-run
    assert call_counts["requirements"] == first_run_counts["requirements"], (
        "requirements should not re-run"
    )
    print("✓ requirements did not re-run")  # noqa: T201

    # Design's downstream nodes should re-run exactly once more
    # (design itself does NOT re-run - only its transitive dependents)
    for node_id in DOWNSTREAM_OF_DESIGN:
        assert call_counts[node_id] == first_run_counts[node_id] + 1, (
            f"{node_id} should re-run once"
        )
        print(f"✓ {node_id} re-ran")  # noqa: T201

    # Design should NOT re-run (its own output changed, but it's not
    # downstream of itself)
    assert call_counts["design"] == first_run_counts["design"], "design should not re-run"
    print("✓ design did not re-run")  # noqa: T201

    # ============================================================
    # CHECK AUDIT LOG
    # ============================================================
    audit_path = run_dir / "audit.jsonl"
    audit_log = AuditLog(audit_path)
    audit_records = audit_log.read_all()

    # Find replan entries
    replan_entries = [r for r in audit_records if r.get("decision") == "replan"]
    assert len(replan_entries) == 1, f"Expected 1 replan entry, got {len(replan_entries)}"
    replan_detail = replan_entries[0]["detail"]
    print(f"✓ Replan entry found: {replan_detail}")  # noqa: T201

    # Verify audit chain
    assert audit_log.verify(), "Audit chain verification failed"
    print("✓ Audit chain verifies")  # noqa: T201

    # ============================================================
    # COMPUTE METRICS
    # ============================================================
    metrics = compute_metrics(audit_path)
    metrics_table = render_table(metrics)
    print(f"\n=== METRICS ===\n{metrics_table}")  # noqa: T201

    # ============================================================
    # WRITE OUTPUT FILES
    # ============================================================
    # audit.jsonl already exists in run_dir

    # Write metrics.md
    metrics_md = run_dir / "metrics.md"
    metrics_md.write_text(metrics_table + "\n")
    print(f"\n✓ Wrote {metrics_md}")  # noqa: T201

    # Write README.md
    readme_content = (
        "# Re-plan Demonstration\n\n"
        "This directory contains the output of the replan demonstration (Step 5.4).\n\n"
        "## What happened\n\n"
        "1. **First run**: A diamond-shaped pipeline executed to completion:\n"
        "   - `requirements` → `design` → (`implement`, `test_plan`, `docs`) "
        "→ `tests` → `security`\n"
        "   - All 7 nodes completed successfully (DONE status)\n\n"
        "2. **Modification**: The file produced by the `design` node "
        "(`design_output.txt`, representing `design/openapi.yaml`) was modified.\n\n"
        "3. **Second run**: The engine detected the stale design output via "
        "hash comparison:\n"
        "   - The nodes that depend on `design` (`implement`, `test_plan`, "
        "`docs`) and their transitive dependents (`tests`, `security`) were "
        "marked STALE\n"
        "   - The `design` node itself was NOT marked STALE (it only checks its "
        "inputs, not its own output)\n"
        '   - A "replan" audit record was created listing the stale nodes\n'
        "   - Only the stale nodes re-executed; `requirements` and `design` "
        "did NOT re-run\n\n"
        "## Verification Results\n\n"
        "- ✅ Only downstream nodes of `design` re-ran (5 nodes: implement, "
        "test_plan, docs, tests, security)\n"
        "- ✅ `requirements` did not re-run (0 additional calls)\n"
        "- ✅ `design` did not re-run (0 additional calls - its own output "
        "changed but it's not downstream of itself)\n"
        '- ✅ Audit log contains a "replan" decision record listing stale '
        "nodes\n"
        "- ✅ Audit hash chain verifies successfully\n"
        "- ✅ All nodes reached DONE status after second run\n\n"
        "## Files\n\n"
        "- `audit.jsonl` - Complete audit trail with hash chain\n"
        "- `metrics.md` - Reliability metrics table\n"
        "- `state.json` - Final run state\n"
        "- `design_output.txt` - Modified design artifact (showing the change)\n"
        "- Other node output files\n\n"
        "## Metrics\n\n"
    )
    readme_content += metrics_table + "\n"
    readme_md = run_dir / "README.md"
    readme_md.write_text(readme_content)
    print(f"✓ Wrote {readme_md}")  # noqa: T201

    # Copy audit.jsonl to runs/replan/audit.jsonl (already there)
    # The audit.jsonl is already in run_dir

    return {
        "run_dir": str(run_dir),
        "call_counts": call_counts,
        "first_run_counts": first_run_counts,
        "replan_detail": replan_detail,
        "metrics": metrics,
        "audit_verified": True,
    }


def main():
    """Main entry point."""
    result = asyncio.run(run_demo())
    print("\n=== DEMO COMPLETE ===")  # noqa: T201
    print(f"Run directory: {result['run_dir']}")  # noqa: T201
    print(f"Total handler calls: {sum(result['call_counts'].values())}")  # noqa: T201
    print("All assertions passed!")  # noqa: T201


if __name__ == "__main__":
    main()
