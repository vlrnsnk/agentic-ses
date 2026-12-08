## Step 0.1 Init
Files: pyproject.toml, .gitignore, README.md (stub), PLAN.md (checklist of every step id below, unticked), orchestrator/__init__.py, tests/test_smoke.py
Do: pyproject with pydantic, pytest, pytest-asyncio, ruff, anthropic, httpx; ruff line-length 100; pytest asyncio_mode=auto. .gitignore: .env, workspaces/, __pycache__, .venv, .pytest_cache. Create venv instructions in README.
Test: smoke test asserts True. Done: `pytest -q` green.
Commit: chore: init repo, plan, claude rules

## Step 0.2 Hooks and permissions
Files: .claude/settings.json, .claude/hooks/block_dangerous.sh, .claude/hooks/format.sh, PLAN.md
Do:
1. .claude/settings.json (exact content):
{
  "permissions": {
    "allow": [
      "Bash(pytest:*)", "Bash(python -m pytest:*)", "Bash(.venv/bin/pytest:*)",
      "Bash(ruff:*)", "Bash(.venv/bin/ruff:*)",
      "Bash(git add:*)", "Bash(git commit:*)", "Bash(git status:*)", "Bash(git diff:*)",
      "Bash(mvn:*)"
    ],
    "deny": [
      "Read(./.env)", "Read(./.env.*)",
      "Bash(git push:*)", "Bash(rm -rf:*)", "Bash(curl:*)"
    ]
  },
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash",
        "hooks": [{ "type": "command", "command": ".claude/hooks/block_dangerous.sh" }] }
    ],
    "PostToolUse": [
      { "matcher": "Edit|Write",
        "hooks": [{ "type": "command", "command": ".claude/hooks/format.sh" }] }
    ]
  }
}
2. block_dangerous.sh: bash script. Read all stdin; extract tool_input.command with
   python3 (NOT jq): python3 -c 'import sys,json; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))'
   If the command matches (grep -E) any of: rm -rf, git push.*--force, git push.*-f( |$),
   cat .*\.env, curl.*\|.*(sh|bash), sudo
   then print a reason to stderr and exit 2. Otherwise exit 0.
3. format.sh: run `ruff format . >/dev/null 2>&1 || true` then exit 0. Do NOT run pytest.
4. chmod +x both scripts.
5. Regenerate PLAN.md: one line `- [ ] Step X.Y Title` for EVERY "## Step" heading in
   docs/STEPS.md (all of them, in order), with 0.1 ticked and 0.2 ticked.
Test (put these as shell checks in tests/test_hooks.py using subprocess):
- stdin {"tool_input":{"command":"rm -rf /"}} -> exit code 2
- stdin {"tool_input":{"command":"git push --force"}} -> exit code 2
- stdin {"tool_input":{"command":"cat .env"}} -> exit code 2
- stdin {"tool_input":{"command":"pytest -q"}} -> exit code 0
- settings.json parses as valid JSON and has the keys permissions and hooks
Commit: chore: claude code hooks and permissions

## Step 0.3 Architecture doc
Files: docs/architecture.md
Do: Mermaid diagrams only: (1) component diagram from CONTRACTS.md, (2) the pipeline DAG, (3) node state machine (PENDING->RUNNING->DONE/FAILED/AWAITING_APPROVAL/STALE). Short prose under each.
Commit: docs: architecture diagrams

## Step 1.1 Hashing and models
Files: orchestrator/hashing.py, orchestrator/models.py, tests/test_models.py
Do: implement exactly as in CONTRACTS.md.
Tests: NodeSpec defaults (max_retries 2); Status values; sha256_text("a") known digest; sha256_file matches sha256_text of same content; Artifact roundtrip via model_dump_json.
Commit: feat: core models and hashing

## Step 1.2 Graph
Files: orchestrator/graph.py, tests/test_graph.py
Tests: diamond graph (a->b,c->d) gives layers [[a],[b,c],[d]]; cycle raises GraphError; unknown dep raises; duplicate id raises; ready_nodes returns only nodes with all deps DONE and status PENDING/STALE; downstream("a") == {b,c,d}.
Commit: feat: dependency graph

## Step 1.3 Audit log
Files: orchestrator/audit.py, tests/test_audit.py
Do: append writes one JSON line with ts (ISO UTC), prev_hash (hash of previous record, "GENESIS" for first), hash = sha256 of the record JSON (sorted keys) without the hash field. verify() recomputes the chain.
Tests: 3 appends verify True; edit a middle line's cost_usd -> verify False; delete a line -> False; read_all returns dicts in order.
Commit: feat: tamper-evident audit log

