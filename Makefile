SEED ?= 42
COUNT ?= 200
OUT ?= data/synthetic/v1
RENDER_OUT ?= data/rendered/v1
OVERLAY ?= 10

.PHONY: data data-check score render render-check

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
