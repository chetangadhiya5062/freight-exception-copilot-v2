# Architecture Decision Records

## ADR-001 - Deterministic settlement library instead of LLM-written code
- **Status:** accepted (2026-10-07)
- **Context:** The original design had an agent write Python at run time ("PyChain WASM") to compute duty and demurrage.
- **Decision:** Settlement math lives in a versioned, unit-tested library. Agents call it as a tool. It uses `Decimal` with half-up rounding to cents.
- **Consequences:** The results are exact and repeatable, and they can be audited. New charge types need code plus tests, not a prompt.

## ADR-002 - Vectorless tree search for tariff classification
- **Status:** accepted for prototype; to be confirmed by experiment E2
- **Context:** The HTS is a strict hierarchy with legal notes. Vector similarity returns lookalike text, not legally relevant text.
- **Decision:** Navigate the tree level by level. A pluggable navigator (keyword now, LLM later) picks branches, and explicit constraint checks prune them. The output is a path with reasons. The rate comes from the rate table.
- **Consequences:** The path is explainable, and there's no embedding drift when the schedule changes. The cost is a few calls per lookup, cached per product.

## ADR-003 - Authorized browser automation only
- **Status:** accepted
- **Context:** The original design proposed CAPTCHA solving and residential proxies to get past terminal portal defences.
- **Decision:** Prefer MCP and APIs, including DCSA. Browser automation runs only on allowlisted portals with authorized accounts. A challenge pauses the session and hands it to a human.
- **Consequences:** Some portals stay manual until a partner integration exists. In return, there's no legal or terms-of-service exposure.

## ADR-004 - PostgreSQL as system of record for cases and audit
- **Status:** accepted for MVP
- **Decision:** Cases, approvals, executions and the hash-chained audit go in Postgres, with pgvector for text search. Neo4j is added only if experiment E3 shows a clear win. Shipments stay mastered in the TMS/ERP.

## ADR-005 - Durable workflow engine for cases
- **Status:** proposed for MVP
- **Decision:** Case lifecycles that wait hours or days run on Temporal. LangGraph handles agent reasoning inside a step. The prototype uses an explicit state machine with the same states.

## ADR-006 - src layout, hatchling and pytest
- **Status:** accepted (2026-10-16)
- **Context:** The package sat at the repo root, and the tests imported it by adding the root to `sys.path`. That can hide packaging mistakes, because tests import the source folder instead of the installed package.
- **Decision:** Move the package to `src/freight_exceptions/`, build it with hatchling, and let uv install it in editable mode. Tests use pytest with shared fixtures in `tests/conftest.py` and `--import-mode=importlib`.
- **Consequences:** Tests import the installed package exactly as users would. `python -m unittest` no longer finds the tests; run `uv run pytest`.

## ADR-007 - Postgres in Docker Compose, settings from environment variables
- **Status:** accepted (2026-10-16)
- **Context:** M03 needs a local database that CI and every developer can start the same way, without secrets in the repo.
- **Decision:** `docker-compose.yml` runs the `pgvector/pgvector:pg16` image with a healthcheck. Connection settings come only from environment variables (`.env` locally, git-ignored; `.env.example` is committed with placeholders). `settings.py` reads them with the standard library and raises `SettingsError` when one is missing. The port binds to 127.0.0.1.
- **Consequences:** No default password and no silent fallback. Compose refuses to start without `.env`. A settings library (pydantic-settings) is deferred until the API needs it (M05).

