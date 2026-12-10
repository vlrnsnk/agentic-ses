# Failure Injection - Case 2b: Policy Violation (Path Traversal)

This demonstrates a policy violation where the handler attempts to write a file with a path containing directory traversal (`../evil.txt`). The policy checker detects this and raises a PolicyError, triggering an immediate safe-stop with NO retries.

## Expected Behavior

1. Handler runs (attempt 1) -> attempts to write ../evil.txt -> PolicyError raised
2. Rollback to checkpoint (no file written)
3. Audit: 'rollback' decision
4. PolicyError triggers immediate safe-stop (NO retry despite max_retries=2)
5. Audit: 'safe_stop' decision
6. safe_stop.json written with reason

## Results

- Handler call count: {'policy_node': 1} (should be 1 - no retry)
- Node status: Status.FAILED
- safe_stop triggered: True
- safe_stop reason: Policy violation: Directory traversal not allowed: ../evil.txt
- Audit chain verified: True

## Audit Decision Sequence (for policy_node)

Expected: rollback → safe_stop (NO retry in between)

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 0.0% |
| Retries | 0 |
| Rollbacks | 1 |
| Safe Stops | 2 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.0 |
| Total Cost (USD) | $0.0000 |
| Total Tokens | 0 |

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `safe_stop.json` - Safe stop details
