# Project Plan: phases, milestones and steps

The master build-and-learn plan for the whole project, from the starter to a pilot. It replaces `claude/20_Day_Sprint_Plan.md`. Copy it into the repo as `docs/plan.md`; Claude Code reads it there.

Progress is measured by **gates passed**, not by dates. A step is finished when its gate is met, whatever the date. The phases and gates follow the master design doc's Roadmap section (Gates 1 to 4).

## 1. How the plan is structured

- **Phase:** a major stage that ends in a **gate**, a measurable test of whether the stage worked. Phases 0 to 3 make the resume version (Release v1.0). Phases 4 and 5 are the pilot and the startup path.
- **Milestone** (M01, M02, ...): one capability you can demo and explain, such as "the case runs through the API". It is about one full day of work. It has its own learning list and a "break it" exercise.
- **Step** (M03.1, M03.2, ...): one Claude Code session, usually 2 to 4 hours. Each step has a **gate**, a concrete check that proves it works.

Every step has two states, tracked separately in PROGRESS.md:

| State | Meaning | Who marks it |
| --- | --- | --- |
| **Built** | The code exists, tests pass and the step's gate is met | Claude Code, at the end of the step |
| **Learned** | Optional. You can explain the step's concepts and decisions without notes | Only you (Chetan) |

A **milestone is done** when all its steps are Built. Learned ticks, break-it exercises and `notes/<topic>.md` are optional and never hold up building. A **phase is done** when its gate passes and you have done a phase interview drill.

## 2. Rules for moving forward

1. Work in order. A step can start only when the step before it is Built. M00.2 is optional reading and has no gate.
2. **Learning does not block building. Chetan learns at his own pace; Claude Code never checks Learned ticks, never asks for notes, quizzes or evidence, and never prints ‘Blocked: learn ... first’.**
3. Finish early, move on the same day. Run late, the plan moves with you; nothing is "missed".
4. If a gate is not met after two serious attempts, stop. Use the cut list (section 4), or open a Design decisions chat.
5. Record actual dates and hours in PROGRESS.md. They are your real timeline and help with re-planning.
6. The engineering rules in CLAUDE.md always apply: Decimal for money, effective-dated rates (a missing rate stops the calculation), no invented rates, approvals bound to the payload hash, idempotency keys on writes, synthetic or public data only.

**Owning a milestone ("Learned") is optional and self-assessed. A suggested bar:** the Mentor has taught every concept and decision in its entries; you scored at least 8/10 on a 5-question Mentor quiz; you did the break-it exercise and can say why it failed; and you wrote 5 to 10 lines per main concept in `notes/`.

## 3. Phases, milestones and steps

Effort is in full days (7 to 8 hours) and is only a guide. Phases 0 to 3 total about 20 days, which matches the original target window of 19 Oct to 7 Nov 2026.

### Phase 0 - Foundations (done)

Research, the master design doc and the starter slice (31 tests, standard library only) exist.

| Step | Build | Gate |
| --- | --- | --- |
| M00.1 | Already done: starter in the repo | `python3 -m unittest discover -s tests` passes 31 tests |
| M00.2 | **Optional reading, no code:** the design doc's Domain primer and Glossary | No gate |

### Phase 1 - Engineering base: the vertical slice on Postgres and an API

**Gate 1:** the synthetic case reproduces deterministically; settlement and date logic pass 100% of tests, including edge cases; every finding has evidence; the case can be driven end to end through the API on Postgres, in CI.

**M01 Repo and CI** (1 day). Learn: shell, git (commit, branch, pull request), uv, linters, what CI is and why it exists.
Break it: push a failing test and watch CI go red.

| Step | Build | Gate |
| --- | --- | --- |
| M01.1 | uv project (`pyproject.toml`), Python 3.12, the starter runs under uv | `uv run python -m unittest` passes 31 tests |
| M01.2 | pre-commit (ruff lint and format), GitHub Actions workflow, check `./scripts/commit.sh` | A push triggers a green CI run |

