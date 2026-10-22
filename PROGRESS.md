# PROGRESS

Plan: `docs/plan.md`. Newest log entry on top. Claude Code updates Current position, the status board (Built), the Numbers ledger and the Learning backlog after every step. Chetan ticks Learned (optional; it never blocks building).

## Current position
- **Phase:** 2 - Research prototype
- **Current step:** M11.1 - LLM navigator (M10.2 Built 2026-10-22). R2 done; M11.1 next
- **Next step:** M11.2 - E2 run (Gate 2)
- Plan change 2026-10-20: M13.3 added (ADR-021)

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
| M11.1 | LLM navigator | [ ] |  | [ ] |  |
| M11.2 | E2 run (Gate 2) | [ ] |  | [ ] |  |
| M12.1 | GEPA E8 (stretch) | [ ] |  | [ ] |  |
| M13.1 | TMS and terminal MCP | [ ] |  | [ ] |  |
| M13.2 | Broker MCP with risk labels | [ ] |  | [ ] |  |
| M13.3 | Container timeline and delay-cause analysis | [ ] |  | [ ] |  |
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
| Gate 1 | Slice reproducible; settlement math fully tested; evidence on every finding; case runs end to end through the API on Postgres in CI | met locally and in a CI replay (test_end_to_end_mscu8849201_resolves on Postgres); GitHub CI run follows the push | 2026-10-16 |
| Gate 2 | Each AI part beats its baseline or is dropped; E1 and E2 in results/ | not yet (E1 done: candidate beats baseline; E2 pending) | |
| Gate 3 | 0 duplicate writes under crashes; 0 unauthorised writes from injected documents; proposal < 5 min | not yet | |
| Gate 4 | Partner-measured savings | not yet | |

## Numbers ledger

| Metric | Value | Step | Date | Source file |
| --- | --- | --- | --- | --- |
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
- M04.2: hash chains (prev hash, entry hash, genesis), tamper evidence vs tamper prevention, append-only tables, triggers (statement vs row level, BEFORE, TRUNCATE), plpgsql RAISE EXCEPTION, advisory locks (pg_advisory_xact_lock), race conditions on "read last then insert", UNIQUE as a fork guard, canonical JSON, timezone-aware timestamps, ORM identity map vs fresh reads, OVERRIDING SYSTEM VALUE, mutation checks
- M04.1: ORM vs Core, declarative models (Mapped, mapped_column), Session, flush vs commit, savepoints (join_transaction_mode), repository pattern, metadata vs schema drift (compare_metadata), exclusion constraints with expressions (coalesce), NULL vs IS NOT DISTINCT FROM, parse_float=Decimal, equivalence (differential) testing, mutation checks, CI service containers and healthchecks
- M03.2: Alembic (revision, upgrade/downgrade), primary, foreign and unique keys, CHECK constraints, identity columns (GENERATED ALWAYS), NUMERIC vs float, jsonb and jsonb_path, reserved words and quoting, EXCLUDE USING gist (btree_gist), inclusive date ranges, idempotency key, transaction rollback in tests
- M03.1: Docker image vs container vs volume, Docker Compose, healthchecks (`pg_isready`), environment variables and `.env` files, port binding to 127.0.0.1, pgvector, never committing secrets
- M02.2: test coverage (line vs branch), pytest-cov, coverage gate (`--fail-under`), boundary-value tests, hand-computed expected values, leap years, half-up rounding
- M02.1: src layout, editable install, build backend (hatchling), pytest (fixtures, conftest.py, parametrize, pytest.raises), import modes
- M01.2: pre-commit hooks, ruff (lint vs format), GitHub Actions (workflow, job, step, runner), CI, `uv sync --locked`, shell script basics (`set -euo pipefail`, `read`)
- M01.1: uv, pyproject.toml, virtual environments (.venv), lock files (uv.lock), .python-version, unittest discovery and why tests/ needs __init__.py

## Log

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

## M08.2 - E1 evaluation (gate met, 2026-10-17)
**Phase / milestone:** Phase 2 / M08 Extraction, experiment E1
**Goal:** Compare qwen3-vl:4b with the Tesseract baseline on held-out bundles 101-200
**Gate:** E1 table on 50 pages in `results/` - MET (evidence: `make e1-test` wrote `results/m08_e1.{md,json}` for 494 pages, 2570 fields, 0 page errors; `grep -rliE 'connection|http 5[0-9]{2}' data/extracted/e1-test/ollama | wc -l` -> 0. qwen3-vl:4b full size vs tesseract 5.3.4: normalised accuracy 0.987 vs 0.882, raw 0.966 vs 0.855, normalised F1 0.987 vs 0.915, box hit rate 0.958 vs 0.908, median IoU 0.722 vs 0.739, 33.87 vs 0.278 s/page, API cost 0; heavy noise 0.975 vs 0.666. Full table: `results/m08_e1.md`)
**Files:** results/m08_e1.md, results/m08_e1.json (committed by accident inside bdffc2f, the M09.2 commit; history not rewritten)
**Concepts used:** held-out split, exact match, F1, IoU hit rate, confidence routing
**Decisions:** none new (ADR-018 protocol applied unchanged)
**How to run:** `make e1-report` (re-reads data/extracted/e1-test)
**Tests:** added 0, total passing 1341
**Numbers:** see the ledger (M08.2 rows)
**Problems and fixes:** the candidate's own confidence never falls below 0.95, so it routes 0.000 of fields to review at every threshold and its 33 wrong fields would be accepted (baseline: 0.226 at 0.9). Routing needs another signal (for example disagreement with Tesseract, or reconciliation checks) before M16.
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M10.1 - Keyword and BM25

## M09.2 - HTS subtree expansion (2026-10-17)
**Phase / milestone:** Phase 2 / M09 Tariff test set
**Goal:** Expand the curated HTS subtree and legal notes so that it covers the 83 CBP rulings
**Gate:** Every ruling's code exists in the tree - MET (evidence, 2026-10-17: `make hts-fetch` -> `release 2026HTSRev21 (Revision 21 (2026)), in force from 2026-10-09`, `rows per heading: 8443 65, 8471 45, 8473 21, 8504 81, 8517 22, 8528 135, 8544 32`, `13 requests`, snapshot sha256 `9482be3a…`; `make hts` -> sha256 `52b293d6…`; `make hts-check` -> `rulings: 83`, `codes in the tree: 36/36`, `in force on the ruling date: 83/83`, `tree: OK`, exit 0. Before the change record, 35 of 36 codes were found: 8504.40.9570 ("Inverters", 4 rulings dated 2025-06-02 to 2025-10-06) is not in 2026 Rev 21. USITC's Chapter 85 PDFs show it in 2025 Rev 32 and 2026 Basic, Rev 5, 8, 9 and 10 (sha256 of Rev 10 `dc9095e3…`) and the split into 9571 to 9579 in 2026 Rev 11 (from 2026-07-01, sha256 `6963bf2a…`). The tree keeps 9570 with `valid_to` 2026-06-30 and marks the new group and its codes `valid_from` 2026-07-01. Three builds (`make hts` twice to temp files, and the committed file) are byte-identical, `cmp` -> `IDENTICAL_3_WAYS`. Tests: `REQUIRE_DB=1 uv run --env-file .env pytest -q --cov` -> `1341 passed`; coverage hts.py 95%, tariff_tree.py 99%, settlement+rates `TOTAL 147 0 40 0 100%` exit 0; `ruff check .` -> `All checks passed!`, `ruff format --check .` -> `66 files already formatted`. The starter's server and laptop classification tests, the M06 committed results and the synthetic tree-search test still pass on the new tree. Mutation checks: 14 mutants, all caught:

