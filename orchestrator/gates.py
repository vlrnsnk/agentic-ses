"""Gate implementations for entry/exit checks."""

import json
from collections.abc import Callable

from orchestrator.context import RunContext
from orchestrator.models import GateResult

Gate = Callable[[RunContext, str], GateResult]


def _artifact_exists(ctx: RunContext, arg: str) -> GateResult:
    """Check if artifact file exists at relative path."""
    path = ctx.workdir / arg
    if path.exists():
        return GateResult(ok=True, reason=f"Artifact exists: {arg}")
    return GateResult(ok=False, reason=f"Artifact not found: {arg}")


def _json_valid(ctx: RunContext, arg: str) -> GateResult:
    """Check if file parses as valid JSON."""
    path = ctx.workdir / arg
    if not path.exists():
        return GateResult(ok=False, reason=f"File not found: {arg}")
    try:
        json.loads(path.read_text())
        return GateResult(ok=True, reason=f"Valid JSON: {arg}")
    except json.JSONDecodeError as e:
        return GateResult(ok=False, reason=f"Invalid JSON in {arg}: {e}")


def _no_open_questions(ctx: RunContext, arg: str) -> GateResult:
    """Check if JSON file has empty open_questions list."""
    path = ctx.workdir / arg
    if not path.exists():
        return GateResult(ok=False, reason=f"File not found: {arg}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return GateResult(ok=False, reason=f"Invalid JSON in {arg}: {e}")

    open_questions = data.get("open_questions", [])
    if not open_questions:
        return GateResult(ok=True, reason=f"No open questions in {arg}")
    return GateResult(
        ok=False,
        reason=f"Open questions in {arg}: {', '.join(open_questions)}",
        pause=True,
    )


def _tests_passed(ctx: RunContext, arg: str) -> GateResult:
    """Check if test_report.json has ok: true."""
    path = ctx.workdir / arg
    if not path.exists():
        return GateResult(ok=False, reason="test_report.json missing")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return GateResult(ok=False, reason=f"Invalid JSON in {arg}: {e}")

    if data.get("ok") is True:
        return GateResult(ok=True, reason="Tests passed")

    # Include output excerpt (first 500 chars) in reason when tests failed
    excerpt = data.get("output_excerpt", "")
    reason = f"Tests failed: {excerpt[:500]}" if excerpt else f"Tests failed: {data}"
    return GateResult(ok=False, reason=reason)


def _no_high_findings(ctx: RunContext, arg: str) -> GateResult:
    """Check if findings.json has no high/critical severity items.

    Accepts either a top-level list or an object with a "findings" key containing a list.
    """
    path = ctx.workdir / arg
    if not path.exists():
        return GateResult(ok=False, reason=f"Findings file not found: {arg}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return GateResult(ok=False, reason=f"Invalid JSON in {arg}: {e}")

    # Extract findings list from either format
    if isinstance(data, list):
        findings = data
    elif isinstance(data, dict) and "findings" in data:
        findings = data["findings"]
        if not isinstance(findings, list):
            return GateResult(ok=False, reason=f"Findings is not a list: {arg}")
    else:
        return GateResult(ok=False, reason=f"Findings is not a list: {arg}")

    high_findings = [f for f in findings if f.get("severity") in ("high", "critical")]
    if not high_findings:
        return GateResult(ok=True, reason="No high/critical findings")
    return GateResult(
        ok=False,
        reason=(
            f"High/critical findings: {', '.join(f.get('rule', 'unknown') for f in high_findings)}"
        ),
    )


def _analysis_valid(ctx: RunContext, arg: str) -> GateResult:
    """Check if analysis.json lists at least 1 impacted file and all paths exist.

    - impacted_files: must be non-empty and every path must exist in the workspace
    - new_files: must not already exist in the workspace (fail naming clashes)
      Missing "new_files" key counts as empty list.
    """
    path = ctx.workdir / arg
    if not path.exists():
        return GateResult(ok=False, reason=f"Analysis file not found: {arg}")
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        return GateResult(ok=False, reason=f"Invalid JSON in {arg}: {e}")

    impacted_files = data.get("impacted_files", [])
    if not impacted_files:
        return GateResult(ok=False, reason="analysis.json must list at least 1 impacted file")

    missing = []
    for rel_path in impacted_files:
        full_path = ctx.workdir / rel_path
        if not full_path.exists():
            missing.append(rel_path)

    if missing:
        return GateResult(
            ok=False,
            reason=f"Missing impacted files in workspace: {', '.join(missing)}",
        )

    # Check new_files - missing key counts as empty list
    new_files = data.get("new_files", [])
    clashes = []
    for rel_path in new_files:
        full_path = ctx.workdir / rel_path
        if full_path.exists():
            clashes.append(rel_path)

    if clashes:
        return GateResult(
            ok=False,
            reason=f"new_files paths already exist in workspace (clashes): {', '.join(clashes)}",
        )

    return GateResult(
        ok=True,
        reason=(
            f"Analysis valid: {len(impacted_files)} impacted file(s) verified, "
            f"{len(new_files)} new file(s) verified"
        ),
    )


GATES: dict[str, Gate] = {
    "artifact_exists": _artifact_exists,
    "json_valid": _json_valid,
    "no_open_questions": _no_open_questions,
    "tests_passed": _tests_passed,
    "no_high_findings": _no_high_findings,
    "analysis_valid": _analysis_valid,
}


def run_gates(ctx: RunContext, gate_specs: list[str]) -> list[GateResult]:
    """Run a list of gate specifications.

    Each spec is "name:arg". Unknown gate names produce a failed GateResult.
    """
    results = []
    for spec in gate_specs:
        if ":" not in spec:
            results.append(GateResult(ok=False, reason=f"Invalid gate spec (missing ':'): {spec}"))
            continue
        name, arg = spec.split(":", 1)
        gate = GATES.get(name)
        if gate is None:
            results.append(GateResult(ok=False, reason=f"Unknown gate: {name}"))
            continue
        results.append(gate(ctx, arg))
    return results
