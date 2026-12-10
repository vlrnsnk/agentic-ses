# Failure Injection - Case 3: Cost Cap Exceeded

This demonstrates the cost cap guardrail. The handler completes successfully but reports a cost (cost_usd=2.0) that exceeds the configured cap (cost_cap_usd=1.0). This triggers a safe-stop AFTER the node passes (the cost check happens after recording the node's cost).

## Expected Behavior

1. Handler runs (attempt 1) -> writes file -> returns NodeResult with cost_usd=2.0
2. Exit gates pass
3. Node marked DONE, cost added to state
4. Cost cap check: spent $2.00 > cap $1.00 -> violation
5. Audit: 'safe_stop' decision
6. safe_stop.json written with reason

## Results

- Handler call count: {'expensive_node': 1}
- Node status: Status.FAILED
- Total cost: $2.0000
- Cost cap: $1.00
- safe_stop triggered: True
- safe_stop reason: Cost cap exceeded: spent $2.0000, cap $1.0000
- Audit chain verified: True

## Audit Decision Sequence (for expensive_node)

Expected: started → passed → safe_stop (no retry, no rollback)

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 0.0% |
| Retries | 0 |
| Rollbacks | 0 |
| Safe Stops | 1 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.0 |
| Total Cost (USD) | $2.0000 |
| Total Tokens | 100 |

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `safe_stop.json` - Safe stop details
- `expensive.txt` - File written by handler (kept because node passed)