## Step 1.4 State and lineage
Files: orchestrator/state.py, tests/test_state.py
Tests: save/load roundtrip; save is atomic (no .tmp left behind); producers_of/consumers_of from a hand-built lineage list.
Commit: feat: run state and lineage

## Step 1.5 Gates
Files: orchestrator/context.py, orchestrator/gates.py, tests/test_gates.py
Do: RunContext + Handler per CONTRACTS. Gates (arg = relative path, use ctx.workdir): artifact_exists; json_valid (file parses as JSON); no_open_questions (JSON key open_questions is empty list; if non-empty return ok=False, pause=True, reason lists them); tests_passed (test_report.json has "ok": true); no_high_findings (findings.json has no item with severity "high" or "critical"). run_gates handles unknown gate names as failure.
Tests: each gate pass and fail case using tmp_path, including reason text and the pause flag.
Commit: feat: entry/exit gates

## Step 1.6 Policy
Files: orchestrator/policy.py, tests/test_policy.py
Tests (table-driven, one row per rule): check_path blocks "/etc/passwd", "../x", ".env", ".git/config", allows "src/Main.java"; scan_secrets catches `AKIA[0-9A-Z]{16}`, `sk-ant-...`, "password = 'abc123'", allows normal text; check_command blocks the denylist, allows `mvn test`; scan_network flags `import requests`, `java.net.http`, `new Socket(`, allows plain code; check_cost over cap returns violation, under cap None.
Commit: feat: policy guardrails

## Step 1.7 Approvals
Files: orchestrator/approvals.py, tests/test_approvals.py
Do: AutoApprove always True. CliApproval uses input() (inject the input function for tests). FileApproval(dir): reads <dir>/<node_id>.json {"approved": bool}; if the file is missing, return False. ReplayApproval(decisions) returns decisions.get(node_id, False).
Tests: each provider, including a missing file and a rejection.
Commit: feat: approval providers

## Step 1.8 Workspace
Files: orchestrator/workspace.py, tests/test_workspace.py
Do: git via subprocess in root (set user.name/email locally). write() runs check_path and scan_secrets/scan_network on content; on violation raise PolicyError(violation). Returns Artifact with sha256 (produced_by="").
Tests: init creates a repo; write creates nested dirs; write of "../x" raises; write with a secret raises; checkpoint returns a sha; write a file, then rollback to the earlier sha removes it.
Commit: feat: workspace with checkpoint and rollback

## Step 1.9 Engine: single node
Files: orchestrator/engine.py, tests/test_engine_node.py
Do: Engine.__init__ builds Graph, RunState (all nodes PENDING), AuditLog at workdir/audit.jsonl, saves state to workdir/state.json after every transition. run_node(id): set RUNNING + audit "started"; run entry gates (fail -> FAILED, audit gate_failed, return False); await handler; record result artifacts in state.artifacts, add NodeState.inputs (artifacts produced by dependency nodes -> sha), append lineage entry, add cost; run exit gates (fail -> FAILED, audit gate_failed); success -> DONE, audit "passed".
Tests (dummy handlers writing a file): success path marks DONE with artifact and lineage; failing entry gate -> FAILED and handler never called; failing exit gate -> FAILED; audit chain verifies.
Commit: feat: engine single-node execution

## Step 1.10 Engine: sequential DAG
Files: orchestrator/engine.py, tests/test_engine_dag.py
Do: run(): loop { ready = graph.ready_nodes(statuses); if none -> break; for each ready node sequentially run_node; if a node FAILED -> break }. Return state.
Tests: 4-node linear dummy run all DONE in order (record order in a list); diamond order respects deps; a failure in b leaves d PENDING.
Commit: feat: engine sequential DAG run

## Step 1.11 Retries and safe-stop
Files: orchestrator/engine.py, tests/test_engine_retry.py
Do: on handler exception or exit-gate failure, if attempts < max_retries: attempts+=1, audit "retry", rerun; else FAILED and trigger safe_stop("retries exhausted: <node>"). Safe-stop also triggers when state.cost_usd > cost_cap_usd (check_cost) or a handler raises PolicyError. Safe-stop sets state.safe_stop, writes workdir/safe_stop.json {reason,node,ts}, audits "safe_stop", and run() ends.
Tests: handler fails once then passes -> DONE with attempts==1; always fails -> safe_stop.json exists, reason mentions node; cost over cap -> safe-stop; PolicyError -> immediate safe-stop (no retry).
Commit: feat: bounded retries and safe-stop

