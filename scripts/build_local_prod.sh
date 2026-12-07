#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${PUSTAKOSH_ENV_FILE:-$ROOT/.env.local}"
if [[ ! -f "$ENV_FILE" ]]; then echo "Missing $ENV_FILE. Copy .env.local.example and configure secrets." >&2; exit 1; fi
set -a; source "$ENV_FILE"; set +a
export APP_ENV=production
[[ "${SECRET_KEY:-}" != "" && ${#SECRET_KEY} -ge 40 && "$SECRET_KEY" != *replace* ]] || { echo "Set a unique SECRET_KEY of at least 40 characters" >&2; exit 1; }
[[ "${DATABASE_URL:-}" == postgresql* ]] || { echo "Non-Docker production requires DATABASE_URL for PostgreSQL" >&2; exit 1; }
PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON_BIN="$ROOT/.venv/bin/python"; fi
command -v npm >/dev/null 2>&1 || { echo "Node.js/npm is required to build frontend" >&2; exit 1; }
(
 cd "$ROOT/backend"
 "$PYTHON_BIN" -m pip install -r requirements.txt
 "$PYTHON_BIN" -m pip install -r ../ml/requirements-serving.txt
 "$PYTHON_BIN" -m alembic upgrade head
)
(
 cd "$ROOT/frontend"
 npm install --no-audit --no-fund
 npm run build
)
echo "Production build ready. Start using scripts/start_local_prod.sh with the same PUSTAKOSH_ENV_FILE."