| Mutant | Result |
| --- | --- |
| notes linked to every node under a named heading (topmost rule dropped) | 1 test fails |
| notes linked by one name per note, not per name | error (exception) |
| `valid_to` = effective day, not the day before | 1 fails |
| added group's subtree not marked `valid_from` | 1 fails |
| dates ignored in `check` | 1 fails |
| non-leaf ruling code allowed | 1 fails |
| rate columns kept in the snapshot | 1 fails |
| no pause between USITC requests | 1 fails |
| no release-change guard in `fetch` | 1 fails |
| child-inside-parent number rule dropped | 1 fails |
| `in_force` lower bound exclusive | 1 fails |
| `search` ignores `as_of` | 1 fails |
| workflow does not pass the entry date | 1 fails |
| group ids not numbered | 1 fails |

**Files:**
- src/freight_exceptions/hts.py: polite read-only USITC client, `fetch`, notes parser, `build` (hierarchy, groups, curation, dated changes, note links), `tree_errors`, `check`, CLI
- tests/test_hts.py: 62 tests: 57 offline with synthetic USITC answers, 5 on the committed data and the gate
- data/hts/usitc_snapshot.json: official text of 7 headings and the notes of Section XVI and Chapters 84 and 85 (no rates)
- data/hts/curation.json: the starter tree's keywords, notes and constraints on the real codes, chapter titles, the 2026 Rev 11 change record with evidence
- data/tariff_tree_subset.json: regenerated by `make hts` (405 nodes, 77 legal notes)
- src/freight_exceptions/tariff_tree.py: nodes carry `valid_from`, `valid_to` and `legal_notes`; `search(..., as_of=)`; `load_legal_notes`
- src/freight_exceptions/workflow.py: the tree search uses the entry date
- tests/test_workflow.py: +1 test (a code that ended before the entry date is not offered)
- Makefile: hts-fetch, hts, hts-check (new targets only)
- README.md
- docs/decisions/ADRs.md: ADR-020

**Concepts used:** HTS hierarchy, group rows, edition/revision, effective-dated nodes, legal notes, content negotiation, HTML parsing, generated data, mutation checks
**Decisions:**
- **Source:** official text from the public USITC REST API - exact codes and descriptions, no typing errors - hand-typed nodes rejected.
- **Old edition:** a dated change record with PDF evidence for 8504.40.9570 - the 4 rulings were correct on their dates and the set is fixed by ADR-019 - dropping them, or a current-edition-only tree, rejected.
- **Keywords:** only the starter's, none added - keywords tuned on the rulings would leak answers into E2.
- **Encoding:** notes requested with `Accept: application/json, text/plain` (UTF-8, real quotation marks) - `*/*` gives ISO-8859-1 with `?` in their place.
- **Notes:** each note is linked to the topmost nodes it names, per name - a retrieval aid for M11, not a legal reading.

All of these are recorded in ADR-020.
**How to run:**
1. `make hts-fetch` (network, 13 requests at 1 request/s; only when the edition changes)
2. `make hts`
3. `make hts-check` (exit 0 when all 83 ruling codes are leaves in force on their dates)
4. Run the tests: `uv run pytest -v tests/test_hts.py`

**Tests:** added 63 (62 hts, 1 workflow), total passing 1341
**Numbers:** 36/36 ruling codes in the tree; 83/83 in force on their dates; 405 nodes (253 leaves, 89 groups); 77 legal notes; 13 requests; 1 dated change; 3 identical builds - in the ledger
**Problems and fixes:**
- The `release` parameter of USITC `exportList` is ignored (an archived edition returned the current rows), and usitc.gov archive pages answer 403, so the old edition is known only from the archived Chapter 85 PDFs (text extracted with pypdf outside the repo). The change record is a manual entry with its evidence.
- The first fetch failed: the same notes URL gave 19 147 ASCII bytes with `curl` and 19 155 UTF-8 bytes from the client, depending on the Accept header. The client now decodes strict UTF-8 and the header is fixed in the code.
- A note naming "heading 8471" hid its "subheading 8471.41" link, because the topmost test ran over the whole note. It now runs per named number.
- `results/m08_e1.json` and `results/m08_e1.md` are untracked and were not made in this step. `./scripts/commit.sh` runs `git add -A`, so it would add them to the M09.2 commit; add or move them first if that is not wanted.
- The legal notes are stored, not used yet: the tree search still scores by description and keywords.
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M10.1 - Keyword and BM25

## M09.1 - CBP rulings test set (2026-10-17)
**Goal:** (Phase 2 / M09) 50 to 100 public CBP rulings in JSONL (description, correct code, source link) as answer keys for E2
**Gate:** Every ruling has a source link; you checked 10 by hand - MET (evidence 2026-10-17: `make rulings-check` -> `rulings: 83`, `with source link: 83/83`, `per heading: 8443 5, 8471 14, 8473 12, 8504 14, 8517 14, 8528 10, 8544 14`, `data: OK`, `hand check: 10/10 filled, complete`, exit 0; `make rulings` twice -> identical sha256 `cae9fdb8…` for the JSONL, `IDENTICAL_JSONL`, `IDENTICAL_REPORT`; 96 requests, 0 dropped for code leaks; 9 records compared with raw CROSS texts, all verbatim; 8 mutants all caught; `REQUIRE_DB=1 uv run --env-file .env pytest -q --cov` -> `1278 passed`, rulings.py 94%)
**Files:** `src/freight_exceptions/rulings.py`, `tests/test_rulings.py` (74 tests), `data/rulings/cbp_v1.jsonl`, `cbp_v1_collect.json`, `cbp_v1_hand_check.csv`, Makefile (rulings, rulings-sample, rulings-check); full original entry with the mutant table in commit 1f1f7e6; run `make rulings`, `make rulings-sample`, fill in the CSV by hand, `make rulings-check`, `uv run pytest -v tests/test_rulings.py`
**Decisions:** collect by code from the public CROSS API (hand collection rejected); electronics headings only; description = the ruling's own sentences up to the first classification cue; leaks and names cause a skip, never an edit; hand-check sample seeded `random.Random(42)` (see ADR-019, ADR-023)
**Tests:** added 74, total passing 1278
**Numbers:** 83 rulings, 83/83 source links, 176 candidates, 89 fetched, skips: too long 5, superseded 1, garbled 1; hand check 10/10 (Chetan, 2026-10-17)
**Problems and fixes:** CROSS term `8443` needed `8443*`; correction notices, initials and a garbled PDF text (N361336) got new skip rules; 8443 has only 5 qualifying rulings
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M09.2 - HTS subtree expansion

