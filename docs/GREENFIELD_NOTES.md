# Greenfield Scenario Run Notes

## Summary
Final run passed all nodes with 0 retries, `mvn test` passed (38 tests: 20 unit in `LinkServiceTest`, 18 integration in `LinkControllerIntegrationTest`) on JDK 17.

## Model Configuration
- **Implement and tests**: Sonnet 5.5 (`claude-sonnet-5-5`)
- **Everything else**: Haiku 5.5 (`claude-haiku-5-5`)

## Cost
Total cost of the final run: **$0.1471** (from `runs/greenfield/metrics.md`)

## Earlier Failures and Remediations

| Failure | Evidence (runs/failure-real*/) | Fix Applied |
|---------|-------------------------------|-------------|
| Thinking blocks crashed the client | `audit-haiku-implement-4-retries.jsonl`, `audit-sonnet-thinking-400.jsonl` | Disabled thinking for Haiku; for Sonnet, used model-specific `thinking: {type: "disabled"}` parameter instead of `thinking: false` |
| Max_tokens truncation detection | `audit-implement.jsonl` | Added truncation detection via `stop_reason == "max_tokens"` |
| findings.json shape mismatch | `audit-security-gate.jsonl` | Fixed security agent output model to match expected schema |
| pom.xml missing from LLM output | `audit-pom-missing.jsonl`, `audit-pom-missing-2.jsonl` | Replaced LLM-generated pom.xml with deterministic template scaffold |
| Compile gate with error feedback | `audit-tests-node.jsonl` | Added compile/exit gate that feeds Maven errors back to implement agent |
| Missing validation dependency | `audit-validation-missing.jsonl` | Added `jakarta.validation-api` to pom.xml template |
| Sonnet rejects `thinking: false` | `audit-sonnet-thinking-400.jsonl` | Use model-specific parameter: `thinking: {"type": "disabled"}` for Sonnet 5.5 |
| Failed attempts not counted in cost | — | Cost accumulator now sums all attempts including retries |
| Gate failure reasons not logged | — | Gate results now include `reason` in audit `detail` field |
| Build logs lost on rollback | — | Logs now written to `logs/` directory before handler runs, survive rollback |

## Observations (Not Benchmarks)
- Haiku produced inconsistent multi-file Java across several runs (varying structure, missing imports, compilation failures)
- Sonnet passed on first try with correct project structure, imports, and tests

## Limitations
1. **Record mode calls the API every run** — only replay mode is free (uses fixtures)
2. **Outputs are non-deterministic across record runs** — identical prompts yield different code
3. **A non-retryable 400 error still burns all retries** — the engine treats any handler exception as retryable; a 400 from the API (e.g., bad parameter) consumes `max_retries` before safe-stop

## Evidence Location
All failure audit trails are in `runs/failure-real*/` and `runs/failure-real-2/`.