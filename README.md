# Freight Exception Starter (vertical slice)

First runnable slice of the **Autonomous Freight Exception & Customs Settlement Platform**.
It takes one synthetic import container (ZXOU8849202, Vietnam -> Los Angeles) through
the whole loop: **detect -> reconcile documents -> classify -> compute -> propose -> approve
-> execute (idempotent) -> verify -> audit**. The library uses only the Python 3.12
standard library and runs offline. You don't need any API keys. Development uses uv (pytest, ruff).

## One-command demo (Docker)

```bash
git clone <this repository> && cd freight-exception-copilot
docker compose up                  # first run builds the images (a few minutes)
```

No `.env`, model, GPU or network is needed at run time. Compose waits for the database and Temporal
to be healthy, runs the migrations, loads the rates, generates the synthetic data (checked against
`data/synthetic/v1.sha256`) and seeds five cases, DEMO-0001 to DEMO-0005. Then it starts the API,
the worker and the UI. A second `up` does not fail and does not duplicate cases.

- UI: http://127.0.0.1:8080 (queue of DEMO cases; open DEMO-0001, approve its four actions, execute them, watch it reach RESOLVED)
- API: http://127.0.0.1:8001/docs
- Temporal UI: http://127.0.0.1:8233
- Stop: `docker compose down` (add `-v` to delete the demo database and data)
- Prove it: `scripts/demo_check.sh` clones the repository into a temporary folder, runs `docker compose up`, approves and executes one case through the API, checks RESOLVED, and tears everything down

**In a dev folder, take care.** `docker compose up -d --wait` with no service names now starts the
whole demo. With your `.env` it uses the dev database and seeds DEMO-* cases into it. For
development start only the infrastructure: `docker compose up -d --wait db temporal`.
Never run `docker compose down -v` in the dev folder: the demo shares the dev database volume, so -v deletes your dev data. Use `docker compose down`.

Limits: the demo cases bypass the agent and the Temporal workflow (the agent path is proven only by
tests, M14 and M15); the worker is idle; each approval logs one `workflow_not_found` audit entry;
the UI is served by `vite preview`, a demo server, not production; there is no login (M24).

## Run it (Windows, macOS or Linux)

```bash
uv sync                                                     # install the package and dev tools
uv run python -m freight_exceptions.cli                     # investigation + proposal
uv run python -m freight_exceptions.cli --demo-approve      # + simulated approvals, timeout, verification
uv run python -m freight_exceptions.cli --as-of 2026-10-10  # see money at risk grow
cp .env.example .env                                      # once; edit the placeholder password
docker compose up -d --wait db temporal                  # dev infrastructure only: Postgres (pgvector) on 127.0.0.1:5432, Temporal on 7233
set -a; . ./.env; set +a                                  # load POSTGRES_* into the shell
uv run alembic upgrade head                               # create the schema
uv run alembic downgrade base                             # drop it again
uv run pytest -v --cov --cov-report=term-missing         # 1071 tests with .env loaded (database tests skip, with a reason, without it)
REQUIRE_DB=1 uv run pytest -v                            # as CI: database tests fail instead of skipping
uv run python -m freight_exceptions.cli --import-rates    # data/rates.json -> rates table (once)
uv run uvicorn freight_exceptions.api:app                # API on 127.0.0.1:8000; OpenAPI page at /docs
make data                                                # 200 synthetic bundles -> data/synthetic/v1 (seed 42), prints the data-set hash
make data-check                                          # regenerate and compare with data/synthetic/v1.sha256
make score                                               # precision/recall per error type -> results/m06_reconciliation.{json,md}
make render                                              # 200 bundles -> PNG + PDF pages and boxes.json in data/rendered/v1, 10 box overlays in _overlays/
make render-check                                        # re-render and compare with data/rendered/v1.sha256
make e1-sweep                                            # dev bundles only: VLM accuracy vs image size -> results/m08_e1_size_sweep.{json,md}
make e1-test                                             # long run on test bundles 101-200 (OCR, then VLM); Ctrl+C stops, run again to resume
make e1-report                                           # E1 table -> results/m08_e1.{json,md}; refuses until the test run is complete
make rulings                                             # CBP rulings test set from the public CROSS API -> data/rulings/cbp_v1.jsonl (~3 min, 1 request/s)
make rulings-sample                                      # the 10 seeded rulings for the hand check -> data/rulings/cbp_v1_hand_check.csv
make rulings-check                                       # offline check of the set and of the filled-in hand check
make baselines                                          # keyword and BM25 tariff baselines: top-1/top-3 on the 83 rulings -> results/m10_baselines.{json,md} (no model; keeps existing vector rows)
make baselines-vector                                   # adds the vector baseline (nomic-embed-text via Ollama + pgvector; needs `alembic upgrade head`, `ollama pull nomic-embed-text`)
make hts-fetch                                           # official HTS text of 7 headings + legal notes from the public USITC API -> data/hts/usitc_snapshot.json (13 requests)
make hts                                                 # snapshot + data/hts/curation.json -> data/tariff_tree_subset.json (byte-stable)
make hts-check                                           # every ruling code is a leaf of the tree and in force on the ruling date
```