## M08.2 - E1 evaluation (2026-10-16)
**Phase / milestone:** Phase 2 / M08 Extraction, experiment E1
**Goal:** Compare qwen3-vl:4b with the Tesseract baseline on held-out bundles 101-200, scored against the printed values (boxes.json)
**Gate:** E1 table on 50 pages in `results/` - NOT MET, PENDING `make e1-test` (no page of bundles 101-200 extracted yet; results/m08_e1.* and ledger rows follow the complete run). Evidence so far: `make e1-report` -> `error: no run_config.json in data/extracted/e1-test/tesseract`, exit 2; `extract --split test --bundles 1-5` -> `error: the test split is bundles 101-200`, exit 2. Dev tuning only, not a result: `make e1-sweep` on bundles 6,7,9,10,12,16 (30 pages, 156 fields, 0 page errors) -> `**Chosen max side for ollama: 0**`, since at 1280 the box hit rate was 0.917, below the floor of 0.929 (0.949 full - 0.020). s/page: full 33.946, 1280 21.492, 1024 19.697, 768 20.305. A re-score was byte-identical (json sha256 2df1ca90…). Preflight: `ok: max side 0 matches`; 1280 -> refused. Live Ctrl+C on dev bundle 11: `timeout -s INT 50` -> `stopped: 1 pages written ...`; re-run -> `resumed: 1 pages already written, 4 new`, 5/5 valid; `--max-side 1024` on the same folder -> `another configuration (max_side)`, exit 2. Tests: `REQUIRE_DB=1 uv run --env-file .env pytest -q` -> `1204 passed`; ruff `All checks passed!`, `61 files already formatted`; coverage e1.py 90%, extract.py 96%, settlement+rates 100%. Mutation checks: 15 mutants, 14 caught: container rule removed 5 fail; resume skip removed 3; no completeness check 1; uncaught Ctrl+C interrupts pytest, rc 2. One survivor: the `valid` guard in field_rows, which is equivalent because error pages carry no fields.
**Files:** src/freight_exceptions/e1.py - normalisation, per-field scoring, breakdowns, F1, routing, paired counts, size sweep and rule, preflight, report guards, CLI; src/freight_exceptions/extract.py - `--split test`, `--max-side` with box mapping, `--resume`, atomic writes, run_config check, Ctrl+C exit 130; tests/test_e1.py - 38 tests; tests/test_extract.py - +15 tests; Makefile - e1-sweep, e1-test, e1-report, E1_MAX_SIDE=0; results/m08_e1_size_sweep.{json,md} - dev-only size sweep; README.md; docs/decisions/ADRs.md - ADR-018
**Concepts used:** held-out split, exact match, normalisation, IoU hit rate, pre-registered rule, resumable run, atomic write, SIGINT
**Decisions:** VLM at full size by the rule fixed before the sweep - 1280 lost box hits - faster smaller sizes rejected; resume skips error pages - no retries - retry on resume rejected; report only from a complete 101-200 run with one digest and prompt - partial or mixed runs rejected; names keep their case in normalisation - case-folding would hide consignee format differences (ADR-018)
**How to run:** in a separate terminal: `make e1-test` (OCR ~3 min, then VLM ~494 x 34 s ≈ 4.7 h; Ctrl+C stops, the same command resumes; ends with `make e1-report`) ; `make e1-report` ; `make e1-sweep` (dev; already done, resumes instantly) ; `uv run pytest -v tests/test_e1.py tests/test_extract.py`
**Tests:** added 53 (38 e1, 15 extract), total passing 1204
**Numbers:** none in the ledger yet - E1 rows are added from results/m08_e1.{json,md} after the complete test run
**Problems and fixes:** smaller images were not proportionally faster (768 px 20.3 s vs 1024 px 19.7 s) - output generation dominates below 1280; the page resumed after Ctrl+C took 4.6 s (Ollama prompt cache of the interrupted request) - noted in ADR-018; the full suite took 337 s while the sweep used the machine, 241 s after
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** finish M08.2 after `make e1-test` (read results/m08_e1.*, ledger rows, tick Built), then M09.1 - CBP rulings test set

## M08.1 - VLM extraction (2026-10-16)
**Phase / milestone:** Phase 2 / M08 Extraction, experiment E1
**Goal:** One model interface and a local VLM returning the field schema with page, box and confidence
**Gate:** Runs on 5 pages and its output validates against the schema - MET (evidence: `make extract-trial` on bundles 1-5 -> `"pages": 25, "pages_valid": 25, "pages_error": 0, "thinking_leaked": 0`, model `qwen3-vl:4b` digest `1343d82e…f683`, prompt `extract_page/v1` sha `a7789c62…`; `REQUIRE_DB=1 uv run --env-file .env pytest -q` -> `1151 passed`; ruff `All checks passed!`)
**Files:** src/freight_exceptions/modelio.py - the one model interface: Ollama, Tesseract+rules, Anthropic (off), fake; src/freight_exceptions/extract.py - per-document schema, money to Decimal, bbox mapping, CLI with 1-100 guard; src/freight_exceptions/bbox_calibrate.py - IoU per coordinate hypothesis; prompts/extract_page/v1.md - versioned prompt; tests/test_modelio.py, tests/test_extract.py, tests/test_bbox_calibrate.py - 56 tests, no Ollama needed; results/m08_bbox_calibration.{md,json}; Makefile - extract-trial, extract-trial-ocr, bbox-calibrate; .env.example, .gitignore; docs/decisions/ADRs.md - ADR-017
**Concepts used:** VLM, constrained decoding, thinking models, IoU, OCR baseline, timeouts without retries
**Decisions:** Ollama HTTP API with `think:false` plus an empty-think prefill - the tag ignores think:false and thought until the context was full - CLI rejected; num_ctx 4096 - 8192 spilled 13% to CPU; BBOX_MODE=norm1000 by measurement (hit 0.946 vs 0.000 for pixels); score against printed values (boxes.json), not ground_truth fields (ADR-017)
**How to run:** `make extract-trial` (bundles 1-5, ~13 min) ; `make bbox-calibrate` ; `make extract-trial-ocr` (needs `sudo apt install tesseract-ocr`) ; `uv run pytest -v tests/test_modelio.py tests/test_extract.py tests/test_bbox_calibrate.py`
**Tests:** added 56, total passing 1151
**Numbers:** 25/25 pages valid; 32.233 s/page mean; 126/130 values exact; box hit rate 0.946 (norm1000) - in the ledger
**Problems and fixes:** first call timed out at 120 s (thinking filled the context, no content) - empty-think prefill, `done_reason: length` now a page error; 4.5 s/page in a probe was the prompt cache - real ~32 s/page; Tesseract not installed (no sudo here) - backend unit-tested on canned TSV, live baseline run still pending
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M08.2 - E1 evaluation

