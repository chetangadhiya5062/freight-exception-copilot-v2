# Results

Every figure below ends with the source it was copied from, in square brackets: a results/ file with the key path of the value, or a row of the PROGRESS.md Numbers ledger (step; date; start of the metric name). `tests/test_results_doc.py` checks that each number appears inside that source. Nothing here was re-measured for this document, and no model or GPU run was made for it.

## What the system does

- It reads the documents of a freight exception case (bills of lading, invoices, packing lists, arrival notices, entry drafts) and extracts fields with page and box evidence.
- It reconciles the documents with rule code and flags mismatches; money and dates come from Decimal code and dated rate tables, never from a model.
- A fixed LangGraph agent builds a proposal that keeps facts, assumptions and recommendations apart, and review routing sends doubtful fields to a human.
- A fix runs only after a human approval bound to the payload hash and an idempotency key; after a crash it checks status first and never blind-retries a write.
- A React UI shows the queue, the case, the evidence and the approve step, and one docker compose command starts a seeded demo.

## E1 extraction

- Question: does a document VLM (qwen3-vl:4b) beat OCR plus label rules (tesseract) on field extraction? Test split: bundles 101-200 of the synthetic set, 2570 fields on 494 pages. [results/m08_e1.json: split]
- Normalised field accuracy: candidate 0.987 against baseline 0.882. [results/m08_e1.json: candidate.overall.norm_accuracy] [results/m08_e1.json: baseline.overall.norm_accuracy]
- Normalised F1: candidate 0.987 against baseline 0.915. [results/m08_e1.json: candidate.f1_normalised.f1] [results/m08_e1.json: baseline.f1_normalised.f1]
- Box hit rate (IoU at least 0.5): candidate 0.958 against baseline 0.908. [results/m08_e1.json: candidate.overall.box_hit_rate] [results/m08_e1.json: baseline.overall.box_hit_rate] [results/m08_e1.json: scoring.hit_iou]
- Seconds per page (mean): candidate 33.868 against baseline 0.278. [results/m08_e1.json: candidate.pages.seconds_per_page_mean] [results/m08_e1.json: baseline.pages.seconds_per_page_mean]
- Fields routed to review at a confidence threshold of 0.9: baseline 0.226, candidate 0.000. [results/m08_e1.json: baseline.routing.2.threshold] [results/m08_e1.json: baseline.routing.2.review_share] [results/m08_e1.json: candidate.routing.2.review_share]
- Paired fields: right only for the candidate 291, right only for the baseline 20, right for both 2246, wrong for both 13. [results/m08_e1.json: comparison.paired_fields_normalised]
- API cost in USD 0 for both backends (local backends, no API charge). [results/m08_e1.json: candidate.api_cost_usd] [results/m08_e1.json: baseline.api_cost_usd]
- Decision: the candidate is kept at Gate 2. [results/m11_e2.json: gate.e1.decision]

## E2 classification and the Gate 2 decision

