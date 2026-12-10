# Failure Injection Demonstration (Step 5.5)

This directory contains the output of three failure injection cases that test the orchestrator's retry, rollback, and safe-stop mechanisms.

## Cases

### Case 1: Mutating Node Always Fails (`case1_mutating_always_fails/`)
- Node: `mutating_node` (mutates=True, max_retries=2)
- Handler writes bad file, then raises exception every time
- Expected: 3 attempts, 2 rollbacks, 2 retries, then safe_stop
- Audit sequence: rollback → retry → rollback → retry → rollback → retry → safe_stop

### Case 2a: Policy Violation - AWS Secret (`case2a_policy_secret/`)
- Node: `policy_node` (mutates=True, max_retries=2)
- Handler writes file with AWS access key (AKIAIOSFODNN7EXAMPLE)
- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop
- Audit sequence: rollback → safe_stop

### Case 2b: Policy Violation - Path Traversal (`case2b_policy_path_traversal/`)
- Node: `policy_node` (mutates=True, max_retries=2)
- Handler attempts to write file with `../evil.txt` path
- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop
- Audit sequence: rollback → safe_stop

### Case 3: Cost Cap Exceeded (`case3_cost_cap/`)
- Node: `expensive_node` (mutates=False, max_retries=2)
- Handler returns cost_usd=2.0 with cap of 1.0
- Expected: 1 attempt, 0 rollbacks, 0 retries, safe_stop after pass
- Audit sequence: started → passed → safe_stop

### Case 4: Non-Retryable LLM API Error (`case4_non_retryable/`)
- Node: `llm_node` (mutates=True, max_retries=2)
- Handler raises NonRetryableLLMError (simulating 404 Not Found)
- Expected: 1 attempt, 1 rollback, 0 retries, immediate safe_stop
- Audit sequence: rollback → safe_stop

## Verification

Each case directory contains:
- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `safe_stop.json` - Safe stop details (when triggered)
- `README.md` - Case-specific documentation

All audit chains should verify successfully (tamper-evident).

## Metrics Summary

### case1_mutating_always_fails
- Success Rate: 0.0%
- Retries: 2
- Rollbacks: 3
- Safe Stops: 1
- MTTR: 0.0s
- E2E: 0.1s
- Total Cost: $0.0000
- Total Tokens: 0

### case2a_policy_secret
- Success Rate: 0.0%
- Retries: 0
- Rollbacks: 1
- Safe Stops: 2
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0000
- Total Tokens: 0

### case2b_policy_path_traversal
- Success Rate: 0.0%
- Retries: 0
- Rollbacks: 1
- Safe Stops: 2
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0000
- Total Tokens: 0

### case3_cost_cap
- Success Rate: 0.0%
- Retries: 0
- Rollbacks: 0
- Safe Stops: 1
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $2.0000
- Total Tokens: 100

### case4_non_retryable
- Success Rate: 0.0%
- Retries: 0
- Rollbacks: 1
- Safe Stops: 1
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0000
- Total Tokens: 0

## Running the Tests

The unit tests for these cases are in `tests/test_demo_failure.py`:

```bash
pytest -q tests/test_demo_failure.py
```