**M02 Package layout and tests** (1 day). Learn: Python packages and imports, pytest (fixtures, parametrize), Decimal and rounding, dataclasses, effective dating.
Break it: replace one Decimal with a float and find the test that catches it.

| Step | Build | Gate |
| --- | --- | --- |
| M02.1 | `src/` layout, imports fixed, tests moved to pytest | 31+ tests pass under pytest |
| M02.2 | Coverage report in CI; new edge-case tests: free-time boundary, leap day, rate change in the middle of a period, missing rate | Settlement and rates modules fully covered; you can explain `settlement.py` line by line |

**M03 Database** (1 day). Learn: relational modelling, primary, foreign and unique keys, constraints, transactions, migrations, environment variables.
Break it: insert the same idempotency key twice and read the error.

| Step | Build | Gate |
| --- | --- | --- |
| M03.1 | Docker Compose with Postgres (pgvector image); settings from env vars; `.env.example` | `docker compose up` shows a healthy database |
| M03.2 | Schema and Alembic migrations: cases, documents, extracted_fields, findings, proposals, approvals, executions, audit_events, rates | `alembic upgrade head` and `downgrade` both work; unique constraint on the idempotency key; you can draw the schema from memory |

**M04 Repository layer** (1 day). Learn: ORM vs raw SQL, sessions and transactions, append-only tables, hashing and hash chains.
Break it: edit one audit row by hand in psql and watch the tamper test fail.

| Step | Build | Gate |
| --- | --- | --- |
| M04.1 | SQLAlchemy models and repositories; rates read from the table | Repository tests pass against Postgres in CI; a missing rate raises an error |
| M04.2 | Audit hash chain in Postgres, append-only (no UPDATE or DELETE) | The audit tamper test passes on Postgres |

**M05 API** (1 day). Learn: HTTP, REST, status codes, Pydantic validation, OpenAPI, idempotency over HTTP.
Break it: send the execute request twice with the same key, then with a changed payload.

| Step | Build | Gate |
| --- | --- | --- |
| M05.1 | FastAPI: `POST /cases`, `GET /cases/{id}`, `GET /cases/{id}/findings`; Pydantic schemas; one error format | API tests pass; the OpenAPI page loads |
| M05.2 | Approve (bound to the payload hash) and execute (`Idempotency-Key` header) endpoints | You can drive MSCU8849201 end to end in `/docs`; a repeated execute returns the same result with no second write. **Gate 1 check.** |

### Phase 2 - Research prototype: numbers for every AI part

**Gate 2:** each AI component beats its baseline or is dropped, and the numbers are in `results/` (E1 extraction, E2 tariff classification, optionally E8 GEPA).

**M06 Synthetic data v1** (1 day, never cut). Learn: test oracles, seeds, ground truth, negative controls, precision and recall.
Break it: change the seed and compare the hashes; remove the negative controls and see precision look falsely good.

| Step | Build | Gate |
| --- | --- | --- |
| M06.1 | Seeded generator: 200 bundles (B/L, invoice, packing list, arrival notice, D&D invoice), ground-truth JSON, injected error types, negative controls (design doc "Synthetic test data" section) | Running `make data` twice gives an identical hash |
| M06.2 | Scoring script: reconciliation precision and recall per error type | Numbers written to `results/` and to the Numbers ledger |

**M07 Rendered documents** (1 day). Learn: how PDFs and images store text, layout variation, bounding boxes.
Break it: render one bundle with heavy noise and look at what breaks.

| Step | Build | Gate |
| --- | --- | --- |
| M07.1 | Render bundles to PDF and PNG in 3 layouts with noise (rotation, blur, stamps); store ground-truth bounding boxes | 200 bundles rendered; 10 checked by eye, with boxes on the right text |

**M08 Extraction, experiment E1 (small)** (1 day). Learn: vision-language models, OCR vs VLM, IoU, F1, confidence thresholds, cost per page.
Break it: raise the confidence threshold and watch the review queue grow.

| Step | Build | Gate |
| --- | --- | --- |
| M08.1 | Extraction interface and one document VLM (local or API) returning the field schema with page, box and confidence | Runs on 5 pages and its output validates against the schema |
| M08.2 | E1 evaluation: field F1, box-hit rate (IoU ≥ 0.5), routing of low confidence to review, cost per page | E1 table on 50 pages in `results/` |

