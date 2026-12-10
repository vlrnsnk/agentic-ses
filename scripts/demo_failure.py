#!/usr/bin/env python3
"""Failure injection demonstration script (Step 5.5).

Runs three failure injection cases:
1. Mutating node with handler that always fails -> retries x2 -> rollbacks x2 -> safe_stop
2. Policy violation (secret + path traversal) -> immediate safe-stop, no retry
3. Cost cap exceeded -> safe-stop

Writes audit.jsonl, metrics.md, and README.md to runs/failure-injection/<case>/.
"""

import asyncio
import shutil
from pathlib import Path

from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.metrics import compute_metrics, render_table
from orchestrator.models import NodeResult, NodeSpec

REPO_ROOT = Path(__file__).parent.parent
OUTPUT_BASE = REPO_ROOT / "runs" / "failure-injection"


def make_case1_specs() -> list[NodeSpec]:
    """Case 1: Mutating node that always fails."""
    return [
        NodeSpec(
            id="mutating_node",
            depends_on=[],
            entry_gates=[],
            exit_gates=[],
            max_retries=2,
            mutates=True,
        ),
    ]


def make_case1_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create handlers for Case 1."""

    async def failing_handler(ctx):
        call_counts["mutating_node"] = call_counts.get("mutating_node", 0) + 1
        attempt = call_counts["mutating_node"]
        # Write a bad file that should be rolled back
        ctx.workspace.write(f"bad_output_attempt_{attempt}.txt", f"bad content attempt {attempt}")
        # Then raise an exception to simulate failure
        raise ValueError(f"Intentional failure on attempt {attempt}")

    return {"mutating_node": failing_handler}


def make_case2a_specs() -> list[NodeSpec]:
    """Case 2a: Policy violation - AWS secret."""
    return [
        NodeSpec(
            id="policy_node",
            depends_on=[],
            entry_gates=[],
            exit_gates=[],
            max_retries=2,
            mutates=True,
        ),
    ]


def make_case2a_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create handlers for Case 2a."""

    async def secret_handler(ctx):
        call_counts["policy_node"] = call_counts.get("policy_node", 0) + 1
        # Write file with AWS access key - this will raise PolicyError
        artifact = ctx.workspace.write("secret.txt", "AKIAIOSFODNN7EXAMPLE")
        return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

    return {"policy_node": secret_handler}


def make_case2b_specs() -> list[NodeSpec]:
    """Case 2b: Policy violation - path traversal."""
    return [
        NodeSpec(
            id="policy_node",
            depends_on=[],
            entry_gates=[],
            exit_gates=[],
            max_retries=2,
            mutates=True,
        ),
    ]


def make_case2b_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create handlers for Case 2b."""

    async def path_traversal_handler(ctx):
        call_counts["policy_node"] = call_counts.get("policy_node", 0) + 1
        # Try to write to a path with directory traversal - will raise PolicyError
        artifact = ctx.workspace.write("../evil.txt", "malicious content")
        return NodeResult(artifacts=[artifact], tokens=10, cost_usd=0.001)

    return {"policy_node": path_traversal_handler}


def make_case3_specs() -> list[NodeSpec]:
    """Case 3: Cost cap exceeded."""
    return [
        NodeSpec(
            id="expensive_node",
            depends_on=[],
            entry_gates=[],
            exit_gates=[],
            max_retries=2,
            mutates=False,
        ),
    ]


def make_case3_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create handlers for Case 3."""

    async def expensive_handler(ctx):
        call_counts["expensive_node"] = call_counts.get("expensive_node", 0) + 1
        artifact = ctx.workspace.write("expensive.txt", "content")
        # Return high cost that exceeds cap
        return NodeResult(
            artifacts=[artifact],
            tokens=100,
            cost_usd=2.0,  # Exceeds cap of 1.0
            summary="Expensive operation",
        )

    return {"expensive_node": expensive_handler}


def make_case4_specs() -> list[NodeSpec]:
    """Case 4: Non-retryable LLM API error (4xx except 429)."""
    return [
        NodeSpec(
            id="llm_node",
            depends_on=[],
            entry_gates=[],
            exit_gates=[],
            max_retries=2,
            mutates=True,
        ),
    ]


