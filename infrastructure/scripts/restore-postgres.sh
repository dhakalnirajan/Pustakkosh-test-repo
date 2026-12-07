#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! -f "$1" ]]; then
  echo "Usage: RESTORE_CONFIRM=YES $0 path/to/backup.dump" >&2
  exit 64
fi
if [[ "${RESTORE_CONFIRM:-}" != "YES" ]]; then
  echo "Restore is destructive. Set RESTORE_CONFIRM=YES after validating the target and backup." >&2
  exit 77
fi
backup=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
test -s "$backup"
if [[ -f "$backup.sha256" ]]; then (cd "$(dirname "$backup")" && sha256sum -c "$(basename "$backup").sha256"); fi
restart_services() { docker compose start api proxy >/dev/null 2>&1 || true; }
trap restart_services EXIT
echo "Stopping API/proxy to prevent writes during restore."
docker compose stop api proxy
docker compose exec -T db pg_restore --clean --if-exists --no-owner -U pustakosh -d pustakosh < "$backup"
docker compose start api proxy
trap - EXIT
echo "Restore command completed. Verify health, row counts, and application behavior before reopening traffic."