## M07.1 - Rendered PDFs and PNGs (2026-10-16)
**Phase / milestone:** Phase 2 / M07 Rendered documents
**Goal:** Render the 200 synthetic bundles to PNG and PDF in 3 layouts with noise, with ground-truth boxes per field
**Gate:** 200 bundles rendered; 10 checked by eye, with boxes on the right text - MET (evidence: `find data/rendered/v1 -maxdepth 1 -type d -name 'bundle_*' | wc -l` -> `200`; PNG count (excluding _overlays) -> `989`; PDF count -> `989` (5 docs x 200 minus 11 HOUSE_BL_MISSING bundles); `make render` -> `e1b8fc19eb2393624c55041ca5749c22569a218a1f1c4661457b9b796092179c  data/rendered/v1 (seed=42, bundles=200, render-v1)`, `wrote 50 overlays`; `make render-check` -> same hash, `OK: matches data/rendered/v1.sha256`; `sha256sum data/rendered/v1/MANIFEST.sha256` -> `e1b8fc19...6092179c` = committed hash. Eye check of 10 overlays (green value boxes, magenta stamp boxes): bundle_0001 CI (B, none), 0002 entry (B, heavy), 0003 CI (C, heavy), 0004 HBL (B, light), 0005 PL (C, heavy), 0007 CI (C, heavy), 0007 HBL (C, heavy, 2.53 deg), 0009 CI (A, heavy), 0009 entry (A, light, -1 deg), 0010 entry (A, heavy, stamp over consignee) - every box on its value text. Tests: `REQUIRE_DB=1 uv run pytest -v --cov` -> `1095 passed`; tests/test_render.py 24 passed incl. test_same_seed_same_files_and_hash, test_hash_matches_committed, test_every_document_rendered_as_png_and_pdf, test_clean_box_contains_ink_and_ring_is_white, test_rotated_value_ink_lies_inside_boxes; coverage settlement+rates `TOTAL 147 0 40 0 100%` exit 0, render.py 99%; ruff `All checks passed!`, `50 files already formatted`. Mutation checks: rotation sign flipped -> 6 fail; box shrunk -> 9 fail; PAD 2 -> 12 (loose boxes) -> 3 fail)
**Files:** src/freight_exceptions/render.py - layouts, noise, ink boxes through rotation, PNG/PDF, boxes.json, manifest, overlays, CLI; tests/test_render.py - 24 tests; data/rendered/v1.sha256 - committed rendered-set hash; Makefile - `render`, `render-check`; .gitignore - data/rendered/v1/; pyproject.toml, uv.lock - pillow 12.3.0; README.md; docs/decisions/ADRs.md - ADR-015
**Concepts used:** bounding boxes, rotation envelope, raster PDF, blur and speckle noise, seeded rendering, overlays
**Decisions:** Pillow raster + image-only PDF - E1 must read pixels, not a text layer - reportlab text PDF rejected; box = ink extent + 2 px, rotated as a 4-corner envelope - textbbox rejected (side bearings, not tight); commit only the hash - ~200 MB reproducible from the seed - committing pages rejected (ADR-015)
**How to run:** `make data` ; `make render` (pages, boxes.json, 10 overlays in data/rendered/v1/_overlays/) ; `make render-check` ; `uv run pytest -v tests/test_render.py`
**Tests:** added 24, total passing 1095; settlement.py and rates.py coverage still 100%
**Numbers:** 200 bundles, 989 PNG, 989 PDF; layouts A 60 / B 70 / C 70; noise none 320 / light 384 / heavy 285; 468 stamped pages; 5545 field boxes; 10/10 overlays correct; rendered-set hash e1b8fc19...6092179c; tests passing 1095
**Problems and fixes:** first full render took 4 min (bicubic rotation on RGBA) - pages drawn and blurred in grayscale, then about 2 min. Boxes from textbbox were not ink-tight on the left (side bearing) - now measured from rendered ink. `make render-check` re-renders and removes _overlays/; `make render` writes them again. The hash depends on the Pillow version pinned in uv.lock
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M08.1 - VLM extraction

## M06.2 - Reconciliation scoring (2026-10-16)
**Phase / milestone:** Phase 2 / M06 Synthetic data v1
**Goal:** Score reconciliation (findings, D&D defects, missing documents) against ground truth: precision and recall per injected error type
**Gate:** Numbers written to `results/` and to the Numbers ledger - MET (evidence: `make data` -> `e3858a9b...a088950  data/synthetic/v1 (seed=42, count=200, synth-v1)`; `make score` -> 7 lines `precision 1.000 recall 1.000`, `overall precision 1.000 recall 1.000 f1 1.000`, `wrote results/m06_reconciliation.json and results/m06_reconciliation.md`; second `make score` -> same sha256 (`d4b8a0f6...` json, `0bf0e7b5...` md); table: 80 TP, 0 FP, 0 FN; controls CONSIGNEE_FORMAT 0/15, CONTAINER_SPACED 0/15; hint 12/12; ledger rows added. Tests: `REQUIRE_DB=1 uv run pytest -q --cov` -> `1071 passed`; tests/test_score.py 23 passed incl. test_metrics_hand_computed, test_flag_everything_scores_badly_on_controls, test_rule_based_reconciliation_is_perfect_on_v1, test_committed_results_match_fresh_run; coverage settlement+rates 100%, score.py 97%; ruff `All checks passed!`, `30 files already formatted`. Mutation checks: consignee normaliser removed -> precision 0.842, CONSIGNEE_FORMAT 15/15 false alarms, 3 tests fail; weight floor 50 -> 5000 kg -> WEIGHT_TRANSPOSED recall 0.000)
**Files:** src/freight_exceptions/score.py - labels, metrics, score_dataset, write_results, CLI; tests/test_score.py - 23 tests; results/m06_reconciliation.json, results/m06_reconciliation.md - committed results; Makefile - `score`; README.md; docs/decisions/ADRs.md - ADR-014
**Concepts used:** precision, recall, F1, TP/FP/FN, negative controls, flag-everything baseline, mutation checks
**Decisions:** score `workflow.investigate`, not `reconcile()` alone - covers D&D and WAITING_DOCS - reconcile-only rejected; FP counted over all bundles - a label on the wrong bundle is a false alarm; Decimal ratio strings, no timestamps - results byte-stable and committed - floats rejected; unknown D&D defect raises - never dropped silently (ADR-014)
**How to run:** `make data` ; `make score` ; `uv run pytest -v tests/test_score.py`
**Tests:** added 23, total passing 1071; settlement.py and rates.py coverage still 100%
**Numbers:** precision 1.000 / recall 1.000 per error type (7) and overall (F1 1.000); 0/30 control false alarms; transposition hint 12/12; flag-everything precision < 0.1; tests passing 1071
**Problems and fixes:** CLI printed `None` for an empty ratio under mutation - now `n/a`. Scores are perfect because rules and generator were written together; they become informative with extraction noise in M07/M08
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M07.1 - Rendered PDFs and PNGs

