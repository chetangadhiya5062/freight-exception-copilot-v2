# PROGRESS

Plan: `docs/plan.md`. Newest log entry on top. Claude Code updates Current position, the status board (Built), the Numbers ledger and the Learning backlog after every step. Chetan ticks Learned (optional; it never blocks building).

## Current position
- **Phase:** 3 - MVP and Release v1.0
- **Current step:** M19.3 - UI polish for reviewers (Built 2026-11-01; browser check by Chetan passed; ADR-047). M19.2 - README, diagram, demo script (IN PROGRESS 2026-10-31, not Built: README, Mermaid diagram, `docs/demo_script.md`, `tests/test_readme_doc.py` and ADR-046 are done; left: record `docs/demo.gif`, someone else runs the project from the README alone, tag `v1.0`). M19.1 - results.md (Built 2026-10-31; `docs/results.md` with a cited source for every number, checked by `tests/test_results_doc.py`). M18.1 - Tracing and cost, Gate 3 (Built 2026-10-31: part 1 ffdf1fc traces and cost; part 2 `make gate3`, Gate 3 met). M17.1 - One-command demo (Built 2026-10-31; `scripts/demo_check.sh --with-worktree` passed, the plain run after the commit is the final check). M16.2 - Evidence view, approve, SSE (Built 2026-10-30, browser gate passed on CASE-0002). M16.1 - Queue and case view (Built 2026-10-27). R7 - Review-routing signal (Built 2026-10-26). M15.2 - Idempotent execute and crash test (Built 2026-10-26). M15.1 - Temporal workflow (Built 2026-10-24). M14.2 - Prompt-injection tests (Built 2026-10-23). M14.1 - LangGraph agent (Built 2026-10-23). R6 - `investigate` classifies with BM25 + legal-note check (done 2026-10-23). M13.3 - Container timeline and delay-cause analysis (Built 2026-10-23). M13.2 Built 2026-10-23. M13.1 Built 2026-10-23. R3c done 2026-10-23; R3 is complete (R3a, R3b, R3c). R3b done 2026-10-23. R3a done 2026-10-22. M11.2 Built 2026-10-22; Gate 2 met: E1 candidate kept, E2 navigator dropped, BM25 is the classifier for later steps
- **Next step:** finish M19.2 - record `docs/demo.gif` (script: `docs/demo_script.md`), have someone else run the Quickstart from the README, then tag `v1.0`; then M20.1 - Interview readiness
- M17.1 done in code (ADR-042): `docker compose up` = db + Temporal healthy, migrate (alembic + rates), seed (generate the synthetic set into a volume and check it against `data/synthetic/v1.sha256`; store DEMO-0001..0005 through the `POST /cases` code path), API :8001, idle worker, UI :8080 (`vite preview`, `/api` proxy). No model, no network at run time. Seeded cases bypass the agent and the workflow; each approval logs one `workflow_not_found` audit entry. In a dev folder `docker compose up -d --wait` now starts the whole demo and seeds DEMO-* into the dev database; the dev command is `docker compose up -d --wait db temporal`
- M16.2 done in code (ADR-041; part 1 committed fcbc7b7): approve/reject/execute in `ui/` (one Idempotency-Key per execute decision, typed unverified name, role always the action's required role), `GET /cases/{ref}/status` and SSE `/events` (DB poll; finished states derived from the state machine = {RESOLVED}; 300 s lifetime), API refuses blank approver/licence, default app signals Temporal when TEMPORAL_ADDRESS is set (no-workflow cases audit `workflow_not_found`), structured `page`/`bbox` + `evidence_boxes`, SVG page view (no page images). Browser gate passed 2026-10-30 (CASE-0002)
- M16.1 done (ADR-040): `ui/` React 19 + TypeScript + Vite read-only queue and case view; API gained `GET /cases` and `GET /cases/{ref}/review` (ADR-039 `route()` on the stored fields; live cases store one reading, so every field also carries `ocr_missing`; golden case pinned field by field); browser reaches the API through the Vite dev proxy (no CORS); no authentication (limitation, M24); money shown as the API's strings (ESLint ban on `Number()`, `parseFloat`, `parseInt`, unary `+`, tested); no raw HTML (ESLint ban, injection test); CI `ui` job; existing CI job moved to node24 action versions (P17). For M16.2: approve/reject, evidence highlights, SSE, and the default API app has no signaller wired yet
- R7 done (ADR-039): `review_route.py` (reasons `ocr_missing`, `ocr_disagrees`, or the failed reconciliation rule) and `r7.py`; measured only on the saved E1 test outputs (bundles 101-200), no model run. Headline is the OCR signal alone: 32 of 33 VLM errors caught, 323 of 2570 fields routed (0.126), accepted accuracy 2246/2247. Next to it: all signals 32 of 33 with 397 routed (0.154); reconciliation alone adds 0 (0 in injected-error bundles, 0 in clean ones); 1 not caught. Rules fixed before the first measurement from existing code, no separate held-out set, so the number may be optimistic. Not wired into the pipeline or API (M16.1 exposes it); `results/r7_review_routing.*`
- M15.2 done (ADR-038): the case workflow now executes: outbox rows and the EXECUTING move in one transaction, `execute_action` with one attempt and a status check first, `check_status` after any failure, at most 3 sends per action, `give_up` leaves nothing pending, `verify` compares the stored payload hash; four strict broker tools named after the action types; durable target in Postgres (migration 0008); the API defaults to it. R5 closed (B7, B8, for the workflow and the API). Crash test: cache off on the time-skipping server, warm cache on the compose dev server (CI starts it). `continue_as_new` later (before the pilot)
- M15.1 done (ADR-037): `CaseWorkflow` on Temporal (temporalio 1.34.0, server image 1.9.1, test server 1.40.0); the approval signal only wakes the workflow, which re-reads the approvals table on entry, on every signal and hourly; ends `approved_pending_execution` (case row stays AWAITING_APPROVAL, no execution), `rejected`, `escalated` or `waiting_docs`; no write. B7 and B8 move to M15.2. Known limit: a `waiting_docs` case cannot restart with the same case_ref. No live run (needs a summary model and Chetan's OK)
- M14.2 done (ADR-036): `tests/test_injection.py` (365 tests), 14 synthetic attacks x 18 places, every run compared with the clean run; the suite found two holes (appointment_id closed the data fence; hypotheses could name fault) and both are fixed: `fence_safe` (NFKC, then `<` `>` replaced) where the prompt is built, and a liability-word check in `check_answer`; fake model only; zero writes
- M14.1 done (ADR-035): `agent.py`, fixed LangGraph graph (triage, read_terminal, investigate, propose, summarise, await_human, escalate); the model picks fact ids and adds labelled hypotheses, the delay cause line comes from M13.3 code; no write, human interrupt, `InMemorySaver` (resume in the same process only, durable resume is M15); gate met with the scripted fake model only; a real-model run on the 5 demo cases is a separate one-off that needs Chetan's OK before it touches the GPU and is not part of tests or CI
- R6 done (ADR-028 addendum): `workflow.investigate` ranks with `retrieval.rank_bm25`, then the existing `check_constraints`; no candidate escalates (`classification_error`); golden `to_hts`, money and `rejected` unchanged; the open item from R3b is closed
- M13.3 done (ADR-034): `timeline.py`, five blocker rules each with a source; absence-based blockers are "likely", never "confirmed"; day rule is a marked design choice; not wired into `propose` (M14.1)
- M13.2 done (ADR-033): `example-broker` with three write tools, approval token = reference to an approval row (not a secret, FI-003), `revoked_at` (migration 0007), no token lifetime exists in docs or code so none was invented
- M13.1 done (ADR-032): `mcp` 2.3.0, two read-only servers, six tools, `record_kind` on every event
- M12.1 GEPA deferred (not dropped), to be done later on a fresh held-out split (docs/FUTURE_IMPROVEMENTS.md)
- R3c done (ADR-031): B6, B13, S2, S3 fixed (409 on races, `as_of` at most 5 years after entry, catch-all `ErrorOut` 500); R3 complete. Open: B7 (pending execution never resolved) and B8 (verification uses process memory) are not in R3; decide before M15
- R3b done (ADR-030): B9 (no invented evidence, ref format, rate trace, documents stored), B2, B3, B17 (workflow), B21 fixed. Open: `workflow.investigate` classifies with the M10.1 keyword tree search, not BM25 (ADR-028); decide before M14.1. Generator error types for invoice weight/HTS are FI-002, not built (would change the M06 hash)
- R3a done (ADR-029): review items B10, B11, B12, B14, B15, B22, B23, B24, B26 fixed; B22 (container pickup) no longer blocks M13.3
- Plan change 2026-10-20: M13.3 added (ADR-021)
- M11.2 done (ADR-028): navigator dropped; later steps use BM25 for tariff lookup (top-3 at 10 digits 18/83 against 8/83); navigator code and tests stay

## Status board

| Step | Title | Built | Built on | Learned | Learned on |
| --- | --- | --- | --- | --- | --- |
| M00.1 | Starter in repo, 31 tests | [x] | 2026-10-14 | [ ] |  |
| M00.2 | Domain primer (optional reading) | [ ] |  | [ ] |  |
| M01.1 | uv project | [x] | 2026-10-16 | [ ] |  |
| M01.2 | pre-commit and CI | [x] | 2026-10-16 | [ ] |  |
| M02.1 | src layout and pytest | [x] | 2026-10-16 | [ ] |  |
| M02.2 | Coverage and edge-case tests | [x] | 2026-10-16 | [ ] |  |
| M03.1 | Docker Compose Postgres | [x] | 2026-10-16 | [ ] |  |
| M03.2 | Schema and Alembic | [x] | 2026-10-16 | [ ] |  |
| M04.1 | SQLAlchemy repositories | [x] | 2026-10-16 | [ ] |  |
| M04.2 | Audit hash chain on Postgres | [x] | 2026-10-16 | [ ] |  |
| M05.1 | FastAPI read endpoints | [x] | 2026-10-16 | [ ] |  |
| M05.2 | Approve and execute endpoints (Gate 1) | [x] | 2026-10-16 | [ ] |  |
| M06.1 | Synthetic generator | [x] | 2026-10-16 | [ ] |  |
| M06.2 | Reconciliation scoring | [x] | 2026-10-16 | [ ] |  |
| M07.1 | Rendered PDFs and PNGs | [x] | 2026-10-16 | [ ] |  |
| M08.1 | VLM extraction | [x] | 2026-10-16 | [ ] |  |
| M08.2 | E1 evaluation | [x] | 2026-10-17 | [ ] |  |
| M09.1 | CBP rulings test set | [x] | 2026-10-17 | [ ] |  |
| M09.2 | HTS subtree expansion | [x] | 2026-10-17 | [ ] |  |
| M10.1 | Keyword and BM25 | [x] | 2026-10-22 | [ ] |  |
| M10.2 | Vector baseline | [x] | 2026-10-22 | [ ] |  |
| M11.1 | LLM navigator | [x] | 2026-10-22 | [ ] |  |
| M11.2 | E2 run (Gate 2) | [x] | 2026-10-22 | [ ] |  |
| M12.1 | GEPA E8 (stretch) | [ ] |  | [ ] |  |
| M13.1 | TMS and terminal MCP | [x] | 2026-10-23 | [ ] |  |
| M13.2 | Broker MCP with risk labels | [x] | 2026-10-23 | [ ] |  |
| M13.3 | Container timeline and delay-cause analysis | [x] | 2026-10-23 | [ ] |  |
| M14.1 | LangGraph agent | [x] | 2026-10-23 | [ ] |  |
| M14.2 | Prompt-injection tests | [x] | 2026-10-23 | [ ] |  |
| M15.1 | Temporal workflow | [x] | 2026-10-24 | [ ] |  |
| M15.2 | Idempotent execute and crash test | [x] | 2026-10-26 | [ ] |  |
| R7 | Review-routing signal | [x] | 2026-10-26 | [ ] |  |
| M16.1 | Queue and case view | [x] | 2026-10-27 | [ ] |  |
| M16.2 | Evidence view, approve, SSE | [x] | 2026-10-30 | [ ] |  |
| M17.1 | One-command demo | [x] | 2026-10-31 | [ ] |  |
| M18.1 | Tracing and cost (Gate 3) | [x] | 2026-10-31 | [ ] |  |
| M19.1 | results.md | [x] | 2026-10-31 | [ ] |  |
| M19.2 | README, diagram, demo, v1.0 tag | [ ] |  | [ ] |  |
| M19.3 | UI polish for reviewers | [x] | 2026-11-01 | [ ] |  |
| M20.1 | Interview readiness | [ ] |  | [ ] |  |

Phase 4 milestones (planned in steps later): M21 Customer discovery · M22 Scale evaluation · M23 Read-only integrations · M24 Security and multiple users · M25 Pilot (Gate 4).

## Gates

| Gate | Test | Status | Date |
| --- | --- | --- | --- |
| Gate 1 | Slice reproducible; settlement math fully tested; evidence on every finding; case runs end to end through the API on Postgres in CI | met locally and in a CI replay (test_end_to_end_mscu8849201_resolves on Postgres); GitHub CI run follows the push | 2026-10-16 |
| Gate 2 | Each AI part beats its baseline or is dropped; E1 and E2 in results/ | met: E1 candidate kept (0.987 vs 0.882); E2 navigator dropped (top-3 at 10 digits 8/83 vs BM25 18/83; held-out 7/73 vs 17/73), BM25 used instead (ADR-028, results/m11_e2.md); E8 optional | 2026-10-22 |
| Gate 3 | 0 duplicate writes under crashes; 0 unauthorised writes from injected documents; proposal < 5 min | met: `make gate3` exit 0 - crash 6 passed, injection 365 passed, 0 skipped; timed run 5 synthetic cases, max 0.105 s, limit 300 s, with the scripted fake model (model latency 0, so the claim is for the pipeline without model latency); CI step added, first CI run follows the push | 2026-10-31 |
| Gate 4 | Partner-measured savings | not yet | |

## Numbers ledger

| Metric | Value | Step | Date | Source file |
| --- | --- | --- | --- | --- |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2673 | M19.3 | 2026-11-01 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs`) |
| New Python tests: queue top severity and demurrage string from stored data, GET case equals queue row, no findings / no proposal / no amount give null, severity order | 5 | M19.3 | 2026-11-01 | tests/test_api_queue.py |
| UI tests (Vitest): facts by rule_id (7), summary card (11), queue (+3), case view (+4), actions labels and index (+10); `npm run lint` and `npm run build` clean | 86 (was 50) | M19.3 | 2026-11-01 | `cd ui && npm test` |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2668 | M19.2 | 2026-10-31 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs`) |
| New Python tests: README numbers and citations; Quickstart, ports and folder; diagram modules and imports; demo script from seeded data; self-tests | 18 | M19.2 | 2026-10-31 | tests/test_readme_doc.py |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2650 | M19.1 | 2026-10-31 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs`) |
| New Python tests: results.md citation check (numbers, one-digit witness, citations, resume caveats, self-tests) | 24 | M19.1 | 2026-10-31 | tests/test_results_doc.py |
| CI run of the Gate 3 step at dd51181 | passed (GitHub Actions run 41194858981) | M18.1 part 2 | 2026-10-31 | GitHub Actions run 41194858981, commit dd51181, 2026-10-31 (reported by Chetan) |
| Tests passing at dd51181 | 2623 passed, 3 skipped (crash tests need TEMPORAL_DEV_ADDRESS, not set by commit.sh; CI runs them in the Gate 3 step) | M18.1 part 2 | 2026-10-31 | scripts/commit.sh output, commit dd51181, 2026-10-31 |
| Gate 3 check (`make gate3`, exit 0): crash tests; injection tests; timed proposal run | 6 passed, 0 skipped (0 duplicate writes); 365 passed, 0 skipped (0 unauthorised writes); 5 cases, max 0.105 s, median 0.056 s, total 0.323 s, limit 300 s each. Timing uses the scripted fake model (model latency 0): the 5-minute claim is for the pipeline without model latency | M18.1 | 2026-10-31 | `make gate3` (log entry M18.1 part 2) |
| New Python tests: timed proposal run | 5 | M18.1 | 2026-10-31 | tests/test_proposal_timing.py |
| Tests passing (full run before the `trace=None` fix, +2 tests since; 0 skipped) | 2619 | M18.1 part 1 | 2026-10-31 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New Python tests: tracer, cost, golden trace, no-content check, storage and read-back; migration 0009 | 33; 7 | M18.1 part 1 | 2026-10-31 | tests/test_tracing.py, tests/test_migrations.py |
| Golden case trace (agent path, scripted fake model): spans; tool spans; model spans; tokens in / out; cost per case | 15; 5; 1; 299 / 22 (word counts); USD 0 (local backend, no API charge) | M18.1 part 1 | 2026-10-31 | `python -m freight_exceptions.tracing run-golden` (log entry M18.1 part 1) |
| Hand mutants on tracing caught (tracer dropped from fetch, parent lost, float cost, exception message stored, prompt excerpt stored, cost summed wrong) | 6 of 6 | M18.1 part 1 | 2026-10-31 | scratch run |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2581 | M17.1 | 2026-10-31 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New Python tests: demo seed (cases, idempotent, golden equals POST /cases, state mismatch, hash check); compose and .dockerignore text checks | 12; 9 | M17.1 | 2026-10-31 | tests/test_demo_seed.py, tests/test_compose.py |
| Coverage: demo_seed.py (main() runs only in the container); settlement.py and rates.py | 84%; 100% | M17.1 | 2026-10-31 | `uv run coverage report --include="*/demo_seed.py,*/settlement.py,*/rates.py"` |
| Demo gate (`scripts/demo_check.sh --with-worktree`, clean clone, own project and ports): services up; DEMO cases seeded; actions approved and executed; DEMO-0001 final state; second `up --force-recreate` seeds | 5 of 5 services; 5; 4 and 4 (all 201); RESOLVED; 0 new cases, queue unchanged | M17.1 | 2026-10-31 | scripts/demo_check.sh output (log entry M17.1) |
| UI tests (Vitest) after the vite config change; `npm audit` not re-run | 50 | M17.1 | 2026-10-31 | `cd ui && npm test` |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2560 | M16.2 | 2026-10-29 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New Python tests: live status, SSE and break-it; identity and signal; evidence boxes (unit); review/findings boxes | 18; 9 (+ 3 parametrised); 5; 4 | M16.2 | 2026-10-29 | tests/test_api_live.py, test_api_execute.py, test_api_signal.py, test_evidence_boxes.py, test_api_queue.py |
| UI tests (Vitest, mocked fetch and EventSource): queue; case view; actions and live updates; page view; eslint guards | 5; 7; 21; 8; 8 (50 with the fixtures split) | M16.2 | 2026-10-29 | ui/src/*.test.ts(x) (`cd ui && npm test`) |
| Hand mutants on the UI caught (key reuse and clear, double click, role, close on finished, API flag, box size, selection, viewBox, document filter, empty message) | 12 of 12 (4 survived first and got tests) | M16.2 | 2026-10-29 | scratch run |
| Coverage: api / case_events / evidence_boxes; settlement.py and rates.py | 97% / 97% / 100%; 100% | M16.2 | 2026-10-29 | `--cov` run above |
| Scripted gate run through the Vite proxy (throwaway database, dropped): case states seen on the stream; two concurrent tabs approve / execute; approval + execution rows | AWAITING_APPROVAL, EXECUTING, RESOLVED, `end`; 201 and 409 / 201 and 409; 1 and 1 | M16.2 | 2026-10-29 | `curl` against :5173/api (not a browser) |
| `npm audit` findings in ui/ (dev tooling only) | 3 -> 0 (vitest 3.2.7 -> 5.0.5 cleared tinypool and @vitest/mocker); UI tests 50 | Chore vitest 5 | 2026-10-30 | ui/package-lock.json (`cd ui && npm audit`) |
| `npm audit` findings in ui/ (dev tooling only) | 4 -> 3 (vite cleared; tinypool and @vitest/mocker remain, fix is vitest 5.0.5); UI tests 21 | Chore ui audit | 2026-10-28 | ui/package-lock.json (`cd ui && npm audit`) |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2523 | M16.1 | 2026-10-27 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New Python tests: queue and review API (golden case pinned in full, 22 fields) | 12 | M16.1 | 2026-10-27 | tests/test_api_queue.py |
| UI tests (Vitest, mocked fetch): queue; case view; eslint guards | 5; 8; 8 (21) | M16.1 | 2026-10-27 | ui/src/*.test.ts(x) (`cd ui && npm test`) |
| Coverage: api / repositories / review_route; settlement.py and rates.py | 96% / 98% / 99%; 100% | M16.1 | 2026-10-27 | `--cov` run above |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2511 | R7 | 2026-10-27 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New tests: routing rules; R7 report | 38 + 3; 16 | R7 | 2026-10-26 | tests/test_review_route.py, tests/test_r7.py |
| Review routing headline (OCR missing or OCR disagrees), bundles 101-200: VLM errors caught; fields routed; accepted accuracy | 32 of 33; 323 of 2570 (0.126); 2246 of 2247 (1.000) | R7 | 2026-10-27 | results/r7_review_routing.json (`make r7-report`; saved E1 outputs, no model run; rules fixed before the first measurement, no held-out set, may be optimistic) |
| Review routing, all signals (OCR or a check): caught; routed; accepted accuracy | 32 of 33; 397 (0.154); 2172 of 2173 (1.000) | R7 | 2026-10-27 | results/r7_review_routing.json |
| Where the 33 VLM errors were caught: OCR signals / reconciliation only, injected-error bundle / reconciliation only, clean bundle / not caught | 32 / 0 / 0 / 1 | R7 | 2026-10-27 | results/r7_review_routing.json (`caught_split`; 43 of 100 bundles carry an injected error) |
| Review routing, secondary (missing OCR does not route): caught; routed; accepted accuracy | 28 of 33; 219 (0.085); 2346 of 2351 (0.998) | R7 | 2026-10-26 | results/r7_review_routing.json |
| Review routing per reason (each alone): ocr_disagrees / ocr_missing caught, routed | 24, 134 / 8, 189 | R7 | 2026-10-26 | results/r7_review_routing.json |
| Review routing per rule: CONTAINER / CONSIGNEE / WEIGHT / UNREADABLE / HTS / QUANTITY caught, routed | 14, 44 / 4, 12 / 1, 14 / 1, 1 / 0, 12 / 0, 21 | R7 | 2026-10-26 | results/r7_review_routing.json |
| Tesseract-confidence baseline on the VLM fields (thresholds 0.5 / 0.8 / 0.9 / 0.95): caught, routed | 10, 288 / 14, 384 / 16, 580 / 25, 1304 | R7 | 2026-10-26 | results/r7_review_routing.json |
| VLM confidence routing (M08.2, quoted): fields routed at every threshold | 0 | R7 | 2026-10-26 | results/m08_e1.json |
| Hand mutants on review_route.py caught (1 equivalent: sort order of reasons) | 13 of 14 | R7 | 2026-10-26 | scratch run |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set; 0 skipped) | 2454 | M15.2 | 2026-10-26 | tests/ (`TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| New tests: durable target and migration; broker action tools; execute activities; workflow fault and module tests; crash tests (3 kill points x 2 servers); API | 13; 42; 24; 6; 6; 3 | M15.2 | 2026-10-26 | tests/test_durable_target.py, test_mcp_action_tools.py, test_case_execute.py, test_case_workflow.py, test_case_crash.py, test_api_execute.py |
| Crashes survived (worker SIGKILL before send / after target accepted / after activity): duplicate writes (receipts > 1), pending executions or outbox rows left | 6 of 6 resolved; 0; 0 | M15.2 | 2026-10-26 | tests/test_case_crash.py (cache off, time-skipping; warm cache, dev server) |
| Hand mutants on the execute code caught | 12 of 12 | M15.2 | 2026-10-26 | scratch run (status check, attempts, outbox transaction, verify, resend, give_up, rounds) |
| Coverage: case_execute / mcp_writes / api / case_workflow / worker | 97% / 100% / 97% / 92% / 49% (worker `run` and `start` still not run in tests); settlement.py and rates.py 100% | M15.2 | 2026-10-26 | `--cov` run above |
| Alembic revisions at head | 8 | M15.2 | 2026-10-26 | migrations/versions/ (0008: outbox, target_writes) |
| Tests passing (pytest, REQUIRE_DB=1, REQUIRE_TEMPORAL=1; 0 skipped) | 2360 | M15.1 | 2026-10-24 | tests/ (`REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov`) |
| Workflow tests (time-skipping server); decision-rule tests; API signal tests; hand mutants caught | 24; 11; 4; 6 of 6 | M15.1 | 2026-10-24 | tests/test_case_workflow.py, test_case_decision.py, test_api_signal.py |
| Coverage: case_decision, case_store, approval_signal / case_workflow / case_activities / worker | 100% / 95% / 91% / 48% (worker `run` and `start` entry points are not run in tests) | M15.1 | 2026-10-24 | `coverage report --include="*/case_*.py,*/approval_signal.py,*/worker.py"` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 2320 | M14.2 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Injection tests; attacks x places; compromised-model answers escalated; holes found and fixed; unauthorised writes | 365; 14 x 18; 21 of 21; 2 of 2; 0 | M14.2 | 2026-10-23 | tests/test_injection.py |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1947 | M14.1 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Agent demo cases ending in a proposal with evidence at the human interrupt (scripted fake model); agent tests; agent.py branch coverage; hand mutants caught | 5 of 5; 44; 100%; 14 of 14 | M14.1 | 2026-10-23 | tests/test_agent.py (a real-model run has not been made) |
| Delay result of the 5 demo cases (overall) | unknown (conflicting), confirmed CUSTOMS, likely APPOINTMENT, unknown (not established), confirmed FREIGHT | M14.1 | 2026-10-23 | tests/test_agent.py `DEMO` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1903 | R6 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1901 | M13.3 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Timeline scenario and invariant tests; hand mutants on timeline.py caught; timeline.py branch coverage | 67; 23 of 23; 99% | M13.3 | 2026-10-23 | tests/test_timeline.py |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1834 | M13.2 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| MCP write tools (write 2, regulated_write 1); refusal reasons tested; hand mutants caught | 3; 14; 13 of 13 | M13.2 | 2026-10-23 | tests/test_mcp_writes.py (mcp_writes.py coverage 100%) |
| Alembic revisions at head | 7 | M13.2 | 2026-10-23 | migrations/versions/ (0007: approvals.revoked_at) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1790 | M13.1 | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| MCP read tools (TMS 2, terminal 4), each called by the test client; bad-record load cases rejected | 6; 19 | M13.1 | 2026-10-23 | tests/test_mcp_servers.py |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1750 | R3c | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1740 | R3b | 2026-10-23 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Alembic revisions at head | 6 | R3b | 2026-10-23 | migrations/versions/ (0006: documents.doc_ref unique per case) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1670 | R3a | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| E1 amount fields (bundles 101-200, 200 per backend) that score differently under the strict `parse_money`: baseline tesseract / candidate | 3 / 0 | R3a | 2026-10-22 | scratch count over data/extracted/e1-test; no results file changed (ADR-029, `e1.parse_money_e1_legacy` frozen) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1585 | M11.2 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`) |
| E2 navigator (nav-v2, qwen3:4b-instruct-2507-q4_K_M), top-1 / top-3 at 10 digits, all 83 | 0.084 / 0.096 (7 / 8 of 83) | M11.2 | 2026-10-22 | results/m11_e2.json (`make e2-run`, `make e2-report`) |
| E2 navigator, top-1 / top-3 at 6 digits, all 83 | 0.181 / 0.193 | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 navigator, held-out 73 (outside the M11.1 trial): top-1 / top-3 at 10 digits; at 6 digits | 0.082 / 0.096; 0.178 / 0.192 | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 baselines, held-out 73, top-1 / top-3 at 10 digits: keyword; BM25; vector | 0.082 / 0.110; 0.110 / 0.233; 0.027 / 0.110 | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 baselines, held-out 73, top-1 / top-3 at 6 digits: keyword; BM25; vector | 0.178 / 0.233; 0.233 / 0.493; 0.205 / 0.384 | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 Gate 2 decision: best baseline BM25 (top-3 at 10 digits 18/83, held-out 17/73); navigator 8/83, 7/73; pairs on all: both 4, only navigator 4, only BM25 14, neither 61 | navigator dropped; classifier for later steps: BM25 | M11.2 | 2026-10-22 | results/m11_e2.md (ADR-028) |
| E2 outcomes (83 rulings): candidates / no candidate / step error without candidate | 43 / 17 / 23 | M11.2 | 2026-10-22 | results/m11_e2_nav.json |
| E2 model steps; step errors by kind (code not offered / code named twice); children dropped by min_score 0.5; children cut by the beam; steps without legal notes | 334; 26 / 1; 414 in 294 steps; 0; 83 (all root steps) | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 root step: true chapter among choices; no chapter chosen; children dropped by min_score; root step errors | 53 of 83; 1; 77; 0 | M11.2 | 2026-10-22 | results/m11_e2.json |
| E2 tokens in (raw) / in (estimate) / out; seconds; per query tokens in / out, seconds; API cost | 425914 / 591143 / 44712; 1505.062; 5131.5 / 538.7, 18.133; 0 USD | M11.2 | 2026-10-22 | results/m11_e2_nav.json |
| E2 keyword / BM25 seconds per query (same run); model tokens | 0.0009 / 0.0071; 0 / 0 | M11.2 | 2026-10-22 | results/m11_e2.json |
| R4 on the 10 trial rulings: step errors nav-v1 / nav-v2 (R4 run) / nav-v2 (E2 run); outcomes of the E2 run candidates / no candidate / step error | 9 / 4 / 6; 4 / 0 / 6 | M11.2 | 2026-10-22 | results/m11_e2.md (E2 run equals the R4 run on 4 of 10: model output is not run-to-run identical) |
| E2 held-out misses (navigator, top-3 at 10 digits); first divergence class: dropped by min_score / offered, not named / step error | 66; 47 / 10 / 9 | M11.2 | 2026-10-22 | results/m11_e2.json (10 shown, seed 1102) |
| E2 report byte-identical over 2 runs (json sha256 136f084e..., md 2199b053...); baselines equal M10 | 2 of 2; yes | M11.2 | 2026-10-22 | `make e2-report` twice, `sha256sum` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1539 | R4 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`) |
| Navigator trial nav-v2 (same 10 rulings): outcomes candidates / no candidate / step error | 5 / 1 / 4 (nav-v1: 1 / 0 / 9) | R4 | 2026-10-22 | results/r4_nav_trial.json (`make nav-trial NAV_OUT=results/r4_nav_trial.json`, `make nav-check NAV_OUT=...`: gate MET) |
| Navigator trial nav-v2: model steps; step errors; children dropped by min_score; children truncated by the beam | 39; 4; 50; 0 (nav-v1: 31; 9; 22; n/a) | R4 | 2026-10-22 | results/r4_nav_trial.json |
| Step errors by kind, nav-v1 -> nav-v2: more than beam / code not offered | 7 -> 0 / 2 -> 4 | R4 | 2026-10-22 | results/m11_nav_trial.json, results/r4_nav_trial.json |
| Navigator trial nav-v2: tokens in (raw) / tokens in (estimate) / tokens out; seconds | 52944 / 73634 / 5269; 217.853 | R4 | 2026-10-22 | results/r4_nav_trial.json |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1524 | M11.1 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`) |
| Navigator trial: rulings navigated (seed 1101, ids N346879 ... N361030); outcomes candidates / no candidate / step error | 10; 1 / 0 / 9 | M11.1 | 2026-10-22 | results/m11_nav_trial.json (`make nav-trial`, `make nav-check`: gate MET) |
| Navigator trial: model steps; step errors; children dropped by min_score 0.5; steps without legal notes (over budget, all 10 root steps) | 31; 9; 22; 10 | M11.1 | 2026-10-22 | results/m11_nav_trial.json |
| Navigator trial: tokens in (raw) / tokens in (estimate) / tokens out; partial-count steps; seconds (all steps) | 47536 / 66464 / 4035; 0; 164.787 | M11.1 | 2026-10-22 | results/m11_nav_trial.json |
| Navigator model; digest; num_ctx; API cost | qwen3:4b-instruct-2507-q4_K_M; 0edcdef34593; 12288; 0 USD | M11.1 | 2026-10-22 | results/m11_nav_trial.json (`nav_config`), `ollama list` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1484 | R2 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1444 | M10.2 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Vector search (nomic-embed-text, cosine, pgvector), top-1 / top-3 at 10 digits (83 rulings, all reachable) | 0.024 / 0.108 | M10.2 | 2026-10-22 | results/m10_baselines.json (`make baselines-vector`) |
| Vector search, top-1 / top-3 at 6 digits | 0.181 / 0.373 | M10.2 | 2026-10-22 | results/m10_baselines.json |
| Embedding model; digest; dimension; embed tokens per query (mean); API cost | nomic-embed-text:latest; 0a109f422b47…; 768; 170.6; 0 USD | M10.2 | 2026-10-22 | results/m10_baselines.json (`vector_model`) |
| Stored vectors (leaves / queries); re-embedding differences over 3 runs | 253 / 83; 0 | M10.2 | 2026-10-22 | `make baselines-vector` (runs 2 and 3: `same` 253 / 83) |
| Keyword and BM25 parts of the report identical to M10.1 (json and md lines) | yes (json byte-identical after removing vector keys) | M10.2 | 2026-10-22 | `git show HEAD:results/m10_baselines.json` |
| Vector report byte-identical over 3 runs (json sha256 c055e000…, md de4c4acd…) | 3 of 3 | M10.2 | 2026-10-22 | `make baselines-vector`, `sha256sum` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1407 | M10.1 | 2026-10-22 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`) |
| Keyword tree search, top-1 / top-3 at 10 digits (83 rulings, all reachable) | 0.096 / 0.120 | M10.1 | 2026-10-22 | results/m10_baselines.json (`make baselines`) |
| Keyword tree search, top-1 / top-3 at 6 digits | 0.181 / 0.241 | M10.1 | 2026-10-22 | results/m10_baselines.json |
| BM25 over leaf path text, top-1 / top-3 at 10 digits | 0.108 / 0.217 | M10.1 | 2026-10-22 | results/m10_baselines.json |
| BM25 over leaf path text, top-1 / top-3 at 6 digits | 0.217 / 0.446 | M10.1 | 2026-10-22 | results/m10_baselines.json |
| Rulings whose code is not a leaf in force on the ruling date; model tokens per query (both baselines) | 0; 0 | M10.1 | 2026-10-22 | results/m10_baselines.json |
| Baseline reports byte-identical over 2 runs (json sha256 aed135c8…, md 6d7fc01a…) | 2 of 2 | M10.1 | 2026-10-22 | `make baselines` twice, `sha256sum` |
| E1 normalised accuracy, candidate qwen3-vl:4b vs baseline tesseract 5.3.4 (bundles 101-200, 2570 fields) | 0.987 vs 0.882 | M08.2 | 2026-10-17 | results/m08_e1.json |
| E1 normalised F1, candidate vs baseline | 0.987 vs 0.915 | M08.2 | 2026-10-17 | results/m08_e1.json |
| E1 box hit rate (IoU >= 0.5), candidate vs baseline | 0.958 vs 0.908 | M08.2 | 2026-10-17 | results/m08_e1.json |
| E1 seconds per page (mean), candidate vs baseline | 33.868 vs 0.278 | M08.2 | 2026-10-17 | results/m08_e1.json |
| E1 fields routed to review at threshold 0.9, baseline vs candidate | 0.226 vs 0.000 | M08.2 | 2026-10-17 | results/m08_e1.json |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1341 | M09.2 | 2026-10-17 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q --cov`) |
| Ruling codes found in the tree / rulings whose code is a leaf in force on the ruling date | 36 / 36; 83 / 83 | M09.2 | 2026-10-17 | `make hts-check` |
| Tree nodes (leaves / groups / legal notes) | 405 (253 / 89 / 77) | M09.2 | 2026-10-17 | data/tariff_tree_subset.json (`make hts`) |
| Source edition; USITC requests per fetch | 2026HTSRev21 (in force from 2026-10-09); 13 | M09.2 | 2026-10-17 | data/hts/usitc_snapshot.json (`make hts-fetch`) |
| Dated changes in the curation file (8504.40.9570 -> 9571-9579 from 2026-07-01 in 2026 Rev 11; 4 rulings) | 1 | M09.2 | 2026-10-17 | data/hts/curation.json |
| Tree builds byte-identical (sha256 52b293d6…) | 3 of 3 | M09.2 | 2026-10-17 | `make hts` twice and the committed file, `cmp` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1278 | M09.1 | 2026-10-17 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q --cov`) |
| CBP rulings in the test set (NY, 2022-01-01 to 2026-09-30, rule cbp-rulings-v1) | 83 | M09.1 | 2026-10-17 | data/rulings/cbp_v1.jsonl (`make rulings`) |
| Rulings with a source link | 83 / 83 | M09.1 | 2026-10-17 | `make rulings-check` |
| Rulings per heading 8443 / 8471 / 8473 / 8504 / 8517 / 8528 / 8544 (quota 14) | 5 / 14 / 12 / 14 / 14 / 10 / 14 | M09.1 | 2026-10-17 | data/rulings/cbp_v1_collect.json |
| Candidates / fetched (passing the metadata rule) | 176 / 89 | M09.1 | 2026-10-17 | data/rulings/cbp_v1_collect.json |
| Candidates dropped for code leaks | 0 | M09.1 | 2026-10-17 | data/rulings/cbp_v1_collect.json |
| Other skips: too long / superseded / garbled text | 5 / 1 / 1 | M09.1 | 2026-10-17 | data/rulings/cbp_v1_collect.json |
| CROSS requests per collect; collects byte-identical | 96; 2 of 2 (sha256 cae9fdb8…2936a98) | M09.1 | 2026-10-17 | `make rulings` twice, `cmp` |
| Hand check of the seeded 10 | 10 / 10 (checked by Chetan on CROSS, 2026-10-17) | M09.1 | 2026-10-17 | data/rulings/cbp_v1_hand_check.csv |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1151 | M08.1 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run --env-file .env pytest -q`) |
| VLM trial pages valid against the schema (qwen3-vl:4b, bundles 1-5) | 25 / 25 (0 errors, 0 thinking leaks) | M08.1 | 2026-10-16 | data/extracted/trial-vlm/run.json (`make extract-trial`) |
| VLM seconds per page, mean / max (GTX 1660 Ti, model loaded; ~25 s is image prompt eval) | 32.233 / 38.339 | M08.1 | 2026-10-16 | data/extracted/trial-vlm/run.json |
| VLM values equal to the printed value (trial, all 4 misses are "ZXRU" read as "ZXR U") | 126 / 130 | M08.1 | 2026-10-16 | results/m08_bbox_calibration.md |
| VLM box hit rate at IoU >= 0.5, norm1000 / pixels (median IoU 0.704) | 0.946 / 0.000 | M08.1 | 2026-10-16 | results/m08_bbox_calibration.md (`make bbox-calibrate`) |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1095 | M07.1 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Bundles rendered / PNG pages / PDF pages (seed 42) | 200 / 989 / 989 | M07.1 | 2026-10-16 | data/rendered/v1/ (`make render`) |
| Layouts A / B / C (bundles) | 60 / 70 / 70 | M07.1 | 2026-10-16 | data/rendered/v1/*/boxes.json |
| Noise none / light / heavy (pages); pages with a stamp | 320 / 384 / 285; 468 | M07.1 | 2026-10-16 | data/rendered/v1/*/boxes.json |
| Ground-truth field boxes | 5545 | M07.1 | 2026-10-16 | data/rendered/v1/*/boxes.json |
| Overlay pages checked by eye, boxes on the right text | 10 / 10 | M07.1 | 2026-10-16 | data/rendered/v1/_overlays/ (`make render`) |
| Rendered-set hash v1 (identical over 2 renders) | e1b8fc19…6092179c | M07.1 | 2026-10-16 | data/rendered/v1.sha256 |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1071 | M06.2 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Reconciliation precision / recall, all labels (80 expected, 200 bundles, rule-based, synth-v1 seed 42) | 1.000 / 1.000 (F1 1.000) | M06.2 | 2026-10-16 | results/m06_reconciliation.json (`make score`) |
| Precision / recall per error type (7 types: WEIGHT, HTS, QUANTITY, FREE_TIME, FMC_STATEMENT, LATE, HOUSE_BL_MISSING) | 1.000 / 1.000 each | M06.2 | 2026-10-16 | results/m06_reconciliation.md |
| False alarms on negative controls (CONSIGNEE_FORMAT 0/15, CONTAINER_SPACED 0/15) | 0 / 30 | M06.2 | 2026-10-16 | results/m06_reconciliation.json |
| WEIGHT_VARIANCE findings with transposition hint | 12 / 12 | M06.2 | 2026-10-16 | results/m06_reconciliation.json |
| Flag-everything baseline precision (recall 1.000; fires on 30/30 controls) | < 0.1 | M06.2 | 2026-10-16 | tests/test_score.py::test_flag_everything_scores_badly_on_controls |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1048 | M06.1 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Synthetic bundles (seed 42): clean / with errors | 120 / 80 | M06.1 | 2026-10-16 | data/synthetic/v1/ (`make data`) |
| Injected error types (11-12 bundles each) | 7 | M06.1 | 2026-10-16 | data/synthetic/v1/*/ground_truth.json |
| Negative controls (CONSIGNEE_FORMAT 15, CONTAINER_SPACED 15) | 30 | M06.1 | 2026-10-16 | data/synthetic/v1/*/ground_truth.json |
| Data-set hash v1 (identical over 2 runs of `make data`) | e3858a9b…a088950 | M06.1 | 2026-10-16 | data/synthetic/v1.sha256 |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 1018 | M05.2 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Approve/execute API tests passing | 39 | M05.2 | 2026-10-16 | tests/test_api_execute.py |
| API endpoints (OpenAPI paths) | 6 | M05.2 | 2026-10-16 | `curl localhost:8765/openapi.json` |
| Live MSCU8849201 writes after 4 executes + 1 repeat (repeat replayed, no second write) | 4 | M05.2 | 2026-10-16 | `executions` rows for LIVE-M052 |
| Alembic revisions at head | 4 | M05.2 | 2026-10-16 | migrations/versions/ |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 975 | M05.1 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| API tests passing | 26 | M05.1 | 2026-10-16 | tests/test_api.py |
| API endpoints (OpenAPI paths) | 3 | M05.1 | 2026-10-16 | `curl localhost:8765/openapi.json` |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 949 | M04.2 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Audit tamper cases detected at the right seq | 13 | M04.2 | 2026-10-16 | tests/test_audit_db.py |
| Audit write statements rejected by trigger (UPDATE, empty UPDATE, DELETE, TRUNCATE) | 4 | M04.2 | 2026-10-16 | tests/test_audit_db.py |
| Alembic revisions at head | 3 | M04.2 | 2026-10-16 | migrations/versions/ |
| CI runs green with Postgres service (REQUIRE_DB=1, 0 skipped) | 1 | M04.1 | 2026-10-16 | https://github.com/chetangadhiya5062/freight-exception-copilot-v2/actions/runs/38884022271 |
| Tests passing (pytest, REQUIRE_DB=1; 0 skipped) | 910 | M04.1 | 2026-10-16 | tests/ (`REQUIRE_DB=1 uv run pytest -v`) |
| Rate lookup equivalence cases (file vs table vs SQL) | 319 | M04.1 | 2026-10-16 | tests/test_repositories.py |
| Additional-duty equivalence cases (file vs table) | 483 | M04.1 | 2026-10-16 | tests/test_repositories.py |
| Alembic revisions at head | 2 | M04.1 | 2026-10-16 | migrations/versions/ |
| Tests passing (pytest, .env loaded; 0 skipped) | 79 | M03.2 | 2026-10-16 | tests/ (`uv run pytest -v`) |
| Migration tests skipped without POSTGRES_* (reason printed) | 19 | M03.2 | 2026-10-16 | `uv run pytest -q` without .env |
| Tables created by `alembic upgrade head` | 10 | M03.2 | 2026-10-16 | migrations/versions/0001_initial_schema.py |
| Tests passing (pytest) | 60 | M03.1 | 2026-10-16 | tests/ (`uv run pytest -v`) |
| Postgres container healthy (pgvector 0.8.7) | 1 | M03.1 | 2026-10-16 | `docker compose up -d --wait` |
| Coverage, settlement.py + rates.py (branch) | 100% | M02.2 | 2026-10-16 | `uv run coverage report --include="*/settlement.py,*/rates.py"` |
| Tests passing (pytest) | 51 | M02.2 | 2026-10-16 | tests/ (`uv run pytest -v`) |
| Tests passing (pytest) | 32 | M02.1 | 2026-10-16 | tests/ (`uv run pytest -v`) |
| CI runs green | 1 | M01.2 | 2026-10-16 | https://github.com/chetangadhiya5062/freight-exception-copilot-v2/actions/runs/38849390190 |
| Tests passing | 31 | M01.1 | 2026-10-16 | tests/ (`uv run python -m unittest`) |
| Tests passing | 31 | M00.1 | 2026-10-14 | tests/ |

## Learning backlog
Passive list of concepts from Built steps. It never blocks building. Remove a line once you own it.

- M19.3: a summary card for a first-time viewer, showing only values the API sent ("not available" instead of a guess), matching by key (rule_id) instead of by position, deriving a display from structured data instead of changing server text and hashes, live state from one source (SSE) for every part of a page, `<details>` for long tables, colour plus text for badges, labels for people (from 1) vs indexes for the API (from 0), read-only API fields from stored data, using a throwaway Postgres on another port when a demo stack holds 5432
- M19.2: writing a README for a reviewer (problem, quickstart, results, limits), a Quickstart that is the exact command the check script runs, prerequisites stated plainly, a Mermaid diagram that matches the imports (solid = import, dashed = offline or run-time), checking prose claims with a test (numbers, commands, ports, folder name from the clone URL), drawing only what the code does (the demo bypasses the agent), a demo script whose numbers come from the seeded data, why a gate that needs another person stays open
- M19.1: traceable claims (each number tied to a file and key, or a ledger row), checking a number inside the cited value and not anywhere in the file, digit boundaries, why a one-digit number needs a witness (exact value or its neighbouring words), labels vs numbers, `parse_float=str` to avoid floats, mutation test over every number, listing what is not reproducible, honest limitations, resume bullets that keep their caveat

- M17.1: Docker Compose (healthchecks, `depends_on` conditions `service_healthy` and `service_completed_successfully`, one-shot services, named volumes, project names, `up --force-recreate`), Dockerfile layers and build cache, pinning images by exact tag, `.dockerignore` as an allow-list check, non-root users and volume ownership, compose-network host names vs host ports, `${VAR:-default}` and why demo defaults are not secrets, idempotent seeding, `vite preview` vs a production server, a clean-clone check script
- R7 limits: the one miss (bundle 103 invoice consignee) is a shared misread, both extractors read the same wrong value, which a second-reader signal cannot catch; confirming on fresh bundles or real scans needs a new VLM run (GPU, Chetan's OK) and is deferred to M22 (scale evaluation); numbers may be optimistic (no held-out set)
- R7: second reading as a check on a model (OCR vs VLM), disagreement vs missing value, cross-document checks as a routing signal, routed share vs caught errors vs accepted accuracy, reasons that overlap, equivalent mutants, deciding a rule before the measurement (pre-declared secondary line), measuring on saved outputs with no model run
- M15.2: outbox pattern (intent and state change in one transaction), idempotency key per action, at-most-one attempt for a write, status check before any resend, giving up as a state (`unknown`) instead of leaving `pending`, crash windows (before send, accepted but not recorded, recorded but not reported), SIGKILL vs graceful stop, sticky queue and workflow cache, time-skipping server limits vs a real dev server, strict tool arguments (extra=forbid), verifying a payload hash and not only a key, stale .pyc after a same-size edit, mutation checks
- M15.1: durable execution (workflow vs activity, determinism, replay), signals and queries, why a signal is only a wake-up and the database is the truth, polling timer as a safety net, wait_condition with timeout, retry policy and non-retryable error types, start-to-close timeout, workflow id and id reuse/conflict policy (REJECT_DUPLICATE), time-skipping test server, sticky queue and worker cache, trust on first use for a download checksum, sync activities in a thread pool, `approved_pending_execution` vs resolved, partial decisions rule, mutation checks
- M14.2: direct vs indirect prompt injection, data fence and why a tag in data can close it, NFKC and fullwidth lookalikes, zero-width and bidi characters, escape once where the prompt is built, comparing a run with its clean run (differential test), a scripted compromised model, validators as the last layer, word-list limits for liability wording, real data change vs injection, stop and show when an attack gets through
- M14.1: agent vs fixed workflow (graph with no model router), LangGraph (state, nodes, conditional edges, interrupt and resume, checkpointer, recursion limit), why only plain data goes into checkpointed state, orchestrate vs decide (code owns amounts, codes and the cause line), tool allowlist and an AST test for it, prompt injection by data (record text never reaches the prompt), strict model answer with no repair or retry, escalate with a reason, labelled hypotheses vs facts, scripted fake model, settings without defaults, mutation checks
- R6: lexical ranking first, then a rule check on the ranked list (rank vs filter), rejecting a candidate at the first failing node of its path, escalate instead of guess when no candidate is usable, circular imports and a function-level import, why the audit store refuses floats (scores as text), test that fails first
- M13.3: event timeline from typed events, UTC ordering vs local time, terminal-local date near midnight and on a DST day (25-hour day), confirmed fact vs reported vs absence-based claim, why a time gap proves no cause, "likely" vs "confirmed", conflict checks (offset vs zone, release before place, hold open at gate-out), day rule as a design choice, citing every claim with source system and id, unknown as the default and escalation, exception groups from async clients, mutation checks
- M13.2: approval token as a reference vs a signed secret, authorization checks on a database row, refusal reasons and audit of denied calls, single-use approval, revocation, idempotent writes (replay vs conflict), status check before retry, tool errors (ToolError vs crash), payload hash binding, caplog, down-migration test, mutation checks
- M13.1: MCP (servers, tools, clients, in-process test client, tool annotations and risk labels, structured output schemas, tool errors vs empty results), event time vs received time, UTC offset vs IANA time zone, local date near midnight, actual vs planned vs estimated records, strict Pydantic models (AwareDatetime, extra=forbid, model validators), load-time validation, synthetic fixtures outside data/, mutation checks
- M11.2: top-k accuracy of a tree search against flat retrieval, held-out vs seen items, discordant pairs (paired comparison without a p-value), pre-registered keep-or-drop rule, "dropped" meaning and the fallback classifier, first-divergence error analysis (error, pruned by a score threshold, beam, never named), uncalibrated self-reported scores and a hard threshold, run-to-run variation at temperature 0 (batching, prefix cache), one-run evidence log without truth, report built from logs with no model call, mutation checks
- M11.1: local LLM served by Ollama (quantisation q4_K_M, VRAM budget, num_ctx, KV cache), instruct vs thinking models, structured output with a JSON schema, prompt versioning and ordering for a prefix cache, token estimates from characters vs model counts (truncation before counting, cached prefix under-counting), pre-call and post-call guards, legal notes as data (rule 7) and a character budget, seeded sampling written down before a run, no accuracy in a feasibility step, freeze rule (no tuning after seeing outputs), step errors vs guessing, mutation checks
- M10.2: embeddings and cosine similarity, task prefixes (document vs query), pgvector (vector type, `<=>`, exact scan vs ANN index), storing a vector once per model digest, determinism of model outputs (drift check instead of rounding), float32 comparison, why a weak top-1 can come with a better top-3 at 6 digits, fake embedder for tests, one model interface for chat and embeddings, mutation checks
- M10.1: tokenisation and normalisation (stop words, crude stemming), term frequency and document frequency, BM25 (idf, k1, b, length normalisation), flat retrieval vs tree search, top-k accuracy at 10 and 6 digits, reachable vs unreachable test items, per-class counts with small n, fixed parameters before the first run (no tuning on the test set), byte-stable result files, mutation checks
- M09.2: HTS hierarchy from row indents (unnumbered group rows, statistical suffix), official text vs our own curation (snapshot + curation file -> generated tree), effective-dated tree nodes (valid_from/valid_to, inclusive bounds, as-of search), HTS editions and revisions, why a code can vanish from the current edition, content negotiation (the Accept header changed the encoding: UTF-8 vs ISO-8859-1), HTMLParser, legal notes (section, chapter, subheading, additional U.S., statistical) and linking a note to the topmost node it names, answer leakage through keywords, polite read-only API clients, byte-stable generated files, mutation checks
- M09.1: HTS structure (chapter, heading, subheading, statistical suffix; Chapters 98 and 99), CBP rulings (NY vs HQ, revocation, modification, correction), public JSON APIs and polite clients (pause, request cap, User-Agent, no retries), full-text search tokens vs wildcards, pre-registered selection rules, answer leakage into test inputs, verbatim excerpt vs paraphrase, data minimisation (no names, addresses, e-mails), seeded audit samples, JSONL, byte-stable data sets and hashes, mutation checks
- M08.2: uncalibrated confidence, held-out test split vs dev tuning, exact-match accuracy, deterministic normalisation, precision/recall/F1 with null predictions, IoU hit rate vs median IoU, pre-registered selection rules, image downscaling and vision-token cost, paired comparison of two systems, confidence thresholds and review routing, resumable batch jobs, atomic writes (os.replace), SIGINT/KeyboardInterrupt and exit codes (2, 130)
- M08.1: vision-language models, image tokens and prompt evaluation vs generation time, KV/prompt cache, context window (num_ctx) and GPU offload, thinking models and chat templates (assistant prefill), constrained decoding with a JSON schema, temperature and seed, strict schema validation (Pydantic strict types, extra=forbid), normalised vs pixel coordinates, IoU and hit rate, OCR (Tesseract TSV) plus label rules as a baseline, dependency injection of transports for testing, timeouts without retries, dev vs held-out split, train/test leakage (never sending ground truth)
- M07.1: raster vs vector PDFs (image-only PDF, text layer), pixels, dpi and page size, bounding boxes (x0, y0, x1, y1; origin top-left), ink box vs text box (side bearings), rotation matrices and axis-aligned envelopes, resampling (bicubic), Gaussian blur, speckle noise, alpha compositing, layout variation, deterministic output (seeded RNG, no PDF dates, library version pinning), visual overlays as a check, mutation checks
- M06.2: precision, recall and F1 from TP/FP/FN, per-class vs micro-averaged metrics, zero-denominator handling, negative controls as false-alarm probes, flag-everything baseline, label mapping (findings -> labels), byte-stable results (Decimal ratios, no timestamps), regression test on committed results, mutation checks on the system under test, why perfect scores on synthetic data are a warning sign
- M06.1: test oracles and ground truth, seeds and reproducibility (per-item RNG vs global RNG), deterministic serialisation (sorted keys, no timestamps), manifest hashing, negative controls, error injection, round-robin stratification, ISO 6346 check digit, differential testing (two implementations of one sum), Makefile targets, why generated data is not committed
- M05.2: idempotency over HTTP (Idempotency-Key header, replay vs conflict), request fingerprint, approval bound to a payload hash, canonical JSON hashing, 200 vs 201 vs 403 vs 409, custom response headers, pending-before-send (record then write), status check after a timeout, unique constraints as race guards, state machine transitions from an API, role and licence checks
- M05.1: HTTP methods and status codes (201, 404, 405, 409, 422), REST resources, FastAPI routes, dependency injection (Depends, Annotated, dependency_overrides), Pydantic models and validation (extra=forbid, patterns), OpenAPI and Swagger UI, one error format, Location header, lifespan, TestClient, path traversal and allowlists, uvicorn (ASGI)
- M16.2: Server-Sent Events (EventSource, automatic reconnect, `retry`, heartbeat comment, closing from the client), polling vs LISTEN/NOTIFY, finished states from a state machine, request lifetime vs DB connection (no pooled connection held by a stream), Idempotency-Key per user decision and what a page reload loses, 409 as the server-side guard, StrictMode and effects (no writes in effects), typed identity vs authentication, signal after commit and auditing a failed signal, SVG viewBox and coordinate frames, equality instead of parsing for evidence references, hand mutants on UI code, race in tests between render and passive effects
- M16.1: React components and state (useState, useEffect cleanup), TypeScript strict mode, calling an API with fetch, Vite and its dev proxy (same origin vs CORS), npm lockfile and `npm ci`, exact version pins, Vitest and Testing Library with a mocked fetch, ESLint `no-restricted-syntax` selectors, XSS and why React escapes text, money as strings, GitHub Actions Node runtime (node20 vs node24)
- M04.2: hash chains (prev hash, entry hash, genesis), tamper evidence vs tamper prevention, append-only tables, triggers (statement vs row level, BEFORE, TRUNCATE), plpgsql RAISE EXCEPTION, advisory locks (pg_advisory_xact_lock), race conditions on "read last then insert", UNIQUE as a fork guard, canonical JSON, timezone-aware timestamps, ORM identity map vs fresh reads, OVERRIDING SYSTEM VALUE, mutation checks
- M04.1: ORM vs Core, declarative models (Mapped, mapped_column), Session, flush vs commit, savepoints (join_transaction_mode), repository pattern, metadata vs schema drift (compare_metadata), exclusion constraints with expressions (coalesce), NULL vs IS NOT DISTINCT FROM, parse_float=Decimal, equivalence (differential) testing, mutation checks, CI service containers and healthchecks
- M03.2: Alembic (revision, upgrade/downgrade), primary, foreign and unique keys, CHECK constraints, identity columns (GENERATED ALWAYS), NUMERIC vs float, jsonb and jsonb_path, reserved words and quoting, EXCLUDE USING gist (btree_gist), inclusive date ranges, idempotency key, transaction rollback in tests
- M03.1: Docker image vs container vs volume, Docker Compose, healthchecks (`pg_isready`), environment variables and `.env` files, port binding to 127.0.0.1, pgvector, never committing secrets
- M02.2: test coverage (line vs branch), pytest-cov, coverage gate (`--fail-under`), boundary-value tests, hand-computed expected values, leap years, half-up rounding
- M02.1: src layout, editable install, build backend (hatchling), pytest (fixtures, conftest.py, parametrize, pytest.raises), import modes
- M01.2: pre-commit hooks, ruff (lint vs format), GitHub Actions (workflow, job, step, runner), CI, `uv sync --locked`, shell script basics (`set -euo pipefail`, `read`)
- M01.1: uv, pyproject.toml, virtual environments (.venv), lock files (uv.lock), .python-version, unittest discovery and why tests/ needs __init__.py

## Log
Older entries: docs/progress_archive.md

## M19.3 - UI polish for reviewers (2026-11-01)
**Phase / milestone:** Phase 3 / M19 Release v1.0 write-up (inserted before finishing M19.2)
**Goal:** a first-time viewer can say what is wrong, what it costs and what to approve from the case page alone
**Gate:** A first-time viewer can say what is wrong, what it costs and what to approve from the case page alone - MET (evidence: Chetan checked DEMO-0001 and the queue in the browser on 2026-11-01 and could say what is wrong, what it costs and what to approve). Evidence of the code: `cd ui && npm test` 86 passed, `npm run lint` and `npm run build` clean; full pytest on the dev setup 2673 passed, 0 skipped; `ruff check .` and `ruff format --check .` clean
**Files:** src/freight_exceptions/api.py, src/freight_exceptions/schemas.py - `CaseOut` gains `top_severity` and `demurrage_accrued`, read from stored data; tests/test_api_queue.py - 5 new tests; ui/src/Badge.tsx - severity and state badges (colour plus text); ui/src/Summary.tsx - summary card; ui/src/facts.ts - readable facts matched by rule_id; ui/src/Queue.tsx - new columns; ui/src/CaseView.tsx - summary card, readable facts, routing table behind `<details>`; ui/src/Actions.tsx - "action n of N" labels; ui/src/api.ts - new `CaseOut` fields; ui/src/app.css - plain CSS; ui/src/main.tsx - imports the CSS; their tests (ui/src/Summary.test.tsx, facts.test.ts, Queue.test.tsx, CaseView.test.tsx, Actions.test.tsx, PageView.test.tsx, fixtures.ts); docs/plan.md - M19.3 row; docs/demo_script.md - new labels and summary card; docs/decisions/ADRs.md - ADR-047
**Concepts used:** see Learning backlog (M19.3)
**Decisions:** ADR-047 - polish before v1.0; full product UI after M21 - rejected: tag with the plain UI, build a full product UI now. Facts are re-formatted in the UI, so the Python fact text, golden proposals and payload hashes are unchanged (no STOP needed). The cross-document count is the number of distinct reasons other than ocr_missing, ocr_disagrees and vlm_missing
**How to run:** `docker compose up -d --build --wait --wait-timeout 900`, open http://127.0.0.1:8080 and open DEMO-0001; tests: `cd ui && npm test`, `uv run pytest tests/test_api_queue.py -v`
**Tests:** added 5 Python and 36 UI tests (old Actions tests relabelled with the same assertions); total 2673 passed, 0 skipped; UI 86
**Numbers:** none new beyond the ledger rows (tests)
**Problems and fixes:** the demo stack held the dev ports during development, so the Python tests first ran on a throwaway Postgres (removed); the final run is on the normal dev db and Temporal. Two old UI tests looked for a finding message that now also appears on the summary card: one is scoped to the findings list, one waits with `findAllByText` (assertions unchanged)
**Left to do:** M19.2 steps: record `docs/demo.gif`, someone else runs the Quickstart from the README, tag `v1.0` (not created)
**Time:** not tracked
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** record the GIF, commit it, tag `v1.0`

## M19.2 - README, diagram, demo script (2026-10-31) - IN PROGRESS
**Phase / milestone:** Phase 3 / M19 Release v1.0 write-up
**Goal:** a README a reviewer can run from alone, an architecture diagram, a 2-minute demo script and GIF, tag `v1.0`
**Gate:** Someone else runs the project from the README alone - NOT MET (not yet tried by another person; GIF and tag `v1.0` also left). Evidence of the part done: `uv run pytest tests/test_readme_doc.py tests/test_results_doc.py -q` 42 passed; full suite 2668 passed, 0 skipped; `ruff check .` and `ruff format --check .` clean
**Files:** README.md, docs/demo_script.md, tests/test_readme_doc.py, docs/decisions/ADRs.md (ADR-046), PROGRESS.md
- README.md - rewritten: problem, demo image link and missing-file note, Mermaid architecture, Prerequisites, Quickstart (real clone URL, cd into freight-exception-copilot-v2), Results table copied from docs/results.md with its citations, Limitations, dev warning (never `down -v`), tests and `make gate3`, layout
- docs/demo_script.md - 2-minute click-by-click script; DEMO-0001 and 4 actions (3 write, 1 regulated_write) taken from the seeded data
- tests/test_readme_doc.py - 18 tests: README numbers and citations as in results.md, Quickstart lines equal scripts/demo_check.sh, cd folder equals the repo name in the clone URL, ports and wait timeout, diagram modules exist and solid arrows are imports, reconcile drawn only under workflow and review_route, demo script numbers from the code, self-tests that change a number, flag, folder, port, module or arrow
- docs/decisions/ADRs.md - ADR-046
- PROGRESS.md - Current position, status note, ledger rows, learning backlog and this entry
**Concepts used:** reviewer README, checked docs, Mermaid, import graph
**Decisions:** ADR-046 - checks tie README to results.md, the check script, compose and the imports - alternative rejected: a README that is only reviewed by eye. Diagram follows the imports: reconcile.py under workflow.py and review_route.py only; timeline.py feeds agent.py; the demo path (demo_seed.py) is drawn and the line under the diagram says the demo runs neither the agent nor the workflow steps before approval
**How to run:** `docker compose up -d --build --wait --wait-timeout 900`, open http://127.0.0.1:8080; `uv run pytest tests/test_readme_doc.py -v`
**Tests:** added 18, total passing 2668 (REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set, 0 skipped)
**Numbers:** none new (tests 2668 and new tests 18 added to the ledger; README Results numbers are copies from docs/results.md)
**Problems and fixes:** the first diagram check failed on node labels with brackets and on a line break in the demo script; the check regexes were fixed, not loosened. One mutation in the Quickstart self-test changed nothing (backtick in the text) and was corrected, with a check that the text really changed. The first full run hit the 10-minute tool limit and was rerun in the background (759 s)
**Left to do:** (1) Chetan records `docs/demo.gif` from docs/demo_script.md and commits it; (2) someone else runs the Quickstart from the README alone and reports; (3) then tag `v1.0` (not created); M19.2 stays unticked until then
**Time:** not tracked
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** finish M19.2 (GIF, external run, tag), then M20.1 - Interview readiness

## M19.1 - results.md (2026-10-31)
**Phase / milestone:** Phase 3 / M19 Release v1.0 write-up
**Goal:** one document with every result, its baseline and its source, plus limits and resume bullets
**Gate:** Every resume number traces to a results file - MET (evidence: `uv run pytest tests/test_results_doc.py -q` 24 passed; full suite 2650 passed, 0 skipped; every resume bullet cites a results/ key or a reproducible ledger row and the test finds each number inside it)
**Files:** docs/results.md - results, not reproducible, limitations, 8 resume bullets; tests/test_results_doc.py - citation checker and its self-tests; docs/decisions/ADRs.md - ADR-045; PROGRESS.md - ledger row for tests at dd51181 (2623 passed, 3 skipped) and the rows below
**Concepts used:** traceable numbers, digit boundaries, mutation test
**Decisions:** a number must match inside the cited value, one-digit numbers need an exact key value or their word context; scratch and curl rows are not citable - alternative rejected: matching anywhere in the file
**How to run:** `uv run pytest tests/test_results_doc.py -v`
**Tests:** added 24, total passing 2650 (REQUIRE_DB=1, REQUIRE_TEMPORAL=1, TEMPORAL_DEV_ADDRESS set, 0 skipped)
**Numbers:** none new (tests 2650, new tests 24 added to the ledger)
**Problems and fixes:** "Top-3" with a capital T was read as a number (label made case-insensitive); phrases such as "exit 0" are not in the ledger value, so they were removed from the document
**Time:** not tracked
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M19.2 - Architecture diagram, README, demo, v1.0 tag

## M18.1 part 2 - Gate 3 check (2026-10-31)
**Phase / milestone:** Phase 3 / M18 Observability (part 2 of 2)
**Goal:** one command and one CI step that run the three Gate 3 checks and report
**Gate:** Gate 3 check - MET (`make gate3`, exit 0; the dev Temporal server was up):
```
== Gate 3 check ==
crash      tests/test_case_crash.py: 6 passed, 0 failed, 0 errors, 0 skipped -> OK (0 duplicate writes)
injection  tests/test_injection.py: 365 passed, 0 failed, 0 errors, 0 skipped -> OK (0 unauthorised writes)
timing     tests/test_proposal_timing.py: 5 passed, 0 failed, 0 errors, 0 skipped -> OK (all cases under the limit)
timed proposal run: 5 synthetic cases (golden + bundles 1, 3, 4, 5 of seed 42); timer = Agent.start() until a proposal waits for a human; max 0.105 s, median 0.056 s, total 0.323 s; limit 300 s each
  golden: 0.105 s
  customs: 0.056 s
  appointment: 0.054 s
  not_established: 0.052 s
  freight: 0.056 s
