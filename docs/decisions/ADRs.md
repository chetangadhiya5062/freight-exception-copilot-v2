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

## ADR-018 - E1 protocol: held-out test split, printed-value scoring, size fixed on dev, resumable run
- **Status:** accepted (2026-10-16)
- **Context:** M08.2 compares `qwen3-vl:4b` with Tesseract plus rules (experiment E1). A fair comparison needs a held-out split, one truth, one fixed normalisation, and tuning only on dev data. At full size the VLM takes about 34 s per page, so the 494-page test run takes hours and must survive being stopped.
- **Decision:** The test split is bundles 101-200 (494 pages, 2570 printed fields). `extract --split test` is the only way to run them and accepts nothing else. `freight_exceptions/e1.py` scores against the printed values and boxes in `boxes.json` (never `ground_truth.json`). Normalisation is fixed: whitespace collapsed everywhere; spaces removed and upper case for `bl_number` and `container_no`; spaces removed for `hts_code`; spaces and commas removed for weights and quantity; money compared as a Decimal after removing `$`, `US$`, `USD`, commas and spaces; names, ports, countries and dates keep their case. A page that fails validation counts every field as wrong. Box hit rate is IoU >= 0.5 over all fields; median IoU is over returned boxes. The image size is tuned once on 6 dev bundles (6, 7, 9, 10, 12, 16: the first two of each layout after the M08.1 trial; 30 pages, 156 fields) at full size, 1280, 1024 and 768 px. The rule was fixed before the sweep ran: the smallest size whose normalised accuracy is within 0.010 of full size, whose hit rate is within 0.020 and which has no more page errors. Full size (`E1_MAX_SIDE=0`) won: at 1280 the hit rate fell from 0.949 to 0.917. `e1 report` refuses unless both runs cover every page of 101-200 with one model digest and prompt, the baseline ran at full size and the candidate at the size the sweep chose. `--resume` skips written pages; page files are written atomically, error pages are not retried, and `run_config.json` must match. Ctrl+C exits 130 and keeps every written page. Backend names live only in the Makefile and env (`E1_CANDIDATE`, `E1_BASELINE`).
- **Rejected:** scoring against `ground_truth.json` fields (it would penalise reading an injected error correctly); picking the size by speed (1024 px was 42% faster but its hit rate fell from 0.949 to 0.814); changing the size rule after seeing the sweep; retrying error pages on resume; one all-or-nothing run; case-folding names (it would hide consignee format differences).
- **Consequences:** The VLM test run is about 494 x 34 s, roughly 4.7 hours, on the GTX 1660 Ti. It is started by `make e1-test` outside Claude Code and can be stopped and resumed. The dev sweep is small (1 field = 0.6 points), so the size choice is coarse. After a resume, the first page can hit Ollama's prompt cache (seen once: 4.6 s instead of about 33 s), which lowers the mean slightly. E1 numbers exist only once `results/m08_e1.*` is written from the complete run.

## ADR-019 - CBP rulings test set: collected from the public CROSS API by a fixed rule
- **Status:** accepted (2026-10-17)
- **Context:** M09.1 needs 50 to 100 public CBP rulings (description, correct code, source link) as answer keys for E2. The plan had Chetan collect them by hand; Chetan chose to have them collected by code instead and to check 10 by hand. CROSS (rulings.cbp.gov) serves its search page from a public JSON API with no login; its robots.txt disallows nothing. Its plain search term matches whole tokens only, so `8471` finds rulings that write the bare heading, while `8471*` finds the coded ones. Ruling texts carry the addressee's name, company, address and the specialist's e-mail. Some newer texts are converted from PDF with lines run together or scrambled. One ruling (N328827) replaces an earlier one (N328251) that CROSS does not mark as modified.
- **Decision:** `freight_exceptions/rulings.py` collects by a rule fixed before the first run (`cbp-rulings-v1`):
  - **Scope:** the NY collection; headings 8443, 8471, 8473, 8504, 8517, 8528 and 8544 (electronics around the existing tree); rulings dated 2022-01-01 to 2026-09-30 (HS 2022 in force, with a fixed end so that re-runs agree).
  - **Eligibility:** category Classification; not revoked, modified or operationally revoked; exactly one 10-digit code outside Chapters 98 and 99, in that heading and printed in the text.
  - **Order and quota:** newest first (date, then ruling number), at most 14 per heading.
  - **Description:** the ruling's own sentences after the salutation, skipping procedural sentences (letter, request, behalf, corrections, returned samples), up to the first sentence with a classification cue (HTSUS, heading, classif, Note, GRI, Explanatory, tariff, rate of duty, provides for, you suggest). Whitespace is collapsed; nothing else is changed.
  - **Skips (counted, never edited):**
    - a code leak in the description or subject: any dotted code, or the ruling's own heading as a whole word, or its 6-, 8- or 10-digit code without dots;
    - an e-mail, URL, phone number or Mr./Ms./Mrs./Dr.;
    - the addressee's surname from the salutation;
    - 4 or more distinct glued words (garbled PDF text);
    - fewer than 80 or more than 2000 characters;
    - a ruling that a later correction replaces.
  - **Records:** each holds ruling, date, code, subject, description, `source_url` = `https://rulings.cbp.gov/ruling/<n>`, and the SHA-256 of the full text. Names, addresses and full texts are never stored. Company and brand names inside product descriptions are kept: they are product facts in public records.
  - **Client:** one request at a time, a 1 s pause, a cap of 400 requests, a 30 s timeout, no retries, a project User-Agent without personal data. An error writes nothing. Output is sorted and byte-stable.
  - **Check and hand check:** `check` re-applies every record rule offline, with a count of 50-100. `sample` picks the hand-check rulings with `random.Random(42)` over the sorted set, so they cannot be chosen by hand. Only Chetan fills in the CSV.