## M06.1 - Synthetic generator (2026-10-16)
**Phase / milestone:** Phase 2 / M06 Synthetic data v1
**Goal:** A seeded generator for 200 document bundles with ground truth, injected errors and negative controls
**Gate:** Running `make data` twice gives an identical hash - MET (evidence: `make data` -> `e3858a9ba6d66b1efe23101acd090da76342f3bd58d8c9e8324025ea1a088950  data/synthetic/v1 (seed=42, count=200, synth-v1)`, `sha256sum data/synthetic/v1/MANIFEST.sha256` -> `e3858a9b...a088950`; second `make data` -> same hash, same sha256sum; `make data-check` -> `OK: matches data/synthetic/v1.sha256`, exit 0; 2190 files. Tests: `REQUIRE_DB=1 uv run pytest -q --cov` -> `1048 passed`; tests/test_synth.py 30 passed incl. test_same_seed_same_files_and_hash (byte-identical), test_other_seed_other_hash, test_hash_matches_committed, test_200_bundles_60_40, test_every_error_type_at_least_10, test_clean_bundles_have_no_findings_or_defects, test_workflow_reaches_expected_state (no bundle escalates for a missing rate), test_tree_search_finds_true_code, test_generator_total_matches_settlement; coverage settlement+rates `TOTAL 147 0 40 0 100%` exit 0, synth.py 98%; ruff `All checks passed!`, `45 files already formatted`. Mutation checks: tier sum off by one fails 7 tests, negative control changing the name fails 3, unseeded RNG fails 4, free-time error not applied fails 3; dropping the 2 % filter on transpositions survives (the 50 kg floor already excludes every case in this data))
**Files:** src/freight_exceptions/synth.py - generator, plan, ground truth, manifest, CLI (`--seed --count --out --expect`); Makefile - `data`, `data-check`; data/synthetic/v1.sha256 - committed data-set hash; .gitignore - data/synthetic/v1/; tests/test_synth.py - 30 tests; README.md; docs/decisions/ADRs.md - ADR-013
**Concepts used:** seeds, ground truth, negative controls, error injection, manifest hash, ISO 6346, differential testing
**Decisions:** one RNG per bundle (`seed:i`) - adding a bundle never shifts the others - global RNG rejected; commit only the hash - 2190 files reproducible from the seed - committing the bundles rejected; HTS codes limited to the two with rates in data/rates.json - no invented rate; one error per bundle, round-robin - every type 11-12 times - random draw rejected (uneven counts) (ADR-013)
**How to run:** `make data` (twice; compare the printed hash) ; `make data-check` ; `uv run pytest -v tests/test_synth.py`
**Tests:** added 30, total passing 1048; settlement.py and rates.py coverage still 100%
**Numbers:** 200 bundles (120 clean, 80 with errors); 7 error types, 11-12 each; 30 negative controls; data-set hash e3858a9b...a088950; tests passing 1048
**Problems and fixes:** ruff B007 on an unused loop variable in the tests - renamed to `_`. Gross weights whose digits have no transposition beyond tolerance (e.g. 1111) are nudged up by 1 kg until one exists. Scoring of findings against ground truth is M06.2
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M06.2 - Reconciliation scoring

## M05.2 - Approve and execute endpoints (2026-10-16)
**Phase / milestone:** Phase 1 / M05 API
**Goal:** Drive MSCU8849201 from proposal to RESOLVED over HTTP, with approvals bound to the payload hash and idempotent execution
**Gate:** You can drive MSCU8849201 end to end in `/docs`; a repeated execute returns the same result with no second write. **Gate 1 check.** - MET (evidence: `REQUIRE_DB=1 uv run pytest -v --cov` -> `1018 passed`, 0 skipped; tests/test_api_execute.py 39 PASSED incl. test_end_to_end_mscu8849201_resolves (4 approvals, 4 executes, 4 repeats -> 4 tool writes, RESOLVED, audit verify (True, None)), test_repeat_execute_same_result_no_second_write, test_same_key_changed_payload_409, test_new_key_for_executed_action_409_no_write, test_timeout_after_apply_checks_status_one_write, test_execute_payload_changed_after_approval_409; coverage settlement+rates `TOTAL 147 0 40 0 100%` exit 0; ruff `All checks passed!`, `43 files already formatted`. Live (dev DB, `alembic current` `0004 (head)`, `--import-rates` -> `imported 5 rate rows`, `uvicorn ... --port 8765`), the same requests `/docs` sends, via curl: `/docs` 200; 6 OpenAPI paths; `POST /cases` LIVE-M052 -> `AWAITING_APPROVAL` 201; proposal money `mpf 519.60, hmf 187.50, demurrage_accrued 1000.00`; 4 approvals 201; 4 executes 201 (`REQUEST_BL_CORRECTION-0001` ... `UPDATE_ERP_STATUS-0004`); repeat with key `live-m052-0` -> `HTTP/1.1 200 OK`, `idempotent-replayed: true`, identical body; same key + changed hash -> `idempotency_key_reused` 409; case `RESOLVED`; 4 execution rows; audit verify `(True, None)`. Driven with curl, not by clicking in the browser. Mutation checks: no replay branch fails 4 tests, no already_executed 1, no current-payload check 1, no pending check 1, blind retry after timeout 2. CI replay in a throwaway `pgvector/pgvector:pg16` (port 55432): `uv sync --locked`, ruff clean, Migrate `-> 0001` ... `0003 -> 0004`, `0004 (head)`, `1018 passed`, coverage 100% exit 0; container removed. GitHub CI run follows the push)
**Files:** src/freight_exceptions/api.py - GET proposal, POST approvals, POST executions (Idempotency-Key), state moves; src/freight_exceptions/schemas.py - ProposalOut, ActionOut, ApprovalCreate/Out, ExecutionCreate/Out; src/freight_exceptions/repositories.py - ProposalRepository, ApprovalRepository, ExecutionRepository; src/freight_exceptions/workflow.py - check_approver, run_write (shared); src/freight_exceptions/orm.py - 2 unique constraints; migrations/versions/0004_approval_execution_guards.py; src/freight_exceptions/cli.py - --import-rates; tests/test_api_execute.py - 39 tests; tests/test_api.py, tests/test_migrations.py - updated, +4; README.md; docs/decisions/ADRs.md - ADR-012
**Concepts used:** Idempotency-Key, payload-hash binding, replay, pending-before-send, unique constraints, state machine
**Decisions:** one action per execute request - one key per write keeps replay exact - batch execute rejected; hash recomputed from the stored payload - an edit after approval is caught - trusting the stored hash rejected; client sends only index and hash - payload never from the client; propose inside POST /cases - one fewer call to drive - separate propose endpoint rejected (ADR-012)
**How to run:** `docker compose up -d --wait` ; `set -a; . ./.env; set +a` ; `uv run alembic upgrade head` ; `uv run python -m freight_exceptions.cli --import-rates` ; `REQUIRE_DB=1 uv run pytest -v tests/test_api_execute.py` ; `uv run uvicorn freight_exceptions.api:app` then open http://127.0.0.1:8000/docs
**Tests:** added 43 (39 approve/execute, 3 migration, 1 rate import), total passing 1018; settlement.py and rates.py coverage still 100%
**Numbers:** tests passing 1018; 39 approve/execute tests; 6 endpoints; 4 writes for 5 live executes; 4 Alembic revisions
**Problems and fixes:** two tests used 7-character keys and failed the 8-character key pattern - longer keys and status asserts added; the existing duplicate-key migration test would also hit the new one-execution-per-approval constraint - it now uses two approvals. The mock tool server is in memory, so it forgets writes on restart; the `executions` table is the durable record
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M06.1 - Synthetic generator

