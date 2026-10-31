SEED ?= 42
COUNT ?= 200
OUT ?= data/synthetic/v1
RENDER_OUT ?= data/rendered/v1
OVERLAY ?= 10
BUNDLES ?= 1-5
EXTRACT_OUT ?= data/extracted/trial-vlm
OCR_OUT ?= data/extracted/trial-ocr
# E1 (M08.2, ADR-018): tune on dev bundles only, report on 101-200
E1_CANDIDATE ?= ollama
E1_BASELINE ?= tesseract
E1_DEV_BUNDLES ?= 6,7,9,10,12,16
E1_SIZES ?= 0 1280 1024 768
E1_SWEEP_OUT ?= data/extracted/e1-sweep
E1_TEST_BUNDLES ?= 101-200
E1_TEST_OUT ?= data/extracted/e1-test
# chosen by make e1-sweep on dev bundles (results/m08_e1_size_sweep.md); 0 = full size
E1_MAX_SIDE ?= 0
EXTRACT = uv run --env-file .env python -m freight_exceptions.extract --rendered $(RENDER_OUT) --resume
# CBP rulings test set (M09.1, ADR-019); `make rulings` reads the public CROSS API
RULINGS ?= data/rulings/cbp_v1.jsonl
RULINGS_HAND ?= data/rulings/cbp_v1_hand_check.csv

.PHONY: data data-check score render render-check extract-trial extract-trial-ocr bbox-calibrate e1-sweep-extract e1-sweep e1-test e1-report r7-report rulings rulings-sample rulings-check temporal-test-server

data:
	uv run python -m freight_exceptions.synth --seed $(SEED) --count $(COUNT) --out $(OUT)

data-check:
	uv run python -m freight_exceptions.synth --out $(OUT) --expect data/synthetic/v1.sha256

score:
	uv run python -m freight_exceptions.score --data $(OUT) --out results

render:
	uv run python -m freight_exceptions.render --data $(OUT) --out $(RENDER_OUT) --seed $(SEED) --overlay $(OVERLAY)

render-check:
	uv run python -m freight_exceptions.render --data $(OUT) --out $(RENDER_OUT) --seed $(SEED) --expect data/rendered/v1.sha256

extract-trial:
	uv run --env-file .env python -m freight_exceptions.extract --rendered $(RENDER_OUT) --bundles $(BUNDLES) --out $(EXTRACT_OUT)

extract-trial-ocr:
	EXTRACT_BACKEND=tesseract uv run --env-file .env python -m freight_exceptions.extract --rendered $(RENDER_OUT) --bundles $(BUNDLES) --out $(OCR_OUT)

bbox-calibrate:
	uv run python -m freight_exceptions.bbox_calibrate --run $(EXTRACT_OUT) --rendered $(RENDER_OUT) --out results

e1-sweep-extract:
	for s in $(E1_SIZES); do \
		EXTRACT_BACKEND=$(E1_CANDIDATE) $(EXTRACT) --bundles $(E1_DEV_BUNDLES) --max-side $$s --out $(E1_SWEEP_OUT)/$(E1_CANDIDATE)-$$s || exit $$?; \
	done
	EXTRACT_BACKEND=$(E1_BASELINE) $(EXTRACT) --bundles $(E1_DEV_BUNDLES) --max-side 0 --out $(E1_SWEEP_OUT)/$(E1_BASELINE)-0

e1-sweep: e1-sweep-extract
	uv run python -m freight_exceptions.e1 sweep --runs $(E1_SWEEP_OUT) --rendered $(RENDER_OUT) --tune-backend $(E1_CANDIDATE) --out results

# The long run (about 494 pages); resumable: stop with Ctrl+C, run again to continue
e1-test:
	uv run python -m freight_exceptions.e1 preflight --sweep results/m08_e1_size_sweep.json --max-side $(E1_MAX_SIDE)
	EXTRACT_BACKEND=$(E1_BASELINE) $(EXTRACT) --split test --bundles $(E1_TEST_BUNDLES) --max-side 0 --out $(E1_TEST_OUT)/$(E1_BASELINE)
	EXTRACT_BACKEND=$(E1_CANDIDATE) $(EXTRACT) --split test --bundles $(E1_TEST_BUNDLES) --max-side $(E1_MAX_SIDE) --out $(E1_TEST_OUT)/$(E1_CANDIDATE)
	$(MAKE) e1-report

