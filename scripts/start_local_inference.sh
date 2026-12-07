#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${PUSTAKOSH_ENV_FILE:-$ROOT/.env.dev}"
[[ -f "$ENV_FILE" ]] || { echo "Missing $ENV_FILE; copy .env.dev.example or configure PUSTAKOSH_ENV_FILE" >&2; exit 1; }
set -a; source "$ENV_FILE"; set +a
PYTHON_BIN="${PYTHON_BIN:-python3}"
[[ -x "$ROOT/.venv/bin/python" ]] && PYTHON_BIN="$ROOT/.venv/bin/python"
export PYTHONPATH="$ROOT/ml${PYTHONPATH:+:$PYTHONPATH}"
export MODEL_ROOT="${MODEL_ROOT:-$ROOT/models}"
export INFERENCE_SHARED_SECRET="${INFERENCE_SHARED_SECRET:?Set INFERENCE_SHARED_SECRET in the environment file}"
exec "$PYTHON_BIN" -m uvicorn pustakosh_ml.serve:app \
  --app-dir "$ROOT/ml" --host "${INFERENCE_BIND_HOST:-127.0.0.1}" \
  --port "${INFERENCE_PORT:-8100}" --workers 1
