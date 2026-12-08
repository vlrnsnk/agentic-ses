# Prompts Directory

This directory contains the system prompts for each agent. Each agent has its own prompt file named `<agent_name>.v1.md`.

## Prompt Files

- `requirements.v1.md` — Requirements agent prompt
- `analysis.v1.md` — Codebase analysis (brownfield) agent prompt
- `design.v1.md` — Design agent prompt
- `implement.v1.md` — Implementation agent prompt
- `test_plan.v1.md` — Test plan agent prompt
- `tests.v1.md` — Tests agent prompt
- `docs.v1.md` — Documentation agent prompt
- `security.v1.md` — Security review agent prompt

## Versioning

The `.v1` suffix indicates the prompt version. When a prompt is updated in a backward-incompatible way, increment the version (e.g., `.v2.md`) and update the agent's `prompt_file` attribute.

## Loading

Prompts are loaded by the `Agent` base class via `_load_prompt()`, which reads from this directory relative to the orchestrator package.