## Step 1.12 Rollback in engine
Files: orchestrator/engine.py, tests/test_engine_rollback.py
Do: for specs with mutates=True: sha = workspace.checkpoint() before the handler; on any failure (before retry or final fail) workspace.rollback(sha) and audit "rollback".
Tests: handler writes bad.txt then exit gate fails -> bad.txt gone after the failure, audit has "rollback"; a successful mutating node keeps its files.
Commit: feat: engine rollback on failure

## Step 1.13 Approvals and pause in engine
Files: orchestrator/engine.py, tests/test_engine_approval.py
Do: after exit gates pass, if requires_approval: audit approval_requested, status AWAITING_APPROVAL, call approvals.request(); True -> audit approved, DONE; False -> audit rejected, FAILED, no retry, run ends. If a gate result has pause=True: status AWAITING_APPROVAL, state.paused = reason, audit "paused", run() returns without failing. Calling run() again re-runs a paused node.
Tests: approve flow; rejection ends run; pause returns state.paused set, later run() after fixing the file finishes DONE.
Commit: feat: approval checkpoints and pause

## Step 1.14 Dynamic re-planning
Files: orchestrator/engine.py, tests/test_engine_replan.py
Do: at the start of run(), call detect_stale(): for each DONE node, compare each NodeState.inputs path/sha with the current sha256_file; on mismatch, mark that node and all graph.downstream() nodes STALE, audit "replan" with detail listing the nodes. STALE nodes re-run via ready_nodes. Untouched nodes stay DONE and are not re-run.
Tests: run a diamond to completion, modify the file produced by b (a dependency of d), run() again -> only d re-runs (count handler calls); no change -> zero re-runs.
Commit: feat: hash-based dynamic re-planning

## Step 1.15 Parallel layers
Files: orchestrator/engine.py, tests/test_engine_parallel.py
Do: in run(), run all ready nodes of a loop iteration with asyncio.gather (run_node is already async). Keep state/audit writes safe by using one asyncio.Lock.
Tests: two handlers each await asyncio.sleep(0.5) finish in < 0.8s; the join node starts only after both; audit chain still verifies.
Commit: feat: parallel paths with join

