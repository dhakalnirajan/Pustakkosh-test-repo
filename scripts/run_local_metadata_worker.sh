#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${PUSTAKOSH_ENV_FILE:-$ROOT/.env.local}"
[[ -f "$ENV_FILE" ]] || { echo "Missing $ENV_FILE" >&2; exit 1; }
set -a; source "$ENV_FILE"; set +a
PYTHON_BIN="${PYTHON_BIN:-python3}"
[[ -x "$ROOT/.venv/bin/python" ]] && PYTHON_BIN="$ROOT/.venv/bin/python"
export PYTHONPATH="$ROOT/backend:$ROOT/ml${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON_BIN" "$ROOT/scripts/metadata_import_worker.py"
