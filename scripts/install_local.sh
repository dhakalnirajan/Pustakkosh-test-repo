#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || { echo "Python 3.11+ is required" >&2; exit 1; }
"$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else "Python 3.11+ is required")'
command -v npm >/dev/null 2>&1 || { echo "Node.js 20+ and npm are required" >&2; exit 1; }
node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' || { echo "Node.js 20+ is required" >&2; exit 1; }
if [[ ! -d "$ROOT/.venv" ]]; then "$PYTHON_BIN" -m venv "$ROOT/.venv"; fi
"$ROOT/.venv/bin/python" -m pip install --upgrade pip
"$ROOT/.venv/bin/python" -m pip install -r "$ROOT/backend/requirements.txt"
"$ROOT/.venv/bin/python" -m pip install -e "$ROOT/ml"
(
  cd "$ROOT/frontend"
  npm install --no-audit --no-fund
)
if [[ ! -f "$ROOT/.env.dev" ]]; then cp "$ROOT/.env.dev.example" "$ROOT/.env.dev"; fi
if [[ ! -f "$ROOT/.env.local" ]]; then cp "$ROOT/.env.local.example" "$ROOT/.env.local"; fi
echo "Local dependencies installed. Configure .env.dev for development or .env.local for production."