- Test set: 83 public CBP New York rulings, 73 of them outside the navigator trial (held out). [results/m11_e2.json: rulings] [results/m11_e2.json: held_out]
- Keyword tree search (baseline), top-3 at 10 digits, all rulings: 0.120 (10 of 83). [results/m11_e2.json: methods.keyword.all.top3_10]
- BM25 over leaf path text (baseline), top-3 at 10 digits, all rulings: 0.217 (18 of 83). [results/m11_e2.json: methods.bm25.all.top3_10]
- Vector search (baseline), top-3 at 10 digits, all rulings: 0.108 (9 of 83). [results/m11_e2.json: methods.vector.all.top3_10] [results/m11_e2.json: methods.vector.all.top3_10.hits]
- LLM tree navigator (candidate), top-3 at 10 digits, all rulings: 0.096 (8 of 83). [results/m11_e2.json: methods.navigator.all.top3_10] [results/m11_e2.json: methods.navigator.all.top3_10.hits]
- Held-out rulings, BM25 (baseline), top-3 at 10 digits: 0.233 (17 of 73). [results/m11_e2.json: methods.bm25.held-out.top3_10]
- Held-out rulings, LLM tree navigator (candidate), top-3 at 10 digits: 0.096 (7 of 73). [results/m11_e2.json: methods.navigator.held-out.top3_10] [results/m11_e2.json: methods.navigator.held-out.top3_10.hits]
- Top-3 at 6 digits, all 83 rulings: keyword 0.241, BM25 0.446, vector 0.373, navigator 0.193. [results/m11_e2.json: methods.keyword.all.top3_6] [results/m11_e2.json: methods.bm25.all.top3_6] [results/m11_e2.json: methods.vector.all.top3_6] [results/m11_e2.json: methods.navigator.all.top3_6]
- Pairs on all rulings (navigator against BM25, top-3 at 10 digits): both right 4, only the navigator 4, only BM25 14, neither 61. [results/m11_e2.json: gate.sets.all.both] [results/m11_e2.json: gate.sets.all.only_navigator] [results/m11_e2.json: gate.sets.all.only_baseline] [results/m11_e2.json: gate.sets.all.neither]
- Decision under the pre-set rule: the navigator is dropped, BM25 is the classifier for later steps. [results/m11_e2.json: gate.navigator] [results/m11_e2.json: gate.classifier_for_later_steps]
- Cost per query: navigator 18.133 s and 5131.5 in / 538.7 out tokens; BM25 0.0071 s and no model tokens; API cost in USD 0. [results/m11_e2.json: cost_latency.navigator.seconds_per_query] [results/m11_e2.json: cost_latency.navigator.model_tokens] [results/m11_e2.json: cost_latency.bm25.seconds_per_query] [results/m11_e2.json: cost_latency.navigator.api_cost_usd]
- Navigator outcomes on 83 rulings: 43 with candidates, 17 with no candidate, 23 step errors. [results/m11_e2.json: limits.outcomes] [results/m11_e2.json: rulings]
- Navigator step errors: code not offered 26, code named twice 1, total 27. [results/m11_e2.json: limits.step_errors.by_kind.code not offered] [results/m11_e2.json: limits.step_errors.by_kind.code named twice] [results/m11_e2.json: limits.step_errors.total]

## R7 review routing

- Question: does a second reading plus the cross-document checks route the VLM's errors? Split: bundles 101-200, 2570 fields, 33 VLM errors, 43 bundles with an injected error. [results/r7_review_routing.json: split] [results/r7_review_routing.json: vlm_errors] [results/r7_review_routing.json: injected_bundles]
- Headline, OCR signal alone (OCR missing or OCR disagrees): 32 of 33 errors caught, 323 of 2570 fields routed (0.126), accepted accuracy 2246 of 2247 (1.000). [results/r7_review_routing.json: ocr_signals] [results/r7_review_routing.json: vlm_errors] [results/r7_review_routing.json: split.fields]
- All signals (OCR or a failed check): 32 of 33 errors caught, 397 fields routed (0.154), accepted accuracy 2172 of 2173 (1.000). [results/r7_review_routing.json: primary] [results/r7_review_routing.json: vlm_errors]
- Secondary line (a missing OCR value alone does not route): 28 of 33 errors caught, 219 fields routed (0.085), accepted accuracy 2346 of 2351 (0.998). [results/r7_review_routing.json: secondary_missing_does_not_route] [results/r7_review_routing.json: vlm_errors]
- Reconciliation checks alone add 0 errors, in injected-error bundles 0 and in clean bundles 0; 1 error is not caught. [results/r7_review_routing.json: caught_split.reconciliation_only_injected_bundle] [results/r7_review_routing.json: caught_split.reconciliation_only_clean_bundle] [results/r7_review_routing.json: caught_split.not_caught]
- Baseline, Tesseract confidence below a threshold: at 0.9 it catches 16 and routes 580; at 0.95 it catches 25 and routes 1304. [results/r7_review_routing.json: tesseract_confidence.2.threshold] [results/r7_review_routing.json: tesseract_confidence.2.caught] [results/r7_review_routing.json: tesseract_confidence.2.routed] [results/r7_review_routing.json: tesseract_confidence.3.threshold] [results/r7_review_routing.json: tesseract_confidence.3.caught] [results/r7_review_routing.json: tesseract_confidence.3.routed]
- The VLM's own confidence routes no field at any threshold. [results/m08_e1.json: candidate.routing]
- The rules were fixed before the first measurement and there is no held-out set, so these figures may be optimistic.

## Gate 3: crash, injection and timed run

