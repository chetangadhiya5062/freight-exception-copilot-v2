# Demo image for the API, worker, migrate and seed services (M17.1, ADR-042).
# Pinned by exact tag; packages come from uv.lock at build time, nothing is fetched at run time.
FROM python:3.12.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home --uid 10001 app \
    && mkdir /app /demo \
    && chown app /app /demo
USER app
WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY --chown=app pyproject.toml uv.lock README.md ./
COPY --chown=app src ./src
RUN uv sync --locked --no-dev

COPY --chown=app alembic.ini ./
COPY --chown=app migrations ./migrations
COPY --chown=app prompts ./prompts
COPY --chown=app data/scenario_zxou8849202 ./data/scenario_zxou8849202
COPY --chown=app data/rates.json data/tariff_tree_subset.json ./data/
COPY --chown=app data/synthetic/v1.sha256 ./data/synthetic/v1.sha256
# synthetic TMS and terminal records for the worker's MCP read tools
COPY --chown=app tests/fixtures/m14_agent ./tests/fixtures/m14_agent