def make_case4_handlers(call_counts: dict[str, int]) -> dict[str, callable]:
    """Create handlers for Case 4: Non-retryable error."""

    from orchestrator.llm.anthropic_client import NonRetryableLLMError

    async def non_retryable_handler(ctx):
        call_counts["llm_node"] = call_counts.get("llm_node", 0) + 1
        # Write a file that should be rolled back
        ctx.workspace.write("output.txt", f"content attempt {call_counts['llm_node']}")
        # Raise a non-retryable error (simulating 400 Bad Request)
        raise NonRetryableLLMError("Invalid request: model not found", 404)

    return {"llm_node": non_retryable_handler}


async def run_case(
    case_name: str,
    make_specs: callable,
    make_handlers: callable,
    run_id: str,
    cost_cap: float = 3.0,
) -> dict:
    """Run a single failure injection case."""
    print(f"\n{'=' * 60}")  # noqa: T201
    print(f"Running {case_name}...")  # noqa: T201
    print(f"{'=' * 60}")  # noqa: T201

    case_dir = OUTPUT_BASE / case_name
    if case_dir.exists():
        shutil.rmtree(case_dir)
    case_dir.mkdir(parents=True)

    specs = make_specs()
    call_counts: dict[str, int] = {}
    handlers = make_handlers(call_counts)

    engine = Engine(
        specs=specs,
        handlers=handlers,
        workdir=case_dir,
        run_id=run_id,
        approvals=None,
        cost_cap_usd=cost_cap,
    )

    final_state = await engine.run()

    # Remove .git directory created by Workspace.init() so outputs can be committed cleanly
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

    print(f"  Final state: safe_stop={final_state.safe_stop is not None}")  # noqa: T201
    print(f"  Call counts: {call_counts}")  # noqa: T201
    print(f"  Audit verified: {audit_verified}")  # noqa: T201
    print(f"  Metrics:\n{metrics_table}")  # noqa: T201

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

    # Compute node status for each case
    if case_name == "case1_mutating_always_fails":
        node_id = "mutating_node"
        node_status = (
            final_state.nodes.get(node_id, {}).status if hasattr(final_state, "nodes") else "N/A"
        )
        readme_content = (
            f"# Failure Injection - Case 1: Mutating Node Always Fails\n\n"
            f"This demonstrates a mutating node (max_retries=2) whose handler "
            f"writes a bad file and then raises an exception on every attempt.\n\n"
            f"## Expected Behavior\n\n"
            f"1. Handler runs (attempt 1) -> writes bad file -> raises exception\n"
            f"2. Rollback to checkpoint (bad file removed)\n"
            f"3. Audit: 'rollback' decision\n"
            f"4. Retry (attempt 2) -> writes bad file -> raises exception\n"
            f"5. Rollback to checkpoint (bad file removed)\n"
            f"6. Audit: 'rollback' decision\n"
            f"7. Retry (attempt 3) -> writes bad file -> raises exception\n"
            f"8. Rollback to checkpoint (bad file removed)\n"
            f"9. Audit: 'rollback' decision\n"
            f"10. Retries exhausted (max_retries=2)\n"
            f"11. Audit: 'safe_stop' decision\n"
            f"12. safe_stop.json written with reason\n\n"
            f"## Results\n\n"
            f"- Handler call count: {call_counts}\n"
            f"- Node status: {node_status}\n"
            f"- safe_stop triggered: {final_state.safe_stop is not None}\n"
            f"- safe_stop reason: {final_state.safe_stop}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            f"## Audit Decision Sequence (for mutating_node)\n\n"
            f"Expected: rollback → retry → rollback → retry → rollback → retry → safe_stop\n\n"
            f"## Metrics\n\n"
            f"{metrics_table}\n\n"
            f"## Files\n\n"
            f"- `audit.jsonl` - Complete audit trail with hash chain\n"
            f"- `metrics.md` - Reliability metrics table\n"
            f"- `state.json` - Final run state\n"
            f"- `safe_stop.json` - Safe stop details\n"
        )
    elif case_name == "case2a_policy_secret":
        node_id = "policy_node"
        node_status = (
            final_state.nodes.get(node_id, {}).status if hasattr(final_state, "nodes") else "N/A"
        )
        readme_content = (
            f"# Failure Injection - Case 2a: Policy Violation (AWS Secret)\n\n"
            f"This demonstrates a policy violation where the handler writes a file "
            f"containing an AWS access key (AKIA...). The policy checker detects "
            f"this and raises a PolicyError, triggering an immediate safe-stop "
            f"with NO retries.\n\n"
            f"## Expected Behavior\n\n"
            f"1. Handler runs (attempt 1) -> writes file with secret -> PolicyError raised\n"
            f"2. Rollback to checkpoint (file removed)\n"
            f"3. Audit: 'rollback' decision\n"
            f"4. PolicyError triggers immediate safe-stop (NO retry despite max_retries=2)\n"
            f"5. Audit: 'safe_stop' decision\n"
            f"6. safe_stop.json written with reason\n\n"
            f"## Results\n\n"
            f"- Handler call count: {call_counts} (should be 1 - no retry)\n"
            f"- Node status: {node_status}\n"
            f"- safe_stop triggered: {final_state.safe_stop is not None}\n"
            f"- safe_stop reason: {final_state.safe_stop}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            f"## Audit Decision Sequence (for policy_node)\n\n"
            f"Expected: rollback → safe_stop (NO retry in between)\n\n"
            f"## Metrics\n\n"
            f"{metrics_table}\n\n"
            f"## Files\n\n"
            f"- `audit.jsonl` - Complete audit trail with hash chain\n"
            f"- `metrics.md` - Reliability metrics table\n"
            f"- `state.json` - Final run state\n"
            f"- `safe_stop.json` - Safe stop details\n"
        )
    elif case_name == "case2b_policy_path_traversal":
        node_id = "policy_node"
        node_status = (
            final_state.nodes.get(node_id, {}).status if hasattr(final_state, "nodes") else "N/A"
        )
        readme_content = (
            f"# Failure Injection - Case 2b: Policy Violation (Path Traversal)\n\n"
            f"This demonstrates a policy violation where the handler attempts to "
            f"write a file with a path containing directory traversal (`../evil.txt`). "
            f"The policy checker detects this and raises a PolicyError, triggering "
            f"an immediate safe-stop with NO retries.\n\n"
            f"## Expected Behavior\n\n"
            f"1. Handler runs (attempt 1) -> attempts to write ../evil.txt -> PolicyError raised\n"
            f"2. Rollback to checkpoint (no file written)\n"
            f"3. Audit: 'rollback' decision\n"
            f"4. PolicyError triggers immediate safe-stop (NO retry despite max_retries=2)\n"
            f"5. Audit: 'safe_stop' decision\n"
            f"6. safe_stop.json written with reason\n\n"
            f"## Results\n\n"
            f"- Handler call count: {call_counts} (should be 1 - no retry)\n"
            f"- Node status: {node_status}\n"
            f"- safe_stop triggered: {final_state.safe_stop is not None}\n"
            f"- safe_stop reason: {final_state.safe_stop}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            f"## Audit Decision Sequence (for policy_node)\n\n"
            f"Expected: rollback → safe_stop (NO retry in between)\n\n"
            f"## Metrics\n\n"
            f"{metrics_table}\n\n"
            f"## Files\n\n"
            f"- `audit.jsonl` - Complete audit trail with hash chain\n"
            f"- `metrics.md` - Reliability metrics table\n"
            f"- `state.json` - Final run state\n"
            f"- `safe_stop.json` - Safe stop details\n"
        )
    elif case_name == "case3_cost_cap":
        node_id = "expensive_node"
        node_status = (
            final_state.nodes.get(node_id, {}).status if hasattr(final_state, "nodes") else "N/A"
        )
        readme_content = (
            f"# Failure Injection - Case 3: Cost Cap Exceeded\n\n"
            f"This demonstrates the cost cap guardrail. The handler completes "
            f"successfully but reports a cost (cost_usd=2.0) that exceeds the "
            f"configured cap (cost_cap_usd=1.0). This triggers a safe-stop "
            f"AFTER the node passes (the cost check happens after recording the "
            f"node's cost).\n\n"
            f"## Expected Behavior\n\n"
            f"1. Handler runs (attempt 1) -> writes file -> returns NodeResult with cost_usd=2.0\n"
            f"2. Exit gates pass\n"
            f"3. Node marked DONE, cost added to state\n"
            f"4. Cost cap check: spent $2.00 > cap $1.00 -> violation\n"
            f"5. Audit: 'safe_stop' decision\n"
            f"6. safe_stop.json written with reason\n\n"
            f"## Results\n\n"
            f"- Handler call count: {call_counts}\n"
            f"- Node status: {node_status}\n"
            f"- Total cost: ${final_state.cost_usd:.4f}\n"
            f"- Cost cap: $1.00\n"
            f"- safe_stop triggered: {final_state.safe_stop is not None}\n"
            f"- safe_stop reason: {final_state.safe_stop}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            f"## Audit Decision Sequence (for expensive_node)\n\n"
            f"Expected: started → passed → safe_stop (no retry, no rollback)\n\n"
            f"## Metrics\n\n"
            f"{metrics_table}\n\n"
            f"## Files\n\n"
            f"- `audit.jsonl` - Complete audit trail with hash chain\n"
            f"- `metrics.md` - Reliability metrics table\n"
            f"- `state.json` - Final run state\n"
            f"- `safe_stop.json` - Safe stop details\n"
            f"- `expensive.txt` - File written by handler (kept because node passed)\n"
        )
    elif case_name == "case4_non_retryable":
        node_id = "llm_node"
        node_status = (
            final_state.nodes.get(node_id, {}).status if hasattr(final_state, "nodes") else "N/A"
        )
        readme_content = (
            f"# Failure Injection - Case 4: Non-Retryable LLM API Error\n\n"
            f"This demonstrates a non-retryable LLM API error (4xx except 429). "
            f"The handler writes a file and then raises a NonRetryableLLMError "
            f"(simulating a 404 Not Found error). The engine should detect "
            f"retryable=False and trigger an immediate safe-stop with NO retries.\n\n"
            f"## Expected Behavior\n\n"
            f"1. Handler runs (attempt 1) -> writes file -> raises NonRetryableLLMError\n"
            f"2. Rollback to checkpoint (file removed)\n"
            f"3. Audit: 'rollback' decision\n"
            f"4. NonRetryableLLMError has retryable=False -> immediate "
            f"safe-stop (NO retry despite max_retries=2)\n"
            f"5. Audit: 'safe_stop' decision with detail "
            f"'non-retryable error: ...'\n"
            f"6. safe_stop.json written with reason\n\n"
            f"## Results\n\n"
            f"- Handler call count: {call_counts} (should be 1 - no retry)\n"
            f"- Node status: {node_status}\n"
            f"- safe_stop triggered: {final_state.safe_stop is not None}\n"
            f"- safe_stop reason: {final_state.safe_stop}\n"
            f"- Audit chain verified: {audit_verified}\n\n"
            f"## Audit Decision Sequence (for llm_node)\n\n"
            f"Expected: rollback → safe_stop (NO retry in between)\n\n"
            f"## Metrics\n\n"
            f"{metrics_table}\n\n"
            f"## Files\n\n"
            f"- `audit.jsonl` - Complete audit trail with hash chain\n"
            f"- `metrics.md` - Reliability metrics table\n"
            f"- `state.json` - Final run state\n"
            f"- `safe_stop.json` - Safe stop details\n"
        )
    else:
        readme_content = f"# {case_name}\n\nNo description available.\n"

    readme_md = case_dir / "README.md"
    readme_md.write_text(readme_content)
    print(f"  Wrote {readme_md}")  # noqa: T201


