# Freight Exception Copilot

A container held at the port costs money every day: demurrage, storage, missed deliveries. The
cause is usually a mismatch hidden in the paperwork (a weight typed wrongly, a wrong tariff
code, an invoice that breaks the billing rules), and fixing it means several people checking
several systems. This project reads the documents of one exception case, extracts fields with
page and box evidence, reconciles the documents with rule code, ranks the tariff code, computes
duty and demurrage with `Decimal` and dated rate tables (never with a model), and builds a
proposal that keeps facts, assumptions and recommendations apart. A human approves each action in
a web UI; only then does a durable workflow execute the fix with idempotent, audited writes. All
data is synthetic or public.

![Demo](docs/demo.gif)

If the image above is missing, the GIF has not been recorded yet: `docs/demo_script.md` is the
2-minute script for recording it.

## Architecture

```mermaid
flowchart LR
  docs[Documents]
  ext["extract.py (E1)"]
  rec["reconcile.py"]
  rr["review_route.py (R7)"]
  hts["hts.py"]
  tt["tariff_tree.py"]
  ret["retrieval.py (E2, BM25)"]
  wf["workflow.py"]
  ds["demo_seed.py"]
  tl["timeline.py"]
  ms["mcp_servers.py"]
  ag["agent.py (LangGraph)"]
  api["api.py"]
  ui["Approval UI (ui/)"]
  sig["approval_signal.py"]
  wk["worker.py"]
  cw["case_workflow.py (Temporal)"]
  ca["case_activities.py"]
  ce["case_execute.py (outbox, execute)"]
  mw["mcp_writes.py (MCP tools)"]
  pg[("Postgres")]
  tr["tracing.py"]

  docs -.->|offline run| ext
  ext --> rr
  rec --> rr
  rec --> wf
  hts -.->|offline build| tt
  tt --> wf
  ret --> wf
  ds --> wf
  ds --> pg
  wf --> ag
  ms -.->|MCP client| tl
  tl --> ag
  ag --> tr
  tr --> pg
  rr --> api
  wf --> api
  api --> pg
  api <--> ui
  api --> sig
  sig -.->|signal| cw
  wk --> cw
  wk --> ca
  wk --> ce
  ca --> ag
  ce --> mw
  ce --> pg
```

Solid arrows are code dependencies that exist in `src/freight_exceptions/` (a test checks them
against the imports); dashed arrows are offline steps or run-time links. Postgres holds cases,
approvals, the hash-chained audit log and the trace spans.

**What the one-command demo runs.** It seeds the cases through the `POST /cases` code path
(`demo_seed.py` calls `workflow.py`), so it does not run the agent or the workflow steps before
the approval; the API, the approval UI, the Temporal worker and execution are real (ADR-042). The
agent path is proven by tests with a scripted fake model.

## Prerequisites

- Docker with Compose v2.
- Host ports 8080 (UI), 8001 (API), 8233 (Temporal UI), 7233 (Temporal) and 5432 (Postgres) free; all are bound to 127.0.0.1.
- Internet for the first image pull.
- The first build can take several minutes; the check script waits up to `--wait-timeout 900` seconds.
- The demo needs no model, no API key and no GPU: the cases are seeded (ADR-042).

## Quickstart

```bash
git clone https://github.com/chetangadhiya5062/freight-exception-copilot-v2.git && cd freight-exception-copilot-v2
docker compose up -d --build --wait --wait-timeout 900
```

Then open http://127.0.0.1:8080, open the case `DEMO-0001`, approve its actions, execute them and
watch it reach RESOLVED. The API is at http://127.0.0.1:8001/docs and the Temporal UI at
http://127.0.0.1:8233. Stop the demo with `docker compose down`.

`scripts/demo_check.sh` runs the same `docker compose up` in a fresh clone, approves and executes
one case through the API, checks RESOLVED and a second start, and tears everything down.
`docs/demo_script.md` is the click-by-click script.

## Results

Every number is copied from [docs/results.md](docs/results.md) with the same citation;
`tests/test_readme_doc.py` checks it. The data is synthetic, apart from the public CBP rulings.