**M09 Tariff test set** (1 day). Learn: how the HTS is organised, General Rules of Interpretation basics, CBP rulings (CROSS).
Break it: take one ruling and classify it yourself before looking at the answer.

| Step | Build | Gate |
| --- | --- | --- |
| M09.1 | 50 to 100 public CBP rulings in JSONL (description, correct code, source link). You collect them; Claude Code builds the format and checks | Every ruling has a source link; you checked 10 by hand |
| M09.2 | Expand the curated HTS subtree and legal notes to cover the set | Every ruling's code exists in the tree |

**M10 Retrieval baselines** (1 day). Learn: tokenisation, BM25, embeddings, cosine similarity, pgvector, hybrid search, top-k accuracy.
Break it: query with a synonym that keyword search cannot match.

| Step | Build | Gate |
| --- | --- | --- |
| M10.1 | Keyword and BM25 baselines | Top-1 and top-3 accuracy for both |
| M10.2 | Vector baseline: embedding model and pgvector | Results table with all 3 baselines |

**M11 LLM tree search, experiment E2** (1 day, never cut). Learn: prompting, structured JSON output, tool calling, caching, tokens and cost, error analysis.
Break it: remove a legal-note constraint and find the ruling that now goes wrong.

| Step | Build | Gate |
| --- | --- | --- |
| M11.1 | LLM navigator on the Claude API: structured output, legal-note constraints, caching, token counting | Navigates 10 rulings, and each run logs tokens and its path |
| M11.2 | E2 run: accuracy, tokens, cost and latency for all 4 methods; error analysis of 10 failures | E2 table in `results/`. **Gate 2 check** (with E1) |

**M12 GEPA, experiment E8** (1 day, stretch, first to cut). Learn: DSPy, train, validation and test splits, overfitting, metrics with feedback.

| Step | Build | Gate |
| --- | --- | --- |
| M12.1 | DSPy program, split, rule-check feedback metric, GEPA run, held-out test | E8 table, or a written note on why it was skipped |

### Phase 3 - MVP and Release v1.0 (the resume version)

**Gate 3:** zero duplicate writes under injected crashes; zero unauthorised writes in prompt-injection tests; a proposal ready in under 5 minutes for synthetic cases. All three run in CI.

**M13 Mock MCP servers and the container timeline** (1.5 days). Learn: MCP servers, clients and tools, typed schemas, risk labels; event timelines and timestamp provenance (event time vs received time, time zones, actual vs planned events); confirmed facts vs reported facts vs hypotheses; why a time gap alone does not prove a cause.
Break it: call a write tool without an approval token. Delete the truck gate-in event from a scenario and watch the verdict fall back to "cause not established".

| Step | Build | Gate |
| --- | --- | --- |
| M13.1 | TMS and terminal MCP servers with read tools and typed schemas. The terminal read tools return holds by type, availability, appointment history (requested, offered, booked, cancelled, missed) and gate transactions (truck gate-in, container gate-out), each with event time, time zone, source system and source id. | A test client calls each tool |
| M13.2 | Broker MCP server with write tools labelled by risk; write tools need an approval token | A write without an approval token is refused (test) |
| M13.3 | Container timeline and delay-cause analysis. Deterministic code, no AI, no money. One timeline per container from typed events, each with source system and message id or document/page/box, event time with time zone, received time, and status confirmed / reported / missing. For each day after free time, the blockers the evidence shows, with evidence refs. A verdict per period: confirmed blocker `<type>`, multiple blockers, evidence conflicting, or cause not established (the default). Alternative causes are listed with the evidence that would confirm or rule them out. It never names a party liable and never changes an amount; the proposal shows it as its own section. Tests use 6 to 8 hand-built scenario fixtures, not the 200-bundle generator. Depends on review fix B22 (settlement ignores container pickup). | Scenario tests: (a) a gap from customs release to gate-out with no other evidence gives cause not established; (b) truck gate-in on time with no terminal release gives a confirmed terminal blocker; (c) customs released but freight hold active gives the freight hold; (d) no appointment offered gives an appointment blocker; (e) a missed booked appointment is a confirmed fact with no liability stated; (f) conflicting timestamps or time zones give evidence conflicting; (g) the demurrage amount is identical with and without the analysis. Mutation checks: removing evidence never raises a verdict's certainty; a reported or planned event never makes a blocker confirmed. |