## ADR-008 - Alembic migrations, identity keys, NUMERIC money, non-overlapping rate windows
- **Status:** accepted (2026-10-16)
- **Context:** M03.2 needs a versioned schema where the database itself refuses states that CLAUDE.md forbids: float money, findings without evidence, duplicate writes, ambiguous rates.
- **Decision:** Alembic with hand-written SQLAlchemy Core migrations (ORM models come in M04.1), psycopg 3. Every surrogate key is `bigint GENERATED ALWAYS AS IDENTITY`, including `audit_events.seq`; business ids (`case_ref`, `doc_ref`) are unique text. Money is `NUMERIC` with a currency column (`proposal_amounts`, `rates`), never a jsonb number. `findings.values` rejects every JSON number (CHECK on `"values"`, quoted because VALUES is a reserved word), so all numbers there, amounts, counts and days alike, are stored as strings and read back with `Decimal(...)`. `findings.evidence` must be a non-empty array. `executions.idempotency_key` is UNIQUE. `rates.valid_to` is the inclusive last day (as in `rates.py`), so the CHECK is `valid_to >= valid_from`, and `EXCLUDE USING gist (code WITH =, daterange(valid_from, valid_to, '[]') WITH &&)` (btree_gist) stops overlapping windows per code.
- **Consequences:** Code writing findings must stringify numbers. Migration tests build and drop their own `freight_test` database and skip, with a printed reason (`-rs`), only when POSTGRES_* is unset; CI skips them until Postgres joins CI in M04.1. Append-only enforcement for `audit_events` is M04.2.


## ADR-009 - ORM models beside hand-written migrations; one origin per rate row
- **Status:** accepted (2026-10-16)
- **Context:** M04.1 needs repositories and rates read from the table. `rates.py` allows origin-specific rates (`applies_to_origins`), so the same code can validly have overlapping windows for different origins; 0001's exclusion on `(code, daterange)` would reject them.
- **Decision:** SQLAlchemy 2.0 declarative models in `orm.py`, while migrations stay hand-written; a test runs `alembic.autogenerate.compare_metadata` against the migrated database and must find no difference. Migration 0002 adds a nullable `rates.origin` (ISO-2, NULL = all origins); a JSON entry with N origins becomes N rows, and the exclusion becomes `(code WITH =, coalesce(origin, '') WITH =, daterange WITH &&)`. `RateRepository.table()` regroups rows into the original `RateEntry`s so `settlement.py` is unchanged; `lookup()` queries SQL with the same rules as `rates.py` (missing or ambiguous raises `RateNotFound`). `import_json` parses with `parse_float=Decimal`. CI runs a Postgres service with `REQUIRE_DB=1`, so database tests fail instead of skipping. `text[]` origins rejected: gist cannot exclude on array overlap without extra extensions.
- **Consequences:** An all-origins row may overlap an origin row of the same code; the DB allows it and lookups report it as ambiguous, exactly as `rates.py`. Downgrading 0002 fails if origin-split rows overlap. Equivalence tests compare file and table lookups on both sides of every window boundary.

## ADR-010 - Append-only audit chain in Postgres
- **Status:** accepted (2026-10-16)
- **Context:** M04.2 moves the hash-chained audit log from `audit.py` (memory/JSONL) into `audit_events`. The table must refuse edits, and any edit made around that refusal must be detectable.
- **Decision:** Migration 0003 adds a statement-level trigger `trg_audit_events_append_only` that raises on UPDATE, DELETE and TRUNCATE (even when no row matches), a CHECK that every hash is 64 lowercase hex characters, and UNIQUE(prev_hash), so the table holds one global chain with no forks. `AuditRepository.append` takes `pg_advisory_xact_lock` before reading the last hash, so concurrent appends queue instead of failing on the unique constraint. The entry hash covers case_id, ts (UTC ISO), actor, event, data_hash and prev_hash; `seq` is not hashed because the database assigns it, and order is fixed by the prev_hash links. Floats in audit data and naive timestamps are rejected, because they would not round-trip through jsonb/timestamptz byte for byte. `verify()` reads plain rows, not ORM objects, so a cached object cannot hide an edit. One chain per case rejected: deleting a whole case's chain would go unnoticed.
- **Consequences:** The table owner can still disable the trigger (the tamper tests do this inside a rolled-back transaction); separate owner and app roles come with M24. A hash chain alone cannot detect removal of the newest entries or a full rewrite of every later hash; anchoring the head hash outside the database is future work. The in-memory `AuditLog` in `workflow.py` is unchanged until the API writes cases to Postgres.