## M05.1 - FastAPI read endpoints (2026-10-16)
**Phase / milestone:** Phase 1 / M05 API
**Goal:** Create a case from a synthetic scenario and read it and its findings over HTTP, with one error format
**Gate:** API tests pass; the OpenAPI page loads - MET (evidence: `REQUIRE_DB=1 uv run pytest -v --cov` -> `975 passed in 6.26s`, 0 skipped; tests/test_api.py 26 PASSED incl. test_create_case, test_findings_have_evidence_and_no_json_numbers, test_audit_chain_written_and_intact, test_empty_rate_table_escalates, test_invalid_body_422 (11 cases incl. `../data`, `/etc/passwd`), test_docs_page_loads; coverage settlement+rates `TOTAL 147 0 40 0 100%` exit 0; ruff `All checks passed!`, `41 files already formatted`. Live: `uv run uvicorn freight_exceptions.api:app --port 8765` -> `curl /docs` `docs 200`; `/openapi.json` paths `['/cases', '/cases/{case_ref}', '/cases/{case_ref}/findings']`; `POST /cases` -> `201`; `GET /cases/LIVE-M051/findings` -> 3 findings with evidence; `GET /cases/NOPE` -> `{"error":{"code":"not_found","message":"case 'NOPE' not found","details":[]}} 404`. Mutation checks: removing the duplicate check fails 1 test, validation status 400 fails 12, dropping findings fails 4, removing the scenario check fails 1)
**Files:** src/freight_exceptions/api.py - create_app, POST /cases, GET /cases/{case_ref}, GET /cases/{case_ref}/findings, error handlers, get_session; src/freight_exceptions/schemas.py - CaseCreate, CaseOut, FindingOut, ErrorOut; tests/test_api.py - 26 tests; pyproject.toml, uv.lock - fastapi, uvicorn, dev httpx2; README.md - run command, layout; docs/decisions/ADRs.md - ADR-011
**Concepts used:** FastAPI, Pydantic, dependency injection, OpenAPI, status codes, error format, allowlist
**Decisions:** scenario by name matched to `^scenario_[a-z0-9_]+$` under data/ - no client path reaches the filesystem - free path rejected; cases addressed by case_ref - stable business id - internal id rejected; investigate only, proposals in M05.2 - approve needs them there; workflow audit entries copied into the Postgres chain in the same transaction (ADR-011)
**How to run:** `docker compose up -d --wait` ; `set -a; . ./.env; set +a` ; `uv run alembic upgrade head` ; `REQUIRE_DB=1 uv run pytest -v tests/test_api.py` ; `uv run uvicorn freight_exceptions.api:app` then open http://127.0.0.1:8000/docs
**Tests:** added 26, total passing 975; settlement.py and rates.py coverage still 100%
**Numbers:** tests passing 975; 26 API tests; 3 endpoints
**Problems and fixes:** ruff B008 on `Depends()` defaults - `DbSession = Annotated[Session, Depends(get_session)]`; TestClient warned that httpx is deprecated - dev dependency switched to httpx2; the live compose DB has an empty rates table, so the live case LIVE-M051 is ESCALATED (no fallback rate, as intended) and stays in the dev DB (audit rows are append-only)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M05.2 - Approve and execute endpoints (Gate 1)

