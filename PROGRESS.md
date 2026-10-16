# PROGRESS

Plan: `docs/plan.md`. Newest log entry on top. Claude Code updates Current position, the status board (Built), the Numbers ledger and the Learning backlog after every step. Chetan ticks Learned (optional; it never blocks building).

## Current position
- **Phase:** 1 - Engineering base
- **Current step:** M02.2 - Coverage and edge-case tests
- **Next step:** M03.1 - Docker Compose Postgres

## Status board

| Step | Title | Built | Built on | Learned | Learned on |
| --- | --- | --- | --- | --- | --- |
| M00.1 | Starter in repo, 31 tests | [x] | 2026-10-14 | [ ] |  |
| M00.2 | Domain primer (optional reading) | [ ] |  | [ ] |  |
| M01.1 | uv project | [x] | 2026-10-16 | [ ] |  |
| M01.2 | pre-commit and CI | [x] | 2026-10-16 | [ ] |  |
| M02.1 | src layout and pytest | [x] | 2026-10-16 | [ ] |  |
| M02.2 | Coverage and edge-case tests | [ ] |  | [ ] |  |
| M03.1 | Docker Compose Postgres | [ ] |  | [ ] |  |
| M03.2 | Schema and Alembic | [ ] |  | [ ] |  |
| M04.1 | SQLAlchemy repositories | [ ] |  | [ ] |  |
| M04.2 | Audit hash chain on Postgres | [ ] |  | [ ] |  |
| M05.1 | FastAPI read endpoints | [ ] |  | [ ] |  |
| M05.2 | Approve and execute endpoints (Gate 1) | [ ] |  | [ ] |  |
| M06.1 | Synthetic generator | [ ] |  | [ ] |  |
| M06.2 | Reconciliation scoring | [ ] |  | [ ] |  |
| M07.1 | Rendered PDFs and PNGs | [ ] |  | [ ] |  |
| M08.1 | VLM extraction | [ ] |  | [ ] |  |
| M08.2 | E1 evaluation | [ ] |  | [ ] |  |
| M09.1 | CBP rulings test set | [ ] |  | [ ] |  |
| M09.2 | HTS subtree expansion | [ ] |  | [ ] |  |
| M10.1 | Keyword and BM25 | [ ] |  | [ ] |  |
| M10.2 | Vector baseline | [ ] |  | [ ] |  |
| M11.1 | LLM navigator | [ ] |  | [ ] |  |
| M11.2 | E2 run (Gate 2) | [ ] |  | [ ] |  |
| M12.1 | GEPA E8 (stretch) | [ ] |  | [ ] |  |
| M13.1 | TMS and terminal MCP | [ ] |  | [ ] |  |
| M13.2 | Broker MCP with risk labels | [ ] |  | [ ] |  |
| M14.1 | LangGraph agent | [ ] |  | [ ] |  |
| M14.2 | Prompt-injection tests | [ ] |  | [ ] |  |
| M15.1 | Temporal workflow | [ ] |  | [ ] |  |
| M15.2 | Idempotent execute and crash test | [ ] |  | [ ] |  |
| M16.1 | Queue and case view | [ ] |  | [ ] |  |
| M16.2 | Evidence view, approve, SSE | [ ] |  | [ ] |  |
| M17.1 | One-command demo | [ ] |  | [ ] |  |
| M18.1 | Tracing and cost (Gate 3) | [ ] |  | [ ] |  |
| M19.1 | results.md | [ ] |  | [ ] |  |
| M19.2 | README, diagram, demo, v1.0 tag | [ ] |  | [ ] |  |
| M20.1 | Interview readiness | [ ] |  | [ ] |  |

Phase 4 milestones (planned in steps later): M21 Customer discovery · M22 Scale evaluation · M23 Read-only integrations · M24 Security and multiple users · M25 Pilot (Gate 4).

## Gates