- **Rejected:**
  - hand collection (slow, typo-prone, and it would block M09.2-M11);
  - search by the bare heading (it misses coded rulings);
  - descriptions written or paraphrased by a model (they could leak the answer and are not the ruling's words);
  - editing out leaks or names (skip instead);
  - a broad set across many chapters (M09.2 would need a much larger tree);
  - an open end date (a re-run would change the set).
- **Consequences:** 83 rulings, 96 requests, about 2.5 minutes. Two runs give byte-identical files. 0 dropped for code leaks: the stop cues end every excerpt before the classification text. Heading counts are uneven: 8443 has only 5 qualifying rulings, 8528 has 10 and 8473 has 12. Some kept descriptions keep CROSS conversion faults below the garble threshold, such as "aspart numbers". Brand names stay, so keyword baselines can match brands. The set reflects CROSS on 2026-10-16; a later revocation changes a re-run, which the stored text hash and `make rulings` twice will show. M09.2 must hold every code in the tree.


## ADR-020 - HTS subtree: official text from the public USITC API, built by code, with dated changes
- **Status:** accepted (2026-10-17)
- **Context:** M09.2 needs every code of the 83 CBP rulings (36 distinct 10-digit codes in headings 8443, 8471, 8473, 8504, 8517, 8528, 8544) to exist in the tariff tree, and the legal notes the tree search needs. The starter tree was hand-abridged and had about 20 nodes. The public USITC HTS REST API (`hts.usitc.gov/reststop`, no login) serves the current edition as JSON, and the notes of Section XVI and Chapters 84 and 85 as HTML. 35 of the 36 codes are in the current edition (2026 Revision 21). 8504.40.9570 ("Inverters", 4 rulings from 2025) is not: 2026 Revision 11 (in force from 2026-07-01) split it into 8504.40.9571 to 9579. The archived Chapter 85 PDFs show 9570 in 2025 Revision 32 and in 2026 Revisions 5, 8, 9 and 10 and the split in Revision 11. The `release` parameter of `exportList` is ignored by the server, and the usitc.gov archive pages answer 403, so the old edition cannot be fetched as JSON.
- **Decision:** `freight_exceptions/hts.py` has three commands.
  - **fetch** (`make hts-fetch`): 13 read-only requests, 1 s pause, cap of 40, 30 s timeout, no retries, a project User-Agent. It stores the description rows of the seven headings (number, indent, description; never the rate columns) and the notes HTML verbatim in `data/hts/usitc_snapshot.json`. It fails if the current release changes during the fetch. The notes are requested with `Accept: application/json, text/plain`, which makes the server answer in UTF-8 with the real quotation marks; with `*/*` it answers in ISO-8859-1 and replaces them with `?`.
  - **build** (`make hts`): snapshot + `data/hts/curation.json` -> `data/tariff_tree_subset.json`, byte-stable. Hierarchy comes from the row indents. Codes are in CBP form (`8471.50.0150`). Descriptions are verbatim with one trailing colon removed. Unnumbered rows become group nodes with the id `<parent>/<n>`; they are never leaves. The curation file holds the starter tree's keywords, notes and constraints (moved to the real codes, unchanged), the chapter titles (checked against the USITC titles) and the dated changes. No keyword is added for the rulings: tuning keywords on the test set would leak the answers into E2.
  - **check** (`make hts-check`): structure rules (valid unique codes, children inside their parent's number, leaves are 10-digit codes, known notes, ordered dates) and, for every ruling, that its code is a leaf and every node on its path is in force on the ruling date.
- **Dated changes:** a node has optional `valid_from` and `valid_to` (inclusive). A change record in the curation file names the release, the effective date and the evidence (the release name, the PDF URL and its SHA-256). `removed` re-creates a code that the snapshot edition lacks, with `valid_to` = the day before; `added` marks a group and its subtree with `valid_from`. `search(..., as_of=date)` skips nodes not in force and lists them in `rejected`; the workflow passes the entry date. The one change is 2026 Revision 11 for 8504.40.9570.
- **Legal notes:** each numbered note is stored under an id (`XVI-2`, `84-5`, `84-S1` subheading, `85-US3` additional U.S., `85-ST10` statistical), and linked to the topmost nodes whose heading, subheading or code its text names (a range such as "8501 to 8504" counts every heading in it). Chapter nodes carry all notes of their chapter and of the section. The links are a retrieval aid for M11, not a legal reading. The tree search does not use the notes yet.
- **Rejected:**
  - typing the nodes by hand (slow, typo-prone, and the codes must match the official ones exactly);
  - the full PDF or the full 20 MB schedule (the test set needs seven headings);
  - keeping the current edition only (it would fail the gate for 4 rulings that were correct on their dates);
  - dropping the 4 rulings with 9570 (the set is fixed by the rule in ADR-019, and an unfavourable code is no reason to change it);
  - keywords written after reading the rulings;
  - ISO-8859-1 notes (they replace the quotation marks with `?`).
- **Consequences:** 405 nodes (253 leaves, 89 groups) and 77 notes. The tree holds the 2026-10-09 edition plus the one dated change, so a ruling code that an earlier edition had and Revision 21 lacks needs a new change record; `make hts-check` fails loudly then. The snapshot is the official text on 2026-10-17 and is committed (about 130 KB). A newer edition means a new fetch and a diff of the tree. The change record is verified by PDF text from hts.usitc.gov, not by a machine-readable archive.


## ADR-023 - Latest approval decision by time, origin-specific duty rows win, hand-check sample fixed by its file
- **Status:** accepted (2026-10-22)
- **Context:** The 17 Oct review found that `execute` accepted any approval row as an approval, so a later reject did not revoke an approve, that an unknown decision word was stored, and that the first write could happen before a later action's payload hash was checked (B4, B5). Floats could enter money through `json.loads` (B16, rule 1). An all-origins additional-duty row overlapping an origin-specific row of the same programme was added on top of it. The rulings hand-check sample was redrawn from the whole set, so adding a ruling would change which 10 had been checked (B25).
- **Decision:**
  - **Approvals:** only `approve` and `reject` are accepted. Each approval carries `decided_at` (timezone-aware) and an `id`. For each action the latest decision by `(decided_at, id)`, not by list order, decides; a reject after an approve revokes it. `execute` checks the payload hash of every approved action before the state moves to EXECUTING and before any write, so one bad hash means zero writes.
  - **Money:** `RateTable.load` and `load_scenario` parse JSON with `parse_float=Decimal`.
  - **Additional duties:** the key must be `addl:<programme>:<hts prefix>`, else `RateNotFound`. Within a programme a row for the origin beats an all-origins row; two rows of the same programme and specificity that overlap on the date raise `RateNotFound`. The database path builds the same `RateTable`, so file and database stay equivalent.
  - **Hand check:** the sample is the ten ids in the hand-check CSV itself, each checked to exist in the set; `sample` is used only to draw it the first time.
  - **Golden scenario:** now `scenario_zxou8849202` with ZX-prefixed codes and an "Example" consignee; no real carrier or company name.
- **Rejected:** taking the list order as time (a replay or an import can reorder rows); ignoring unknown decisions silently; adding every matching additional-duty row (double charges); redrawing the sample (it would invalidate a hand check already done).
- **Consequences:** `Approval` has two new fields with defaults. The API already allows one decision per action, so its behaviour is unchanged. The M06 generator hash and every committed result are unchanged.

## ADR-022 - A dead backend aborts the run; run config and the E1 report bind to the tuned run
- **Status:** accepted (2026-10-21); amends ADR-017 and ADR-018
- **Context:** The 17 Oct review found that a refused connection or an HTTP 5xx was written as an ordinary page error (an outage would fill a run with error pages), that `run_config.json` left out settings that change the output, that E1 did not check image size and box mode page by page, and that the report did not tie the candidate to the model the size was tuned on.
- **Decision:**
  - **Outage:** `http_transport` raises `BackendUnavailable` for a connection failure and for HTTP 5xx. The backends re-raise it. `extract.run` writes no file for that page, and the CLI exits 3 with the page name and the count of pages written. Timeouts, HTTP 4xx, cut output and schema failures stay counted page errors (ADR-018).
  - **Run config:** each backend reports `run_config()`: model, `num_ctx`, empty-think prefill, seed, timeout and backend version (Ollama `/api/version`, `tesseract --version`). It is stored as `backend_config` and compared on `--resume`. Run folders written before this change lack the key and are not resumed.
  - **E1 consistency:** `max_side` and `image_size_sent` must be equal on every page of a run, and `max_side` must equal the run config. `bbox_mode` must be equal on every valid page (error pages carry none).
  - **E1 report:** it also needs `--sweep-runs` and refuses unless the candidate backend is the sweep's `tuned_backend` and its model digest equals the digest of the sweep run at the chosen size.
  - **Folders:** a run into a folder that already has page files or `run.json` is refused unless `--resume` or `--fresh` is given (exit 2). `--fresh` deletes `bundle_*/*.json` and `run.json` there and prints the count. No Makefile target passes `--fresh`.
  - **Cost:** `api_cost_usd` comes from the backend: "0" for local backends, with its basis stated, and "n/a" for any other backend, because no price table exists and no price is invented.
- **Rejected:** retrying after an outage (rule 5 and ADR-018); deleting old pages silently on a non-resume run (it can destroy hours of work); changing the committed results to add the new fields.
- **Consequences:** The committed E1 run passes every new check and reproduces `results/m08_e1.json` apart from the new `api_cost_basis` key, which is not written into the committed file. `make extract-trial` now refuses to rerun into a folder with pages: use `--fresh` by hand or a new `--out`.

## ADR-021 - Delay cause is established from evidence by deterministic code, separate from money and liability
- **Status:** accepted (2026-10-20)
- **Context:** Demurrage accrues after free time, but the container may have been blocked by a customs or freight hold, a missing appointment or a terminal-side problem. A time gap between customs release and gate-out looks like a cause but is not one. Settlement today ignores container pickup in the workflow (review item B22), and no code analyses why a container stayed.
- **Decision:** Step M13.3 builds the delay-cause analysis as deterministic code with no AI and no money.
  - One timeline per container from typed events, each with source system and message id or document/page/box, event time with time zone, received time, and status confirmed / reported / missing.
  - For each day after free time, the blockers the evidence shows, with evidence references.
  - A verdict per period: confirmed blocker `<type>`, multiple blockers, evidence conflicting, or **cause not established (the default)**.
  - Alternative causes are listed with the evidence that would confirm or rule them out.
  - It never names a party liable and never changes an amount. The proposal shows it as its own section. The M14.1 case summary takes the cause only from this analysis.
- **Rejected:**
  - inferring the cause from the time gap (a gap proves nothing about why);
  - LLM attribution of cause (not reproducible, and document text could steer it);
  - changing the 200-bundle generator to carry events (the scenarios need hand-built fixtures with known answers; the generator's hash and the M06 results must stay fixed).
- **Consequences:** M13.1 terminal tools must return holds, availability, appointment history and gate transactions with event time, time zone, source system and source id. M13.3 depends on fix B22. Tests use 6 to 8 hand-built scenario fixtures. Liability stays with a human. Real event sources (M23) map only actual events to confirmed.

## ADR-024 - Retrieval baselines: keyword tree search and flat BM25, fixed before the first run
- **Status:** accepted (2026-10-22)
- **Context:** M10.1 needs top-1 and top-3 accuracy for a keyword and a BM25 baseline on the 83 CBP rulings, as the baselines for E2 (M11.2). The tree has 253 leaves, and many are called "Other", so the text of a leaf alone says little. The curated keywords were written before the rulings were read (ADR-020), so they may be used in the documents without leaking answers.
- **Decision:** `freight_exceptions/retrieval.py`, rule `retrieval-baselines-v1`. The query is the ruling's `description` only. Both methods rank only leaves in force on the ruling date and return at most 10.
  - **keyword:** the existing `tariff_tree.search` with `KeywordNavigator`, beam 2, `as_of` = ruling date; the ranked leaves are its candidates.
  - **bm25:** one flat document per leaf: the descriptions and curated keywords of every node on its path below the root. No codes, no legal notes. Okapi BM25 with k1 = 1.2, b = 0.75 and idf = ln(1 + (N - df + 0.5) / (df + 0.5)); each distinct query term counts once; ties broken by code; leaves with score 0 are not returned. Same term normalisation as the keyword method (`tariff_tree.terms`). Standard library only.
  - **Scoring:** top-1 and top-3 at 10 digits (exact code) and at 6 digits (first k distinct `dddd.dd` groups of the ranked list). Reported over all rulings and over the reachable ones (code is a leaf in force on the ruling date), with the unreachable ids listed. Per heading, with a note for headings with fewer than 10 rulings (8443 has 5; D24). Model tokens per query: 0.
  - Nothing is tuned, so there is no dev/test split; the parameters above are the defaults and stay fixed.
- **Rejected:** tuning k1, b or the keywords on the rulings (answer leakage into E2); adding the ruling subject to the query (it often names the class); path text without ancestors (a leaf "Other" would be unfindable); including legal notes (they are for the navigator, M11); a new library for BM25.
- **Consequences:** Both baselines are weak on this set (see `results/m10_baselines.md`), mostly because the descriptions are long product texts and the leaf descriptions are short. M10.2 adds the vector baseline to the same table and the same scoring; M11.2 compares all four.

## ADR-025 - Vector baseline: nomic-embed-text through modelio, vectors stored in pgvector, fixed before the first run
- **Status:** accepted (2026-10-22)
- **Context:** M10.2 adds a vector baseline to the M10.1 table (ADR-024) with the same scoring. Rule 15: every model call goes through `modelio.py`. No paid API. Tests and CI have neither Ollama nor a GPU. Reruns must give the same bytes without hiding differences.
- **Decision:**
  - **Model:** `nomic-embed-text:latest` in Ollama 0.40.5, digest `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` (137M parameters, F16, 768 dimensions, context 2048, Apache-2.0). Chosen for its small size, open licence and good quality on short English retrieval. Env: `EMBED_BACKEND=ollama`, `OLLAMA_EMBED_MODEL`, `EMBED_TIMEOUT_S`.
  - **Task prefixes:** the model needs them. They live in `prompts/embed_tariff/v1.json`: `search_document: ` before every leaf text and `search_query: ` before every ruling description. The prompt version and the file's sha256 go into the results.
  - **Texts:** leaf = the descriptions of its path below the root joined by ` > `, then `. Keywords: ` and the curated keywords of the path, if any. These are the same nodes and words as the BM25 documents, as readable text, with no codes and no legal notes. Query = the ruling's `description` only.
  - **Calls:** `POST /api/embed`, one text per request (vectors do not depend on batching), `truncate: false` (a long text is an error and is never cut), no retries. Each answer is validated: one vector, the expected dimension, all values finite.
  - **Storage:** migration 0005 adds `CREATE EXTENSION IF NOT EXISTS vector` (until now no migration created it) and the tables `leaf_embeddings` (PK `code, model_digest`) and `query_embeddings` (PK `ruling, model_digest`), with `model`, `dim`, `text_sha256` and `vector(768)`. Each vector is stored once per digest.
  - **Stability check:** every run re-embeds every text and compares it with the stored vector. If any vector differs, or a text changed (`text_sha256`), the run stops with exit 4, reports the count, the first ids and the largest difference, and writes no results. Nothing is rounded or overwritten.
  - **Ranking:** in SQL, `ORDER BY embedding <=> query, code LIMIT 10` (cosine distance, ties broken by code), over the leaves in force on the ruling date. Exact scan with no ANN index (253 rows; an approximate index could change the order).
  - **Results:** `make baselines` stays keyword and BM25 only, with no model call. It keeps the vector part of an existing results file unchanged. `make baselines-vector` runs the vector baseline (needs the DB and Ollama) and writes all three. The keyword and BM25 rows stay byte-identical. Tests use only a fake embedder.
  - **ORM type:** a small `Vector` `UserDefinedType` in `orm.py`, registered for reflection. `pgvector-python` was rejected because its SQLAlchemy type needs numpy, a new dependency for one column type.
  - Nothing is tuned on the rulings: prefixes, texts and distance are fixed above.
- **Rejected:** rounding vectors or scores to hide run-to-run noise; a paid embedding API; tuning prefixes or leaf texts on the rulings (answer leakage into E2); hybrid search (M11); an ANN index; batch embedding.
- **Consequences:** A model update changes the digest, which gives new rows and new results, never a silent mix. The vector rows need a local run, so CI checks the code and the keyword and BM25 rows, while the vector rows are checked by two identical local runs (PROGRESS.md).