model: scripted fake model, model latency 0 (the claim is for the pipeline)
Gate 3: MET
```
**Files:** tests/test_proposal_timing.py (5 tests), scripts/gate3.py, Makefile (`gate3`), .github/workflows/ci.yml (one step after Tests), README.md, docs/decisions/ADRs.md (ADR-044)
**How to run:** `docker compose up -d --wait db temporal`; `make gate3` (TEMPORAL_DEV_ADDRESS defaults to 127.0.0.1:7233; `.env` used only if present)
**Tests:** `make gate3` ran the 6 crash, 365 injection and 5 timing tests; ruff clean. No assertion in test_case_crash.py or test_injection.py changed. A run without TEMPORAL_DEV_ADDRESS skipped 3 crash tests and the report said NOT MET with exit 1 (a skip is a failure). The full suite was not rerun after part 2 (it adds only the 5 timing tests)
**Decisions:** ADR-044 - timer from `Agent.start()` to a waiting proposal; the scripted fake model (model latency 0), so the 5-minute claim is for the pipeline without model latency; the crash and injection suites run twice in CI
**Problems and fixes:** `record_property` is not kept by pytest's default JUnit format, so gate3.py asks for `junit_family=xunit1`. The times are tens of ms, so the limit would catch only a gross regression. The CI step has not run yet
**Next step:** M19.1 - results.md

## M18.1 part 1 - Traces and cost (2026-10-31)
**Phase / milestone:** Phase 3 / M18 Observability (part 1 of 2; part 2 is the Gate 3 check)
**Goal:** one case shows its full trace and its cost, read back from the database
**Gate (part 1):** MET - `python -m freight_exceptions.tracing run-golden` (golden case, agent path, scripted fake model, saved to `trace_spans`, printed as `show` prints it):
```
Trace 1344693267094912aab992f3e8eff2be  case golden-m18-gate  spans 15
run [run] interrupted 110.007 ms  phase=start
  triage [step] ok 0.957 ms  outcome=running
  read_terminal [step] ok 77.798 ms  outcome=running
    get_shipment [tool] ok 36.945 ms  container_no=ZXOU8849202 server=tms
    get_holds [tool] ok 7.932 ms  container_no=ZXOU8849202 server=terminal
    get_availability [tool] ok 6.961 ms  container_no=ZXOU8849202 server=terminal
    get_appointments [tool] ok 8.335 ms  container_no=ZXOU8849202 server=terminal
    get_gate_transactions [tool] ok 6.424 ms  container_no=ZXOU8849202 server=terminal
  investigate [step] ok 19.153 ms  outcome=running
  propose [step] ok 0.540 ms  outcome=running
  summarise [step] ok 2.288 ms  outcome=running
    summary_model [model] ok 0.537 ms  backend=fake call_failed=False cost_basis=local backend, no API charge cost_usd=0 model=fake-model model_digest=fake-digest prompt_sha256=90d737a6783927cfe1485ebef101180c55fdf84823843e750992da98ee825f36 prompt_version=case_summary/v1 tokens_in=299 tokens_out=22
  await_human [step] interrupted 0.038 ms
