# Approval Demo - Case C: Rejected (approved=false)

This demonstrates the behavior when a node with `requires_approval=True` has an approval file with `approved: false`.

## Setup

- Pipeline: requirements → design → implement → tests → release
- Release node has `requires_approval=True`
- `approvals/release.json` exists with `{"approved": false}`

## Expected Behavior

1. Pipeline runs through requirements, design, implement, tests (all DONE)
2. Release node runs, passes exit gates, then hits approval checkpoint
3. Audit: 'approval_requested' decision for release
4. FileApproval.request('release', summary) reads approvals/release.json
5. File exists with approved=false → returns False
6. Audit: 'rejected' decision for release
7. Release node status = FAILED
8. Pipeline stops (no retry on rejection)

## Results

- Handler call counts: {'requirements': 1, 'design': 1, 'implement': 1, 'tests': 1, 'release': 1}
- Release node status: FAILED
- safe_stop triggered: False
- Audit chain verified: True

## Audit Decision Sequence (for release)

Expected: started → approval_requested → rejected

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 80.0% |
| Retries | 0 |
| Rollbacks | 0 |
| Safe Stops | 0 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.0 |
| Total Cost (USD) | $0.0040 |
| Total Tokens | 40 |

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `approvals/release.json` - `{"approved": false}`