| Result | Value | Source |
| --- | --- | --- |
| Field extraction on synthetic pages, VLM against Tesseract plus rules (normalised accuracy) | candidate 0.987, baseline 0.882 | [results/m08_e1.json: candidate.overall.norm_accuracy] [results/m08_e1.json: baseline.overall.norm_accuracy] |
| Tariff classification on public CBP rulings, top-3 at 10 digits: BM25 against the LLM tree navigator | BM25 0.217 (18 of 83), navigator 0.096 (8 of 83); the navigator was dropped | [results/m11_e2.json: methods.bm25.all.top3_10] [results/m11_e2.json: methods.navigator.all.top3_10] [results/m11_e2.json: methods.navigator.all.top3_10.hits] |
| Review routing on synthetic fields (OCR signal), no held-out set | 32 of 33 VLM errors caught, 323 of 2570 fields routed | [results/r7_review_routing.json: ocr_signals] [results/r7_review_routing.json: vlm_errors] [results/r7_review_routing.json: split.fields] |
| Crash tests, duplicate writes | 6 passed, 0 skipped (0 duplicate writes) | [ledger: M18.1; 2026-10-31; Gate 3 check] |
| Prompt-injection tests, unauthorised writes | 365 passed, 0 skipped (0 unauthorised writes) | [ledger: M18.1; 2026-10-31; Gate 3 check] |
| Timed proposal run on synthetic cases, scripted fake model (model latency 0) | 5 cases, max 0.105 s, limit 300 s each | [ledger: M18.1; 2026-10-31; Gate 3 check] |
| Python tests at one commit | 2623 passed, 3 skipped | [ledger: M18.1 part 2; 2026-10-31; Tests passing at dd51181] |
| Clean-clone demo check | 5 of 5 services up, first demo case RESOLVED, 0 new cases on restart | [ledger: M17.1; 2026-10-31; Demo gate] |

A perfect reconciliation score on synthetic data built with the same rules is a regression check,
not an accuracy claim; see docs/results.md.

## Limitations

The full list is in [docs/results.md](docs/results.md#limitations). In short:

- Synthetic data only; the only public data is a small set of CBP rulings.
- Integrations are mocks built from published specifications; nothing talks to a carrier, CBP, a terminal or an ERP.
- The demo cases bypass the agent and the workflow before approval; no real-model agent run was made on them.
- No authentication: the approver name is typed and not verified. `vite preview` is a demo server.
- Timing uses a scripted fake model, so it covers the pipeline without model latency.
- The review-routing figures have no held-out set and may be optimistic.

## Development

**In a dev folder, take care.** `docker compose up -d --wait` with no service names starts the
whole demo and seeds DEMO-* cases into the database in your `.env`. For development start only
the infrastructure: `docker compose up -d --wait db temporal`.
**Never run `docker compose down -v` in the dev folder:** the demo shares the dev database
volume, so `-v` deletes your dev data. Use `docker compose down`.

```bash
uv sync                                                   # install the package and dev tools
cp .env.example .env                                      # once; edit the placeholder password
docker compose up -d --wait db temporal                   # Postgres (pgvector) and Temporal
set -a; . ./.env; set +a                                  # load POSTGRES_* into the shell
uv run alembic upgrade head                               # create the schema
uv run python -m freight_exceptions.cli --import-rates    # data/rates.json -> rates table (once)
uv run uvicorn freight_exceptions.api:app                 # API on 127.0.0.1:8000; OpenAPI page at /docs
make ui-install && make ui-dev                            # React UI on the Vite dev server
```

Tests:

```bash
uv run pytest -v                                          # database and Temporal tests skip, with a reason, without .env
REQUIRE_DB=1 uv run --env-file .env pytest -v             # as CI: database tests fail instead of skipping
make ui-test                                              # UI typecheck, lint and Vitest
docker compose up -d --wait db temporal && make gate3     # crash, injection and timing tests as one report (Gate 3)
```

Without a database, the standard-library scenario still runs offline:

```bash
uv run python -m freight_exceptions.cli --demo-approve    # ZXOU8849202: investigate, propose, approve, execute, verify
```

Measurements are regenerated with `make` targets (`make data`, `make score`, `make render`,
`make e1-report`, `make rulings-check`, `make baselines`, `make hts`, `make r7-report`); see the
`Makefile`. Traces: `uv run --env-file .env python -m freight_exceptions.tracing run-golden`, then
`show golden` (ADR-043).

All model calls go through `modelio.py`, with the backend chosen by environment variables (see
`.env.example`); prompts are versioned files under `prompts/`.

## Repository layout

```
src/freight_exceptions/  the Python package: domain rules (settlement, rates, reconcile, dd_invoice),
                         extraction (extract, e1), retrieval and tariff search (retrieval, tariff_tree, hts),
                         review routing (review_route), agent (agent, timeline), API (api),
                         workflow and execution (case_workflow, case_activities, case_execute, worker),
                         MCP tools (mcp_servers, mcp_writes), storage (orm, repositories, audit), tracing
ui/                      React + TypeScript approval UI (Vite, Vitest)
migrations/              Alembic migrations
prompts/                 versioned prompt files
scripts/                 demo_check.sh (clean-clone demo check), gate3.py (Gate 3 report), commit.sh
data/                    rates.json, tariff tree, golden scenario, CBP rulings; the synthetic set is generated
results/                 measured results (JSON and markdown)
tests/                   pytest suite
docs/                    results.md, demo_script.md, decisions/ADRs.md, plan.md, design.md
docker-compose.yml       the one-command demo and the dev infrastructure
CLAUDE.md                engineering rules for people and AI coding agents working in this repo
```

## Important limits

All shipment data is synthetic. The CBP rulings in `data/rulings/` are public records (product
paragraphs only). The tariff tree is a curated subset, and the rates and FMC checks are simplified.
Check everything against official sources (USITC HTS, CBP, 46 CFR 541) before any real use.