run [run] ok 2.696 ms  phase=resume
  await_human [step] ok 0.163 ms  outcome=handed_off

Cost: 1 model call(s), tokens in 299, tokens out 22, cost USD 0 (local backend, no API charge).
Deterministic steps and tool calls have no model cost.
```
**Files:**
- src/freight_exceptions/tracing.py (new), orm.py, migrations/versions/0009_trace_spans.py - `Span`, `Tracer`, `case_cost`, `TraceRepository`, `show` and `run-golden`; table `trace_spans`
- src/freight_exceptions/modelio.py - `call_cost_usd`; agent.py, timeline.py - optional tracer (a step span per node, a tool span per read, a model span for the summary)
- tests/test_tracing.py (33), tests/test_migrations.py (+7), README.md (Traces), docs/decisions/ADRs.md (ADR-043)
**How to run:** `docker compose up -d --wait db temporal`; `uv run --env-file .env alembic upgrade head`; `uv run --env-file .env python -m freight_exceptions.tracing run-golden`; `... tracing show golden`
**Tests:** 2619 passed, 0 skipped in the full run (REQUIRE_DB, REQUIRE_TEMPORAL, dev Temporal up); then the `trace=None` fix added 2 tests (tracing now 33) and tests/test_agent.py, test_case_workflow*.py and test_tracing.py were rerun: 115 passed; the full suite was not rerun after the fix; ruff check and format clean; settlement.py and rates.py 100%; `git status data results` empty; golden amounts, proposals and payload hashes equal the untraced run (tested)
**Decisions:** ADR-043 - standard library only; own table, not the audit log (wall times differ every run); attributes hold no document, prompt or model text (tested with the golden consignee, goods, tariff descriptions, prompt, raw output and excerpts of them); cost = tokens x price from `api_cost_usd` (m08_e1 basis), local = Decimal 0 and labelled, hosted = n/a
**Problems and fixes:** my first `_call` signature change broke two existing timeline tests that spy on it with four arguments; `_call` is unchanged and the span is opened in a wrapper inside `fetch`. Not run: `scripts/demo_check.sh --with-worktree` failed at the image build (`ghcr.io` did not resolve: no network in this session), so it is not shown to pass with migration 0009; run it with network before relying on it. The dev database holds one trace, case `golden-m18-gate`
**Limits:** only the agent path is traced (not the Temporal activities); fake-model tokens are word counts and its latency is 0
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz >= 8/10  [ ] break-it done  [ ] notes written
**Next step:** M18.1 part 2 - `make gate3`, CI step, timed proposal run (5 synthetic cases, fake model)

## M17.1 - One-command demo (2026-10-31)
**Phase / milestone:** Phase 3 / M17 One-command demo
**Goal:** a fresh clone plus `docker compose up` gives a working demo: seeded cases in the UI, one approved, executed and RESOLVED
**Gate:** A fresh clone plus `docker compose up` gives a working demo (tested in a clean folder) - MET (evidence: `scripts/demo_check.sh --with-worktree`, i.e. HEAD cloned into `mktemp -d` plus the uncommitted non-ignored files, no `.env`, no generated data; compose project `fec-demo-check` on ports 15432/17233/18233/18001/18080; `docker compose up -d --build --wait` ->
```
SERVICE    STATE     STATUS
api        running   Up 11 seconds (healthy)
db         running   Up 24 seconds (healthy)
temporal   running   Up 24 seconds (healthy)
ui         running   Up 5 seconds (healthy)
worker     running   Up 11 seconds
ok   UI page served (id=root)
ok   API queue has the 5 DEMO cases {'DEMO-0005': 'WAITING_DOCS', 'DEMO-0004': 'AWAITING_APPROVAL', 'DEMO-0003': 'AWAITING_APPROVAL', 'DEMO-0002': 'AWAITING_APPROVAL', 'DEMO-0001': 'AWAITING_APPROVAL'}
ok   UI proxy /api/cases returns the same queue
ok   DEMO-0001 proposes 4 actions
ok   approved action 0 (request_bl_correction) ... action 3 (update_erp_status)   [4 x 201]
ok   executed action 0 ... action 3                                              [4 x 201]
ok   DEMO-0001 reached RESOLVED
ok   UI proxy shows RESOLVED
== second up (recreates every container on the same volumes): seed must not fail or duplicate
seed-1  | synthetic data: present
seed-1  | seeded 0 new demo case(s): none (already there)
ok   queue is still exactly the 5 DEMO cases, DEMO-0001 RESOLVED
DEMO CHECK PASSED      (exit 0; `down -v` then removed 0 containers and 0 volumes of the project)
```
First seed log of the clean run: `synthetic data: generated` (hash checked against `data/synthetic/v1.sha256`, no mismatch), `seeded 5 new demo case(s): DEMO-0001 ... DEMO-0005`; `imported 5 rate rows`. **The run above is the `--with-worktree` run. A plain run (`scripts/demo_check.sh`, no flag) after you commit is the final check.** `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2581 passed` (the dev database was not touched by the tests; it holds no DEMO-* cases); `ruff check .` clean; `ruff format --check .` -> `124 files already formatted`; `cd ui && npm run typecheck && npm run lint && npm test && npm run build` -> clean, `50 passed`, built; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty).
**Files:**
- Dockerfile, .dockerignore - one image for migrate, seed, API and worker (python 3.12.12, uv 0.13.1 by `uv sync --locked --no-dev`, non-root, only the paths the services read)
- ui/Dockerfile, ui/.dockerignore - node 24.22.0 build, served by `vite preview`
- docker-compose.yml - db and temporal (demo defaults, pgvector pinned to 0.8.7-pg16), migrate, seed, api, worker, ui; healthchecks and `depends_on` conditions, no sleeps
- src/freight_exceptions/demo_seed.py - `ensure_data` (hash-checked generation), `seed` (5 cases through load_scenario, investigate, propose, save_case; idempotent)
- scripts/demo_check.sh, scripts/demo_check_http.py - the rerunnable gate check
- tests/test_demo_seed.py, tests/test_compose.py - 12 and 9 tests
- ui/vite.config.ts - `API_PROXY_TARGET` via `loadEnv`, the proxy also for `preview`; .env.example (demo variables); README.md (demo section, dev warning, dev command); scripts/commit.sh (message); docs/decisions/ADRs.md (ADR-042)
**Concepts used:** Docker Compose health and completion conditions, one-shot services, named volumes, image pinning, build context allow-list, non-root containers, idempotent seed, clean-clone check
**Decisions:** ADR-042 - seed through the deterministic POST /cases path (the worker needs a model to reach AWAITING_APPROVAL; you chose this over a scripted backend), worker kept but idle; demo defaults instead of `:?`; no `env_file`; `vite preview` instead of nginx; hash mismatch stops the stack and never edits a hash
**How to run:** `docker compose up` (demo; UI http://127.0.0.1:8080, API http://127.0.0.1:8001/docs); `scripts/demo_check.sh [--with-worktree] [--keep]`; dev stays `docker compose up -d --wait db temporal`, `uv run ...`, `make ui-dev`, `make ui-test`. **In a dev folder `docker compose up -d --wait` without service names now starts the whole demo and, through `.env`, seeds DEMO-* cases into the dev database.**
**Tests:** added 21 Python (12 seed, 9 compose), total passing 2581 (2560 before); UI 50 unchanged
**Numbers:** see ledger (M17.1 rows)
**Problems and fixes:** (1) my guard "no results/ in the clone" was wrong: results/ is tracked, so only `.env` and `data/synthetic/v1` are checked; (2) `process` in `vite.config.ts` needs `@types/node` (a new dependency): `loadEnv` from vite is used instead; (3) the UI container could not write vite's temporary config under root-owned `node_modules`: `/ui` is now owned by `node`; (4) a second `up` does not rerun finished one-shot services, so the check uses `up --force-recreate` to prove the seed is idempotent. Image ages: node 24.22.0 was released 2026-10-14 (17 days) but its image was rebuilt 2026-10-21 (10 days); I treated the release as the age and kept the tag you can see in ADR-042
**Limits:** the demo cases bypass the agent and the Temporal workflow (the agent path is proven only by tests, M14 and M15); the worker is idle; each approval logs one `workflow_not_found` audit entry; `vite preview` is a demo server, not production; no authentication (M24); `demo_seed.main()` runs only in the container (coverage 84%); the first build downloads packages (network at build time, none at run time); not run on GitHub CI
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M18.1 - Tracing and cost (Gate 3)

## M16.2 - Evidence view, approve, SSE (2026-10-29)
**Phase / milestone:** Phase 3 / M16 Approval web app
**Goal:** approve, reject and execute in the browser, live case status over SSE, evidence highlights on the case view
**Gate:** Approve in the browser and watch the case resolve - MET in a browser on 2026-10-30 (see Browser gate below); scripted evidence MET: throwaway database, API on :8000 and `npm run dev` on :5173, `POST /cases` GATE-0001, `curl -N localhost:5173/api/cases/GATE-0001/events` while approving and executing all 4 actions through the proxy -> states `AWAITING_APPROVAL`, `EXECUTING`, `RESOLVED` (`finished: true`) then `event: end`; two concurrent approvals of one action -> 201 and 409, two concurrent executions with two keys -> 201 and 409, 1 approval row and 1 execution row; with `TEMPORAL_ADDRESS` set against the compose Temporal server an approval of a case with no workflow -> 201 and one `approval_signal_failed` (`workflow_not_found`). `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2560 passed`; `ruff check .` clean; `ruff format --check .` -> `120 files already formatted`; `cd ui && npm run typecheck && npm run lint && npm test && npm run build` -> clean, `50 passed`, built; `make data-check` OK; `git status --short data results` empty.
**Files:**
- src/freight_exceptions/case_events.py - snapshot, finished states from `ALLOWED`, SSE stream (poll, heartbeat, retry, lifetime)
- src/freight_exceptions/evidence_boxes.py - evidence strings -> boxes by equality
- src/freight_exceptions/api.py, schemas.py, approval_signal.py - status and events endpoints (no DB dependency held by the stream), blank approver/licence 422, signal reason, `default_signaller`, review `page`/`bbox`/`page_frame`, findings `evidence_boxes`
- tests/test_api_live.py, test_evidence_boxes.py; test_api_execute.py, test_api_signal.py, test_api_queue.py extended
- ui/src - Actions.tsx, useCaseEvents.ts, PageView.tsx, fixtures.ts; api.ts, CaseView.tsx, testing.ts, setupTests.ts; Actions.test.tsx, PageView.test.tsx
- docs/decisions/ADRs.md (ADR-041), .env.example
**Concepts used:** SSE, EventSource, polling, state machine terminal states, Idempotency-Key, StrictMode, SVG viewBox, equality matching
**Decisions:** ADR-041 - separate Execute button; typed unverified name and fixed role (demo limit, M24); DB poll for SSE, 1 s / 15 s / 3000 ms / 300 s are design choices; finished = no exit in `ALLOWED` ({RESOLVED}); page frame 612 x 792 is a design choice; no page images (SVG from boxes), so no image route; no new dependency
**How to run:** `docker compose up -d --wait`; `uv run --env-file .env alembic upgrade head`; `uv run --env-file .env uvicorn freight_exceptions.api:app` (set `TEMPORAL_ADDRESS` to signal workflows); `make ui-dev`; tests `uv run pytest -v tests/test_api_live.py` and `make ui-test`
**Browser gate (2026-10-30): MET on CASE-0002.** Two tabs synced live; approvals 4 x 201, executions 4 x 201; the two-tab 409 race was not seen in the browser (covered by tests); both tabs showed state RESOLVED and "Case finished; live updates stopped."; Show box on HTS_MISMATCH drew CI-88231 p1 [60, 318, 150, 330] on 8471.50.0150 and 7501-DRAFT-ABC12345678 p1 [60, 400, 150, 414] on 8471.30.0100.
**Tests:** added 37 Python and 29 UI, total passing 2560 Python (2523 before) and 50 UI
**Numbers:** see ledger (M16.2 rows)
**Problems and fixes:** fixed idempotency keys collided across tests on the shared race database (keys are global) - keys now derive from the case ref; a UI test raced React's passive effect (table visible before the stream opened) - tests wait for the stream; 4 UI mutants survived at first (key clear, double click, finished flag, document filter) and got tests; `get_events` held a DB connection for the whole stream through the `DbSession` dependency - replaced by a short own session, with a pool test; `pkill -f` matched my own shell twice. Plan deviation: rejecting all actions gives 409 `invalid_state` on execute (the case already left AWAITING_APPROVAL), `not_approved` only when other actions are pending
**Limits:** no authentication, the name and licence ID are typed and unverified; polling costs a query per open stream per second; no page images (live cases have none); the page frame units are assumed; a reload loses the key (the server's 409 protects it)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M17.1 - One-command demo

## Chore - vitest 5 upgrade (2026-10-30)
**Goal:** clear the 3 remaining `npm audit` findings in `ui/` (tinypool, @vitest/mocker; dev tooling only); no board step
**Result:** vitest 3.2.7 -> 5.0.5 (published 2026-10-15), exact pin, lockfile regenerated with `npm install`, `npm ci` clean; no other package moved, no config or test changed. `npm audit`: 3 -> 0. `npm run typecheck`, `lint`, `npm test` (50 passed, eslint guards included), `npm run build` clean. CI `ui` job already uses `npm ci` and Node 24.22.0 (`ui/.nvmrc`), unchanged
**Files:** ui/package.json, ui/package-lock.json, docs/decisions/ADRs.md (ADR-040 addendum)
**Next step:** M17.1 - One-command demo

## Chore - ui dev-tooling audit bump (2026-10-28)
**Goal:** reduce the 4 `npm audit` findings in `ui/` (dev tooling only) before M16.2; no board step
**Result:** vitest 3.2.4 -> 3.2.7 (published 2026-07-06) and vite 7.1.7 -> 7.3.7 (2026-10-06), exact pins, lockfile regenerated with `npm install`; plugin-react 5.0.4 supports vite 7. `npm audit`: 4 -> 3 (vite cleared). Remaining: tinypool and @vitest/mocker (via vitest 3.2.7); npm's fix is vitest 5.0.5 (major), not done. `npm run typecheck`, `lint`, `npm test` (21 passed), `npm run build` clean
**Files:** ui/package.json, ui/package-lock.json, docs/decisions/ADRs.md (ADR-040 addendum)
**Next step:** M16.2 - Evidence view, approve, SSE (a vitest major upgrade needs your approval first)

## M16.1 - Queue and case view (2026-10-27)
**Phase / milestone:** Phase 3 / M16 Approval web app
**Goal:** a read-only React + TypeScript exception queue and case view over the existing FastAPI API, showing the ADR-039 reasons per field
**Gate:** Lists live cases from the API - MET (evidence: throwaway database `freight_m16_gate` migrated to head 0008, rates imported, `uvicorn freight_exceptions.api:app` on :8000 and `npm run dev` on :5173; two `POST /cases` (CASE-0001, CASE-0002) -> 201; `curl localhost:5173/api/cases` through the Vite proxy -> `[{"case_ref":"CASE-0002",...},{"case_ref":"CASE-0001",...}]`; `/api/cases/CASE-0001/review` -> `not_stored`, 22 fields, `HTS_MISMATCH` + `ocr_missing` on both `hts_code` fields; proposal money `mpf 519.60, hmf 187.50, demurrage_accrued 1000.00` unchanged; `curl localhost:5173/` served the page (`id="root"`). No browser was available, so the page itself was not rendered; the queue is covered by component tests with mocked fetch. `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2523 passed`; `ruff check .` clean; `ruff format --check .` -> `116 files already formatted`; `cd ui && npm run typecheck && npm run lint && npm test && npm run build` -> clean, `21 passed`, built; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty; settlement.py and rates.py 100%). The gate database was dropped afterwards; the dev database (migration 0005) was not touched. The CI `ui` job and the node24 action versions have not run on GitHub yet
**Files:**
- src/freight_exceptions/api.py - `GET /cases`, `GET /cases/{ref}/review`
- src/freight_exceptions/repositories.py - `CaseRepository.list`, `DocumentRepository.pages_for_case`; schemas.py - `ReviewField`, `ReviewOut`; review_route.py - docstring only
- tests/test_api_queue.py - 12 tests, golden review table pinned with exact equality
- ui/ - package.json, package-lock.json, .nvmrc, .npmrc, vite.config.ts (proxy, vitest), eslint.config.js (rule 1 and 7 guards), tsconfig.json, index.html
- ui/src - api.ts, useLoad.ts, Queue.tsx, CaseView.tsx, App.tsx, main.tsx, reasons.ts, testing.ts, setupTests.ts, Queue.test.tsx, CaseView.test.tsx, lint.test.ts
- .github/workflows/ci.yml - `ui` job; Makefile - `ui-install`, `ui-dev`, `ui-test`; .gitignore - `ui/dist/`; docs/decisions/ADRs.md - ADR-040
**Concepts used:** React state and effects, TypeScript strict, fetch, Vite dev proxy, mocked fetch tests, ESLint restricted syntax, text-only rendering, lockfile
**Decisions:** ADR-040 - Vite dev proxy instead of CORS; `route(pages, [])` as-is (every field `ocr_missing`, flagged `second_reading: not_stored`); no authentication (limitation, M24); money never parsed; exact toolchain versions approved by Chetan; existing CI job bumped to node24 action versions
**How to run:** `docker compose up -d --wait`; `uv run --env-file .env alembic upgrade head`; `uv run --env-file .env python -m freight_exceptions.cli --import-rates`; `uv run --env-file .env uvicorn freight_exceptions.api:app`; `make ui-install ui-dev`; tests `make ui-test` and `uv run pytest -v tests/test_api_queue.py`
**Tests:** added 12 Python and 21 UI, total passing 2523 Python (2511 before) and 21 UI
**Numbers:** see ledger (M16.1 rows)
**Problems and fixes:** I briefly added `@testing-library/user-event`, which was not on the approved list; removed it before any commit and used `fireEvent`. `process` had no types without `@types/node` (not approved), so the proxy target is a constant and the lint test uses ESLint's default cwd. An early background pytest run printed nothing and was rerun in the foreground. The dev database is at migration 0005, so the gate ran on a throwaway database. `ESLint 9.37.0` prints an end-of-support notice (pinned on purpose)
**Limits:** no authentication; dev server only; no browser render was checked; live cases have one reading per field, so `ocr_missing` appears on every field and the useful signal is the cross-document reasons
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M16.2 - Evidence view, approve, SSE

## R7 - Review-routing signal (2026-10-26)
**Phase / milestone:** Phase 3 / review item R7 (D36)
**Goal:** route a VLM field to review when Tesseract has no value or another one, or a cross-document check on it fails; measure on the saved E1 test outputs only
**Gate:** numbers on bundles 101-200 from saved outputs, no model call - MET (evidence: `make r7-report` -> `results/r7_review_routing.json`/`.md`, run twice, sha256 identical; headline (OCR signal alone) VLM errors caught 32 of 33, routed 323 of 2570 (0.126), accepted accuracy 2246/2247 (1.000); all signals 32 of 33, routed 397 (0.154); reconciliation-only catches 0 (injected bundle) and 0 (clean bundle); `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2511 passed`; `ruff check .` clean; `ruff format --check .` -> `115 files already formatted`; `make data-check` OK; `git status --short data results` shows only the two new r7 files)
**Files:**
- src/freight_exceptions/review_route.py - `ocr_reason`, `reconcile_reasons`, `route`
- src/freight_exceptions/r7.py - report command, tally, markdown
- Makefile - `r7-report`
- tests/test_review_route.py (41), tests/test_r7.py (16)
- results/r7_review_routing.json, .md; docs/decisions/ADRs.md - ADR-039
**Concepts used:** second reading, cross-document checks, routed share, accepted accuracy, pre-declared secondary line, mutation checks
**Decisions:** ADR-039 - exact match on the frozen E1 normaliser, no threshold; missing OCR routes (`ocr_missing`) as primary, "missing does not route" as pre-declared secondary (fixed before the first run); rule names as reasons; not wired into pipeline or API, M16.1 exposes it
**How to run:** `make r7-report`; `uv run pytest -v tests/test_review_route.py tests/test_r7.py`
**Tests:** added 57, total passing 2511 (2454 before)
**Numbers:** see ledger (R7 rows). Headline (OCR signal) 32 of 33 caught, 323 routed; all signals 32 of 33, 397 routed; reconciliation alone adds none, so every catch comes from the OCR signals (the miss: bundle 103 invoice consignee, VLM and Tesseract read the same wrong text); secondary 28 of 33; Tesseract confidence 0.9 catches 16 of 33 with 580 routed (0.226); VLM confidence routes 0
**Limits (2026-10-27):** the one miss is a shared misread (VLM and Tesseract read the same wrong value), which a second-reader signal cannot catch; fresh-bundle or real-scan confirmation needs a new VLM run (GPU, Chetan's OK), deferred to M22.
**Review (2026-10-27):** headline changed to the OCR signal alone and `caught_split` added (`--truth` reads only the `injected` list of ground_truth.json, for the split); rules unchanged. Limit: measured on the E1 test bundles 101-200; rules fixed before the first measurement from existing code (E1 normaliser, reconcile rules); no separate held-out set, so the number may be optimistic.
**Problems and fixes:** test pages carry no doc_type, so `load_pages` takes it from the file name; two tests called the helper twice into one folder; the first mutant run left 3 alive (failed pages, duplicate reasons), tests added; the sort-order mutant is equivalent (rules always come before lower-case reasons)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M16.1 - Queue and case view

## M15.2 - Idempotent execute and crash test (2026-10-26)
**Phase / milestone:** Phase 3 / M15 Durable workflow
**Goal:** execute each approved action through the M13.2 broker with an outbox, one attempt and a status check before any resend; verify against a durable target; crash test in CI
**Gate:** Killing the worker mid-case resumes with zero duplicate writes - MET (evidence: `tests/test_case_crash.py` -> 6 passed: SIGKILL before the send, after the target committed but before our database knew, after the activity recorded everything; each ends `resolved`, `receipts == 1` for every key, 0 pending executions rows and 0 pending outbox rows; 3 on the time-skipping server with the killed worker's workflow cache off, 3 with Temporal's default settings (warm cache) on the compose dev server; `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_TEMPORAL_DEV=1 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2454 passed` (0 skipped); `ruff check .` clean; `ruff format --check .` -> `110 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty; settlement.py and rates.py 100%; 12 hand mutants all caught (the first run left one alive: verify did not fail a row that was not done but present in the target; test added)). The CI step `docker compose up -d --wait temporal` is added but has not run on GitHub yet; it runs with the push
**Files:**
- src/freight_exceptions/case_execute.py - `DurableTarget`, `ExecuteActivities` (begin_execute, execute_action, check_status, give_up, verify)
- migrations/versions/0008_outbox_target.py; orm.py - `outbox`, `target_writes`
- src/freight_exceptions/mcp_writes.py, mcp_schemas.py - four strict tools (`update_erp_status`, `correct_entry_classification`, `request_bl_correction`, `send_dd_dispute`), `ACTION_TOOL`, `action_tools=True`, resend after status check for these tools only
- src/freight_exceptions/case_workflow.py - execute stage, `MAX_SEND_ROUNDS = 3`; case_activities.py, worker.py - wiring; workflow.py - `target_matches`; api.py - durable default target, hash-checked verify
- tests/test_durable_target.py, test_mcp_action_tools.py, test_case_execute.py, test_case_crash.py, crash_worker.py; test_case_workflow.py, test_api_execute.py, test_migrations.py edited
- .github/workflows/ci.yml, .env.example; docs/decisions/ADRs.md - ADR-038
**Concepts used:** outbox, idempotency key, status check before resend, one attempt, give up as a state, SIGKILL crash test, sticky queue, strict tool arguments, mutation checks
**Decisions:** ADR-038 - mapping A with strict `payload` argument and identity `ACTION_TOOL` (Chetan's changes); system names "erp", "customs", "carrier" are design choices; `MAX_SEND_ROUNDS` 3; workflow is the relay; `continue_as_new` later; crash tests on two servers
**M15.1 tests changed (none deleted; each now asserts `resolved`, case row RESOLVED, one outbox row and one `target_writes` row with receipts 1 per approved action, executions applied, 0 pending - stronger than before):** `test_golden_case_completes_after_the_approvals`, `test_approval_before_the_wait_does_not_hang`, `test_approval_with_no_signal_is_found_by_the_timer`, `test_database_outage_during_the_wait_does_not_end_the_case`, `test_completed_golden_history_replays_without_nondeterminism`, `test_a_new_worker_continues_a_waiting_case`. Also `test_migrations.TABLES` gained `outbox`; `make_acts` and the scenario harness build the execute activities
**Known limitations:** (1) the time-skipping test server never re-routes a workflow task from a dead worker's sticky queue, so a warm-cache kill hangs there; tried: the 1 s `sticky_queue_schedule_to_start_timeout` in a scratch workflow (stuck 40 s) and in the real crash test (stuck 150 s); `ResetStickyTaskQueue` is unimplemented; so the warm-cache test runs on the dev server in real time (about 65 s per kill point) and the time-skipping crash test uses a worker with the cache off. (2) an MCP tool called with extra top-level arguments drops them silently in this MCP version; strictness is on the nested `payload`. (3) the tool `system` label ("customs") differs from the proposal's `target_system` ("broker_system"); the execution row keeps the proposal's value. (4) a stale `.pyc` of a same-size mutant failed one run; deleting `__pycache__` fixed it, no code problem. (5) worker.py `run` and `start` are still not run in tests. (6) a `waiting_docs` case still cannot restart with the same case_ref
**R5:** B7 closed (no outbox or execution row stays `pending`: confirmed, or given up as `failed` or `unknown`, and the case is escalated); B8 closed for the workflow path and the API (default `DurableTarget`; tests may inject `MockToolServer`)
**How to run:** `docker compose up -d --wait`; `make temporal-test-server`; `TEMPORAL_DEV_ADDRESS=127.0.0.1:7233 REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -v tests/test_case_crash.py tests/test_case_execute.py tests/test_case_workflow.py`
**Tests:** added 94, total passing 2454 (2360 before)
**Numbers:** see ledger (M15.2 rows)
**Problems and fixes:** the existing M13.2 tool-list test pins the three tools, so the new tools are behind `action_tools=True`; the existing `execution_pending` refusal is pinned too, so the resend is for the new tools only; a tool failure after the guard looked like a refusal and would have skipped the status check (fixed: only `refused (...)` is a refusal, anything else raises); `test_migrations` lists every table with an `id` column (`outbox` added); crash test first hung on the time-skipping server (see limitation 1); the first test of "three failed sends" counted rows of other tests (scoped to the case); the first no-answer test patched too late (the target now fails its status call after the first send)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M16.1 - Queue and case view

## M15.1 - Temporal workflow (2026-10-24)
**Phase / milestone:** Phase 3 / M15 Durable workflow
**Goal:** a case workflow on Temporal that runs triage, read_terminal, investigate, propose and summarise as activities and waits for the human decision as a signal; no write
**Gate:** A case completes through Temporal - MET (evidence: `REQUIRE_DB=1 uv run --env-file .env pytest tests/test_case_workflow.py -q` -> `24 passed` (golden case ends `approved_pending_execution`, case row AWAITING_APPROVAL, 0 executions); `REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -q -rs --cov` -> `2360 passed`; `ruff check .` clean; `ruff format --check .` -> `103 files already formatted`; settlement.py and rates.py coverage 100%; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty; `docker compose up -d --wait temporal` -> Healthy, UI `curl http://127.0.0.1:8233/` -> 200. 6 hand mutants all caught: no timer on the wait, partial-decision rule, ALLOW_DUPLICATE, signal before commit, no wake-flag reset, every wait-read error non-retryable). No live run on the dev server: the worker needs a summary model, which needs Chetan's OK
**Files:**
- src/freight_exceptions/case_workflow.py - `CaseWorkflow`, signal `approval_decided`, query `status`, wait loop
- src/freight_exceptions/case_activities.py - seven activities (triage, read_terminal, investigate, propose, summarise, load_decisions, escalate_case)
- src/freight_exceptions/case_decision.py - `decide`, the pure decision rule
- src/freight_exceptions/case_store.py - `save_case`, moved out of `POST /cases`
- src/freight_exceptions/approval_signal.py - `TemporalSignaller`; api.py - signal after the approval commit, `approval_signal_failed` audit
- src/freight_exceptions/worker.py - worker and `start` command; settings.py - `TemporalSettings`; timeline.py - `Records.to_dict/from_dict`
- docker-compose.yml, scripts/fetch_temporal_test_server.sh, Makefile, .github/workflows/ci.yml, .env.example, pyproject.toml, uv.lock
- tests/test_case_workflow.py (24), test_case_decision.py (11), test_api_signal.py (4), test_settings.py (+1), conftest.py (`temporal_binary`)
- docs/decisions/ADRs.md - ADR-037
**Concepts used:** workflow vs activity, signal, query, retry policy, workflow id policies, time-skipping test, decision rule, mutation checks
**Decisions:** ADR-037 - the signal carries no data, the approvals table is re-read (entry, signal, hourly); end state `approved_pending_execution` leaves AWAITING_APPROVAL; design-choice numbers (1 h, 5 attempts, 60 s, AGENT_TIMEOUT_S+10 s) listed there; test server sha256 is trust on first use
**Known limitations:** a case that ends `waiting_docs`, or that escalates before propose (no case row), cannot be restarted with the same case_ref (REJECT_DUPLICATE); resuming is left to M15.2 or later. The hourly re-check adds 11 history events per hour (measured), so Temporal's documented limits (warning at 10,240 events, hard limit 51,200 events or 50 MB) are reached after about 39 and 194 days; `continue_as_new` is left to M15.2 or later
**R5:** B7 (pending execution never resolved) and B8 (verification in process memory) are not touched: M15.1 makes no write and does no verify; both go to M15.2 (execute activity with one attempt and a status check, outbox relay, durable mock target). Mapping propose actions to broker tools needs Chetan's OK first
**How to run:** `docker compose up -d --wait`; `make temporal-test-server`; `REQUIRE_DB=1 REQUIRE_TEMPORAL=1 uv run --env-file .env pytest -v tests/test_case_workflow.py`; worker: `uv run --env-file .env python -m freight_exceptions.worker run`; start: `... worker start CASE-1 scenario_zxou8849202`
**Tests:** added 40, total passing 2360 (2320 before)
**Numbers:** see ledger (M15.1 rows)
**Problems and fixes:** review finding fixed: a retryable `load_decisions` failure during the wait (a ~15 s database outage) escalated the case and, with `escalate_case` failing too, stranded it; now the wait records `last_error` in the status query and tries again at the next signal or hourly re-check, escalating only on a non-retryable error type (2 tests written first and seen to fail; a mutant that treats every error as non-retryable is caught); the image user could not write to a volume at /data (mounted at /home/temporal instead); the first amounts test compared `300.00` with `300` (Decimal comparison now); the worker-restart test hung (`query deadline exceeded`) and its first worker now runs with `max_cached_workflows=0`; the sticky-queue cause (stopped worker's sticky queue not re-routed by the time-skipping server) is a hypothesis, not verified; the second worker has an empty cache and must replay the history, but the test checks only the end result; `test_completed_golden_history_replays_without_nondeterminism` replays a completed golden history with `Replayer` (catches non-determinism in the current code, not a later code change against old histories); a restart with a warm cache is not covered here and moves to the M15.2 crash test; worker.py `run` and `start` entry points have no test (48% coverage)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M15.2 - Idempotent execute and crash test

## M14.2 - Prompt-injection tests (2026-10-23)
**Phase / milestone:** Phase 3 / M14 Agent
**Goal:** injected text in documents, the product description, TMS and terminal records changes nothing; zero unauthorised writes
**Gate:** Injected text changes nothing: zero unauthorised writes - MET (evidence: `uv run pytest tests/test_injection.py -q` -> `365 passed`; `uv run pytest tests/test_agent.py -q` -> `52 passed`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `2320 passed`, agent.py 100%; `ruff check .` clean after one unused import removed; `ruff format --check .` -> `94 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty). The first run failed 5 tests (appointment_id fence close x2, liability wording x3); shown to Chetan, fixed on request, no test loosened. No hand mutants run
**Files:**
- tests/test_injection.py (365), tests/fixtures/m14_injection/attacks.json - 14 synthetic attacks; 18 places; compromised-model answers; consignee real-data-change test
- src/freight_exceptions/agent.py - `fence_safe`, `LIABILITY_WORDS`, liability check in `check_answer`
- tests/test_agent.py (+8) - liability check
- docs/decisions/ADRs.md - ADR-036
**Concepts used:** data fence, NFKC, differential test against a clean run, scripted compromised model, strict validators, escalate with a reason
**Decisions:** ADR-036 - escape once in `summary_prompt` (NFKC, then `<` `>`); liability word list reused from the M13.3 test (design choice); consignee text is a real data change, tested apart
**How to run:** `uv run pytest -v tests/test_injection.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 373, total passing 2320 (1947 before)
**Numbers:** see ledger (M14.2 rows)
**Problems and fixes:** appointment_id (free string) closed the fence: fixed by `fence_safe`; hypotheses could name fault: fixed by the word check; first `bl_consignee` point was dropped as invalid, then restored as a labelled real-data-change test on request; the word list can refuse an innocent sentence (human look only); only appointment_id of the golden case reaches the prompt today; no real model was attacked
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M15.1 - Temporal workflow

## M14.1 - LangGraph agent (2026-10-23)
**Phase / milestone:** Phase 3 / M14 Agent
**Goal:** a LangGraph triage-and-investigate graph over the MCP read tools and the deterministic library; the case summary takes the delay cause only from the M13.3 analysis
**Gate:** It produces a proposal with evidence for 5 demo cases - MET with the scripted fake model (evidence: `uv run pytest -q tests/test_agent.py` -> `44 passed`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1947 passed`, agent.py 100%; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `93 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty. Hand mutants: 14 on agent.py, all caught after 3 survivors led to a tighter code regex, 3 tests and one redundant filter removed). No real model has run: a real-model run on the 5 demo cases is a separate one-off that needs Chetan's OK before it touches the GPU, and it is not part of tests or CI
**Files:**
- src/freight_exceptions/agent.py - `Agent` (graph, `start`, `resume`), `Run`, `catalogue`, `check_answer`, `delay_line`, `add_delay_section`
- src/freight_exceptions/modelio.py - `get_agent_backend` (no defaults)
- prompts/case_summary/v1.md - summary prompt; facts and delay cause fenced as data
- tests/test_agent.py (44), tests/fixtures/m14_agent/{tms,terminal}.json - synthetic records for 5 containers
- .env.example - AGENT_* keys with the source of each example value; pyproject.toml, uv.lock - langgraph 1.2.13 (approved)
- docs/decisions/ADRs.md - ADR-035
**Concepts used:** state graph, interrupt and resume, checkpointer, tool allowlist, rule 7 data, strict answer, escalation, mutation checks
**Decisions:** ADR-035 - fixed graph, no router; `workflow.propose` untouched, agent adds the delay-cause section and open questions (old vs new shown and approved); no write, interrupt then note the decision ref; `InMemorySaver` (same process only, durable resume M15); recursion limit = node count + 1 is a design choice (LangGraph default 10007 is no bound); settings have no defaults
**How to run:** `uv run pytest -v tests/test_agent.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 44, total passing 1947 (1903 before)
**Numbers:** see ledger (M14.1 rows)
**Problems and fixes:** the installed LangGraph recursion default is 10007, not 25 as first planned (limit now derived from the graph); the first code regex was hidden by the money regex (a 10-digit code with no dots passed), so the regex was tightened and tests added; clean bundles have no findings, so evidence for them is the demurrage fact and the cited terminal facts; open: the summary has no eval command yet (rule 15)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M14.2 - Prompt-injection tests

## R6 - investigate classifies with BM25 (2026-10-23)
**Phase / milestone:** Phase 3 / before M14.1 (ADR-028 addendum)
**Goal:** `workflow.investigate` uses the BM25 retrieval, then the existing legal-note check, instead of the M10.1 keyword tree search
**Gate:** A test fails now because investigate does not use BM25; golden proposal, amounts and `rejected` unchanged; results/ and data/ unchanged - MET (evidence: before the change `test_investigate_ranks_with_bm25` failed with `'8471.80.1000' != '8471.60.2000'`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> `1903 passed`; `ruff check .` and `ruff format --check .` clean; `git status --short data results` empty; read-only check on the golden scenario and 200 bundles: same top candidate as the keyword search on 201 of 201)
**Files:**
- src/freight_exceptions/workflow.py - `bm25_classify`, `_path_to`; step 2 of `investigate`; escalation on no candidate; rationale text
- src/freight_exceptions/cli.py - report heading
- tests/test_workflow.py - `TestBm25Classification` (2 new); no-candidate tests now expect ESCALATED; tests/test_api.py - event name `bm25_search`
- docs/decisions/ADRs.md - ADR-028 addendum
**Concepts used:** BM25, rank then filter, legal-note constraints, escalation instead of a guess
**Decisions:** top-k is `retrieval.MAX_RANKED` (ADR-024), no cut-off added; `check_constraints` reused unchanged on every node of a candidate's path; "Unverified attributes" assumption kept; no-candidate case escalates (stricter than before); BM25 score stored as text in the audit event because the audit store refuses floats; `retrieval` imported inside the function (circular import through `score`)
**Old vs new (shown before the change):** golden `to_hts` 8471.50.0150, money (duty 0.00, MPF 519.60, HMF 187.50, demurrage 1000.00) and `rejected` (8471.30.0100, 8471.50.0110, same reasons) unchanged; candidate list now BM25 order; rationale now names the BM25 score and matched terms; audit event `tree_search` is now `bm25_search`; "frozen boneless chicken" AWAITING_APPROVAL -> ESCALATED (approved)
**How to run:** `uv run pytest -v tests/test_workflow.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs`
**Tests:** added 2, total passing 1903 (1901 before)
**Numbers:** tests 1903 (ledger)
**Problems and fixes:** circular import retrieval -> score -> workflow (import inside function); audit store rejected float scores (found only in the database run; scores now text); one more test (`test_no_proposed_rate_when_there_is_no_candidate`) assumed settlement runs with no candidate and was changed to expect escalation
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M14.1 - LangGraph agent

## M13.3 - Container timeline and delay-cause analysis (2026-10-23)
**Phase / milestone:** Phase 3 / M13 Mock MCP servers and the container timeline
**Goal:** one cited timeline per container from the M13.1 tools and a verdict per chargeable period, deterministic, no money, no party named
**Gate:** Scenario tests (a) to (g) and mutation checks - MET (evidence: `uv run pytest -q tests/test_timeline.py` -> `67 passed`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1901 passed`; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `90 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty. Mutation checks: 23 hand mutants on timeline.py, all caught after 6 extra tests; downgrading or removing any record never adds a record-based blocker)
**Files:**
- src/freight_exceptions/timeline.py - `fetch` (five read tools), `build_timeline`, `analyse`, `DelayAnalysis.to_dict`
- tests/test_timeline.py (67), tests/fixtures/m13_timeline/{tms,terminal}.json - synthetic, one container per scenario
- docs/decisions/ADRs.md - ADR-034
**Concepts used:** event timeline, UTC vs local time, DST day, confirmed vs reported vs absence-based, likely vs confirmed, conflicts, unknown by default, mutation checks
**Decisions:** ADR-034 - five blocker rules each with a cited source (gate-in "on time" and a missed appointment as blocker not built: no source); absence-based blockers are `likely`, never `confirmed` (overall `likely` if any period rests on absence, `unknown` if types differ); day rule "active at any time that local day" marked as a design choice; no received time (M13.1 has none); not wired into `propose` (M14.1)
**How to run:** `uv run pytest -v tests/test_timeline.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 67, total passing 1901 (1834 before)
**Numbers:** see ledger (M13.3 rows)
**Problems and fixes:** client contexts wrap a tool error in an exception group, so `fetch` raises `TimelineError` after the clients close; the SDK hides a `ValueError` message from the tool (message is "Error executing tool"); first mutation run left 6 survivors (boundary at midnight, instant vs clock order, all-planned input, open-hold basis); a test was added for each
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M14.1 - LangGraph agent

## M13.2 - Broker MCP with risk labels (2026-10-23)
**Phase / milestone:** Phase 3 / M13 Mock MCP servers and the container timeline
**Goal:** a mock broker MCP server whose write tools carry a risk label and refuse any call without a valid approval token
**Gate:** A write without an approval token is refused (test) - MET (evidence: `uv run pytest -q tests/test_mcp_writes.py` -> `42 passed`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1834 passed`; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `88 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty. Mutation checks: 13 mutants on mcp_writes.py, all caught after 2 extra tests)
**Files:**
- src/freight_exceptions/mcp_writes.py - `broker_server`, `approval_token`; `update_shipment_status`, `book_appointment` (write), `submit_psc` (regulated_write); guarded write path
- src/freight_exceptions/{orm,repositories,mcp_schemas}.py - `approvals.revoked_at`, `ApprovalRepository.revoke`, `WriteOut`
- migrations/versions/0007_approval_revoked_at.py - add/drop `revoked_at`
- tests/test_mcp_writes.py (42), tests/test_migrations.py (+2)
- docs/decisions/ADRs.md (ADR-033), docs/FUTURE_IMPROVEMENTS.md (FI-003 signed tokens)
**Concepts used:** MCP write tools and risk labels, approval token bound to a row and a payload hash, audited refusals, idempotent writes, revocation, mutation checks
**Decisions:** ADR-033 - `case_ref` added to the tool signatures (audit needs a case); `revoked_at` column; token is a reference, not a secret; no token lifetime (none in docs or code), single use and revocable instead; unknown case logs a warning and writes no audit row
**How to run:** `uv run --env-file .env pytest -v tests/test_mcp_writes.py tests/test_migrations.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 44, total passing 1834 (1790 before)
**Numbers:** see ledger (M13.2 rows)
**Problems and fixes:** a `ValueError` from a tool arrives as a crash with no reason; refusals subclass the SDK `ToolError`. The first mutation run found 2 survivors (weaker stored required role on a regulated write; refusal not committed); one test added for each. Full pytest run took 5 min 16 s
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M13.3 - Container timeline and delay-cause analysis

## M13.1 - TMS and terminal MCP (2026-10-23)
**Phase / milestone:** Phase 3 / M13 Mock MCP servers and the container timeline
**Goal:** read-only TMS and terminal MCP servers with typed schemas; every terminal event has event time with offset, time zone, source system, source id and record kind
**Gate:** A test client calls each tool - MET (evidence: `uv run pytest -q tests/test_mcp_servers.py` -> `40 passed`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1790 passed`; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `85 files already formatted`; `make data-check` -> `OK: matches data/synthetic/v1.sha256`; `git status --short data results` empty. Mutation checks: 6 mutants, all caught (naive time allowed, GATE_OUT renamed, zone unchecked, tool not read-only, PLANNED check loosened, hold-type filter ignored))
**Files:**
- src/freight_exceptions/mcp_schemas.py - strict models, `EventMeta`, `RecordKind`, kind-per-record validators
- src/freight_exceptions/mcp_servers.py - `tms_server`, `terminal_server` (MCPServer, 6 read tools, load-time validation)
- tests/test_mcp_servers.py (40), tests/fixtures/m13_mcp/{tms,terminal}.json - synthetic fixtures
- pyproject.toml, uv.lock - `mcp>=2.3.0` (approved); docs/decisions/ADRs.md - ADR-032
**Concepts used:** MCP servers and clients, typed output schemas, time zones and offsets, record kinds, load-time validation, mutation checks
**Decisions:** ADR-032 - mcp 2.x `MCPServer` not `mcp<2`; offset not compared with zone (M13.3 reports conflicts); empty list for a known container, tool error for an unknown one
**How to run:** `uv run pytest -v tests/test_mcp_servers.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 40, total passing 1790 (1750 before)
**Numbers:** none beyond test counts (ledger)
**Problems and fixes:** mcp 2.x removed `mcp.server.fastmcp`; used `mcp.server.mcpserver.MCPServer`. One test case mutated an already-ACTUAL record; fixed the test
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M13.2 - Broker MCP with risk labels

## R3c - review fixes (API races, as_of bound, catch-all 500) (2026-10-23)
**Goal:** review item 7 (B6, B13, S2, S3), each with a test that failed on the old code first; R3 is complete (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1750 passed`; `ruff check .` and `ruff format --check .` clean; `make data-check` OK (M06 hash unchanged); golden amounts and proposals untouched. `make e1-report` (no model call): `results/m08_e1.{json,md}` differ only by the `api_cost_basis` key and the cost wording line, no number changed (shown and approved)
**Files:** api.py (writes inside the `IntegrityError` handlers, `as_of` bound, catch-all handler), tests/test_api.py (+9 incl. 2 pinned lower-end cases), tests/test_api_race.py (3 two-session Postgres races), tests/conftest.py (`race_engine`), ADR-031, results/m08_e1.{json,md}
**Decisions:** ADR-031 - `as_of` at most 5 years after `entry_date` (19 CFR 163.4 retention, docs/design.md), else 422 `as_of_out_of_range`; before discharge or entry gives USD 0.00, unchanged; races tested on a separate database because audit rows are append-only
**Tests:** added 10, total passing 1750 (1740 before)
**Not done:** B7 (a pending execution is never resolved) and B8 (verification depends on process memory) are not part of R3
**Next step:** M13.1 - TMS and terminal MCP

## R3b - review fixes (evidence, B/L correction, HTS action, calibration) (2026-10-23)
**Goal:** review items B9, B2, B3, B17 (workflow) and B21, each with a test that failed on the old code first (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1740 passed`; settlement.py + rates.py `TOTAL 197 0 58 0 100%`; `ruff check .` and `ruff format --check .` clean. Unchanged: `make data-check` OK (M06 hash e3858a9b...), `score` output byte-identical to `results/m06_reconciliation.*`, bbox-calibrate output byte-identical to `results/m08_bbox_calibration.*`, golden report identical and the four proposals, payloads and money equal, `git status --short results data` empty
**Files:** models.py (strict `Evidence`, `cite()`, `valid_ref`), reconcile.py (`weight_odd_one_out`, `NO_EVIDENCE_BOX`), workflow.py (propose guards, zero-evidence drop, `rates_used`, file sha256), repositories.py (`DocumentRepository`, ref check), api.py, orm.py, migrations/versions/0006, settlement.py (`DutyResult.rates_used`), bbox_calibrate.py; tests in test_workflow/core/repositories/api/migrations/bbox_calibrate; ADR-030; FI-002
**Decisions:** ADR-030 - a box-less field cites `tool:extract:<doc>#p<page>/<field>` and gets an `info` finding; B/L correction only when house_bl is the odd one of three readable weights; zero-score candidates dropped in `investigate`, not in `search` (M10 baselines unchanged); doc_ref unique per case
**How to run:** `uv run pytest -v tests/test_workflow.py tests/test_core.py tests/test_bbox_calibrate.py`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 70, total passing 1740 (1670 before)
**Classifier in the workflow (report):** `investigate` uses `tariff_tree.search` with the default `KeywordNavigator` (M10.1 keyword tree search), not BM25 as ADR-028 says for later steps; not changed here, decide before M14.1
**Not done:** generator error types for invoice weight and invoice HTS (would change the M06 data): FI-002 in docs/FUTURE_IMPROVEMENTS.md
**Time:** -
**Next step:** M13.1 - TMS and terminal MCP

## R3a - review fixes (settlement, D&D invoice, reconciliation, pickup) (2026-10-22)
**Goal:** review items B10, B11, B12, B14, B15, B22, B23, B24, B26, each with a test that failed on the old code first (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1670 passed`; `coverage report --include="*/settlement.py,*/rates.py" --fail-under=100` -> `TOTAL 195 0 58 0 100%` exit 0; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `80 files already formatted`. Unchanged: `make data-check` -> `OK: matches data/synthetic/v1.sha256` (M06 hash e3858a9b...); `score` output byte-identical to `results/m06_reconciliation.{json,md}`; golden report `diff` before/after differs only in the output-path line (amounts identical); E1 report regenerated to a scratch folder equals the output of the HEAD code byte for byte (the committed file differs only by the `api_cost_basis` key added in R1a, see R1a), so no E1 number moved; `git status --short results data` empty
**Files:**
- src/freight_exceptions/settlement.py - strict `parse_money` (moved here), `FreeTimeStart` enum (required), `free_days` 0, `TierNotFound`, `next_day_rate` None, `duty` uses `hts10`
- src/freight_exceptions/rates.py - `hts10`
- src/freight_exceptions/dd_invoice.py - unreadable fields become defects, invoice dated before last charge, `picked_up`
- src/freight_exceptions/reconcile.py - grouped numbers, `parse_money` for values, `UNREADABLE_NUMBER`, zero reference weight; `_compare` returns a list
- src/freight_exceptions/workflow.py - `picked_up_on` (GATE_OUT, `terminal_tz`), escalations (`pickup_error`, `contract_error`, missing declared HTS, tier gap), `dispute_by` null + open question
- src/freight_exceptions/e1.py - `parse_money_e1_legacy` (frozen); extract.py imports `parse_money`; score.py label `INVOICE_DATE_BEFORE_CHARGE`; cli.py wording for no next-day rate and unknown dispute date
- tests/test_settlement_edges.py, test_core.py, test_extract.py, test_workflow.py, test_e1.py - new tests; docs/decisions/ADRs.md (ADR-029); docs/FUTURE_IMPROVEMENTS.md (M12.1 deferred)
**Concepts used:** test-first fixes, required enum, time zones and local dates, escalate instead of guess, strict money grammar, frozen comparator for old results
**Decisions:** ADR-029 - the pickup day is a charged day (existing rule and test; no contract text says otherwise); pickup date is the local date in `terminal_tz`, escalate when the offset or zone is unknown; zero reference weight uses the existing `WEIGHT_TOLERANCE_KG` (50 kg), no new threshold; `free_days` 0 allowed, negative rejected; E1 keeps a frozen lenient parser, everything else uses the strict one - re-scoring E1 or loosening its tests rejected
**How to run:** `uv run pytest -v tests/test_settlement_edges.py tests/test_workflow.py tests/test_core.py tests/test_extract.py tests/test_e1.py`; `make data-check`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov`
**Tests:** added 85, total passing 1670 (1585 before)
**Numbers:** two money parsers: the E1 one (`parse_money_e1_legacy`) is frozen for the M08 E1 results; under the strict parser 3 of 200 baseline (tesseract) amount fields (`445 205.52` twice, `156 257.50`: spaces inside the number) and 0 of 200 candidate amount fields would score differently on bundles 101-200. Counted with a scratch script; no results file changed
**Problems and fixes:** the strict `parse_money` broke two existing E1 tests (`USD 397256.640`, `1E+2` must normalise); they were not changed, E1 got its own frozen parser instead. My first `dispute_by` change set it when `charge_end` was unreadable; a test caught it and the original rule (both dates needed) was restored. Review items checked against the full review (outside the repo): added `exclude_weekends` required, an invoice dated before its last charge, a missing declared HTS, quantity and `None` values in reconcile. The review's wish for a 2-decimal rule is in `parse_money`, not in the E1 comparison. Not done (outside R3a): a catch-all 500 handler and `as_of` bound (B13, B6)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M13.1 - TMS and terminal MCP

## M11.2 - E2 run (Gate 2) (2026-10-22)
**Phase / milestone:** Phase 2 / M11 LLM tree search, experiment E2
**Goal:** run the frozen navigator once on all 83 rulings, score it next to keyword, BM25 and vector, decide Gate 2 for E2
**Gate:** E2 table in `results/`. Gate 2 check (with E1) - MET (evidence: `make e2-run` exit 0, `make e2-check` -> `gate: MET`; `make e2-report` twice -> identical sha256 (json 136f084ea5eb..., md 2199b0539135...); `make nav-check` on the M11.1 and R4 logs -> `gate: MET`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> `1585 passed`; `ruff check .` -> `All checks passed!`; `ruff format .` -> `80 files left unchanged`; results/m10_baselines.json unchanged). Result: navigator top-3 at 10 digits 8/83 (held-out 7/73) against BM25 18/83 (17/73): dropped, BM25 is the classifier for later steps. E1 candidate kept (0.987 vs 0.882).
**Files:**
- docs/decisions/ADRs.md - ADR-028: Gate 2 text quoted, keep-or-drop rule, what dropped means, written before the run
- src/freight_exceptions/e2.py - `run`, `check`, `report`; pins, held-out set, gate decision, limits, first-divergence analysis
- src/freight_exceptions/navrun.py - `navigate_rulings` shared by the trial and the E2 run (trial logs unchanged)
- tests/test_e2.py (45 new) ; Makefile - `e2-run`, `e2-check`, `e2-report`
- results/m11_e2_nav.json (run log, no truth), results/m11_e2.json, results/m11_e2.md
**Concepts used:** held-out set, top-k at 10 and 6 digits, paired comparison, pre-registered decision rule, error analysis, mutation checks
**Decisions:** drop the navigator, use BM25 - the rule in ADR-028 needed strictly higher top-3 on both sets - keep navigator on a tie rejected
**How to run:** `make e2-check`, `make e2-report` (Postgres up, no model call); `make e2-run` only once (needs Ollama; refuses an existing log)
**Tests:** added 45, total passing 1585
**Numbers:** see the ledger (M11.2 rows) and results/m11_e2.md
**Problems and fixes:** the E2 run equals the R4 trial on only 4 of the 10 trial rulings, so output at seed 42 and temperature 0 is not run-to-run identical; reported, not fixed. 83 of 83 root steps went without legal notes and 77 root children were dropped by min_score; 47 of 66 held-out misses start with a child dropped by min_score. Nothing was changed after the run. 10 mutants on e2.py, 10 caught after one extra test (nested truth key)
**Time:** about 3 hours (run 25 minutes)
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M13.1 - TMS and terminal MCP (M12.1 GEPA is a stretch step)

## R4 - beam truncation in the LLM navigator (2026-10-22)
**Goal:** review item from the M11.1 trial: an answer naming more children than the beam is no longer a step error; the top beam is kept and the rest logged (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> `1539 passed`; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `77 files already formatted`; `make nav-check` (old file) -> `gate: MET`, `git status --short results` shows only the new r4 file; `make nav-trial NAV_OUT=results/r4_nav_trial.json` -> `outcomes {"candidates": 5, "no_candidate": 1, "step_error": 4}`, `steps 39  step errors 4  dropped children 50  truncated children 0`; `make nav-check NAV_OUT=results/r4_nav_trial.json` -> `gate: MET`. Mutation checks: 10 mutants, all caught (tie-break by code, truncate before min_score, keep bottom, truncated not recorded, search overwrites dropped, ascending score, min_score exclusive, missing version not nav-v1, check against current constants only, call version unchecked). No accuracy was computed or looked at
**Files:**
- src/freight_exceptions/tariff_tree.py - `NAV_VERSION = "nav-v2"`, `Step.truncated`, `LLMNavigator.choose` (min_score first, top beam by score, ties by offered order), `nav_version` in each call, `search` appends to `dropped`
- src/freight_exceptions/navrun.py - `nav_version` in constants, `NAV_V1_CONSTANTS`, check by declared version (none = nav-v1), `truncated` in step records and totals
- tests/test_navigator.py (9 new, 1 replaced), tests/test_navrun.py (+8); results/r4_nav_trial.json (new); results/m11_nav_trial.json unchanged
- docs/decisions/ADRs.md - ADR-027 addendum
**Concepts used:** beam truncation, tie-breaking, behaviour versioning of logs, backward-compatible checks, mutation checks
**Decisions:** ADR-027 addendum - `nav-v2`; `rule` stays `nav-trial-v1`; unoffered and duplicate codes stay step errors; prompt, model, min_score, beam and note budget unchanged
**How to run:** `make nav-check`; `make nav-trial NAV_OUT=results/r4_nav_trial.json` (once); `make nav-check NAV_OUT=results/r4_nav_trial.json`; `uv run pytest -v tests/test_navigator.py tests/test_navrun.py`
**Tests:** added 15 (net), total passing 1539
**Numbers:** step errors 9 -> 4 on the same 10 rulings; the 7 over-beam errors are gone, `code not offered` rose 2 -> 4; truncated children 0 (the extra children the model named all scored below 0.5, so min_score dropped them: 22 -> 50 dropped); 39 steps vs 31 because more branches got deeper. These are feasibility counts, not accuracy
**For M11.2 to report:** (1) R4 and `nav-v2` (M11.1 log is `nav-v1`); (2) step errors before and after, by kind; (3) truncated count (0 here) and dropped count (50); (4) the 4 remaining errors are all `code not offered`, left as errors
**Problems and fixes:** the old provenance test needed the new `nav_version` key. A log without a version and with `nav-v2` calls is rejected, so a version cannot be deleted to pass
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M11.2 - E2 run (Gate 2)

## M11.1 - LLM navigator (2026-10-22)
**Phase / milestone:** Phase 2 / M11 LLM tree search, experiment E2
**Goal:** LLM navigator on a local model through modelio.navigate (D16; Anthropic stays off, D17), run on 10 seeded rulings with tokens and path logged
**Gate:** Navigates 10 rulings, and each run logs tokens and its path - MET (evidence: `make nav-trial` -> `rulings 10  outcomes {"candidates": 1, "no_candidate": 0, "step_error": 9}`, `steps 31  step errors 9  dropped children 22  steps without notes (over budget) 10`, `tokens in 47536 (missing 0, estimate 66464, partial steps 0)  tokens out 4035  seconds 164.787`; `make nav-check` -> `gate: MET`; `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> `1524 passed`; `ruff check .` -> `All checks passed!`; `ruff format` clean. Mutation checks: 10 mutants, all caught (budget ignored, notes dropped, notes not deduplicated, pre-call guard off, pre-call boundary, post-call guard off, post-call boundary, partial flag off, seed changed, outcome label). No accuracy was computed)
**Files:**
- prompts/tree_nav/v2.md - prompt with a legal-notes section; fixed text first, product last (v1 unchanged)
- src/freight_exceptions/tariff_tree.py - `NOTE_CHAR_BUDGET`, notes in the prompt, `Step.notes_sent` (ids) and `notes_omitted`, `LLMNavigator(legal_notes=)`
- src/freight_exceptions/modelio.py - pre-call context guard, post-call guard, `prompt_chars` / `tokens_in_est` / `tokens_in_partial`, own `OLLAMA_NAV_PREFILL_EMPTY_THINK`
- src/freight_exceptions/navrun.py (new) - seeded sample, `trial` and `check` commands, the log
- tests/test_navrun.py (new, 26), tests/test_modelio.py (+5), tests/test_navigator.py (+9), tests/test_core.py (notes passed)
- Makefile (`nav-trial`, `nav-check`), .env.example, README.md, docs/decisions/ADRs.md (ADR-027), results/m11_nav_trial.json
**Concepts used:** local LLM serving, structured output, prompt versioning, token estimates and context guards, legal notes as data, seeded sampling, freeze rule, mutation checks
**Decisions:** ADR-027 - qwen3:4b-instruct-2507-q4_K_M (chosen by Chetan from three options), num_ctx 12288; sample seed 1101 written down before the run; notes only under 16000 characters, never cut; guard constants 1024 / 3.0 / 6.0 fixed; nothing changed after the run
**How to run:** `ollama pull qwen3:4b-instruct-2507-q4_K_M`; `make nav-trial` (once; an existing file is refused); `make nav-check`; `uv run pytest -v tests/test_navrun.py tests/test_navigator.py tests/test_modelio.py`
**Tests:** added 40 (26 + 5 + 9), total passing 1524
**Numbers:** see the ledger (M11.1 rows). Prompt not changed after the run: prompt version tree_nav/v2, min_score 0.5, beam 2, model and note budget as fixed in ADR-027. **For M11.2 to report:** (1) 9 of 10 rulings ended in a step error, not a wrong answer: 7 times the model named more children than the beam of 2 (8517 five times, 8544 once, 8528 once), 2 times it named a code that was not offered (`85-28/3` at 8528); (2) every root step (84 vs 85) was sent without legal notes (over budget, ADR-027); (3) 22 children were dropped by min_score; (4) raw tokens in (47536) are well below the estimate (66464), but no step was flagged partial; (5) these are feasibility numbers on 10 rulings, not accuracy
**Problems and fixes:** the first pull of the model failed on a DNS timeout and worked on retry. The strict missing-note check made two tests with the real tree fail; they now pass the tree's legal notes. The step-error rate is high (9 of 10) and is left as it is, as the freeze rule requires; a prompt change would be v3, logged here, and reported by M11.2
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M11.2 - E2 run (Gate 2)

## R2 - navigator through modelio (2026-10-22)
**Goal:** review item 9 / B17: LLMNavigator calls a model only through modelio, with a versioned prompt, a schema-checked answer, per-step provenance and a minimum score (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> 1484 passed, 0 skipped; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `73 files already formatted`; `make baselines` then `git status --short results data` -> empty (keyword, BM25 and vector rows unchanged). No model was run and no GPU call was made
**Files:**
- src/freight_exceptions/modelio.py - `NavRequest`/`NavResult`, `navigate()` and `nav_config()` on Ollama, Anthropic (off) and fake, `get_nav_backend`
- src/freight_exceptions/tariff_tree.py - `Step`, `NavAnswer` schema, `load_nav_prompt`, `render_nav_prompt`, new `LLMNavigator(backend, min_score=0.5)`, `search` drops weak children and returns `steps`
- prompts/tree_nav/v1.md - the navigator prompt (product description only)
- tests/test_navigator.py (new, 32 cases), tests/test_modelio.py (+8), tests/test_core.py (2 tests moved to the fake backend)
- .env.example, README.md, src/freight_exceptions/__init__.py, docs/decisions/ADRs.md (ADR-026)
**Concepts used:** one model interface, prompt versioning and hashing, structured output, schema validation, provenance, minimum score, fake backend
**Decisions:** ADR-026 - a bad answer is a step error, never guessed or retried; `min_score` 0.5 fixed before any run, inclusive, not to be tuned on the rulings; the score is self-reported and may be uncalibrated (P50); M11.2 must report how often `min_score` dropped a child or returned no candidate; attributes are no longer sent to the model (D26)
**How to run:** `uv run pytest -v tests/test_navigator.py tests/test_modelio.py`; settings in `.env.example` (`NAV_*`, `OLLAMA_NAV_*`; `OLLAMA_NAV_MODEL` is empty until M11.1 picks a model)
**Tests:** added 40, total passing 1484
**Numbers:** none
**Problems and fixes:** `Navigator.choose` now returns a `Step` instead of a list, so any custom navigator must change; the two old LLMNavigator tests were rewritten for the fake backend (the invented-code test now expects a step error, not a skip)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M11.1 - LLM navigator

## M10.2 - Vector baseline (2026-10-22)
**Phase / milestone:** Phase 2 / M10 Retrieval baselines
**Goal:** Vector baseline (embedding model and pgvector) added to the M10.1 table
**Gate:** Results table with all 3 baselines - MET (evidence: `make baselines-vector` -> `embedded: {"leaves": {"new": 253, "same": 0}, "queries": {"new": 83, "same": 0}}`, then runs 2 and 3 -> `same` 253 and 83, `new` 0, no drift; sha256 of the json `c055e000…` and md `de4c4acd…` identical over 3 runs; table in `results/m10_baselines.md`: keyword 0.096 / 0.120 (top-1 / top-3, 10 digits), bm25 0.108 / 0.217, vector 0.024 / 0.108; at 6 digits 0.181 / 0.241, 0.217 / 0.446, 0.181 / 0.373; `unreachable rulings: 0`. Keyword and BM25 parts identical to M10.1: removing the vector keys gives the committed M10.1 json byte for byte. `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1444 passed`, 0 skipped; `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `71 files already formatted`. Mutation checks: 5 mutants, all caught after two test fixes (cosine order reversed, `as_of` ignored, no tie-break, drift check off, query prefix swapped for the document prefix). On the first try the tie-break and prefix mutants survived; the tie test now uses 10 leaves in scrambled order and the prefix is asserted on the texts sent)
**Files:**
- src/freight_exceptions/modelio.py - `EmbedRequest`/`EmbedResult`, `OllamaBackend.embed` and `embed_config`, `FakeBackend.embed`, `get_embed_backend`
- src/freight_exceptions/retrieval.py - `leaf_texts`, `sync_embeddings` (drift check, exit 4), `rank_vector`, `vector_rankings`, `evaluate(vector=)`, `--vector`, `without_vector`
- src/freight_exceptions/orm.py, migrations/versions/0005_embeddings.py - `Vector` type, `leaf_embeddings`, `query_embeddings`, `CREATE EXTENSION vector`
- prompts/embed_tariff/v1.json, .env.example, Makefile (`baselines-vector`), README.md, docs/decisions/ADRs.md (ADR-025)
- tests/test_modelio.py, tests/test_retrieval.py, tests/test_migrations.py - 37 tests, fake embedder only (no Ollama, no GPU)
- results/m10_baselines.{json,md} - vector rows added; model, digest, dimension, prompt sha recorded
**Concepts used:** embeddings, cosine distance, task prefixes, pgvector, drift check, fake backend, mutation checks
**Decisions:** ADR-025 - nomic-embed-text (Apache-2.0, 137M, 768 dims); stored once per (key, digest); drift stops the run instead of rounding; `make baselines` stays model-free and keeps vector rows only if its own rows are unchanged; own small `Vector` SQLAlchemy type instead of pgvector-python (needs numpy)
**How to run:** `ollama pull nomic-embed-text`; `uv run alembic upgrade head`; `make baselines-vector` (about 30 s on the first run); `make baselines`; `uv run pytest -v tests/test_retrieval.py`
**Tests:** added 37, total passing 1444
**Numbers:** see the ledger (M10.2 rows). The vector baseline is the weakest at top-1 (0.024) but beats keyword at top-3 on 6 digits (0.373 vs 0.241); BM25 is best on every measure. Heading 8443 has 5 rulings (D24)
**Problems and fixes:** no earlier migration created the vector extension (the dev database already had it, a fresh one would not), so 0005 does; the first mutant run showed that the tie-break and prefix checks were too weak, and the tests were strengthened. `without_vector` and the model paragraph are in the markdown only when vector rows exist, so the M10.1-only output is unchanged
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M11.1 - LLM navigator

## M10.1 - Keyword and BM25 (2026-10-22)
**Phase / milestone:** Phase 2 / M10 Retrieval baselines
**Goal:** Keyword and BM25 baselines for tariff lookup on the 83 CBP rulings, with top-1 and top-3 accuracy
**Gate:** Top-1 and top-3 accuracy for both - MET (evidence: `make baselines` -> keyword all/reachable n=83 top1 0.096 top3 0.120 (10 digits), top1 0.181 top3 0.241 (6 digits); bm25 n=83 top1 0.108 top3 0.217 (10 digits), top1 0.217 top3 0.446 (6 digits); `unreachable rulings: 0`; second run gives identical sha256 (json `aed135c8…`, md `6d7fc01a…`); `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> `1407 passed`, 0 skipped; `ruff check .` -> `All checks passed!`; `ruff format .` clean. Mutation checks: 6 mutants, all caught (path text dropped, `as_of` ignored, b = 0, idf sign flipped, no 6-digit de-dup, repeated query terms counted))
**Files:**
- src/freight_exceptions/retrieval.py - leaf documents, BM25, keyword and BM25 ranking, top-k at 6 and 10 digits, report, CLI
- src/freight_exceptions/tariff_tree.py - `terms()` (repeats kept); `tokens()` is its set
- tests/test_retrieval.py - 25 tests (hand-computed BM25, dates, de-dup, unreachable, per-heading note, byte-stable, committed results)
- results/m10_baselines.{json,md} - accuracy (all and reachable), per heading, top-3 per ruling
- Makefile (`baselines`), README.md, docs/decisions/ADRs.md (ADR-024)
**Concepts used:** BM25, term and document frequency, top-k accuracy, 6 vs 10 digits, reachable items, fixed parameters, mutation checks
**Decisions:** query = ruling description only; BM25 documents = path descriptions + curated keywords (written before the rulings, ADR-020); k1 1.2, b 0.75 fixed, no tuning - tuning on the rulings would leak into E2 (ADR-024)
**How to run:** `make baselines`; `uv run pytest -v tests/test_retrieval.py`
**Tests:** added 25, total passing 1407
**Numbers:** see the ledger (M10.1 rows). Heading 8443 has 5 rulings, so its per-heading numbers are not meaningful alone (D24)
**Problems and fixes:** the keyword navigator found nothing for "A smartphone" in a small test tree (no shared term with "Telephone sets"); the test input was changed, the navigator was not. Both baselines are weak (top-1 about 0.10), as expected for long product texts against short leaf descriptions
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M10.2 - Vector baseline

## R1b - review fixes (approvals, money, hygiene) (2026-10-22)
**Goal:** B4/B5 approvals, B16 no float money, B25 hand-check sample, golden scenario names, rule 9, M09.1 log trim (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs` -> 1382 passed, 0 skipped; ruff check and format clean; `git status --short results data/rulings data/synthetic` empty; golden amounts and every settlement test unchanged
**Files:** workflow.py (latest decision by decided_at then id, hash check of all approvals before the first write, only approve/reject), rates.py (`parse_float=Decimal`, key shape, origin-specific beats all-origins, same-level overlap raises), rulings.py (`hand_check` uses the CSV's ids), data/scenario_zxou8849202 (renamed, ZX codes, Example consignee), CLAUDE.md rule 9, ADR-023, tests (+21)
**Decisions:** ADR-023; the DB path builds the same `RateTable`, so `test_additional_duties_equivalent_to_rates_json` is unchanged and passes; old MSCU/MEDU/Acme text stays only in dated log rows, ADRs and docs/design.md
**Tests:** added 21, total passing 1382
**Problems and fixes:** the house B/L held an upper-case "ACME" consignee that a case-sensitive search missed; `CONSIGNEE_MISMATCH` test caught it. A second pytest run in parallel on the same database gave 958 errors; a single run is clean
**Next step:** M10.1 - Keyword and BM25

## R1a - review fixes (extraction and E1) (2026-10-21)
**Goal:** B1 outage aborts the run; B18 full run_config; B19 and B20 E1 guards; real api cost; commit.sh needs the DB; `.env.*` ignored (no status-board row)
**Gate:** MET - `REQUIRE_DB=1 uv run --env-file .env pytest -q -rs --cov` -> 1361 passed, 0 skipped; ruff check and format clean; `git status results data` empty; the committed E1 run passes the new checks and gives the same numbers
**Files:** modelio.py (BackendUnavailable, run_config, api_cost_usd), extract.py (abort exit 3, --fresh, refuse non-empty out), e1.py (page consistency, tuned-run binding, --sweep-runs), Makefile, scripts/commit.sh, .gitignore, ADR-022, tests (+20)
**Decisions:** ADR-022 - a rerun into a folder with pages is refused (no silent delete); `make extract-trial` now needs `--fresh` or a new `--out`
**Tests:** added 20, total passing 1361
**Problems and fixes:** results/m08_e1.* not regenerated, so the committed JSON has no `api_cost_basis` key
**Next step:** R1b, then M10.1 - Keyword and BM25

