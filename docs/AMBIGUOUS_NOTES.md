# Ambiguous Scenario Run Notes

## Summary
The ambiguous scenario demonstrates the pipeline's pause/resume capability for handling open questions during requirements gathering.

## Pause/Resume Flow

### Phase 1: Paused at Requirements
- The first run started and reached the **requirements** step
- The requirements agent identified **open questions** that needed human clarification
- The pipeline **paused** at the approvals gate, waiting for answers
- State saved to `runs/ambiguous/phase1-paused/`

### Clarifications Supplied
- Answers were provided via `clarifications.json` in the scenario directory
- The clarifications file contains the human responses to the open questions

### Phase 2: Resumed
- The pipeline was resumed with the clarifications
- It continued from the requirements step through design, implement, tests, docs, security, and release
- Completed run artifacts in `runs/ambiguous/phase2-resumed/`

## Evidence Location
- Paused state: `runs/ambiguous/phase1-paused/`
- Resumed run: `runs/ambiguous/phase2-resumed/`
- Scenario with clarifications: `scenarios/ambiguous/`