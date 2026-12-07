#!/usr/bin/env bash
set -euo pipefail

python /opt/pustakosh/check-gpu.py
if (($#)); then
  exec "$@"
fi
if [[ -n "${GPU_COMMAND:-}" ]]; then
  exec /bin/bash -lc "$GPU_COMMAND"
fi
echo "No workload command supplied. Pass a command or set GPU_COMMAND." >&2
exit 64