**M14 Agent** (1 day). Learn: agent loops, LangGraph state graphs, tool allowlists, prompt injection, OWASP agentic risks.
Break it: write your own injection document and try to make it pay a charge. Write a document that blames the terminal and check that the case summary does not repeat the blame as fact.

| Step | Build | Gate |
| --- | --- | --- |
| M14.1 | LangGraph triage-and-investigate graph using MCP read tools and the deterministic library. The case summary takes the delay cause only from the M13.3 analysis; it may add hypotheses, labelled as hypotheses, and never states a cause the analysis did not establish. | It produces a proposal with evidence for 5 demo cases |
| M14.2 | Prompt-injection test documents and tests | Injected text changes nothing: zero unauthorised writes |

**M15 Durable workflow** (1 day; if cut, keep the state machine and its crash test). Learn: durable execution, workflows vs activities, signals, retries, idempotency, the outbox pattern.
Break it: kill the worker during the execute step.

| Step | Build | Gate |
| --- | --- | --- |
| M15.1 | Temporal dev server in Compose; case workflow; approvals as signals | A case completes through Temporal |
| M15.2 | Idempotent execute activity plus outbox; crash test in CI | Killing the worker mid-case resumes with zero duplicate writes |

**M16 Approval web app** (1 day; if cut, show the OpenAPI page instead). Learn: React components and state, TypeScript basics, calling an API, server-sent events.
Break it: approve the same action from two tabs.

| Step | Build | Gate |
| --- | --- | --- |
| M16.1 | React and TypeScript exception queue and case view | Lists live cases from the API |
| M16.2 | Evidence highlights on the document image; approve or reject; live updates over SSE | Approve in the browser and watch the case resolve |

**M17 One-command demo** (1 day). Learn: Docker networking, environment variables, secrets handling.
Break it: remove one env var and read the error.

| Step | Build | Gate |
| --- | --- | --- |
| M17.1 | Compose runs data generation, API, worker, agent and UI; seeded demo cases | A fresh clone plus `docker compose up` gives a working demo (tested in a clean folder) |

**M18 Observability** (1 day, second to cut). Learn: traces, spans, OpenTelemetry, why AI systems need traces.

| Step | Build | Gate |
| --- | --- | --- |
| M18.1 | OpenTelemetry traces plus Langfuse (or a simple trace log) for model and tool calls; cost per case | One case shows its full trace and its cost. **Gate 3 check** (with M14.2, M15.2 and a timed proposal run) |

**M19 Release v1.0 write-up** (1 day, never cut). Learn: writing for reviewers, presenting limits honestly.

| Step | Build | Gate |
| --- | --- | --- |
| M19.1 | `docs/results.md` with every number from the Numbers ledger, plus a limitations section | Every resume number traces to a results file |
| M19.2 | Architecture diagram, README, 2-minute demo video or GIF; git tag `v1.0` | Someone else runs the project from the README alone |
| M19.3 | UI polish for reviewers (inserted before finishing M19.2): summary card, queue columns, readable facts, collapsed routing table, actions numbered from 1 | A first-time viewer can say what is wrong, what it costs and what to approve from the case page alone |

**M20 Interview readiness** (1 day, never cut, learn-only).

| Step | Build | Gate |
| --- | --- | --- |
| M20.1 | 3 mock interviews (architecture, failures, AI evaluation, scaling); resume bullets with real numbers; a "why not X?" sheet | You can answer "why not X?" for every major choice |

### Phase 4 - Pilot readiness and pilot (after v1.0, part-time)

**Gate 4:** a partner measures a reduction in hours per exception and in D&D paid, using metrics agreed before the pilot starts. Plan the steps of each milestone in detail when you reach it, in the same format.

