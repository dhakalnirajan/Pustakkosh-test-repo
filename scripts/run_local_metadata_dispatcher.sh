#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${PUSTAKOSH_ENV_FILE:-$ROOT/.env.local}"
[[ -f "$ENV_FILE" ]] || { echo "Missing $ENV_FILE" >&2; exit 1; }
set -a; source "$ENV_FILE"; set +a
: "${METADATA_IMPORT_TENANT_ID:?Set the explicit tenant registry ID for this dispatcher}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
[[ -x "$ROOT/.venv/bin/python" ]] && PYTHON_BIN="$ROOT/.venv/bin/python"
exec "$PYTHON_BIN" "$ROOT/scripts/metadata_outbox_dispatcher.py" --tenant-id "$METADATA_IMPORT_TENANT_ID"