e1-report:
	uv run python -m freight_exceptions.e1 report --baseline $(E1_TEST_OUT)/$(E1_BASELINE) --candidate $(E1_TEST_OUT)/$(E1_CANDIDATE) --sweep results/m08_e1_size_sweep.json --sweep-runs $(E1_SWEEP_OUT) --rendered $(RENDER_OUT) --out results

r7-report:
	uv run python -m freight_exceptions.r7 report --vlm $(E1_TEST_OUT)/$(E1_CANDIDATE) --ocr $(E1_TEST_OUT)/$(E1_BASELINE) --rendered $(RENDER_OUT) --truth $(OUT) --m08 results/m08_e1.json --out results

rulings:
	uv run python -m freight_exceptions.rulings collect --out $(RULINGS)

rulings-sample:
	uv run python -m freight_exceptions.rulings sample --data $(RULINGS) --out $(RULINGS_HAND)

rulings-check:
	uv run python -m freight_exceptions.rulings check --data $(RULINGS) --hand-check $(RULINGS_HAND)

# HTS subtree for the tariff tree (M09.2, ADR-020); `make hts-fetch` reads the public USITC API
HTS_SNAPSHOT ?= data/hts/usitc_snapshot.json
HTS_CURATION ?= data/hts/curation.json
HTS_TREE ?= data/tariff_tree_subset.json

.PHONY: hts-fetch hts hts-check

hts-fetch:
	uv run python -m freight_exceptions.hts fetch --out $(HTS_SNAPSHOT)

hts:
	uv run python -m freight_exceptions.hts build --snapshot $(HTS_SNAPSHOT) --curation $(HTS_CURATION) --out $(HTS_TREE)

hts-check:
	uv run python -m freight_exceptions.hts check --tree $(HTS_TREE) --rulings $(RULINGS)

# Retrieval baselines for tariff lookup (M10.1, ADR-024): keyword tree search and BM25, no model calls
.PHONY: baselines baselines-vector

baselines:
	uv run python -m freight_exceptions.retrieval baselines --tree $(HTS_TREE) --rulings $(RULINGS) --out results

# Vector baseline (M10.2, ADR-025): needs Postgres (alembic upgrade head) and Ollama with the embedding model
baselines-vector:
	uv run --env-file .env python -m freight_exceptions.retrieval baselines --vector --tree $(HTS_TREE) --rulings $(RULINGS) --out results

# LLM navigator trial (M11.1, ADR-027): 10 seeded rulings, one run, no accuracy; needs Ollama and the nav model
NAV_OUT ?= results/m11_nav_trial.json

.PHONY: nav-trial nav-check

nav-trial:
	uv run --env-file .env python -m freight_exceptions.navrun trial --tree $(HTS_TREE) --rulings $(RULINGS) --out $(NAV_OUT)

nav-check:
	uv run python -m freight_exceptions.navrun check --run $(NAV_OUT) --rulings $(RULINGS)

# E2 (M11.2, ADR-028): the frozen navigator on all 83 rulings, once; the report needs Postgres, no model call
E2_NAV ?= results/m11_e2_nav.json

.PHONY: e2-run e2-check e2-report

e2-run:
	uv run --env-file .env python -m freight_exceptions.e2 run --tree $(HTS_TREE) --rulings $(RULINGS) --out $(E2_NAV)

e2-check:
	uv run python -m freight_exceptions.e2 check --nav $(E2_NAV) --rulings $(RULINGS)

e2-report:
	uv run --env-file .env python -m freight_exceptions.e2 report --nav $(E2_NAV) --tree $(HTS_TREE) --rulings $(RULINGS) --out results

# Pinned Temporal time-skipping test server for tests/test_case_workflow.py (M15.1, ADR-037)
temporal-test-server:
	./scripts/fetch_temporal_test_server.sh

# Gate 3 check (M18.1, ADR-044): crash tests, injection tests and a timed proposal run in one report.
# Needs `docker compose up -d --wait db temporal`; --env-file only if .env exists (CI has none).
TEMPORAL_DEV_ADDRESS ?= 127.0.0.1:7233
export TEMPORAL_DEV_ADDRESS
GATE3_ENV = $(if $(wildcard .env),--env-file .env,)

.PHONY: gate3
gate3:
	REQUIRE_DB=1 REQUIRE_TEMPORAL=1 REQUIRE_TEMPORAL_DEV=1 uv run $(GATE3_ENV) python scripts/gate3.py

.PHONY: ui-install ui-dev ui-test
ui-install:
	cd ui && npm ci

ui-dev:
	cd ui && npm run dev

ui-test:
	cd ui && npm run typecheck && npm run lint && npm test
