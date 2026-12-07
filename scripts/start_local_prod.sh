#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${PUSTAKOSH_ENV_FILE:-$ROOT/.env.local}"
[[ -f "$ENV_FILE" ]] || { echo "Missing $ENV_FILE" >&2; exit 1; }
set -a; source "$ENV_FILE"; set +a
export APP_ENV=production
[[ "${SECRET_KEY:-}" != "" && ${#SECRET_KEY} -ge 40 && "$SECRET_KEY" != *replace* ]] || { echo "Invalid production SECRET_KEY" >&2; exit 1; }
[[ "${DATABASE_URL:-}" == postgresql* ]] || { echo "Production PostgreSQL DATABASE_URL is required" >&2; exit 1; }
[[ "${REDIS_URL:-}" == redis://* || "${REDIS_URL:-}" == rediss://* ]] || { echo "Production REDIS_URL is required for shared rate limiting" >&2; exit 1; }
[[ -f "$ROOT/frontend/dist/index.html" ]] || { echo "Run scripts/build_local_prod.sh first" >&2; exit 1; }
PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON_BIN="$ROOT/.venv/bin/python"; fi
command -v "$PYTHON_BIN" >/dev/null 2>&1 || { echo "Python is required" >&2; exit 1; }
mkdir -p "$ROOT/logs"
API_PID=""; WEB_PID=""
cleanup() {
  [[ -z "$API_PID" ]] || kill "$API_PID" 2>/dev/null || true
  [[ -z "$WEB_PID" ]] || kill "$WEB_PID" 2>/dev/null || true
  [[ -z "$API_PID" ]] || wait "$API_PID" 2>/dev/null || true
  [[ -z "$WEB_PID" ]] || wait "$WEB_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
(
  cd "$ROOT/backend"
  exec "$PYTHON_BIN" -m uvicorn app.main:app --host "${API_BIND_HOST:-127.0.0.1}" --port "${API_PORT:-8000}" --workers "${API_WORKERS:-4}" --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"
) >"$ROOT/logs/api-prod.log" 2>&1 & API_PID=$!
(
  cd "$ROOT/backend"
  exec "$PYTHON_BIN" -m uvicorn app.web:app --host "${WEB_BIND_HOST:-127.0.0.1}" --port "${WEB_PORT:-8080}" --workers "${WEB_WORKERS:-2}" --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"
) >"$ROOT/logs/web-prod.log" 2>&1 & WEB_PID=$!
for _ in $(seq 1 40); do
  if curl -fsS "http://${API_BIND_HOST:-127.0.0.1}:${API_PORT:-8000}/health" >/dev/null 2>&1 && curl -fsS "http://${WEB_BIND_HOST:-127.0.0.1}:${WEB_PORT:-8080}/health" >/dev/null 2>&1; then break; fi
  if ! kill -0 "$API_PID" 2>/dev/null || ! kill -0 "$WEB_PID" 2>/dev/null; then
    echo "An application process exited during startup; inspect logs/" >&2; exit 1
  fi
  sleep 0.5
done
printf 'Pustakosh production processes are running.\nAPI: http://%s:%s\nFrontend: http://%s:%s\n' \
  "${API_BIND_HOST:-127.0.0.1}" "${API_PORT:-8000}" "${WEB_BIND_HOST:-127.0.0.1}" "${WEB_PORT:-8080}"
echo "Place Nginx/HAProxy with TLS, WAF and rate limits in front of these loopback listeners. Logs: $ROOT/logs"
# Exit if either service exits; keep this process suitable for systemd supervision.
wait -n "$API_PID" "$WEB_PID"
echo "A Pustakosh process exited; stopping its sibling." >&2
exit 1