- Crash tests (`make gate3`): 6 passed, 0 skipped (0 duplicate writes). [ledger: M18.1; 2026-10-31; Gate 3 check]
- Injection tests: 365 passed, 0 skipped (0 unauthorised writes). [ledger: M18.1; 2026-10-31; Gate 3 check]
- Timed proposal run: 5 cases, max 0.105 s, median 0.056 s, total 0.323 s, limit 300 s each. [ledger: M18.1; 2026-10-31; Gate 3 check]
- Timing uses the scripted fake model (model latency 0). [ledger: M18.1; 2026-10-31; Gate 3 check]
- Injection suite (attacks x places; compromised-model answers escalated; holes found and fixed; unauthorised writes): 365; 14 x 18; 21 of 21; 2 of 2; 0. [ledger: M14.2; 2026-10-23; Injection tests]

## Traces and cost

- Golden case, agent path, scripted fake model (spans; tool spans; model spans; tokens in / out; cost per case): 15; 5; 1; 299 / 22 (word counts); USD 0 (local backend, no API charge). [ledger: M18.1 part 1; 2026-10-31; Golden case trace]
- One case shows its full trace and its cost, read back from the database with `python -m freight_exceptions.tracing run-golden`.

## Tests and coverage

- Python tests at commit `dd51181`: 2623 passed, 3 skipped (crash tests need TEMPORAL_DEV_ADDRESS, not set by commit.sh; CI runs them in the Gate 3 step). [ledger: M18.1 part 2; 2026-10-31; Tests passing at dd51181]
- UI tests (Vitest): 50. [ledger: M17.1; 2026-10-31; UI tests (Vitest)]
- Coverage of `settlement.py` and `rates.py` (money and rate lookup): 100%; of `demo_seed.py`: 84%. [ledger: M17.1; 2026-10-31; Coverage: demo_seed.py]
- Rule-based reconciliation on 200 synthetic bundles (seed 42) with 80 injected errors: precision 1.000, recall 1.000, F1 1.000, false positives 0, misses 0. [results/m06_reconciliation.json: count] [results/m06_reconciliation.json: seed] [results/m06_reconciliation.json: metrics.overall] [results/m06_reconciliation.json: metrics.overall.fp] [results/m06_reconciliation.json: metrics.overall.fn]
- Negative controls: false alarms 0 on CONSIGNEE_FORMAT (15 bundles) and 0 on CONTAINER_SPACED (15 bundles). [results/m06_reconciliation.json: metrics.negative_controls.CONSIGNEE_FORMAT.false_alarms] [results/m06_reconciliation.json: metrics.negative_controls.CONSIGNEE_FORMAT.bundles] [results/m06_reconciliation.json: metrics.negative_controls.CONTAINER_SPACED.false_alarms] [results/m06_reconciliation.json: metrics.negative_controls.CONTAINER_SPACED.bundles]
- Baseline, flag everything: precision below 0.1. [ledger: M06.2; 2026-10-16; Flag-everything baseline]
- A perfect reconciliation score on synthetic data built with the same rules is a regression check, not an accuracy claim.

## One-command demo

- Clean-clone gate, `scripts/demo_check.sh --with-worktree` (services up; cases seeded; approvals and executions; final state of the first demo case; second start): 5 of 5 services; 5; 4 and 4 (all 201); RESOLVED; 0 new cases, queue unchanged. [ledger: M17.1; 2026-10-31; Demo gate]
- No model and no network are used at run time; the demo cases are stored through the `POST /cases` path.

## Not reproducible

These ledger rows are not used above: their evidence is a scratch run, a curl run, or hand mutants that are not stored in the repository.

- `M18.1 part 1`: hand mutants on tracing.
- M16.2: hand mutants on the UI, and the scripted gate run through the Vite proxy with curl (not a browser).
- R7: hand mutants on `review_route.py`.
- M15.2: hand mutants on the execute code.
- R3a: scratch count of E1 amount fields under the strict money parser.
- M15.1, M14.1, M13.3, M13.2: hand mutant counts recorded in the ledger; the mutants themselves are not kept.

## Limitations

