# 20-Day Sprint Plan: build the resume version of the platform

Start date: Mon 19 Oct 2026. End: Sat 7 Nov 2026. Expect about 7 to 8 hours a day.
Claude Code builds; Chetan reviews every change, runs it, breaks it and explains it. **No step counts as done until Chetan can explain it without notes.**

## What we are building (resume scope)

A working "Freight Exception Copilot". It runs on synthetic data and has real AI, real evaluation numbers and real safety tests.

In scope: Postgres + FastAPI backend · synthetic data generator (200 bundles, rendered PDFs) · document extraction with a vision model · reconciliation, settlement and D&D checks (from the starter) · tariff classification with keyword vs BM25 vs vector vs tree search, measured · Claude-powered agent (LangGraph) using mock MCP tool servers · durable case workflow on Temporal with crash tests · approval web app · Docker Compose · GitHub Actions CI · README, demo video and a results write-up.

Out of scope for 20 days: Kafka, Kubernetes, real carrier or customs connections, multi-tenancy, JEPA. GEPA is a stretch goal for days 18 and 19 if time allows.

This plan replaces the narrower sprint in section 0 of Learning_and_Build_Plan.md (written 14 Oct, before we knew there were no exams in this window and that Claude Code would do the building).

**If you fall behind, cut in this order:** first day 18 (GEPA), then day 17 (observability), then day 15 (web app: show the API docs page instead), then day 14 (Temporal: keep the starter's state machine and its crash test). Never cut days 6, 11, 19 or 20; they produce the numbers and the story.

## Ground rules for Claude Code (paste once at the start of every session)

> Read CLAUDE.md, PROGRESS.md and docs/sprint.md. Today is Day N. Work only on Day N's tasks. Use plan mode: show a short plan (files, tests) before writing code. Do not explain while coding; keep output to progress and results. Keep each change small and commit after each working step. At the end, give a summary of at most 10 lines: files changed, what each does in one line, how to run it, test results. Then append the same summary to PROGRESS.md. Never use float for money, never invent rates, and never commit real data or secrets.

**Learning happens in a separate "Mentor" chat in this project**, not in Claude Code. Paste the 10-line summary there and ask your questions. If a question needs the actual code, paste only the relevant function, or run `/teach <file>` in Claude Code for that one file.

## Daily plan

| Day | Build (Claude Code) | Learn (Mentor chat + reading) | Done when |
| --- | --- | --- | --- |
| 1 | Ubuntu tooling, private GitHub repo with the starter, uv project, pre-commit, GitHub Actions running tests | Shell, git (commit, branch, PR), what CI is | Push triggers a green CI run |
| 2 | Restructure into a package layout (`src/`, `tests/`, `docs/`), pytest instead of unittest, coverage report | Python packages and imports, pytest, Decimal, dataclasses | 31+ tests pass under pytest; you can explain settlement.py line by line |
| 3 | Docker Compose with Postgres; SQL schema for cases, documents, findings, proposals, approvals, executions, audit, rates; migrations with Alembic | Relational modelling, primary and unique keys, transactions, migrations | `docker compose up` gives a database with the schema; you can draw the schema from memory |
| 4 | Repository layer (SQLAlchemy) and move the rate table and audit hash chain into Postgres | ORM vs raw SQL, append-only tables, hashing | Audit tamper test passes on Postgres |
| 5 | FastAPI service: open a case, get a case, list findings, approve an action; Pydantic schemas; OpenAPI page | HTTP, REST, status codes, validation | You can drive the whole case through the API in the browser docs page |
| 6 | Synthetic generator v1: 200 bundles, seeded, ground truth, negative controls (doc section "Synthetic test data") | Test oracles, seeds, ground truth, why negative controls matter | `make data` regenerates the identical set; scoring script reports precision and recall of reconciliation |
| 7 | Render bundles to PDF and PNG in 3 layouts with noise; store bounding boxes | How PDFs and images work; why layout varies | 200 bundles of real-looking documents |
| 8 | Extraction: a document VLM (local or API) returns the field schema with page, box and confidence; low confidence routes to review | Vision-language models, OCR vs VLM, confidence thresholds | Field F1 and box-hit rate measured on 50 pages (experiment E1, small) |
| 9 | Tariff test set: 50 to 100 public CBP rulings collected by hand, with the correct code; expand the curated HTS subtree to cover them | How HTS works, General Rules of Interpretation basics | Labelled set committed with a source link for each ruling |
| 10 | Retrieval baselines: keyword, BM25, vector (pgvector + an embedding model) | Embeddings, cosine similarity, BM25, hybrid search | Top-1 and top-3 accuracy for each baseline in a table |
| 11 | Tree search with an LLM navigator (Claude API), with caching and token counting | Prompting, structured JSON output, tool calling, cost | E2 result table: accuracy, tokens and cost per query for all 4 methods |
| 12 | Mock MCP servers (TMS, broker, terminal) with typed tools and risk labels | MCP: servers, clients, tools, why risk labels exist | Claude Code or a test client can call each tool |
| 13 | LangGraph agent: triage and investigate a case using MCP tools plus the deterministic library; prompt-injection test documents | Agent loops, state graphs, tool allowlists, prompt injection | The agent produces a proposal with evidence; injected text changes nothing |
| 14 | Temporal workflow for the case lifecycle; approvals as signals; idempotent execution activity; outbox | Durable execution, activities vs workflows, idempotency | Kill the worker mid-case: it resumes, with zero duplicate writes (crash test in CI) |
| 15 | Approval web app (React + TypeScript): exception queue, case view with evidence highlights on the document image, approve or reject | React components, state, calling an API, server-sent events | Approve an action in the browser and watch the case resolve |
| 16 | End-to-end: one command runs data generation, the API, the worker, the agent and the UI; seed demo cases | Docker networking, environment variables, secrets handling | A fresh clone plus `docker compose up` gives a working demo |
| 17 | Observability: OpenTelemetry traces plus Langfuse (or a simple trace log) for model and tool calls; cost per case | Tracing, spans, why AI systems need traces | One case shows its full trace and its cost |
| 18 | Stretch: GEPA (DSPy) on the navigator prompt with rule-check feedback, held-out test | Prompt optimisation, train/validation/test split, overfitting | E8 table, or a written note on why it was skipped |
| 19 | Results write-up (docs/results.md), architecture diagram, README with a 2-minute demo video or GIF, limitations section | Writing for reviewers, presenting trade-offs honestly | Someone else can run the project and understand it from the README |
| 20 | Interview day: 3 mock interviews on the project (architecture, failures, AI evaluation, scaling) plus resume bullets | Telling the story: problem, design, numbers, lessons | You can answer "why not X?" for every major choice |

## Resume bullets to aim for (fill in the real numbers you get)

- Built an AI-assisted freight exception platform (FastAPI, Postgres, Temporal, LangGraph, MCP, React) that investigates container holds, computes duty and demurrage exactly, and executes approved fixes with idempotent, audited writes.
- Compared 4 tariff classification methods on N public CBP rulings; vectorless tree search reached X% top-3 accuracy vs Y% for vector RAG at Z tokens per query.
- Designed a synthetic test harness (200 document bundles with injected errors and negative controls); reconciliation reached P precision / R recall; document extraction reached F1 of F.
- Proved safety properties in CI: zero duplicate external writes under injected crashes; zero unauthorised writes from prompt-injected documents.

## Honest limits to state in interviews

The data is synthetic and the tariff set is small. The integrations are mocks built from published specifications. These are strengths if you say them clearly, and weaknesses if an interviewer has to find them.