async def main():
    """Run all three failure injection cases."""
    print("Starting Failure Injection Demonstration (Step 5.5)")  # noqa: T201
    print(f"Output directory: {OUTPUT_BASE}")  # noqa: T201

    OUTPUT_BASE.mkdir(parents=True, exist_ok=True)

    results = []

    # Case 1: Mutating node always fails
    result1 = await run_case(
        "case1_mutating_always_fails",
        make_case1_specs,
        make_case1_handlers,
        "failure-case1",
    )
    write_readme("case1_mutating_always_fails", result1["case_dir"], result1)
    results.append(result1)

    # Case 2a: Policy violation - secret
    result2a = await run_case(
        "case2a_policy_secret",
        make_case2a_specs,
        make_case2a_handlers,
        "failure-case2a",
    )
    write_readme("case2a_policy_secret", result2a["case_dir"], result2a)
    results.append(result2a)

    # Case 2b: Policy violation - path traversal
    result2b = await run_case(
        "case2b_policy_path_traversal",
        make_case2b_specs,
        make_case2b_handlers,
        "failure-case2b",
    )
    write_readme("case2b_policy_path_traversal", result2b["case_dir"], result2b)
    results.append(result2b)

    # Case 3: Cost cap
    result3 = await run_case(
        "case3_cost_cap",
        make_case3_specs,
        make_case3_handlers,
        "failure-case3",
        cost_cap=1.0,
    )
    write_readme("case3_cost_cap", result3["case_dir"], result3)
    results.append(result3)

    # Case 4: Non-retryable LLM API error
    result4 = await run_case(
        "case4_non_retryable",
        make_case4_specs,
        make_case4_handlers,
        "failure-case4",
    )
    write_readme("case4_non_retryable", result4["case_dir"], result4)
    results.append(result4)

    # Write summary README at the base directory
    summary_content = (
        "# Failure Injection Demonstration (Step 5.5)\n\n"
        "This directory contains the output of three failure injection cases "
        "that test the orchestrator's retry, rollback, and safe-stop mechanisms.\n\n"
        "## Cases\n\n"
        "### Case 1: Mutating Node Always Fails (`case1_mutating_always_fails/`)\n"
        "- Node: `mutating_node` (mutates=True, max_retries=2)\n"
        "- Handler writes bad file, then raises exception every time\n"
        "- Expected: 3 attempts, 2 rollbacks, 2 retries, then safe_stop\n"
        "- Audit sequence: rollback → retry → rollback → retry → rollback → retry → safe_stop\n\n"
        "### Case 2a: Policy Violation - AWS Secret (`case2a_policy_secret/`)\n"
        "- Node: `policy_node` (mutates=True, max_retries=2)\n"
        "- Handler writes file with AWS access key (AKIAIOSFODNN7EXAMPLE)\n"
        "- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop\n"
        "- Audit sequence: rollback → safe_stop\n\n"
        "### Case 2b: Policy Violation - Path Traversal (`case2b_policy_path_traversal/`)\n"
        "- Node: `policy_node` (mutates=True, max_retries=2)\n"
        "- Handler attempts to write file with `../evil.txt` path\n"
        "- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop\n"
        "- Audit sequence: rollback → safe_stop\n\n"
        "### Case 3: Cost Cap Exceeded (`case3_cost_cap/`)\n"
        "- Node: `expensive_node` (mutates=False, max_retries=2)\n"
        "- Handler returns cost_usd=2.0 with cap of 1.0\n"
        "- Expected: 1 attempt, 0 rollbacks, 0 retries, safe_stop after pass\n"
        "- Audit sequence: started → passed → safe_stop\n\n"
        "### Case 4: Non-Retryable LLM API Error (`case4_non_retryable/`)\n"
        "- Node: `llm_node` (mutates=True, max_retries=2)\n"
        "- Handler raises NonRetryableLLMError (simulating 404 Not Found)\n"
        "- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop\n"
        "- Audit sequence: rollback → safe_stop\n\n"
        "## Verification\n\n"
        "Each case directory contains:\n"
        "- `audit.jsonl` - Complete audit trail with hash chain\n"
        "- `metrics.md` - Reliability metrics table\n"
        "- `state.json` - Final run state\n"
        "- `safe_stop.json` - Safe stop details (when triggered)\n"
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
        "## Running the Tests\n\n"
        "The unit tests for these cases are in `tests/test_demo_failure.py`:\n\n"
        "```bash\n"
        "pytest -q tests/test_demo_failure.py\n"
        "```\n"
    )

    summary_md = OUTPUT_BASE / "README.md"
    summary_md.write_text(summary_content)
    print(f"\nWrote summary {summary_md}")  # noqa: T201

    print("\n=== ALL CASES COMPLETE ===")  # noqa: T201
    for result in results:
        case_dir = result["case_dir"]
        print(f"  {result['case_name']}: {case_dir}")  # noqa: T201


if __name__ == "__main__":
    asyncio.run(main())
