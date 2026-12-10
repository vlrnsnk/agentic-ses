# Agentic SDLC Orchestrator

**The orchestrator is the product.** It runs a requirement → design → code → tests → docs → security → release pipeline as a DAG with gates, approvals, retries, rollback, audit log, and metrics. The URL shortener is the demonstration application it builds.

---

## 1. What This Is

A deterministic orchestration engine that coordinates LLM agents to execute a software development lifecycle. The engine itself contains no LLM calls — it manages the graph, state, gates, checkpoints, and policy. Agents (requirements, analysis, design, implement, test-plan, tests, docs, security, release) are thin wrappers that call an `LLMClient` with structured prompts and validated JSON outputs.

**Demonstration target**: A Spring Boot (Java 17, Maven) URL shortener REST API with:
- `POST /api/links` — create a short link (7-char alphanumeric code)
- `GET /{shortCode}` — redirect (302) and record a click (timestamp + User-Agent)
- `GET /api/links/{shortCode}/stats` — total clicks + up to 10 most recent clicks

---

## 2. Architecture Overview

### 2.1 Component Diagram

```mermaid
flowchart TB
    subgraph Engine[Orchestrator Engine]
        E[Engine] --> G[Graph]
        E --> S[RunState]
        E --> A[AuditLog]
        E --> W[Workspace]
        E --> P[Policy]
        E --> AP[Approvals]
        E --> R[Record/Replay]
    end

    subgraph LLM[LLM Layer]
        LLM1[FakeClient]
        LLM2[AnthropicClient]
        LLM3[RecordReplayClient]
        LLM4[StructuredOutput]
    end

    subgraph Agents[Agents]
        AG1[Requirements]
        AG2[Analysis]
        AG3[Design]
        AG4[Implement]
        AG5[TestPlan]
        AG6[Tests]
        AG7[Docs]
        AG8[Security]
        AG9[BaseAgent]
    end

    subgraph Gates[Gates]
        GT1[artifact_exists]
        GT2[json_valid]
        GT3[no_open_questions]
        GT4[tests_passed]
        GT5[no_high_findings]
    end

    E --> LLM
    E --> Agents
    E --> Gates
    S --> A
    W --> P
```

**Prose**: The Engine is the central coordinator. It owns the dependency `Graph`, mutable `RunState`, append-only `AuditLog`, file `Workspace` (with git-backed checkpoints/rollback), `Policy` guardrails, and an `ApprovalProvider`. The LLM layer provides a `LLMClient` protocol with a fake, a real Anthropic client, a record/replay wrapper, and a structured-output helper. Agents implement the `Agent` protocol (name, prompt file, output model, `build_user_prompt`, `run`). Gates are pure functions `Gate = (RunContext, str) -> GateResult` registered in `GATES` and invoked by `run_gates`.

### 2.2 Pipeline DAG

```mermaid
flowchart LR
    R[requirements] --> A[analysis]
    A --> D[design]
    R --> D
    D --> I[implement]
    D --> TP[test_plan]
    I --> T[tests]
    TP --> T
    I --> DC[docs]
    TP --> DC
    T --> S[security]
    DC --> S
    S --> REL[release]
```

**Prose**: The pipeline follows the DAG defined in `CONTRACTS.md`. `requirements` feeds into `design` (and optionally `analysis` for brownfield). `design` fans out to `implement` and `test_plan` in parallel. Both feed `tests` and `docs` (parallel), which join at `security`. The final `release` node requires approval and runs last. Node ids are exactly: `requirements`, `analysis`, `design`, `implement`, `test_plan`, `tests`, `docs`, `security`, `release`.

### 2.3 Node State Machine

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING : run_node()
    RUNNING --> AWAITING_APPROVAL : requires_approval OR gate.pause
    RUNNING --> DONE : handler succeeds, exit gates pass
    RUNNING --> FAILED : handler exception OR gate fail (no retries left)
    FAILED --> RUNNING : retry (attempts < max_retries)
    DONE --> STALE : detect_stale() input hash mismatch
    STALE --> RUNNING : run_node() again
    AWAITING_APPROVAL --> DONE : approval granted
    AWAITING_APPROVAL --> FAILED : approval rejected
    AWAITING_APPROVAL --> RUNNING : pause resolved (re-run)
