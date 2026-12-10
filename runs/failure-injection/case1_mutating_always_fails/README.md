# Failure Injection - Case 1: Mutating Node Always Fails

This demonstrates a mutating node (max_retries=2) whose handler writes a bad file and then raises an exception on every attempt.

## Expected Behavior

1. Handler runs (attempt 1) -> writes bad file -> raises exception
2. Rollback to checkpoint (bad file removed)
3. Audit: 'rollback' decision
4. Retry (attempt 2) -> writes bad file -> raises exception
5. Rollback to checkpoint (bad file removed)
6. Audit: 'rollback' decision
7. Retry (attempt 3) -> writes bad file -> raises exception
8. Rollback to checkpoint (bad file removed)
9. Audit: 'rollback' decision
10. Retries exhausted (max_retries=2)
11. Audit: 'safe_stop' decision
12. safe_stop.json written with reason

## Results

- Handler call count: {'mutating_node': 3}
- Node status: Status.FAILED
- safe_stop triggered: True
- safe_stop reason: retries exhausted: mutating_node
- Audit chain verified: True

## Audit Decision Sequence (for mutating_node)

Expected: rollback → retry → rollback → retry → rollback → retry → safe_stop

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 0.0% |
| Retries | 2 |
| Rollbacks | 3 |
| Safe Stops | 1 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.2 |
| Total Cost (USD) | $0.0000 |
| Total Tokens | 0 |

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `safe_stop.json` - Safe stop details
