# Implementation Plan

All steps from `docs/STEPS.md` as a checklist. Tick `[x]` when done.

## Phase 0: Bootstrap
- [ ] **Step 0.1** Init — pyproject, .gitignore, README, PLAN, orchestrator/__init__.py, tests/test_smoke.py
- [ ] **Step 0.2** Hooks — .claude/settings.json, block_dangerous.sh, format_and_test.sh
- [ ] **Step 0.3** Architecture doc — docs/architecture.md with Mermaid diagrams

## Phase 1: Core Engine
- [ ] **Step 1.1** Hashing and models — orchestrator/hashing.py, orchestrator/models.py, tests/test_models.py
- [ ] **Step 1.2** Graph — orchestrator/graph.py, tests/test_graph.py
- [ ] **Step 1.3** Audit log — orchestrator/audit.py, tests/test_audit.py
- [ ] **Step 1.4** State and lineage — orchestrator/state.py, tests/test_state.py
- [ ] **Step 1.5** Gates — orchestrator/context.py, orchestrator/gates.py, tests/test_gates.py
- [ ] **Step 1.6** Policy — orchestrator/policy.py, tests/test_policy.py
- [ ] **Step 1.7** Approvals — orchestrator/approvals.py, tests/test_approvals.py
- [ ] **Step 1.8** Workspace — orchestrator/workspace.py, tests/test_workspace.py
- [ ] **Step 1.9** Engine: single node — orchestrator/engine.py, tests/test_engine_node.py
- [ ] **Step 1.10** Engine: sequential DAG — orchestrator/engine.py, tests/test_engine_dag.py
- [ ] **Step 1.11** Retries and safe-stop — orchestrator/engine.py, tests/test_engine_retry.py
- [ ] **Step 1.12** Rollback in engine — orchestrator/engine.py, tests/test_engine_rollback.py
- [ ] **Step 1.13** Approvals and pause in engine — orchestrator/engine.py, tests/test_engine_approval.py
- [ ] **Step 1.14** Dynamic re-planning — orchestrator/engine.py, tests/test_engine_replan.py
- [ ] **Step 1.15** Parallel layers — orchestrator/engine.py, tests/test_engine_parallel.py
- [ ] **Step 1.16** Metrics — orchestrator/metrics.py, tests/test_metrics.py

## Phase 2: LLM Layer
- [ ] **Step 2.1** LLM clients — orchestrator/llm/__init__.py, orchestrator/llm/base.py, orchestrator/llm/anthropic_client.py, orchestrator/llm/fake.py, tests/test_llm_clients.py
- [ ] **Step 2.2** Record/replay — orchestrator/llm/replay.py, tests/test_replay.py
- [ ] **Step 2.3** Structured output — orchestrator/llm/structured.py, tests/test_structured.py
- [ ] **Step 2.4** Cost wiring — orchestrator/agents/__init__.py, tests/test_cost_wiring.py

## Phase 3: Agents
- [ ] **Step 3.1** Agent base — orchestrator/agents/base.py, prompts/README.md, tests/test_agent_base.py
- [ ] **Step 3.2** Requirements agent — prompts/requirements.v1.md, orchestrator/agents/requirements.py, tests/test_requirements_agent.py
- [ ] **Step 3.3** Design agent — prompts/design.v1.md, orchestrator/agents/design.py, tests/test_design_agent.py
- [ ] **Step 3.4** Implement agent — prompts/implement.v1.md, orchestrator/agents/implement.py, tests/test_implement_agent.py
- [ ] **Step 3.5** Test-plan, tests, docs agents — prompts/{test_plan,tests,docs}.v1.md, orchestrator/agents/generic.py, tests/test_generic_agents.py
- [ ] **Step 3.6** Security review — orchestrator/agents/security.py, tests/test_security_agent.py
- [ ] **Step 3.7** Codebase scan (brownfield) — orchestrator/agents/analysis.py, prompts/analysis.v1.md, tests/test_analysis_agent.py

## Phase 4: Pipeline & CLI
- [ ] **Step 4.1** Pipeline — orchestrator/pipeline.py, tests/test_pipeline.py
- [ ] **Step 4.2** Build runner — orchestrator/build_runner.py, tests/test_build_runner.py
- [ ] **Step 4.3** CLI — orchestrator/cli.py, orchestrator/__main__.py, tests/test_cli.py

## Phase 5: Scenarios
- [ ] **Step 5.1** Greenfield scenario — scenarios/greenfield/requirement.md, run with --mode record
- [ ] **Step 5.2** Brownfield scenario — scenarios/brownfield/, run with --baseline
- [ ] **Step 5.3** Ambiguous scenario — scenarios/ambiguous/, pause + clarifications + resume
- [ ] **Step 5.4** Re-plan demo — modify design, re-run, verify only dependent nodes re-ran
- [ ] **Step 5.5** Failure injection — invalid output -> retries -> rollback -> safe_stop

## Phase 6: CI & Docs
- [ ] **Step 6.1** CI — .github/workflows/ci.yml
- [ ] **Step 6.2** AI_USAGE.md — AI usage documentation
- [ ] **Step 6.3** README and summary — full documentation with Mermaid, walkthroughs, metrics
- [ ] **Step 6.4** Clean clone — verify fresh clone works in replay mode, tag v1.0