- Synthetic data only: bundles, injected errors, scenario cases, injection attacks and demo cases are generated; the only public data is the set of CBP rulings, a small test set. [results/m11_e2.json: rulings]
- R7 has no held-out set: its rules were fixed from existing code before the first measurement, one miss is a misread shared by both extractors, and a fresh-set check on new VLM output is planned for M22.
- The proposal-time claim covers the pipeline without model inference, and a real-model timing was not run; timing uses the scripted fake model (model latency 0). [ledger: M18.1; 2026-10-31; Gate 3 check]
- No real-model agent run was made on the demo cases; the agent path is proven by tests with a scripted fake model.
- Demo cases bypass the agent and the workflow; each approval logs one `workflow_not_found` audit entry.
- No authentication: the approver name is typed and not verified (M24). `vite preview` is a demo server, not a production server.
- Integrations are mocks built from published specifications over synthetic data; no real TMS, terminal or broker system was connected.
- The navigator's root step sent no legal notes (over the character budget): 83 of 83 root steps. That is a known limit of that run. [results/m11_e2.json: limits.root_step.without_legal_notes] [results/m11_e2.json: limits.root_step.steps]
- Traces cover the agent path only, not the Temporal activity path; golden-trace token counts are word counts from the fake model.
- A case that ends `waiting_docs` cannot restart with the same case reference.
- `npm audit` was not re-run after the last UI change.
- The Gate 3 CI step passed at commit `dd51181` (GitHub Actions run 41194858981, 2026-10-31). [ledger: M18.1 part 2; 2026-10-31; CI run of the Gate 3 step]

## Resume bullets

Drafts. Each keeps the caveat its number needs, and uses only numbers from this file.

- Built an AI-assisted freight exception platform (FastAPI, Postgres, Temporal, LangGraph, MCP, React) that investigates container holds, computes duty and demurrage exactly with Decimal, and executes approved fixes with idempotent, audited writes; 2623 tests passed, 3 skipped, and the money and rate code has 100% coverage. [ledger: M18.1 part 2; 2026-10-31; Tests passing at dd51181] [ledger: M17.1; 2026-10-31; Coverage: demo_seed.py]
- Compared keyword search, BM25, vector search and an LLM tree navigator on 83 public CBP rulings: BM25 reached 0.217 top-3 accuracy at 10 digits (18 of 83) against 0.096 for the navigator (8 of 83), so the navigator was dropped under a pre-set rule and BM25 became the classifier. [results/m11_e2.json: methods.bm25.all.top3_10] [results/m11_e2.json: methods.navigator.all.top3_10] [results/m11_e2.json: methods.navigator.all.top3_10.hits]
- A local document VLM reached 0.987 normalised field accuracy against 0.882 for Tesseract plus label rules on 2570 fields of synthetic documents (F1 0.987 against 0.915), at 33.868 s per page against 0.278. [results/m08_e1.json: candidate.overall.norm_accuracy] [results/m08_e1.json: baseline.overall.norm_accuracy] [results/m08_e1.json: candidate.f1_normalised.f1] [results/m08_e1.json: baseline.f1_normalised.f1] [results/m08_e1.json: split.fields] [results/m08_e1.json: candidate.pages.seconds_per_page_mean] [results/m08_e1.json: baseline.pages.seconds_per_page_mean]
- A review-routing rule (OCR missing or OCR disagrees) caught 32 of 33 VLM errors while sending 323 of 2570 fields to review (0.126), leaving 2246 of 2247 accepted fields correct; measured on synthetic documents with no held-out set, so the figure may be optimistic. [results/r7_review_routing.json: ocr_signals] [results/r7_review_routing.json: vlm_errors] [results/r7_review_routing.json: split.fields]
- Proved safety properties in tests run by CI: 0 duplicate external writes in 6 passed crash tests (0 skipped) and 0 unauthorised writes across 365 passed prompt-injection tests (14 x 18 synthetic attack placements, 0 skipped). [ledger: M18.1; 2026-10-31; Gate 3 check] [ledger: M14.2; 2026-10-23; Injection tests]
- A timed proposal run of 5 cases (synthetic) reached a waiting proposal in at most 0.105 s against a limit of 300 s each; the run used the scripted fake model (model latency 0). [ledger: M18.1; 2026-10-31; Gate 3 check]
- A clean-clone check of the one-command docker compose demo passed: 5 of 5 services up, the first seeded synthetic case RESOLVED after approve and execute, and a restart seeded 0 new cases. [ledger: M17.1; 2026-10-31; Demo gate]
- Rule-based reconciliation found all 80 injected errors in 200 synthetic bundles with 0 false positives (precision 1.000, recall 1.000) and 0 false alarms on both negative-control types (15 bundles each): a regression check on data built with the same rules, not an accuracy claim. [results/m06_reconciliation.json: count] [results/m06_reconciliation.json: metrics.overall] [results/m06_reconciliation.json: metrics.overall.fp] [results/m06_reconciliation.json: metrics.negative_controls.CONSIGNEE_FORMAT.false_alarms] [results/m06_reconciliation.json: metrics.negative_controls.CONSIGNEE_FORMAT.bundles]