## Step 1.16 Metrics
Files: orchestrator/metrics.py, tests/test_metrics.py
Do: compute_metrics(audit_path) -> dict: success_rate (nodes with "passed" / distinct nodes started), retries, rollbacks, safe_stops, mttr_seconds (avg time from a node's first gate_failed/retry to its next passed; 0 if none), e2e_seconds (last ts - first ts), total_cost_usd, total_tokens. render_table(metrics) -> markdown table string.
Tests: a hand-written audit fixture yields known numbers.
Commit: feat: reliability metrics

## Step 2.1 LLM clients
Files: orchestrator/llm/__init__.py, orchestrator/llm/base.py, orchestrator/llm/anthropic_client.py, orchestrator/llm/fake.py, tests/test_llm_clients.py
Do: LLMResponse/LLMClient per CONTRACTS. FakeClient(responses: list[str]) pops in order, tokens = len(text)//4, cost 0. AnthropicClient reads ANTHROPIC_API_KEY from env, uses the anthropic SDK messages.create, computes cost from a PRICING dict at the top of the file (put per-million-token input/output prices for claude-haiku-5-5; check the Anthropic pricing page and leave a TODO comment with the date checked).
Tests: FakeClient order and exhaustion error; AnthropicClient with a mocked SDK object returns the parsed LLMResponse and computed cost.
Commit: feat: llm client interface and clients

## Step 2.2 Record/replay
Files: orchestrator/llm/replay.py, tests/test_replay.py
Do: RecordReplayClient(inner: LLMClient | None, mode: "live"|"record"|"replay", fixtures_dir: Path). key = sha256_text(model + system + user). record: call inner, save fixtures_dir/<key>.json. replay: load fixture or raise FixtureMissing(key, hint) (clear message). live: passthrough.
Tests: record then replay offline returns identical text; replay miss raises FixtureMissing; live never writes files.
Commit: feat: record/replay fixtures

## Step 2.3 Structured output
Files: orchestrator/llm/structured.py, tests/test_structured.py
Do: complete_structured(client, model_cls, *, system, user, model) -> (parsed, total_tokens, total_cost). Extract JSON (strip ``` fences, find first { to last }), validate with pydantic. On failure make ONE repair call ("Return only valid JSON matching this schema: <schema>. Previous output: ..."), then raise StructuredOutputError.
Tests with FakeClient: clean JSON; fenced JSON; JSON with prose around; malformed then repaired; malformed twice raises.
Commit: feat: schema-validated llm output

## Step 2.4 Cost wiring
Files: orchestrator/agents/__init__.py (empty), tests/test_cost_wiring.py
Do: nothing new in engine; add a test showing a handler returning NodeResult(cost_usd=1.5) twice with cost_cap_usd=2.0 triggers safe-stop after the second node.
Commit: test: cost cap safe-stop

## Step 3.1 Agent base
Files: orchestrator/agents/base.py, prompts/README.md, tests/test_agent_base.py
Do: Agent per CONTRACTS. prompts live in prompts/<name>.v1.md; loader reads the file. run(): build prompt, complete_structured, write artifacts via ctx.workspace, audit record (agent, model, input_hash, output_hash, tokens, cost), return NodeResult. Subclasses implement build_user_prompt and write_outputs(ctx, parsed) -> list[Artifact].
Tests: a tiny subclass with FakeClient writes its artifact and returns tokens/cost.
Commit: feat: agent base

## Step 3.2 Requirements agent
Files: prompts/requirements.v1.md, orchestrator/agents/requirements.py, tests/test_requirements_agent.py
Do: input = the requirement text (read workdir/requirement.md) plus workdir/clarifications.json if present. Output model: problem:str, assumptions:list[str], open_questions:list[str], risks:list[str]. Writes requirements.json. Prompt must say: list ambiguities as open_questions instead of guessing; with clarifications provided, open_questions must be empty.
Tests with FakeClient: well-defined requirement -> empty questions; vague one -> non-empty; clarifications text appears in the user prompt.
Commit: feat: requirements agent

## Step 3.3 Design agent
Files: prompts/design.v1.md, orchestrator/agents/design.py, tests/test_design_agent.py
Do: input = requirements.json (+ analysis.json if present). Output: openapi_yaml:str, data_model:str, tasks:list[{id,title,depends_on}]. Writes design/openapi.yaml, design/data-model.md, design.json (tasks).
Tests: with FakeClient the three files exist and tasks parse.
Commit: feat: design agent

## Step 3.4 Implement agent
Files: prompts/implement.v1.md, orchestrator/agents/implement.py, tests/test_implement_agent.py
Do: input = design.json + openapi. Output: files:list[{path,content}] for a Spring Boot (Java 17, Maven) app under src/. Every file is written via workspace.write (policy-checked). Prompt requires: pom.xml, controller, service, repository (in-memory), model, application.properties.
Tests: FakeClient returns 2 files -> both written; a file with path "../evil" -> PolicyError raised; a file containing a secret -> PolicyError.
Commit: feat: implementation agent

## Step 3.5 Test-plan, tests, docs agents
Files: prompts/{test_plan,tests,docs}.v1.md, orchestrator/agents/generic.py, tests/test_generic_agents.py
Do: one FileOutputAgent(name, prompt_file, inputs: list[str], output_dir) reusing the files output model. test_plan -> test-plan.md; tests -> src/test/java/...; docs -> docs/API.md + README section. Inputs are named artifacts.
Tests: each variant with FakeClient writes expected paths.
Commit: feat: test-plan, test and docs agents

## Step 3.6 Security review
Files: orchestrator/agents/security.py, tests/test_security_agent.py
Do: deterministic pass first: run scan_secrets and scan_network over all workdir/src files; then one LLM review (prompt prompts/security.v1.md) returning findings:list[{severity,rule,detail}]. Merge into findings.json.
Tests: planted secret yields a high finding without any LLM call; a clean tree plus FakeClient with no findings gives an empty list.
Commit: feat: security review

## Step 3.7 Codebase scan (brownfield)
Files: orchestrator/agents/analysis.py, prompts/analysis.v1.md, tests/test_analysis_agent.py
Do: deterministic file tree + the first 2KB of each file (cap 40 files), then the LLM returns impacted_files, impacted_apis, data_flows, risks -> analysis.json.
Tests: tree scan on a tmp dir; FakeClient output parsed to analysis.json.
Commit: feat: codebase analysis agent

## Step 4.1 Pipeline
Files: orchestrator/pipeline.py, tests/test_pipeline.py
Do: build_pipeline(brownfield: bool, llm) -> (specs, handlers). Exit gates: requirements: json_valid:requirements.json, no_open_questions:requirements.json; design: artifact_exists:design/openapi.yaml; implement: mutates=True; tests: tests_passed:test_report.json; security: no_high_findings:findings.json; release: requires_approval=True. A test_runner handler (Step 4.2 provides the real one; for now write {"ok": true, "skipped": true}).
Tests: with FakeClient responses queued per agent, a full greenfield run finishes DONE; graph layers match the intended DAG.
Commit: feat: sdlc pipeline

## Step 4.2 Build runner
Files: orchestrator/build_runner.py, tests/test_build_runner.py
Do: run_tests(workdir, skip_build: bool) -> NodeResult. skip_build writes test_report.json {"ok": true, "skipped": true, "note": "build skipped"}. Otherwise run `mvn -q test` (via check_command first), capture output into test_output.txt, and write {"ok": returncode==0, "skipped": false}.
Tests: skip path; the real path with subprocess mocked (pass and fail).
Commit: feat: build and test runner

## Step 4.3 CLI
Files: orchestrator/cli.py, orchestrator/__main__.py, tests/test_cli.py
Do: argparse. `run --requirement FILE --run-id ID --mode live|record|replay --approve auto|cli|file --baseline DIR --skip-build --cost-cap 3.0`; `metrics RUN_ID`. Copies the requirement to workdir/requirement.md; copies the baseline into the workspace when given. Fixtures in fixtures/. Prints the metrics table at the end.
Tests: argument parsing; a replay-mode run with prepared fixtures (use FakeClient via a test hook) exits 0.
Commit: feat: cli

## Step 5.1 Greenfield scenario
Do (manual run, then commit): scenarios/greenfield/requirement.md = "Build a URL shortener REST API: create short link, redirect, click analytics per link." Run with --mode record using a real key and cost cap 1.5. Fix prompts if outputs are bad (re-record only the changed agent). Commit workspaces output copied to runs/greenfield/ (src, design, audit.jsonl, metrics.md, state.json) + fixtures/.
Commit: feat: greenfield scenario run

## Step 5.2 Brownfield scenario
scenarios/brownfield/baseline/ = copy of runs/greenfield/ source. requirement.md = "Add link expiry and per-IP rate limiting." Run with --baseline, record. analysis.json must list impacted files. Commit runs/brownfield/.
Commit: feat: brownfield scenario run

## Step 5.3 Ambiguous scenario
scenarios/ambiguous/requirement.md = "Make links safer." First run pauses with open_questions (state.paused set). Create clarifications.json (answers: block known malware domains, no auth changes), run again; it resumes and completes. Commit both audit trails.
Commit: feat: ambiguous scenario with pause and resume

## Step 5.4 Re-plan demo
Test + committed log: complete a replay run, modify design/openapi.yaml, run again; assert only dependent nodes re-ran and audit has a "replan" record. Save the audit excerpt to runs/replan/.
Commit: feat: replan demonstration

## Step 5.5 Failure injection (never cut)
Test + committed log: a handler (or FakeClient output) that produces invalid output on every attempt -> retries x2 -> rollback -> safe_stop.json. Assert all four audit decisions appear. Save to runs/failure-injection/.
Commit: test: failure injection

## Step 6.1 CI
Files: .github/workflows/ci.yml. Run ruff + pytest on push (Python 3.11), no secrets, no network.
Commit: ci: ruff and pytest

## Step 6.2 AI_USAGE.md
Do: where AI was used (Claude Code with Nemotron to build; Haiku as runtime agents), what was human-reviewed, validation (tests, hooks, record/replay), cost spent (I will supply the real figure). Leave `<FILL: real spend>` placeholders.
Commit: docs: ai usage and ownership

## Step 6.3 README and summary
Do: architecture overview with the Mermaid diagrams, control flow, key decisions, risks and trade-offs, assumptions, limitations, setup (venv, replay mode needs no API key), testing approach, three scenario walkthroughs linking runs/, metrics tables from the real runs, final engineering summary (plan/rationale, artifacts, risks, assumptions, limitations).
Commit: docs: readme and engineering summary

## Step 6.4 Clean clone
Do: clone into a temp dir, follow the README exactly in replay mode, fix gaps, tag v1.0.
Commit: chore: clean-clone fixes