```

**Prose**: Nodes start `PENDING`. `ready_nodes` picks nodes whose dependencies are all `DONE` and status is `PENDING` or `STALE`. On execution the node becomes `RUNNING`. If entry gates fail, it goes `FAILED` immediately. On handler success, exit gates run; if they pass and `requires_approval` is false, the node is `DONE`. If `requires_approval` is true or a gate returns `pause=True`, the node enters `AWAITING_APPROVAL`. From there, approval grants `DONE`, rejection yields `FAILED` (no retry), and a pause re-runs the node when `run()` is called again. On handler exception or exit-gate failure, if retries remain the node retries (`RUNNING` again after audit `"retry"`), otherwise it is `FAILED` and triggers safe-stop. `detect_stale()` at the start of each `run()` marks any `DONE` node whose recorded input hashes no longer match the current files as `STALE`, along with all transitive dependents; `STALE` nodes re-enter the ready queue.

---

## 3. Control Flow and the DAG

| Mechanism | Description |
|-----------|-------------|
| **Gates** | Entry and exit gates per node: `artifact_exists`, `json_valid`, `no_open_questions`, `tests_passed`, `no_high_findings`. Unknown gate name = failure. |
| **Parallel paths with join** | `design` → (`implement` \|\| `test_plan`) → (`tests` \|\| `docs`) → `security` → `release`. Engine runs all ready nodes in a layer with `asyncio.gather`, protected by a single `asyncio.Lock` for state/audit writes. |
| **Human approval at release** | `release` node has `requires_approval=true`. Providers: `AutoApprove`, `CliApproval`, `FileApproval`, `ReplayApproval`. Approval grants `DONE`; rejection = `FAILED` (no retry). |
| **Bounded retries** | `max_retries=2` default (overridden per node). On handler exception or exit-gate failure: `attempts++`, audit `"retry"`, re-run. Exhausted → `FAILED` + safe-stop. |
| **Rollback** | Nodes with `mutates=true` (e.g., `implement`) checkpoint via `git commit` before handler. On any failure (before retry or final), `git reset --hard` + `git clean -fd`, audit `"rollback"`. |
| **Safe-stop** | Triggers on: retries exhausted, cost cap exceeded (`cost_cap_usd`, default $3.00), `PolicyError`. Writes `safe_stop.json`, audits `"safe_stop"`, ends `run()`. |
| **Dynamic re-plan on artifact hash change** | At start of `run()`, `detect_stale()` compares each `DONE` node's recorded input `sha256` with current file hash. Mismatch → node + all transitive dependents marked `STALE`. Only stale nodes re-run. Audit `"replan"` with detail listing affected nodes. |
| **Hash-chained audit log** | JSONL file. Each record: `ts`, `run_id`, `node`, `agent`, `model`, `input_hash`, `output_hash`, `tokens`, `cost_usd`, `decision`, `detail`, `prev_hash`, `hash`. `hash = sha256(record_without_hash)`. `verify()` recomputes the chain. |
| **Metrics** | Computed from audit: success rate, retries, rollbacks, safe stops, MTTR (avg time from first gate failure/retry to next pass), E2E seconds, total cost, total tokens. Rendered as Markdown table. |

---

## 4. Key Decisions and Why

| Decision | Rationale |
|----------|-----------|
| **Deterministic orchestrator, LLM agents inside** | The engine (graph, state, gates, policy, approvals, rollback) is pure Python — testable, replayable, no surprises. LLMs only appear behind the `LLMClient` protocol. |
| **pom.xml from a deterministic template** | Early runs showed Haiku/Sonnet generating invalid or incomplete `pom.xml` (missing dependencies, wrong plugins). A fixed template scaffold guarantees compilable projects; agents only fill in source files. |
| **Compile/test gates with error feedback** | `implement` agent receives Maven errors from the test gate on retry, enabling self-correction. |
| **Record/replay** | `RecordReplayClient` hashes `(model + system + user)` as fixture key. `record` mode saves responses; `replay` loads them. CI and reviewers run in `replay` mode — zero cost, zero network, deterministic. |
| **Sonnet for code, Haiku for the rest** | Greenfield observations: Haiku produced inconsistent multi-file Java (varying structure, missing imports, compilation failures). Sonnet passed on first try with correct structure, imports, and tests. Cost: implement + tests use Sonnet; all other agents use Haiku. |
| **Hash-based staleness, not timestamps** | File timestamps are unreliable across checkouts/containers. SHA-256 of content is deterministic and catches any change. |
| **Single `asyncio.Lock` for parallel layers** | Simpler than fine-grained locking; contention is low (state/audit writes are fast). Guarantees audit chain integrity. |

---

## 5. Three Scenarios

| Scenario | Requirement | Status | Evidence |
|----------|-------------|--------|----------|
| **Greenfield** | "Build a URL shortener REST API: create short link, redirect, click analytics per link." | **Green ✓** — All 8 nodes passed, 0 retries, `mvn test` passed (38 tests: 20 unit in `LinkServiceTest`, 18 integration in `LinkControllerIntegrationTest`) on JDK 17 | [`runs/greenfield/`](../runs/greenfield/) — `audit.jsonl`, `metrics.md`, source under `src/` |
| **Brownfield** | Baseline = copy of an earlier recorded greenfield run that had 54 passing tests (kept as stable starting point; `scenarios/brownfield/baseline`). Final greenfield in `runs/greenfield` is a later re-record with different generated classes. "Add link expiry and per-IP rate limiting." | **Partial** — Pipeline caught regression via test gate, rolled back, 4 retries exhausted, safe-stopped at `implement`. Analysis agent correctly identified impacted files, shared test client IP collision, need for injectable Clock, X-Forwarded-For handling. | [`runs/brownfield/`](../runs/brownfield/) — `audit.jsonl` (4 retries + safe-stop at implement), [`docs/BROWNFIELD_NOTES.md`](../docs/BROWNFIELD_NOTES.md) |
| **Ambiguous** | "Make links safer." | **Pause → Resume ✓** — First run paused at `requirements` with 7 open questions. `clarifications.json` provided (block malware domains, no auth changes). Second run resumed and completed all nodes. | [`runs/ambiguous/phase1-paused/`](../runs/ambiguous/phase1-paused/), [`runs/ambiguous/phase2-resumed/`](../runs/ambiguous/phase2-resumed/) |

### Metrics Summary

| Scenario | Success Rate | Retries | Rollbacks | Safe Stops | E2E (s) | Cost (USD) | Tokens |
|----------|--------------|---------|-----------|------------|---------|------------|--------|
| Greenfield | 100.0% | 0 | 0 | 0 | 76.3 | $0.1471 | 56,341 |
| Brownfield | 75.0% | 4 | 5 | 1 | 189.6 | $0.4162 | 101,445 |
| Ambiguous (phase 2) | 100% | 0 | 0 | 0 | ~42 | $0.042 | 24,130 |

*Note*: Brownfield cost now includes failed attempts (v1.1 fix). The 75% success rate reflects the test gate catching the regression; the pipeline rolled back 5 times over 4 retries and safe-stopped.

---

## 6. Real Failures the System Caught

During development (recorded in `runs/failure-real/` and `runs/failure-real-2/`):

| Failure | Evidence | Fix Applied |
|---------|----------|-------------|
| Thinking blocks crashed the client | `audit-haiku-implement-4-retries.jsonl`, `audit-sonnet-thinking-400.jsonl` | Haiku 5.5 accepts `thinking: {"type": "disabled"}`; Sonnet 5.5 requires `thinking: {"type": "between_tools"}` to disable thinking — `{"type": "disabled"}` returns 400 |
| Max_tokens truncation detection | `audit-implement.jsonl` | Added truncation detection via `stop_reason == "max_tokens"` |
| findings.json shape mismatch | `audit-security-gate.jsonl` | Made `no_high_findings` gate accept both a top-level list and `{"findings": [...]}` |
| pom.xml missing from LLM output | `audit-pom-missing.jsonl`, `audit-pom-missing-2.jsonl` | Replaced LLM-generated pom.xml with deterministic template scaffold |
| Compile gate with error feedback | `audit-tests-node.jsonl` | Added compile/exit gate that feeds Maven errors back to implement agent |
| Missing validation dependency | `audit-validation-missing.jsonl` | Added `spring-boot-starter-validation` to pom.xml template |
| Gate failure reasons not logged | — | Gate results now include `reason` in audit `detail` field |
| Build logs lost on rollback | — | Logs now written to `logs/` directory before handler runs, survive rollback |

---

## 7. Re-plan and Failure-Injection Demos

### Re-plan Demo (`runs/replan/`)
1. Completed a replay run (all nodes `DONE`).
2. Modified `design/openapi.yaml` (changed an endpoint path).
3. Ran again — engine detected hash mismatch on `design` output, marked `implement`, `test_plan`, `docs`, `tests`, `security` as `STALE`.
4. Only those 5 nodes re-ran; `requirements` and `design` stayed `DONE`.
5. Audit contains a `"replan"` decision listing the 5 stale nodes.
6. Metrics: 100% success, 0 retries, 0 rollbacks, E2E 0.1s, cost $0.012.

### Failure Injection (`runs/failure-injection/`)

| Case | Trigger | Result | Audit Decisions |
|------|---------|--------|-----------------|
| `case1_mutating_always_fails` | Handler always raises on `implement` (mutates=true) | 2 retries → 3 rollbacks → safe-stop | `started`, `retry`×2, `rollback`×3, `safe_stop` |
| `case2a_policy_secret` | Handler writes a file containing an AWS key | PolicyError → immediate safe-stop (no retry) | `started`, `rollback`, `safe_stop`×2 |
| `case2b_policy_path_traversal` | Handler writes to `../evil` | PolicyError → immediate safe-stop | `started`, `rollback`, `safe_stop`×2 |
| `case3_cost_cap` | Handler reports cost exceeding `cost_cap_usd` | Safe-stop on cost cap | `started`, `safe_stop` |

All four cases produce the expected audit trail with every decision type appearing at least once.

---

## 8. Risks, Trade-offs, Assumptions and Limitations

| Category | Detail |
|----------|--------|
| **Record mode calls the API every run** | Only replay mode is free (uses fixtures). Record mode incurs real Anthropic API costs on every execution. |
| **Non-deterministic generation** | Identical prompts yield different code across record runs. Fixtures capture one sample; replay is deterministic but only for that sample. |
| **Brownfield did not reach green** | The scenario demonstrates the pipeline's safety mechanisms (detection, rollback, safe-stop) but not a successful completion. The model failed to fix the regression after 4 retries with feedback. |
| **Open redirect inherent to shorteners** | The `GET /{shortCode}` endpoint returns 302 to an arbitrary user-supplied URL. This is an accepted risk for a URL shortener; mitigations (blocklists, interstitial pages) are out of scope. |
| **Single lock for parallel writes** | Contention is low but present; fine-grained locking would complicate the audit chain. |
| **No persistence across restarts** | The URL shortener demo uses in-memory storage. The orchestrator itself persists `RunState` and `AuditLog` to disk. |

---

## 9. Setup

### Prerequisites
- Python 3.11+
- `uv` or `venv` + `pip`
- Maven (for record/live mode; not needed for replay)
- Anthropic API key (for record/live mode only)

### Install (Replay Mode — No API Key Needed)
```bash
cd /path/to/agentic-ses
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
# Or: pip install pydantic pytest pytest-asyncio ruff anthropic httpx
```

### Run Tests
```bash
python -m pytest -q
```

### Replay Each Scenario (Zero Cost, Zero Network — Works From a Clean Clone)

**Prerequisites**: Python 3.11+, `venv`, no API key.

```bash
# 0. Clone and set up (run once)
git clone <repo-url> agentic-ses
cd agentic-ses
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

