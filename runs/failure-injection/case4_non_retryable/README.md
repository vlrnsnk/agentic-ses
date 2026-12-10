# Failure Injection - Case 4: Non-Retryable LLM API Error

This demonstrates a non-retryable LLM API error (4xx except 429). The handler writes a file and then raises a NonRetryableLLMError (simulating a 404 Not Found error). The engine should detect retryable=False and trigger an immediate safe-stop with NO retries.

## Expected Behavior

1. Handler runs (attempt 1) -> writes file -> raises NonRetryableLLMError
2. Rollback to checkpoint (file removed)
3. Audit: 'rollback' decision
4. NonRetryableLLMError has retryable=False -> immediate safe-stop (NO retry despite max_retries=2)
5. Audit: 'safe_stop' decision with detail 'non-retryable error: ...'
6. safe_stop.json written with reason

## Results

- Handler call count: {'llm_node': 1} (should be 1 - no retry)
- Node status: Status.FAILED
- safe_stop triggered: True
- safe_stop reason: non-retryable error: Invalid request: model not found
- Audit chain verified: True

## Audit Decision Sequence (for llm_node)

Expected: rollback → safe_stop (NO retry in between)

## Metrics

| Metric | Value |
|---|---|
| Success Rate | 0.0% |
| Retries | 0 |
| Rollbacks | 1 |
| Safe Stops | 1 |
| MTTR (s) | 0.0 |
| E2E (s) | 0.0 |
| Total Cost (USD) | $0.0000 |
| Total Tokens | 0 |

## Files

- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `safe_stop.json` - Safe stop details
