#!/usr/bin/env bash
# Commit the current step with the message Claude Code wrote to .commit-msg, then push.
# Usage: ./scripts/commit.sh [-y]   (-y skips the y/N prompt)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

if [ ! -s .commit-msg ]; then
    echo "No .commit-msg found. Nothing to commit." >&2
    exit 1
fi

echo "== Changed files"
git status --short
echo
echo "== Commit message"
cat .commit-msg
echo

echo "== Lint"
uv run ruff check .
uv run ruff format --check .
echo "== Tests (REQUIRE_DB=1, .env loaded)"
if [ ! -f .env ]; then
    echo "error: .env not found; copy .env.example to .env" >&2
    exit 1
fi
if ! uv run --env-file .env python -c "
import psycopg
from freight_exceptions.settings import DbSettings
psycopg.connect(DbSettings.from_env().url, connect_timeout=5).close()
" 2>/dev/null; then
    echo "error: database not reachable (POSTGRES_* in .env); start it with: docker compose up -d --wait db temporal" >&2
    exit 1
fi
REQUIRE_DB=1 uv run --env-file .env pytest -q --cov
uv run coverage report --include="*/settlement.py,*/rates.py" --fail-under=100

if [ "${1:-}" = "-y" ]; then
    answer=y
elif ! read -r -p "Commit and push? [y/N] " answer; then
    echo "No input available. Run in a terminal, or use: ./scripts/commit.sh -y" >&2
    exit 1
fi
if [ "$answer" != "y" ] && [ "$answer" != "Y" ]; then
    echo "Aborted."
    exit 1
fi

git add -A
git commit -F .commit-msg
git push
rm .commit-msg