## ADR-011 - FastAPI read endpoints over the repositories; one error format
- **Status:** accepted (2026-10-16)
- **Context:** M05.1 exposes cases and findings over HTTP. The API must keep the existing rules: rates from the table, evidence on every finding, no float money, an audit trail.
- **Decision:** `POST /cases` takes `{case_ref, scenario, as_of?}`; `scenario` must match `^scenario_[a-z0-9_]+$` and name a folder under `data/`, so no client path reaches the filesystem. It runs the existing read-only `workflow.investigate` with `RateRepository.table()`; an empty or missing rate escalates the case (no fallback). The case row, its findings (via `FindingRepository`, evidence required) and the audit entries (`case_created`, then the workflow's own entries, via `AuditRepository`) are written in one transaction. Cases are addressed by `case_ref`, not the internal id. Every error (404, 405, 409, 422 including validation and unknown scenario) returns `{"error": {"code", "message", "details"}}`, declared in OpenAPI as `ErrorOut`. Finding values stay strings. The session is a FastAPI dependency (`get_session`), so tests swap in the rolled-back savepoint session. Running `propose` and storing proposals is left to M05.2, where approve needs them.
- **Consequences:** The case ends in `INVESTIGATING` (or `WAITING_DOCS` / `ESCALATED`) after POST. The live database needs rates imported before a case gets money figures. The engine is created in the app lifespan from `POSTGRES_*`; a missing variable stops startup. No authentication yet (M24).

## ADR-012 - Approve and execute over HTTP: payload-hash binding and Idempotency-Key
- **Status:** accepted (2026-10-16)
- **Context:** M05.2 lets a person drive MSCU8849201 to `RESOLVED` over the API. Rules 4 and 5 apply: an approval is bound to the payload hash, a write needs an idempotency key, and a write is never blind-retried.
- **Decision:** `POST /cases` now also runs `workflow.propose` when the investigation completes; the proposal is stored with each action's payload as canonical JSON and its money in `proposal_amounts` (Decimal, 2 dp). `GET /cases/{ref}/proposal` shows facts, assumptions and open questions separately, and each action's `payload_hash`, recomputed from the stored payload. `POST /cases/{ref}/approvals` requires the hash of the current payload (409 otherwise), the action's required role and, for a regulated action, a licence id (403 otherwise); one decision per action. `POST /cases/{ref}/executions` executes one approved action and needs an `Idempotency-Key` header. The same key with the same body returns the stored result (200, `Idempotent-Replayed: true`) with no tool call; the same key with another body returns 409 `idempotency_key_reused`; a new key for an already executed action returns 409 `already_executed`. A `pending` execution row is committed before the write is sent; the write uses the derived key from `workflow.idempotency_key`, and after a timeout the target's status is checked first (`workflow.run_write`, shared with the CLI workflow). A pending row is never resent (409 `execution_in_progress`). Migration 0004 adds UNIQUE(approvals.proposal_id, action_index) and UNIQUE(executions.approval_id). When every action is decided and every approved one is applied and confirmed in the target, the case moves to `VERIFYING` and then `RESOLVED`; all rejected returns it to `INVESTIGATING`.
- **Rejected:** executing all approved actions in one request (one key for several writes makes a partial failure hard to replay); trusting a client-supplied payload (the client only names the action and its hash).
- **Consequences:** The write target is an in-process `MockToolServer`, so it forgets its writes when the server restarts; the `executions` table stays the durable record. Role and licence id come from the request body until authentication arrives (M24). Resolving pending executions after a crash, and the outbox, come with Temporal (M15).

## ADR-013 - Seeded synthetic bundles, regenerated rather than committed
- **Status:** accepted (2026-10-16)
- **Context:** M06.1 needs 200 bundles with ground truth as the test oracle for reconciliation and D&D checks (design doc "Synthetic test data"). The numbers in M06.2 onward must be reproducible.
- **Decision:** `freight_exceptions/synth.py` writes each bundle in the folder layout of `data/scenario_mscu8849201` (plus `05_arrival_notice.json` and `ground_truth.json`), so `workflow.load_scenario` reads it unchanged. One `random.Random(f"{seed}:{i}")` per bundle and a seeded plan (40 % errors, one of 7 error types round-robin; every 4th clean bundle gets one of 2 negative controls). JSON is written with sorted keys and no timestamps; `MANIFEST.sha256` lists each file's SHA-256, and the hash of the manifest is the data-set hash. Only that hash is committed (`data/synthetic/v1.sha256`); `data/synthetic/v1/` is git-ignored and rebuilt by `make data`. HTS codes are limited to the two with rates in `data/rates.json` (no rate invented); container owner codes start with `ZX` and parties with "Example". The clean D&D total is a separate day-by-day tier sum, cross-checked against `settlement.demurrage` in tests. A DD error changes one invoice field so `check_invoice` reports exactly one defect.
- **Rejected:** committing 2,190 generated files (noise in diffs; the seed reproduces them); a global RNG (adding one bundle would shift all others).
- **Consequences:** Any change to the generator's output changes the hash; bump `GENERATOR_VERSION` and `v1.sha256` together. Confidence values are the only floats (not money). Rendering to PDF/PNG is M07.1; prompt-injection bundles are M14.2.

## ADR-014 - Reconciliation scored as labels per bundle, results committed
- **Status:** accepted (2026-10-16)
- **Context:** M06.2 needs precision and recall per injected error type against `ground_truth.json`, written to `results/` and the Numbers ledger.
- **Decision:** `freight_exceptions/score.py` runs `workflow.investigate` (the same path the API uses) on every bundle. Predicted labels are the non-info finding rule ids, the D&D defects mapped by message prefix (an unknown defect raises, never drops silently), and `WAITING_DOCS` from the case state. Expected labels are `expected_findings`, `expected_dd_defects` and `WAITING_DOCS` from `expected_state`. Per error type: TP and FN over bundles carrying that error, FP over all bundles that show the label without expecting it. Negative controls report false alarms per control. Ratios are Decimal strings with 3 places (half up); `None` when the denominator is 0. `results/m06_reconciliation.{json,md}` hold no timestamps and are committed; a test checks that a fresh run reproduces them byte for byte.
- **Rejected:** scoring `reconcile()` alone (would miss the D&D and missing-document paths); counting only bundle-level pass/fail (hides which label is wrong); floats for ratios (not byte-stable).
- **Consequences:** v1 scores 1.000 everywhere because the rules and the generator were written together; the numbers become informative once extraction (M08) adds noise. Mutation checks show the scorer catches a broken normaliser (precision 0.842, 15/15 control false alarms) and a loose tolerance (WEIGHT recall 0.000).

## ADR-015 - Rendered pages: Pillow raster with image-only PDF, boxes from ink after rotation
- **Status:** accepted (2026-10-16)
- **Context:** M07.1 needs real-looking pages (3 layouts, rotation, blur, stamps) with ground-truth boxes for the E1 extraction evaluation in M08, reproducible like the M06 data.
- **Decision:** `freight_exceptions/render.py` draws each `documents/*.json` of a synthetic bundle on one 1275x1650 page (letter at 150 dpi) with Pillow and its bundled font. Layout (A label-left, B boxed grid, C label-above) is chosen per bundle and noise (none/light/heavy: rotation up to 1 or 3 degrees, Gaussian blur, speckle, red stamp) per page, from `random.Random(f"{seed}:render:{bundle}")`. A field's box is the ink extent of its value plus 2 px, carried through the rotation as the axis-aligned envelope of the 4 corners, in pixels with origin top-left. The PDF is the same image (scan-like, no text layer) saved without creation or modification dates. `boxes.json` per bundle holds boxes, layout, noise and the synthetic data-set hash; angles and blur are strings (no floats). `MANIFEST.sha256` gives the rendered-set hash; only `data/rendered/v1.sha256` is committed. Light stamps avoid value boxes; heavy stamps may cover them.
- **Rejected:** reportlab text PDFs (a text layer lets extraction skip vision, which is not what E1 measures; boxes would need a second coordinate system); `textbbox` as the box (includes side bearings, so boxes were not ink-tight); committing ~200 MB of pages.
- **Consequences:** The hash depends on the Pillow version (pinned in uv.lock; currently 12.3.0) and its bundled font; a Pillow upgrade may need a new hash. A full render takes about 2 minutes.

## ADR-016 - Local-first models for AI steps
- **Status:** accepted (2026-10-16)
- **Context:** M08 adds the first model calls (extraction). There is no budget for a paid API now, and the GPU is a GTX 1660 Ti with 6 GB.
- **Decision:** Every model call goes through one interface (CLAUDE.md rule 15). M08 backends: local Qwen3-VL-4B through Ollama (model files on F: via `OLLAMA_MODELS`); Tesseract OCR plus rules as the free baseline; an Anthropic backend that is implemented but off by default and tested only with a fake. Paid models and fine-tuning wait for funding and real pilot data. Tune on bundles 1-100 and report on 101-200. Switching models later means running the eval, then shadow mode, then changing the setting.
- **Rejected:** a paid API now; fine-tuning on synthetic data; heavy frameworks just for abstraction.
- **Consequences:** Extraction quality is bounded by a 4B local model and OCR until funding arrives; the shared eval keeps backends comparable, so a later switch is a measured settings change rather than a code change.

## ADR-017 - Extraction interface: one module, string values, boxes mapped by measurement
- **Status:** accepted (2026-10-16)
- **Context:** M08.1 adds the first model calls. Rule 15 asks for one interface with env-selected backends, versioned prompts and schema-checked output. A smoke test showed `qwen3-vl:4b` producing thinking text despite `--think=false`, and JSON numbers for money and weights. Its box coordinates were unknown.
- **Decision:** `freight_exceptions/modelio.py` is the only module that knows backends: Ollama (default), Tesseract plus label rules (baseline), Anthropic (off unless `ANTHROPIC_ENABLED=1`, tested with a fake transport) and a fake for unit tests. It is chosen by `EXTRACT_BACKEND`, and a missing setting is an error. HTTP uses stdlib `urllib` behind an injectable transport, so there is no new dependency. A request holds only the page PNG and the prompt. `extract.py` validates each answer against a per-document Pydantic schema (strict strings, `extra=forbid`, field names = `ground_truth.json`), parses money to Decimal, and marks bad values `invalid` rather than dropping them. Each page records backend, model, digest, prompt version and sha256, seconds and tokens. Ollama calls use `think: false`, a JSON-schema `format`, temperature 0, seed 42, `num_ctx` 4096 and `num_predict` 2048. `OLLAMA_PREFILL_EMPTY_THINK=1` starts the answer with an empty think block. There is a per-page timeout. A timeout, a cut output or a schema failure is recorded as a page error and never retried. Model boxes are kept raw (`bbox_raw`) and mapped to page pixels only under `BBOX_MODE`, which `bbox_calibrate.py` picks by IoU against `boxes.json`. Extraction is scored against the **printed** value (`boxes.json`), not `ground_truth.json` `fields`, which hold the correct value before injected errors and negative controls. Development runs are limited to bundles 1-100.
- **Rejected:** the Ollama CLI (no schema `format`, harder to time); trusting `think: false` alone (with a schema the model thought until the context was full and returned no content); `num_ctx` 8192 (13% of the model spilled to CPU); assuming the box unit (pixel boxes would have hit 0 of 130); retries on timeout; numbers or floats in the schema.
- **Consequences:** On bundles 1-5, 25/25 pages validate, 126/130 values match the printed text, and boxes are 0-1000 normalised (hit rate 0.946 at IoU 0.5). About 25 of the ~32 s per page is image prompt evaluation, so the image size is the main speed lever for M08.2. The empty-think prefill is specific to thinking chat templates; a model change needs `make bbox-calibrate` and a check of this flag.
