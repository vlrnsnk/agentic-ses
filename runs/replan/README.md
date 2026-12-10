# Re-plan Demonstration

This directory contains the output of the replan demonstration (Step 5.4).

## What happened

1. **First run**: A diamond-shaped pipeline executed to completion:
   - `requirements` → `design` → (`implement`, `test_plan`, `docs`) → `tests` → `security`
   - All 7 nodes completed successfully (DONE status)

2. **Modification**: The file produced by the `design` node (`design_output.txt`, representing `design/openapi.yaml`) was modified.

3. **Second run**: The engine detected the stale design output via hash comparison:
   - The nodes that depend on `design` (`implement`, `test_plan`, `docs`) and their transitive dependents (`tests`, `security`) were marked STALE
   - The `design` node itself was NOT marked STALE (it only checks its inputs, not its own output)
   - A "replan" audit record was created listing the stale nodes
   - Only the stale nodes re-executed; `requirements` and `design` did NOT re-run

## Verification Results

- ✅ Only downstream nodes of `design` re-ran (5 nodes: implement, test_plan, docs, tests, security)
- ✅ `requirements` did not re-run (0 additional calls)
- ✅ `design` did not re-run (0 additional calls - its own output changed but it's not downstream of itself)
- ✅ Audit log contains a "replan" decision record listing stale nodes
- ✅ Audit hash chain verifies successfully
- ✅ All nodes reached DONE status after second run

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `design_output.txt` - Modified design artifact (showing the change)
- Other node output files

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 100.0% |
| Retries | 0 |
| Rollbacks | 0 |
| Safe Stops | 0 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.1 |
| Total Cost (USD) | $0.0120 |
| Total Tokens | 120 |