Outputs go to `out/CASE-0001_report.md` and `out/CASE-0001_audit.jsonl`.

## What the scenario shows

| Step | Module | What happens |
| --- | --- | --- |
| Reconcile | `reconcile.py` | Finds the B/L weight 1,480 vs 1,840 kg (flags a likely digit transposition) and the HTS mismatch 8471.30 vs 8471.50. Formatting differences in names and container numbers are normalised, not flagged. |
| Classify | `tariff_tree.py` | **Vectorless tree search**: HTS > 84 > 8471 > 8471.50.01 > 8471.50.0150, with a reason at each step. 8471.30 (laptops) is rejected by explicit legal-note checks: not portable, 46 kg > 10 kg, no keyboard or display. |
| Compute | `settlement.py`, `rates.py` | Duty delta USD 0 (both codes are Free). MPF USD 519.60, HMF USD 187.50. Last free day 2 Oct; demurrage USD 1,000 by 7 Oct, then USD 300/day. All values are `Decimal`, from effective-dated rate data (the FY2026 vs FY2027 MPF caps are tested). |
| D&D invoice | `dd_invoice.py` | Carrier bills USD 1,300 against a recomputed USD 1,000. The invoice applies 3 free days instead of 4 and lacks the FMC compliance statement, so it is disputable. |
| Propose | `workflow.py` | Four actions, each with a risk level and the approver role it needs. The customs correction needs a **licensed broker** with a licence id. |
| Execute | `workflow.py` | Approval is bound to a payload hash. Every write has an idempotency key. A simulated timeout is resolved by checking status, never by blind retry. |
| Audit | `audit.py`, `repositories.py` | SHA-256 hash-chained log; tampering is detected. In Postgres, `audit_events` rejects UPDATE, DELETE and TRUNCATE, and `AuditRepository.verify()` finds the first broken entry. |

## Plugging in an LLM (optional)

`tariff_tree.LLMNavigator` calls a model only through `modelio.get_nav_backend(env)`; the
backend is chosen by `NAV_BACKEND` (`ollama` local first; `anthropic` stays off unless
`ANTHROPIC_ENABLED=1`). See `.env.example` for the `NAV_*` and `OLLAMA_NAV_*` settings.

```python
import os
from freight_exceptions.modelio import get_nav_backend
from freight_exceptions.tariff_tree import (
    LLMNavigator,
    ProductFacts,
    load_legal_notes,
    load_tree,
    search,
)

TREE = "data/tariff_tree_subset.json"
res = search(
    load_tree(TREE),
    ProductFacts("rack-mount server ..."),
    navigator=LLMNavigator(get_nav_backend(os.environ), legal_notes=load_legal_notes(TREE)),
)
for step in res.steps:  # backend, model, digest, prompt version and sha, tokens, seconds
    print(step.parent, step.error, step.call)
```

The prompt is `prompts/tree_nav/v2.md` (the legal notes of the offered children are included when they total at most 16000 characters; the root step sends none) and the model sees the product description only. The answer must match a schema; a code that was not offered, or an answer that fails the schema, is a recorded step error and that branch is not explored. Children scoring below `min_score` (0.5) are dropped, and the search can return no candidate. Code still enforces the constraint checks before the model is asked (ADR-026, ADR-027).

The M11.1 trial runs the navigator on 10 rulings picked by a fixed seed and logs each step's tokens and path (no accuracy; that is M11.2). It needs Ollama and `ollama pull qwen3:4b-instruct-2507-q4_K_M`: `make nav-trial`, then `make nav-check`.

## Traces and cost per case (M18.1)

One case leaves a trace: a span for each workflow step, each tool call and each model call, with
parent, start, end, duration, status and attributes (ids, names, counts, token numbers, hashes
and labels only; never document text, prompt text or model output). Spans are stored in the
`trace_spans` table (migration 0009), not in the audit log (ADR-043). Cost per case is tokens times
a price; a local model costs 0 and is labelled so; deterministic steps have no model cost.

