# Architecture

This document describes the high-level architecture of the agentic SDLC orchestrator.

---

## 1. Component Diagram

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

---

## 2. Pipeline DAG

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

---

## 3. Node State Machine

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