#### Greenfield — 100% success, recorded with build ON (needs JDK 17 + Maven)
```bash
python -m orchestrator run \
  --requirement scenarios/greenfield/requirement.md \
  --run-id greenfield-replay \
  --mode replay \
  --approve auto \
  --cost-cap 3.0
```
**Expected**: All 8 nodes pass, 0 retries, 0 rollbacks. Metrics table shows 100.0% success rate, cost $0.1471, tokens 56,341.
**Note**: This replay was recorded **with the build on**, so it needs JDK 17 and Maven installed.
On macOS: `brew install openjdk@17 maven`, then `export JAVA_HOME=$(/usr/libexec/java_home -v 17)`.
To replay without Java/Maven, add `--skip-build` (but the original recording had it enabled).

#### Brownfield — Not Reproducible via Replay
Brownfield is not reproducible via replay on this commit. Its fixtures were recorded before later prompt changes, and fixtures are keyed by the full prompt text, so replay stops at the analysis node with "Fixture missing" (verified on a clean clone). The recorded run is the evidence: `runs/brownfield/` (audit.jsonl with 4 retries and a safe-stop at implement, analysis.json, changes.diff) and `docs/BROWNFIELD_NOTES.md`.

#### Ambiguous — Two phases (pause → resume with clarifications)

