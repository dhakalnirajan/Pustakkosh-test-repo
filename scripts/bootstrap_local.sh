#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || { echo "Python 3.11+ is required" >&2; exit 1; }
"$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else "Python 3.11+ is required")'
command -v npm >/dev/null 2>&1 || { echo "Node.js 20+ and npm are required" >&2; exit 1; }
node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' || { echo "Node.js 20+ is required" >&2; exit 1; }
"$PYTHON_BIN" -m venv .venv
.venv/bin/python -m pip install --upgrade pip wheel
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m pip install -r ml/requirements-serving.txt
.venv/bin/python -m pip install -e ml
(
  cd frontend
  npm install --no-audit --no-fund
)
mkdir -p data/local logs models
if [[ ! -f .env.dev ]]; then cp .env.dev.example .env.dev; fi
if [[ ! -f .env.local ]]; then cp .env.local.example .env.local; fi
cat <<'MSG'
Bootstrap complete.
  Development: cp .env.dev.example .env.dev (edit as needed), then ./scripts/run_local_dev.sh
  Production:  edit the created .env.local, configure managed PostgreSQL + Redis + secrets,
               then ./scripts/build_local_prod.sh and ./scripts/start_local_prod.sh
Model inference is started separately with ./scripts/start_local_inference.sh.
MSG
