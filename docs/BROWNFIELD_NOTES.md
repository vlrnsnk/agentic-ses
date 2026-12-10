# Brownfield Scenario Run Notes

## Summary
The brownfield scenario did not reach a green build. The pipeline caught regressions via the test check and rolled back, but after 4 retries with feedback the model still did not fix the failing tests, so it safe-stopped.

**Baseline**: The baseline at `scenarios/brownfield/baseline` is a copy of an **earlier recorded greenfield run that had 54 passing tests**, kept as the stable starting point. The final greenfield in `runs/greenfield` is a **later re-record with different generated classes** (38 tests on JDK 17).

## Analysis Agent Findings (Correct)
The analysis agent correctly identified:
- **Impacted files and hazards** in the existing codebase
- **Shared test client IP vs rate limit** collision
- **Need for an injectable Clock** for time-dependent logic
- **X-Forwarded-For** header handling for client identification

## Pipeline Gate Bugs Found (Self-Correction)
Two earlier bugs were caught by the pipeline's own gates:
1. **Stale duplicate package contaminated the baseline** — a leftover artifact from a previous run polluted the analysis baseline
2. **Analysis_valid gate wrongly rejected planned new files** — fixed by separating `impacted_files` (existing files that change) from `new_files` (brand new files to create)

## Implementation Regression
The implement step produced code that broke existing tests:
- `unknownPropertyReturns400` test failed (returned 201 instead of 400)
- `invalidExpiresInMinutes` validation test failed (returned 201 instead of 400)

The pipeline caught this via the test check gate and rolled back. After 4 retries with feedback, the model still did not fix it, so the engine safe-stopped.

## Known Limitations
1. **Brownfield did not reach a green build** — the scenario demonstrates the pipeline's safety mechanisms (detection, rollback, safe-stop) but not a successful completion
2. **Cost accounting under-reports failed attempts** — the cost accumulator does not fully capture the cost of rolled-back attempts

## Evidence Location
- Baseline and artifacts: `scenarios/brownfield/`
- Failed run with audit trail: `runs/brownfield/`
- Failure injection evidence: `runs/failure-real-2/` (audit-brownfield-*.jsonl)