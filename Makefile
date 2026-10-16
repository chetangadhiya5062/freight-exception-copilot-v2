SEED ?= 42
COUNT ?= 200
OUT ?= data/synthetic/v1

.PHONY: data data-check

data:
	uv run python -m freight_exceptions.synth --seed $(SEED) --count $(COUNT) --out $(OUT)

data-check:
	uv run python -m freight_exceptions.synth --out $(OUT) --expect data/synthetic/v1.sha256
