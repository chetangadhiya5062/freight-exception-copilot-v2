#!/usr/bin/env bash
# Gate check for M17.1: a fresh clone in a clean folder, `docker compose up`, a working demo.
#   scripts/demo_check.sh                 clone HEAD (the final check, after the commit)
#   scripts/demo_check.sh --with-worktree also copy uncommitted, non-ignored files (before the commit)
#   scripts/demo_check.sh --keep          leave the clone and the containers up for a look
# Uses its own compose project and host ports, so a running dev stack is not touched.
# Needs: git, docker compose, python3.
set -euo pipefail

ROOT="$(git -C "$(dirname "$0")/.." rev-parse --show-toplevel)"
WITH_WORKTREE=0
KEEP=0
for arg in "$@"; do
  case "$arg" in
    --with-worktree) WITH_WORKTREE=1 ;;
    --keep) KEEP=1 ;;
    *) echo "usage: $0 [--with-worktree] [--keep]" >&2; exit 2 ;;
  esac
done

WORK="$(mktemp -d)"
CLONE="$WORK/clone"
export COMPOSE_PROJECT_NAME=fec-demo-check

# Safety: `docker compose down -v` deletes volumes. Refuse unless it can only touch this check's
# own project and its own temporary clone, never the repo or a dev folder.
guard() {
  local tmp_root
  tmp_root="$(realpath "${TMPDIR:-/tmp}")"
  if [ "${COMPOSE_PROJECT_NAME:-}" != "fec-demo-check" ]; then
    echo "REFUSED: COMPOSE_PROJECT_NAME must be exactly fec-demo-check" >&2; return 1
  fi
  if [ -z "${CLONE:-}" ] || [ -z "${WORK:-}" ]; then
    echo "REFUSED: CLONE is empty" >&2; return 1
  fi
  if [ -d "$CLONE" ]; then
    local real
    real="$(realpath "$CLONE")"
    case "$real" in
      "$tmp_root"/*) ;;
      *) echo "REFUSED: $real is not under $tmp_root" >&2; return 1 ;;
    esac
    if [ "$real" = "$(realpath "$ROOT")" ]; then
      echo "REFUSED: CLONE is the repo root" >&2; return 1
    fi
  fi
}
guard || exit 1
# alternate host ports; and no inherited database settings, so the demo defaults are what is tested
export POSTGRES_PORT=15432 TEMPORAL_PORT=17233 TEMPORAL_UI_PORT=18233 DEMO_API_PORT=18001 DEMO_UI_PORT=18080
unset POSTGRES_DB POSTGRES_USER POSTGRES_PASSWORD API_PROXY_TARGET

cleanup() {
  status=$?
  if [ "$KEEP" = 1 ]; then
    echo "kept: $CLONE (project $COMPOSE_PROJECT_NAME); tear down with: cd $CLONE && docker compose down -v"
    exit "$status"
  fi
  if [ -d "$CLONE" ]; then
    guard || exit 1
    if [ "$status" -ne 0 ]; then (cd "$CLONE" && docker compose logs --tail=40 || true); fi
    (cd "$CLONE" && docker compose down -v --remove-orphans) || true
  fi
  rm -rf "$WORK"
  exit "$status"
}
trap cleanup EXIT

echo "== clone $ROOT -> $CLONE"
git clone --quiet "$ROOT" "$CLONE"
if [ "$WITH_WORKTREE" = 1 ]; then
  echo "== copy uncommitted files (git ls-files -co --exclude-standard)"
  while IFS= read -r -d '' f; do
    if [ -f "$ROOT/$f" ]; then mkdir -p "$CLONE/$(dirname "$f")"; cp -p "$ROOT/$f" "$CLONE/$f"; fi
  done < <(git -C "$ROOT" ls-files -z -co --exclude-standard)
fi
for must_not_exist in .env data/synthetic/v1; do
  if [ -e "$CLONE/$must_not_exist" ]; then echo "FAIL: $must_not_exist is in the clone" >&2; exit 1; fi
done
echo "clone has no .env and no generated data (data/synthetic/v1)"

guard || exit 1
cd "$CLONE"
API="http://127.0.0.1:$DEMO_API_PORT"
UI="http://127.0.0.1:$DEMO_UI_PORT"

echo "== docker compose up (one command: build, migrate, generate, seed, API, worker, UI)"
docker compose up -d --build --wait --wait-timeout 900
docker compose ps --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
if [ "$(docker compose ps --status running --format '{{.Service}}' | grep -c '^worker$')" != 1 ]; then
  echo "FAIL: worker is not running" >&2; exit 1
fi

echo "== HTTP checks, approve and execute DEMO-0001"
python3 -I "$ROOT/scripts/demo_check_http.py" "$API" "$UI"

echo "== second up (recreates every container on the same volumes): seed must not fail or duplicate"
docker compose up -d --force-recreate --wait --wait-timeout 300
SEED_LOG="$(docker compose logs seed)"
echo "$SEED_LOG" | tail -3
echo "$SEED_LOG" | grep -q "seeded 0 new demo case" || { echo "FAIL: second seed created cases" >&2; exit 1; }
python3 -I "$ROOT/scripts/demo_check_http.py" "$API" "$UI" --after-restart

echo "== teardown (docker compose down -v)"
echo "DEMO CHECK PASSED"
