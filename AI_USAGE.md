# AI Usage and Ownership

## How AI Was Used

**Claude Code** with a free **Nemotron model (via OpenRouter)** built the orchestrator step by step from `docs/STEPS.md` following the rules in `CLAUDE.md`.

**Hooks in `.claude/`** enforce:
- Blocked dangerous commands (`rm -rf`, `git push --force`, `cat .env`, `curl | sh`, `sudo`)
- Auto-format on edit via `ruff format`

**Permission allowlist** in `.claude/settings.json` permits only:
- `pytest`, `ruff`, `git add/commit/status/diff`, `mvn`

**Runtime agents inside the orchestrator:**
- **Haiku 5.5** (`claude-haiku-5-5`) — default for most pipeline agents
- **Sonnet 5.5** (`claude-sonnet-5-5`) — used for `implement` and `tests` agents

## Human Review

Every step was reviewed by:
- Running the test suite (`pytest -q`)
- Checking diffs (`git diff`)

Human decisions were limited to:
1. **Scope** — accepting the project structure and pipeline design
2. **Clarifications** — resolving ambiguities in requirements (e.g., "Make links safer" → `clarifications.json`)
3. **Accepting the open-redirect finding** — security agent flagged it; human chose to keep it as a documented risk
4. **Falling back on brownfield** — when greenfield artifacts didn't cleanly apply, human approved reusing the baseline

## Validation

Validation strategy:
- **pytest** — unit and integration tests for every component
- **ruff** — lint (`ruff check .`) and format (`ruff format --check .`)
- **Compile and test gates** — pipeline exit gates (`json_valid`, `tests_passed`, `no_high_findings`)
- **Record/replay** — deterministic offline runs via `RecordReplayClient` (no network calls in tests)

## Cost

Real spend of the agents was about **<FILL: console total>**.