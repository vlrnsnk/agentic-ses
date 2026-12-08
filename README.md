# Agentic SDLC Orchestrator

A Python 3.11 orchestration engine for requirement → design → code → tests → docs → security → release as a DAG with gates, approvals, retries, rollback, audit log, and metrics.

## Quick Start

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -e .

# Run tests
pytest -q

# Run orchestrator (replay mode, no API key needed)
python -m orchestrator run --requirement scenarios/greenfield/requirement.md --run-id test-run --mode replay
```

## Project Structure

```
orchestrator/         # Core orchestration engine
├── hashing.py        # SHA-256 utilities
├── models.py         # Pydantic models (Status, NodeSpec, Artifact, etc.)
├── graph.py          # Dependency graph (topological sort, ready nodes)
├── audit.py          # Tamper-evident JSONL audit log
├── state.py          # Run state with lineage tracking
├── context.py        # Run context for node handlers
├── gates.py          # Entry/exit gate implementations
├── policy.py         # Policy guardrails (paths, secrets, commands, network, cost)
├── approvals.py      # Approval providers (auto, CLI, file, replay)
├── workspace.py      # Git-backed workspace with checkpoint/rollback
├── engine.py         # Execution engine (DAG, retries, parallel, replan)
├── metrics.py        # Reliability metrics from audit log
├── llm/              # LLM client abstraction
│   ├── base.py       # LLMClient protocol
│   ├── anthropic_client.py
│   ├── fake.py
│   ├── replay.py     # Record/replay fixtures
│   └── structured.py # Schema-validated JSON output
├── agents/           # Pipeline agents
│   ├── base.py       # Agent base class
│   ├── requirements.py
│   ├── design.py
│   ├── implement.py
│   ├── generic.py    # Test-plan, tests, docs agents
│   ├── security.py
│   └── analysis.py   # Brownfield codebase analysis
├── pipeline.py       # Pipeline builder
├── build_runner.py   # Maven test runner
└── cli.py            # Command-line interface
tests/                # Test suite
prompts/              # Agent prompt templates
docs/                 # Documentation
scenarios/            # Example scenarios
```

## Replay Mode

Replay mode uses pre-recorded LLM fixtures (no API key required):

```bash
python -m orchestrator run --requirement scenarios/greenfield/requirement.md --run-id my-run --mode replay
```

## Live Mode

Live mode requires an Anthropic API key:

```bash
export ANTHROPIC_API_KEY=your-key-here
python -m orchestrator run --requirement scenarios/greenfield/requirement.md --run-id my-run --mode live
```

## License

MIT