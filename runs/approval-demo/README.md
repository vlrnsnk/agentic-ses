# Human-Approval Demonstration

This directory contains the output of three approval cases that test the orchestrator's human-approval checkpoint mechanism using `FileApproval` provider.

## Cases

### Case A: No Approval File (`case_a_no_approval_file/`)
- Release node has `requires_approval=True`
- No `approvals/release.json` file exists
- Expected: approval_requested → rejected, release FAILED, pipeline stops
- Audit sequence: started → approval_requested → rejected

### Case B: Approved (`case_b_approved_true/`)
- Release node has `requires_approval=True`
- `approvals/release.json` exists with `{"approved": true}`
- Expected: approval_requested → approved → passed, release DONE
- Audit sequence: started → approval_requested → approved → passed

### Case C: Rejected (`case_c_approved_false/`)
- Release node has `requires_approval=True`
- `approvals/release.json` exists with `{"approved": false}`
- Expected: approval_requested → rejected, release FAILED, pipeline stops
- Audit sequence: started → approval_requested → rejected

## Verification

Each case directory contains:
- `audit.jsonl` - Complete audit trail with hash chain
- `metrics.md` - Reliability metrics table
- `state.json` - Final run state
- `approvals/release.json` - Approval decision file (cases B & C)
- `README.md` - Case-specific documentation

All audit chains should verify successfully (tamper-evident).

## Metrics Summary

### case_a_no_approval_file
- Success Rate: 80.0%
- Retries: 0
- Rollbacks: 0
- Safe Stops: 0
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0040
- Total Tokens: 40

### case_b_approved_true
- Success Rate: 100.0%
- Retries: 0
- Rollbacks: 0
- Safe Stops: 0
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0050
- Total Tokens: 50

### case_c_approved_false
- Success Rate: 80.0%
- Retries: 0
- Rollbacks: 0
- Safe Stops: 0
- MTTR: 0.0s
- E2E: 0.0s
- Total Cost: $0.0040
- Total Tokens: 40

## How --approve file Works

The `--approve file` CLI option creates a `FileApproval` provider that reads approval decisions from JSON files in the `approvals/` directory within the run workspace.

```python
approvals = FileApproval(workdir / "approvals")
```

When a node with `requires_approval=True` reaches its approval checkpoint, the engine calls:

```python
approved = self._approvals.request(node_id, result.summary)
```

The `FileApproval.request()` method:

1. Looks for `approvals/<node_id>.json` (e.g., `approvals/release.json`)
2. If file doesn't exist → returns `False` (rejected)
3. If file exists → parses JSON and returns `bool(data.get("approved", False))`
4. On JSON decode error or OS error → returns `False`

## Manual Steps for a Reviewer

To manually approve or reject a release node in a real run:

1. **Run the pipeline with `--approve file`**:
   ```bash
   orchestrator run --requirement requirement.md --run-id my-release --approve file
   ```
   The pipeline will execute up to the release node and pause at the approval checkpoint.

2. **Review the release artifacts**:
   Check the workspace at `workspaces/my-release/` for the release artifacts.

3. **Create the approval decision file**:
   ```bash
   mkdir -p workspaces/my-release/approvals
   echo '{"approved": true}' > workspaces/my-release/approvals/release.json
   ```
   Or to reject:
   ```bash
   echo '{"approved": false}' > workspaces/my-release/approvals/release.json
   ```

4. **Resume the pipeline**:
   Run the same command again (same `--run-id`):
   ```bash
   orchestrator run --requirement requirement.md --run-id my-release --approve file
   ```
   The engine will load the existing state, detect the paused release node, read the approval file, and either approve (continue to DONE) or reject (FAILED).

5. **Verify the audit trail**:
   Check `workspaces/my-release/audit.jsonl` for the `approval_requested` and `approved`/`rejected` decisions with hash chain integrity.

## Running the Tests

The unit tests for these cases are in `tests/test_demo_approval.py`:

```bash
pytest -q tests/test_demo_approval.py
```