## M04.2 - Audit hash chain on Postgres (2026-10-16)
**Phase / milestone:** Phase 1 / M04 Repository layer
**Goal:** Audit entries written to Postgres as one append-only hash chain, with tampering detected
**Gate:** The audit tamper test passes on Postgres - MET (evidence: compose DB `uv run alembic upgrade head` -> `Running upgrade 0002 -> 0003`, `alembic current` -> `0003 (head)`; psql `\d audit_events` -> `trg_audit_events_append_only BEFORE DELETE OR UPDATE OR TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION audit_events_append_only()`, `"uq_audit_events_prev_hash" UNIQUE CONSTRAINT, btree (prev_hash)`, `"ck_audit_events_hash_format" CHECK (...)`; `REQUIRE_DB=1 uv run pytest -v --cov` -> `949 passed in 10.93s`, 0 SKIPPED; test_tampered_middle_entry_detected `[data] [actor] [event] [ts] [data_hash] [prev_hash] [entry_hash] PASSED`, test_moved_to_other_case_detected, test_data_edit_with_recomputed_data_hash_detected, test_deleted_middle_entry_detected, test_deleted_first_entry_detected, test_swapped_entries_detected, test_append_after_tamper_still_reports_first_break PASSED; test_update_delete_truncate_rejected (UPDATE, UPDATE ... WHERE false, DELETE, TRUNCATE) PASSED; test_orm_metadata_matches_migrated_schema PASSED. Mutation checks on verify(): removing the prev_hash check fails 3 tests, the data_hash check 1, the entry_hash check 7. CI replay in a throwaway `pgvector/pgvector:pg16` container (port 55432, CI env values, healthy): `uv sync --locked`, ruff `All checks passed!`, format `38 files already formatted`, Migrate `Running upgrade  -> 0001`, `0001 -> 0002`, `0002 -> 0003`, `0003 (head)`, Tests `949 passed in 11.50s`, coverage settlement+rates `TOTAL 147 0 40 0 100%` exit 0; container removed. A GitHub CI run follows the push)
**Files:** migrations/versions/0003_audit_append_only.py - statement trigger rejecting UPDATE/DELETE/TRUNCATE, hash-format CHECK, UNIQUE(prev_hash); src/freight_exceptions/orm.py - same CHECK and UNIQUE on AuditEventRow; src/freight_exceptions/repositories.py - AuditRepository (append under advisory lock, verify), AUDIT_LOCK_KEY; tests/test_audit_db.py - 37 tests; tests/test_migrations.py - 2 tests for 0003; README.md - migration list, audit row; docs/decisions/ADRs.md - ADR-010
**Concepts used:** hash chain, append-only trigger, advisory lock, UNIQUE fork guard, canonical JSON, tamper tests
**Decisions:** one global chain - deleting a whole case's entries stays detectable - per-case chains rejected; seq not hashed - the DB assigns it, prev_hash fixes order - OVERRIDING SYSTEM VALUE on insert rejected; statement-level trigger - also rejects an UPDATE matching no row - row-level trigger rejected; floats and naive timestamps rejected - they do not round-trip byte for byte; owner can still disable the trigger - separate roles in M24 (ADR-010)
**How to run:** `docker compose up -d --wait` ; `set -a; . ./.env; set +a` ; `uv run alembic upgrade head` ; `REQUIRE_DB=1 uv run pytest -v tests/test_audit_db.py` ; `REQUIRE_DB=1 uv run pytest -v`
**Tests:** added 39 (37 audit, 2 migration), total passing 949; settlement.py and rates.py coverage still 100%
**Numbers:** tests passing 949; 13 tamper cases detected; 4 write statements rejected; 3 Alembic revisions
**Problems and fixes:** swapping two rows by UPDATE hit the immediate UNIQUE checks on the hashes - the swap test deletes both rows and reinserts them with swapped seq (OVERRIDING SYSTEM VALUE); ruff format changed one quoted SQL string in the test file
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M05.1 - FastAPI read endpoints