```bash
docker compose up -d --wait db temporal      # the dev infrastructure
uv run --env-file .env alembic upgrade head && uv run --env-file .env python -m freight_exceptions.cli --import-rates
uv run --env-file .env python -m freight_exceptions.tracing run-golden     # scripted fake model, no network
uv run --env-file .env python -m freight_exceptions.tracing show golden    # read it back (add --json)
```

`run-golden` runs the golden case through the agent with the scripted fake model, saves its trace
and prints exactly what `show` prints. Output of one run (durations vary; the fake model's token
counts are word counts; this one was run with `--case-ref golden-m18-gate`):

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

Limits: only the agent path is traced (the Temporal activities are not); with the fake model the
durations and tokens show the pipeline, not a real model.

## Gate 3 check (M18.1)

```bash
docker compose up -d --wait db temporal     # the dev Temporal server must be up (the warm-cache crash test)
make gate3
```

One report for the three Gate 3 parts: the M15.2 crash tests (zero duplicate writes), the M14.2
injection tests (zero unauthorised writes) and a timed proposal run on five synthetic cases (the
golden scenario and bundles 1, 3, 4 and 5 of seed 42). The timer runs from `Agent.start()` until a
proposal waits for a human. The summary model is the scripted fake model, so **model latency is 0**:
the 5-minute limit is shown for the pipeline without model latency, not for a real model.
`TEMPORAL_DEV_ADDRESS` defaults to 127.0.0.1:7233; `.env` is used only if it exists. A skipped test
counts as a failure. CI runs the same command as one step (ADR-044).

## Layout

```
src/freight_exceptions/  models, containers (ISO 6346), rates, settlement, reconcile,
                         tariff_tree (vectorless RAG), dd_invoice (FMC rule), audit, workflow, settings, cli,
                         synth (seeded synthetic bundles), score (reconciliation precision/recall), orm (SQLAlchemy models), repositories (cases, findings, rates from the table, audit chain),
                         rulings (CBP rulings test set: collect from CROSS, check, hand-check sample),
                         hts (HTS subtree: fetch from USITC, build the tariff tree with legal notes, check against the rulings),
                         api (FastAPI: POST /cases, GET /cases/{id}, .../findings, .../proposal,
                         POST .../approvals, POST .../executions with Idempotency-Key), schemas (Pydantic)
docker-compose.yml    Postgres with pgvector; .env.example lists the settings
migrations/           Alembic migrations (0001 = initial schema, 0002 = rate origin, 0003 = append-only audit,
                      0004 = one decision per action, one execution per approval, 0009 = trace spans)
data/                 rates.json, tariff_tree_subset.json (generated by `make hts`: 405 nodes, 77 legal notes, no rates), scenario_zxou8849202/,
                      hts/usitc_snapshot.json (official text, 2026 Revision 21) and hts/curation.json (keywords, constraints, dated changes),
                      synthetic/v1.sha256 (bundles themselves are generated by `make data`, not committed)
                      rendered/v1.sha256 (pages are generated by `make render`, not committed)
                      rulings/cbp_v1.jsonl (83 public CBP rulings: product text, code, source link; no names),
                      rulings/cbp_v1_collect.json (selection rule and skip counts), rulings/cbp_v1_hand_check.csv
tests/                1278 pytest unit, edge-case, workflow, migration, repository, API, generator, extraction and rulings tests;
                      tests/fixtures/ holds synthetic test-only rates
results/              measured results (m06_reconciliation.json/.md, regenerated by `make score`;
                      m08_bbox_calibration, m08_e1_size_sweep and m08_e1 from the extraction targets)
docs/decisions/       architecture decision records (ADRs)
CLAUDE.md             engineering rules for AI coding agents working in this repo
```

## Important limits

- All shipment data is **synthetic**. The CBP rulings in `data/rulings/` are **public** records
  (product paragraphs only). The tariff tree is a **curated subset**. The rates and
  the FMC checks are simplified. Check everything against official sources (USITC HTS,
  CBP, 46 CFR 541) before any real use.
- The tools are mocks. Nothing here talks to a carrier, CBP, a terminal or an ERP.

## Next steps (roadmap Phase 2)

1. Replace the synthetic extraction JSON with a document VLM that outputs the same schema, page and bbox.
2. Compare keyword, vector and tree-search classification on the CBP rulings set (`data/rulings/`).
3. Move cases and audit into PostgreSQL; wrap the tools as MCP servers; put the workflow on Temporal.