| Gate | Test | Status | Date |
| --- | --- | --- | --- |
| Gate 1 | Slice reproducible; settlement math fully tested; evidence on every finding; case runs end to end through the API on Postgres in CI | not yet | |
| Gate 2 | Each AI part beats its baseline or is dropped; E1 and E2 in results/ | not yet | |
| Gate 3 | 0 duplicate writes under crashes; 0 unauthorised writes from injected documents; proposal < 5 min | not yet | |
| Gate 4 | Partner-measured savings | not yet | |

## Numbers ledger

| Metric | Value | Step | Date | Source file |
| --- | --- | --- | --- | --- |
| Tests passing (pytest) | 32 | M02.1 | 2026-10-16 | tests/ (`uv run pytest -v`) |
| CI runs green | 1 | M01.2 | 2026-10-16 | https://github.com/chetangadhiya5062/freight-exception-copilot-v2/actions/runs/38849390190 |
| Tests passing | 31 | M01.1 | 2026-10-16 | tests/ (`uv run python -m unittest`) |
| Tests passing | 31 | M00.1 | 2026-10-14 | tests/ |

## Learning backlog
Passive list of concepts from Built steps. It never blocks building. Remove a line once you own it.

- M02.1: src layout, editable install, build backend (hatchling), pytest (fixtures, conftest.py, parametrize, pytest.raises), import modes
- M01.2: pre-commit hooks, ruff (lint vs format), GitHub Actions (workflow, job, step, runner), CI, `uv sync --locked`, shell script basics (`set -euo pipefail`, `read`)
- M01.1: uv, pyproject.toml, virtual environments (.venv), lock files (uv.lock), .python-version, unittest discovery and why tests/ needs __init__.py

## Log

## M02.1 - src layout and pytest (2026-10-16)
**Phase / milestone:** Phase 1 / M02 Package layout and tests
**Goal:** Package under src/, installed by uv, tests in pytest style
**Gate:** 31+ tests pass under pytest - MET (evidence: `uv run pytest -v` -> `collected 32 items` ... `32 passed in 0.09s`)
**Files:** src/freight_exceptions/ - package moved from repo root; src/freight_exceptions/cli.py - ROOT is parents[2]; pyproject.toml - hatchling build, pytest dev dep, pytest config; uv.lock - re-locked; tests/conftest.py - data_dir, scenario_dir, rates fixtures; tests/test_core.py, tests/test_workflow.py - pytest style, no sys.path; tests/__init__.py - removed; .github/workflows/ci.yml, scripts/commit.sh - run pytest; CLAUDE.md rule 8, README.md - pytest and src/; docs/decisions/ADRs.md - ADR-006
**Concepts used:** src layout, editable install, pytest fixtures, parametrize
**Decisions:** src layout + hatchling - tests import the installed package, not the folder - sys.path insertion rejected; `--import-mode=importlib` - no tests/__init__.py needed (ADR-006)
**How to run:** `uv sync` ; `uv run pytest -v` ; `uv run python -m freight_exceptions.cli`
**Tests:** added 1 (parametrize split of the duty-free check), total passing 32
**Numbers:** tests passing 32 (pytest)
**Problems and fixes:** leftover freight_exceptions/__pycache__ at the old path - removed
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M02.2 - Coverage and edge-case tests

