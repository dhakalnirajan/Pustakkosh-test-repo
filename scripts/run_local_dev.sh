#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
mkdir -p "$ROOT/data/local" "$ROOT/logs"
if [[ -f "$ROOT/.env.dev" ]]; then set -a; source "$ROOT/.env.dev"; set +a; fi
export APP_ENV=development
export SECRET_KEY="${SECRET_KEY:-local-dev-secret-not-for-production-please-change-32-bytes}"
export DATABASE_URL="${DATABASE_URL:-sqlite:///$ROOT/data/local/pustakosh-dev.db}"
export CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:5173}"
export MODEL_INFERENCE_TIMEOUT_MS="${MODEL_INFERENCE_TIMEOUT_MS:-400}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON_BIN="$ROOT/.venv/bin/python"; fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then echo "Python 3.11+ is required" >&2; exit 1; fi
if [[ ! -d "$ROOT/frontend/node_modules" ]]; then echo "Install frontend dependencies first: cd frontend && npm install" >&2; exit 1; fi
(
  cd "$ROOT/backend"
  "$PYTHON_BIN" -m alembic upgrade head
  "$PYTHON_BIN" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
) >"$ROOT/logs/backend-dev.log" 2>&1 &
API_PID=$!
(
  cd "$ROOT/frontend"
  npm run dev -- --host 127.0.0.1 --port 5173
) >"$ROOT/logs/frontend-dev.log" 2>&1 &
WEB_PID=$!
cleanup() { kill "$API_PID" "$WEB_PID" 2>/dev/null || true; wait "$API_PID" "$WEB_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
printf 'Pustakosh development: http://localhost:5173\nAPI docs: http://localhost:8000/docs\nLogs: %s/logs\n' "$ROOT"
wait