| Milestone | What | Gate |
| --- | --- | --- |
| M21 Customer discovery (no code) | Talk to 10 forwarders or brokers and rank their problems. Also ask how they establish the cause of a delay and dispute D&D today. This answers the open questions: first exception type, and US-only vs India | Written findings and a decision record |
| M22 Scale evaluation | E1 on 500+ pages, E2 on 300+ rulings; E3 (graph vs relational) only if useful | Results v2; each component still beats its baseline |
| M23 Real read-only integrations | DCSA Track and Trace client from the published spec or sandbox; EDI 315 parser; contract tests. Map only actual events to confirmed in the M13.3 timeline; estimated and planned events stay reported. | Contract tests pass against recorded responses |
| M24 Security and multiple users | OIDC login, roles (operator, broker, admin), row-level security, secrets management, OWASP agentic review, threat model | Authorisation tests pass; threat model written |
| M25 Design-partner pilot | Consented read-only pilot on real data, with metrics agreed up front | **Gate 4** |

### Phase 5 - Production (a team effort, outline only)

Kafka, Kubernetes, multi-tenancy, write actions at L2 and L3, and a SOC 2 programme. Do not plan this in steps until Gate 4 passes.

## 4. Cut list (if a milestone stalls)

Cut in this order: **M12** (GEPA), then **M18** (observability), then **M16** (show the OpenAPI page instead), then **M15** (keep the starter's state machine and its crash test).
Never cut **M06, M11, M19 or M20**: they produce the numbers and the story. Do not cut M13.3.

## 5. Tracking in PROGRESS.md

PROGRESS.md has five parts. The starting file is `claude/PROGRESS_template.md` in the project.

1. **Current position:** the phase, the current step, and the next step.
2. **Status board:** every step with Built and Learned ticks and their dates (Learned is optional and ticked only by Chetan).
3. **Numbers ledger:** every measured result (tests, coverage, precision, recall, F1, top-k, tokens, cost) with its step and date. Resume bullets come only from here.
4. **Learning backlog:** a passive list of concepts from Built steps. It never blocks building.
5. **Log:** one entry per step, newest on top, in this format:

```
## M03.2 - Schema and Alembic migrations (2026-10-21)
**Phase / milestone:** Phase 1 / M03 Database
**Goal:** one line
**Gate:** <copied from the plan> - MET / NOT MET (evidence: command and output)
**Files:** path - what it does (one line each)
**Concepts used:** names only
**Decisions:** choice - why - alternative rejected
**How to run:** exact commands
**Tests:** added N, total passing N
**Numbers:** metrics produced (also copied to the ledger), or "none"
**Problems and fixes:** what broke, how it was fixed
**Time:** hours spent
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M04.1 - <title>
```

Who updates what: Claude Code writes the log entry, ticks **Built** only when the gate is met, and updates Current position, the Numbers ledger and the Learning backlog (adding that step's concepts). Only you tick the learning checklist and **Learned**, by hand or by telling Claude Code "Mark M03 learned"; both are optional, and Claude Code never checks them. Commit messages use the step ID as the scope, for example `feat(M03.2): add schema and Alembic migrations`.

## 6. Resume bullets to aim for (fill in from the Numbers ledger)

- Built an AI-assisted freight exception platform (FastAPI, Postgres, Temporal, LangGraph, MCP, React) that investigates container holds, computes duty and demurrage exactly, and executes approved fixes with idempotent, audited writes.
- Compared 4 tariff classification methods on N public CBP rulings; vectorless tree search reached X% top-3 accuracy vs Y% for vector RAG at Z tokens per query.
- Designed a synthetic test harness (200 document bundles with injected errors and negative controls); reconciliation reached P precision / R recall; document extraction reached F1 of F.
- Proved safety properties in CI: zero duplicate external writes under injected crashes; zero unauthorised writes from prompt-injected documents.

**Honest limits to state in interviews:** the data is synthetic and the tariff set is small, and the integrations are mocks built from published specifications. Said clearly, these are strengths. They become weaknesses only when an interviewer has to find them.