## M01.2 - pre-commit and CI (2026-10-16)
**Phase / milestone:** Phase 1 / M01 Repo and CI
**Goal:** Lint and format on every commit, and CI on every push
**Gate:** A push triggers a green CI run - MET (evidence: `gh run list` -> push of 2e89888, status completed, conclusion success, https://github.com/chetangadhiya5062/freight-exception-copilot-v2/actions/runs/38849390190). Local evidence: `uv run pre-commit run --all-files` -> ruff check Passed, ruff format Passed; `uv run python -m unittest` -> Ran 31 tests OK; commit.sh tested in a throwaway clone with a local bare remote (n -> "Aborted.", y -> committed and pushed, .commit-msg removed, missing .commit-msg -> refused; no stdin -> clear error, `-y` skips the prompt)
**Files:** pyproject.toml - dev group (ruff, pre-commit) and ruff config; uv.lock - re-locked; .pre-commit-config.yaml - local ruff check/format hooks via uv; .github/workflows/ci.yml - uv sync, lint, format check, tests; scripts/commit.sh - shows files and message, lints, tests, asks y/N, commits, pushes; freight_exceptions/, tests/, README.md - one-time ruff fix and format (no logic change; lambda in load_scenario made a def)
**Concepts used:** pre-commit, ruff, GitHub Actions, CI, lock file
**Decisions:** pre-commit hooks run `uv run ruff` - one ruff version from uv.lock for hooks and CI - ruff-pre-commit mirror rejected (second pinned version); rules E,F,I,B with E501 ignored - formatter owns line length - wider UP/RUF sets deferred
**How to run:** `uv sync` ; `uv run pre-commit install` (once) ; `uv run pre-commit run --all-files` ; `./scripts/commit.sh` (or `-y` when there is no terminal)
**Tests:** added 0, total passing 31 (also `python -m unittest discover -s tests -v`: 31 OK)
**Numbers:** none
**Problems and fixes:** 76 ruff findings under the user default rule set - project config selects E,F,I,B; ruff 0.17 also formats Python blocks in README.md (accepted); commit.sh exited silently from the `!` prompt (no stdin for y/N) - added an error message and a `-y` flag
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M02.1 - src layout and pytest (needs M00 Learned first, rule 2)

## M01.1 - uv project (2026-10-16)
**Phase / milestone:** Phase 1 / M01 Repo and CI
**Goal:** Run the starter and its tests under uv on Python 3.12
**Gate:** `uv run python -m unittest` passes 31 tests - MET (evidence: `Ran 31 tests in 0.014s` / `OK`)
**Files:** pyproject.toml - project metadata, Python >=3.12, no dependencies, not packaged; .python-version - pins 3.12; uv.lock - lock file; tests/__init__.py - makes bare unittest discovery find tests/; .gitignore - checked, already lists .venv/ and .commit-msg
**Concepts used:** uv, pyproject.toml, virtual environment, lock file, unittest discovery
**Decisions:** `[tool.uv] package = false` - starter runs as `python -m` from the repo root - src layout/build backend deferred to M02.1
**How to run:** `uv run python -m unittest` ; `uv run python -m freight_exceptions.cli data/scenario_mscu8849201`
**Tests:** added 0, total passing 31 (also `python -m unittest discover -s tests -v`: 31 OK)
**Numbers:** tests passing 31
**Problems and fixes:** bare `python -m unittest` found 0 tests because tests/ was not a package - added tests/__init__.py
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M01.2 - pre-commit and CI

## M00.1 - Starter in the repo (2026-10-14)
**Phase / milestone:** Phase 0 / M00 Foundations
**Goal:** Starter slice, design doc and plan in the repo
**Gate:** `python3 -m unittest discover -s tests` passes 31 tests - MET
**Files:** freight_exceptions/ - starter modules; docs/ - design doc, plan, learning plan
**Concepts used:** -
**Decisions:** see docs/decisions/ADRs.md (ADR-001 to ADR-005)
**How to run:** `python3 -m unittest discover -s tests -v`
**Tests:** total passing 31
**Numbers:** tests passing 31
**Problems and fixes:** none
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M00.2 - Domain primer (learn-only), in parallel with M01.1

**Original entry (archived PROGRESS.md):**

### 14 Oct 2026 — Before the sprint
- Built: starter vertical slice (31 tests passing), design doc (docs/design.md), sprint plan (docs/sprint.md).
- Next: Day 1 of docs/sprint.md (tooling, GitHub repo, CI).
