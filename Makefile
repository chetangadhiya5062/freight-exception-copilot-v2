SEED ?= 42
COUNT ?= 200
OUT ?= data/synthetic/v1

.PHONY: data data-check score

data:
	uv run python -m freight_exceptions.synth --seed $(SEED) --count $(COUNT) --out $(OUT)

data-check:
	uv run python -m freight_exceptions.synth --out $(OUT) --expect data/synthetic/v1.sha256

score:
	uv run python -m freight_exceptions.score --data $(OUT) --out results
