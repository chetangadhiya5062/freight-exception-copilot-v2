SEED ?= 42
COUNT ?= 200
OUT ?= data/synthetic/v1
RENDER_OUT ?= data/rendered/v1
OVERLAY ?= 10
BUNDLES ?= 1-5
EXTRACT_OUT ?= data/extracted/trial-vlm
OCR_OUT ?= data/extracted/trial-ocr

.PHONY: data data-check score render render-check extract-trial extract-trial-ocr bbox-calibrate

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
