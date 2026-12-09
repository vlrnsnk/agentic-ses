# Rules (apply every session)
Project: Python 3.11 agentic SDLC orchestrator. It runs requirement -> design -> code -> tests -> docs -> security -> release as a DAG with gates, approvals, retries, rollback, audit log, metrics.

1. First read docs/CONTRACTS.md and the single step named in my message from docs/STEPS.md.
2. Do ONLY that step. Never start another one. Only touch files the step lists.
3. Tests first: write them, run them, see them fail, then write code until they pass.
4. Use ONLY names/signatures from CONTRACTS.md. Do not rename or add public API. If a contract looks wrong, STOP and tell me.
5. Allowed deps: pydantic, pytest, pytest-asyncio, ruff, anthropic, httpx. Nothing else.
6. Before committing run: `ruff check . && ruff format . && pytest -q`. Never commit red.
7. No network calls in tests. Never read .env.
8. Finish: tick the step in PLAN.md, make ONE commit with the step's message, print `git diff --stat HEAD~1` and a 3-line summary, then STOP.
9. Same failure twice: stop and report the exact error. Do not rewrite unrelated code.
10. A PreToolUse hook blocks any Bash command whose text contains: rm -rf, sudo, git push --force, cat .env, or curl piped to sh. This includes echo/printf/heredocs, test one-liners and commit messages that merely mention them. Never try to test or bypass the hook by running such commands. If a command is blocked, reword it so those strings do not appear, and never edit .claude/ hooks or settings to get around it. The hook is already covered by tests/test_hooks.py.
11. Commands (run from repo root, venv active; if it is not, use .venv/bin/ prefix):
    - Tests: `pytest -q` (single file: `pytest -q tests/test_x.py`, single test: `pytest -q -k name`)
    - Lint: `ruff check .` (auto-fix simple issues: `ruff check --fix .`)
    - Format: `ruff format .`
    Only `ruff format .` runs automatically after each Edit/Write (PostToolUse hook). Tests and lint do NOT run automatically: run them yourself, and always before committing (rule 6).
12. The formatter may rewrite a file right after you edit it. Before editing the same file again, re-read it. If an edit fails with "Couldn't edit file", re-read the file and retry, or rewrite the whole file.
13. Never run `env`, `printenv`, `echo $VAR`, or `export` for any API key or secret variable, and never run the orchestrator in record or live mode. Recording runs are done manually by me.