**Phase 1 — Reproduce the pause** (requirement copied to temp dir without clarifications):
```bash
mkdir -p /tmp/amb && cp scenarios/ambiguous/requirement.md /tmp/amb/
python -m orchestrator run \
  --requirement /tmp/amb/requirement.md \
  --run-id amb-p1 \
  --mode replay \
  --approve auto \
  --skip-build \
  --cost-cap 3.0
```
**Expected**: Run pauses at `requirements` node (status `AWAITING_APPROVAL`) with 7 open questions printed to console. Workspace contains `requirement.md` only. Evidence recorded in `runs/ambiguous/phase1-paused/`.

**Phase 2 — Resume with clarifications** (clarifications.json auto-copied from scenario directory):
```bash
python -m orchestrator run \
  --requirement scenarios/ambiguous/requirement.md \
  --run-id ambiguous-phase2 \
  --mode replay \
  --approve auto \
  --skip-build \
  --cost-cap 3.0
```
**Expected**: All 8 nodes pass, 0 retries, 0 rollbacks. Metrics show ~100% success rate, cost ~$0.042, tokens ~24k. The `clarifications.json` from `scenarios/ambiguous/` is automatically copied into the new workspace before running. Evidence recorded in `runs/ambiguous/phase2-resumed/`.

---