## M04.1 - SQLAlchemy models and repositories (2026-10-16)
**Phase / milestone:** Phase 1 / M04 Repository layer
**Goal:** ORM models and repositories on Postgres; rates read from the table with the same rules as rates.py
**Gate:** Repository tests pass against Postgres in CI; a missing rate raises an error - MET (CI evidence: run https://github.com/chetangadhiya5062/freight-exception-copilot-v2/actions/runs/38884022271 on f4d2d87, conclusion success, all steps success; service `pgvector/pgvector:pg16` with `--health-cmd "pg_isready -U freight_ci -d freight_ci"` -> `db service is healthy.`; `REQUIRE_DB: 1` on every step; Migrate -> `Running upgrade  -> 0001`, `Running upgrade 0001 -> 0002`, `0002 (head)`; Tests -> `910 passed in 13.17s` (0 skipped); coverage gate settlement+rates `TOTAL 147 0 40 0 100%`. Local evidence: compose DB with `REQUIRE_DB=1 uv run pytest -v` -> `910 passed` (0 skipped); `test_missing_rate_unknown_code_raises`, `test_missing_rate_before_first_window_raises`, `test_missing_rate_unlisted_origin_raises`, `test_missing_rate_empty_table_raises`, `test_ambiguous_rate_raises` PASSED (RateNotFound from RateRepository); `test_orm_metadata_matches_migrated_schema` PASSED. CI replay in a throwaway `pgvector/pgvector:pg16` container (port 55432, CI env values, healthy) running the CI steps: `uv sync --locked`, ruff check `All checks passed!`, format `36 files already formatted`, Migrate -> `Running upgrade  -> 0001` / `Running upgrade 0001 -> 0002` / `0002 (head)`, Tests -> `910 passed`, 0 skipped, coverage TOTAL 100% exit 0; container removed. `REQUIRE_DB=1` without POSTGRES_* -> 823 errors (fails, does not skip))
**Files:** migrations/versions/0002_rate_origin.py - nullable `rates.origin` (ISO-2), exclusion on code + coalesce(origin, '') + daterange; src/freight_exceptions/orm.py - models for all 10 tables; src/freight_exceptions/repositories.py - CaseRepository, FindingRepository (no floats, evidence required), RateRepository (import_json, lookup, table); tests/conftest.py - shared session-scoped DB fixtures, ORM session on savepoints, REQUIRE_DB; tests/test_repositories.py - 823 tests; tests/test_migrations.py - shared fixtures, 8 tests for 0002; tests/fixtures/rates_origins.json - synthetic origin rows (test only); .github/workflows/ci.yml - Postgres service with healthcheck, POSTGRES_*, REQUIRE_DB=1, Migrate step; alembic.ini, migrations/env.py - INFO logging for migrations; README.md - commands and layout; docs/decisions/ADRs.md - ADR-009
**Concepts used:** SQLAlchemy ORM, Session, savepoints, repository pattern, compare_metadata, gist exclusion with expressions, equivalence testing, CI service containers
**Decisions:** one origin per row, N rows per multi-origin entry - rates.py allows overlapping windows for different origins, which 0001's exclusion rejected - text[] column rejected (gist cannot exclude on array overlap); table() regroups rows into RateEntry - settlement.py unchanged - rewriting settlement for the DB rejected; ORM beside hand-written migrations with a drift test - migrations stay reviewable - autogenerated migrations rejected; REQUIRE_DB=1 in CI - CI cannot pass by skipping (ADR-009)
**How to run:** `docker compose up -d --wait` ; `set -a; . ./.env; set +a` ; `uv run alembic upgrade head` ; `REQUIRE_DB=1 uv run pytest -v` ; `./scripts/commit.sh` then `gh run list --limit 1`
**Tests:** added 831 (823 repository, 8 migration), total passing 910 (60 passed and 850 skipped without POSTGRES_*); settlement.py and rates.py coverage still 100%
**Numbers:** tests passing 910; 319 lookup and 483 additional-duty equivalence cases; 2 Alembic revisions
**Problems and fixes:** `op.create_exclude_constraint` with a text expression failed (blank column name) - raw `ALTER TABLE ... EXCLUDE` in 0002; mutation check showed table() regrouping of all-origins vs origin rows was untested - added an identical all-origins/CN pair to the fixture (mutation now fails 176 tests); `alembic upgrade` printed nothing - env.py now loads the logging config from alembic.ini; data/rates.json has no origin rows, so origin cases come from the synthetic fixture
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M04.2 - Audit hash chain on Postgres

## M03.2 - Schema and Alembic migrations (2026-10-16)
**Phase / milestone:** Phase 1 / M03 Database
**Goal:** A versioned Postgres schema that rejects float money, evidence-free findings, duplicate idempotency keys and overlapping rates
**Gate:** `alembic upgrade head` and `downgrade` both work; unique constraint on the idempotency key - MET (evidence: `uv run alembic upgrade head` -> `0001 (head)`; `downgrade base`, then `upgrade head` again -> `alembic current` `0001 (head)`; psql `\d executions` -> `"executions_idempotency_key_key" UNIQUE CONSTRAINT, btree (idempotency_key)`; `\d rates` -> `ex_rates_no_overlap EXCLUDE USING gist (code WITH =, daterange(valid_from, valid_to, '[]') WITH &&)`, `ck_rates_window CHECK (valid_to IS NULL OR valid_to >= valid_from)`; with .env loaded `uv run pytest -v` -> `79 passed` (0 skipped); without env `60 passed, 19 skipped` with reason `POSTGRES_* env vars not set; source .env to run migration tests` printed per test; `freight_test` database dropped after the run). The "draw the schema from memory" part is optional learning and is not checked.
**Files:** pyproject.toml, uv.lock - sqlalchemy, alembic, psycopg[binary]; pytest `-rs`; alembic.ini - no URL stored; migrations/env.py - URL from `-x url` or POSTGRES_* via DbSettings; migrations/script.py.mako - template; migrations/versions/0001_initial_schema.py - 10 tables, constraints, btree_gist; src/freight_exceptions/settings.py - `sqlalchemy_url`, `with_db`; tests/test_migrations.py - 19 tests on a throwaway `freight_test` database; README.md - migration commands; docs/decisions/ADRs.md - ADR-008
**Concepts used:** Alembic, identity columns, CHECK, UNIQUE, EXCLUDE gist, NUMERIC, jsonb_path_exists
**Decisions:** all surrogate keys bigint GENERATED ALWAYS AS IDENTITY, business ids as unique text - no id collisions or hand-set ids - uuid and serial rejected; money in NUMERIC columns plus currency, `findings.values` rejects every JSON number (all numbers there are strings, including counts) - DB enforces rule 1 - float or jsonb numbers rejected; `valid_to` inclusive so CHECK is `>=` - matches rates.py - one-day windows stay valid; gist exclusion per code - overlaps impossible at DB level - app-only check rejected; hand-written Core migration - ORM models wait for M04.1 (ADR-008)
**How to run:** `docker compose up -d --wait` ; `set -a; . ./.env; set +a` ; `uv run alembic upgrade head` ; `uv run alembic downgrade base` ; `uv run pytest -v`
**Tests:** added 19, total passing 79 (with .env; 60 passed and 19 skipped without it); settlement.py and rates.py coverage still 100%
**Numbers:** tests passing 79; skipped without env 19; 10 tables
**Problems and fixes:** one test ran two failing inserts in one transaction (InFailedSqlTransaction) - split into a parametrized test. CI has no database yet, so migration tests skip there; Postgres in CI arrives in M04.1
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M04.1 - SQLAlchemy repositories

## M03.1 - Docker Compose Postgres (2026-10-16)
**Phase / milestone:** Phase 1 / M03 Database
**Goal:** A local Postgres with pgvector that starts healthy, configured only by environment variables
**Gate:** `docker compose up` shows a healthy database - MET (evidence: `docker compose up -d --wait` -> `Container freight-exception-copilot-db-1 Healthy`; `docker compose ps` -> `Up 5 seconds (healthy)  127.0.0.1:5432->5432/tcp`; `CREATE EXTENSION vector` -> extversion 0.8.7)
**Files:** docker-compose.yml - pgvector/pgvector:pg16, healthcheck, volume, 127.0.0.1 port; .env.example - placeholder settings (real .env is git-ignored); src/freight_exceptions/settings.py - DbSettings from env vars, SettingsError if missing; tests/test_settings.py - 9 tests; README.md - run commands and layout; docs/decisions/ADRs.md - ADR-007
**Concepts used:** Docker Compose, healthcheck, environment variables, pgvector
**Decisions:** no default password and compose fails without .env - no silent fallback - hard-coded dev password rejected; stdlib settings dataclass - no new dependency - pydantic-settings deferred to M05; port bound to 127.0.0.1 - db not reachable from the network (ADR-007)
**How to run:** `cp .env.example .env` ; `docker compose up -d --wait` ; `docker compose ps` ; `docker compose down` ; `uv run pytest -v`
**Tests:** added 9, total passing 60 (settlement.py and rates.py coverage still 100%)
**Numbers:** tests passing 60; Postgres healthy, pgvector 0.8.7
**Problems and fixes:** none. CI does not start the database yet; it is added with the repository tests in M04.1
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M03.2 - Schema and Alembic

## M02.2 - Coverage and edge-case tests (2026-10-16)
**Phase / milestone:** Phase 1 / M02 Package layout and tests
**Goal:** Settlement and rates fully covered, with edge-case tests
**Gate:** Settlement and rates modules fully covered - MET (evidence: `uv run pytest -v --cov --cov-report=term-missing` -> `51 passed`; `coverage report --include="*/settlement.py,*/rates.py" --fail-under=100` -> rates.py 57 stmts 0 miss 18 branches 0 partial 100%, settlement.py 90 stmts 0 miss 22 branches 0 partial 100%, exit 0). The "explain settlement.py line by line" part is optional learning and is not checked.
**Files:** tests/test_settlement_edges.py - 19 edge-case tests, expected values hand-computed with the arithmetic in comments; pyproject.toml - pytest-cov dev dependency, coverage config (branch, source); uv.lock - re-locked; .github/workflows/ci.yml - coverage report and 100% gate; scripts/commit.sh - same gate; README.md - test count and coverage command
**Concepts used:** line and branch coverage, boundary tests, effective dating, half-up rounding
**Decisions:** gate is 100% only on settlement.py and rates.py - the step's gate - other modules are reported but not gated; branch coverage on - catches untested if-paths that line coverage hides
**How to run:** `uv sync` ; `uv run pytest -v --cov --cov-report=term-missing` ; `uv run coverage report --include="*/settlement.py,*/rates.py" --fail-under=100`
**Tests:** added 19, total passing 51
**Numbers:** tests passing 51; settlement.py and rates.py branch coverage 100% (baseline 96% and 97%)
**Problems and fixes:** none. Leap-day case: 26 Feb 2028 is a Saturday; LFD by the rule in settlement.py is 1 Mar 2028 (weekends count) or 2 Mar 2028 (exclude_weekends)
**Time:** -
**Learning checklist:** [ ] taught in Mentor  [ ] quiz ≥ 8/10  [ ] break-it done  [ ] notes written
**Next step:** M03.1 - Docker Compose Postgres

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