### Optional: Compile and Test the Generated App

`--skip-build` skips the Maven build (writes `{"ok": true, "skipped": true}`). Greenfield was recorded **with the build on**; ambiguous was recorded **with `--skip-build`**. Replay must use the same build setting as the recording.

To compile and test the generated application:

- Use **JDK 17 to 21** (JDK 25+ breaks Mockito's bundled Byte Buddy — a re-record under JDK 27 failed, evidence in `runs/failure-real-2/greenfield-rerecord-mockito`).
- Run the same commands **without `--skip-build`**.
- Maven must be installed and on `PATH`.

```bash
# Example: greenfield replay with build (matches the original recording)
python -m orchestrator run \
  --requirement scenarios/greenfield/requirement.md \
  --run-id greenfield-replay-build \
  --mode replay \
  --approve auto \
  --cost-cap 3.0
```

**Note**: `--cost-cap` does not change the prompt hash; fixtures are keyed by `(model + system + user)` only.

### Record Mode (Requires API Key)
```bash
export ANTHROPIC_API_KEY="sk-ant-..."  # In shell, NEVER in a file
python -m orchestrator run \
  --requirement scenarios/greenfield/requirement.md \
  --run-id my-greenfield \
  --mode record \
  --approve auto \
  --cost-cap 1.5
```
Fixtures are written to `fixtures/` at the repo root.

### View Metrics
```bash
python -m orchestrator metrics greenfield-replay
```

---

## 10. Testing Approach

- **Unit tests** for every contract: `tests/test_models.py`, `test_graph.py`, `test_audit.py`, `test_state.py`, `test_gates.py`, `test_policy.py`, `test_approvals.py`, `test_workspace.py`, `test_engine_node.py`, `test_engine_dag.py`, `test_engine_retry.py`, `test_engine_rollback.py`, `test_engine_approval.py`, `test_engine_replan.py`, `test_engine_parallel.py`, `test_metrics.py`, `test_llm_clients.py`, `test_replay.py`, `test_structured.py`, `test_cost_wiring.py`, `test_agent_base.py`, `test_requirements_agent.py`, `test_design_agent.py`, `test_implement_agent.py`, `test_generic_agents.py`, `test_security_agent.py`, `test_analysis_agent.py`, `test_pipeline.py`, `test_build_runner.py`, `test_cli.py`, `test_hooks.py`.
- **No network calls in tests** — `FakeClient` and mocked `subprocess` used throughout.
- **No `.env` reads** — API key only from shell env in record/live mode.
- **Hook tests** verify the PreToolUse blocker catches `rm -rf`, `git push --force`, `cat .env`, `curl | sh`, `sudo`.
- **CI** runs `ruff check . && ruff format . && python -m pytest -q` on Python 3.11.

---

## 11. Final Engineering Summary

### Plan and Rationale
The goal was a **deterministic orchestration engine** for LLM-driven SDLC, not an autonomous coding agent. The engine owns the control flow (DAG, gates, retries, rollback, approvals, audit) while delegating domain work to specialized agents behind a stable `LLMClient` protocol. This separation makes the system testable, replayable, and auditable — properties that pure agent loops lack.

### Artifacts Produced
- **Orchestrator library** (`orchestrator/`) — 4,919 lines of typed Python (Pydantic models, graph, engine, agents, gates, policy, approvals, workspace, LLM clients, CLI).
- **Prompts** (`orchestrator/prompts/*.v1.md`) — versioned, reviewable, one per agent.
- **Three scenario runs** under `runs/` — complete audit trails, metrics, generated source code.
- **Failure evidence** under `runs/failure-real*/` and `runs/failure-injection/` — real and injected failures with audit traces.
- **Documentation** — `docs/architecture.md` (Mermaid diagrams), `docs/CONTRACTS.md` (API signatures), `docs/GREENFIELD_NOTES.md`, `docs/BROWNFIELD_NOTES.md`, `PLAN.md` (checklist).

### Risks and Mitigations
| Risk | Mitigation |
|------|------------|
| LLM non-determinism breaks builds | Record/replay fixtures; compile/test gates with error feedback; deterministic pom.xml template. |
| Cost overruns | `cost_cap_usd` enforced by engine; safe-stop on breach; Haiku for cheap agents, Sonnet only for code/tests. |
| Policy violations in generated code | `Policy.check_path`, `scan_secrets`, `scan_network`, `check_command` run on every `workspace.write`. |
| Silent data corruption | Hash-chained audit log (`verify()`), atomic state saves (tmp + `os.replace`), git-backed workspace. |
| Stale outputs accepted | `detect_stale()` at every `run()` compares input hashes; marks downstream `STALE`. |
| Human approval bypass | `requires_approval` gates `release`; `ReplayApproval` for deterministic CI. |

### Assumptions
- Maven and Java 17 available for record/live runs.
- Anthropic API key in shell env (never in files).
- Reviewers can run `pytest -q` and `python -m orchestrator ... --mode replay` without external dependencies.
- The URL shortener is a *representative* Spring Boot app — not a production service.

### Limitations (Honest)
1. **Brownfield incomplete** — The pipeline catches regressions but the model couldn't fix them in 4 retries. This is a model capability limit, not an engine bug.
2. **Record mode is expensive** — Each run calls the API; only replay is free.
3. **Non-determinism** — Fixtures freeze one sample; a different record run produces different code.
4. **Open redirect** — Inherent to the shortener demo; accepted risk.
5. **Single lock for parallel writes** — Contention is low but present; fine-grained locking would complicate the audit chain.
6. **No persistence across restarts** — The URL shortener demo uses in-memory storage. The orchestrator itself persists `RunState` and `AuditLog` to disk.
7. **Replay must use the same build setting as the recording** — Greenfield was recorded with the build on; ambiguous with `--skip-build`. Changing `--skip-build` changes the user prompt and thus the fixture key.
8. **JDK 25+ breaks Mockito** — A re-record under JDK 27 failed because Spring Boot's bundled Byte Buddy does not support it (evidence: `runs/failure-real-2/greenfield-rerecord-mockito`).
9. **Human approval demonstrated in `runs/approval-demo/`** — The file provider shows three cases (no file = rejected; approved true = DONE; approved false = rejected, no retry). `--approve cli` prompts interactively. The ambiguous scenario shows pause/resume on human input.
10. **Brownfield replay is not reproducible on the final commit (stale fixtures); greenfield and ambiguous replay are verified from a clean clone.**

---

## What Changed in v1.1

### Human Approval Demonstration (`runs/approval-demo/`)
The file-based approval provider is now demonstrated in three cases:
- **No approval file**: Release node asks for `approvals/release.json`, file missing → rejected (run ends `FAILED`).
- **Approved `true`**: Reviewer pre-creates `approvals/release.json` with `{"approved": true}` → release node proceeds to `DONE`.
- **Approved `false`**: Reviewer pre-creates `approvals/release.json` with `{"approved": false}` → release node rejected immediately, no retry.

The `--approve cli` flag prompts interactively at the approval gate. The ambiguous scenario (`runs/ambiguous/`) also demonstrates a run that pauses at `requirements` and resumes on human input.

### Non-Retryable API Errors — Immediate Safe-Stop
Non-retryable API errors (HTTP 400, 401, 403, 404) now trigger **immediate safe-stop with zero retries**. Previously the engine treated all handler exceptions as retryable, consuming `max_retries` on bad requests. Case 4 in `runs/failure-injection/` demonstrates this: a 400 from an invalid `thinking` parameter for Sonnet stops the run instantly with `safe_stop`, no rollback, no retry.

### Cost and Token Accounting — Failed Attempts Now Counted
The metrics accumulator now sums cost and tokens from all attempts, including failed ones. Recomputing metrics for the recorded brownfield run now shows $0.4162 / 101,445 tokens instead of $0.0045 / 20,895. The Anthropic console showed roughly $0.34 for that run, so the recomputed figure is within about 20% but not exact; the cause of the remaining difference was not investigated. The console remains the source of truth for spend.

---

**Commit**: `docs: v1.1 changes`
