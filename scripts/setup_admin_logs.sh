#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_SRC="$ROOT/frontend/src"
LOG_FILE="$ROOT/logs/backend-dev.log"

mkdir -p "$ROOT/logs"
touch "$LOG_FILE"

echo "1. Creating backend log viewer router..."
cat <<'EOF' > "$BACKEND_DIR/app/admin_system_logs.py"
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

router = APIRouter(prefix="/api/v1/admin", tags=["admin-logs"])


def _resolve_log_path() -> Path:
    custom = os.environ.get("ADMIN_LOG_FILE")
    if custom:
        return Path(custom)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "backend-dev.log"


def _require_admin_if_available() -> Any:
    """Best-effort hook to reuse existing auth/admin guard if present."""
    try:
        from app import dependencies as deps  # type: ignore

        for fn_name in ("require_admin", "get_current_admin", "admin_required"):
            fn = getattr(deps, fn_name, None)
            if callable(fn):
                return Depends(fn)
    except Exception:
        pass
    return None


_admin_dep = _require_admin_if_available()
_router_deps = [_admin_dep] if _admin_dep is not None else []


@router.get("/system-logs", dependencies=_router_deps)
def get_system_logs(
    lines: int = Query(default=200, ge=1, le=2000),
    contains: str = Query(default="", max_length=200),
) -> dict[str, Any]:
    log_path = _resolve_log_path()
    if not log_path.exists():
        return {
            "file": str(log_path),
            "lines": [],
            "total_returned": 0,
            "note": "Log file does not exist yet.",
        }

    try:
        raw_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Unable to read log file: {exc}") from exc

    filtered = raw_lines[-lines:]
    if contains.strip():
        needle = contains.strip().lower()
        filtered = [line for line in filtered if needle in line.lower()]

    return {
        "file": str(log_path),
        "lines": filtered,
        "total_returned": len(filtered),
    }
EOF

echo "2. Registering router in backend/app/main.py (idempotent)..."
python3 - <<PY
from pathlib import Path

main_py = Path("$BACKEND_DIR/app/main.py")
content = main_py.read_text(encoding="utf-8")

import_stmt = "from app.admin_system_logs import router as admin_system_logs_router"
include_stmt = "app.include_router(admin_system_logs_router)"

if import_stmt not in content:
    content = import_stmt + "\n" + content

if include_stmt not in content:
    content = content + "\n\n" + include_stmt + "\n"

main_py.write_text(content, encoding="utf-8")
print("Updated backend/app/main.py")
PY

echo "3. Creating frontend AdminLogsPage at frontend/src/pages/AdminLogsPage.tsx..."
mkdir -p "$FRONTEND_SRC/pages"
cat <<'EOF' > "$FRONTEND_SRC/pages/AdminLogsPage.tsx"
import React, { useCallback, useEffect, useState } from "react";

interface LogsResponse {
  file: string;
  lines: string[];
  total_returned: number;
  note?: string;
}

const API_BASE =
  (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE_URL ||
  "http://127.0.0.1:8000";

export default function AdminLogsPage() {
  const [linesCount, setLinesCount] = useState<number>(200);
  const [filterText, setFilterText] = useState<string>("");
  const [autoRefresh, setAutoRefresh] = useState<boolean>(true);
  const [data, setData] = useState<LogsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);

  const fetchLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const token =
        localStorage.getItem("access_token") ||
        localStorage.getItem("token") ||
        "";
      const params = new URLSearchParams({
        lines: String(linesCount),
        contains: filterText,
      });
      const res = await fetch(`${API_BASE}/api/v1/admin/system-logs?${params.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`HTTP ${res.status}: ${body || res.statusText}`);
      }
      const json: LogsResponse = await res.json();
      setData(json);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load logs");
    } finally {
      setLoading(false);
    }
  }, [linesCount, filterText]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = window.setInterval(fetchLogs, 3000);
    return () => window.clearInterval(timer);
  }, [autoRefresh, fetchLogs]);

  return (
    <div style={{ padding: "1.5rem", fontFamily: "system-ui, sans-serif" }}>
      <h1>Admin System Logs</h1>
      {data?.file && (
        <p style={{ fontSize: "0.875rem", color: "#555" }}>
          Source: <code>{data.file}</code> ({data.total_returned} lines)
        </p>
      )}

      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem" }}>
        <input
          type="text"
          placeholder="Filter logs (e.g. /api/v1/catalog, 401, error)..."
          value={filterText}
          onChange={(e) => setFilterText(e.target.value)}
          style={{ padding: "0.45rem 0.7rem", minWidth: "260px" }}
        />
        <select
          value={linesCount}
          onChange={(e) => setLinesCount(Number(e.target.value))}
          style={{ padding: "0.45rem 0.7rem" }}
        >
          <option value={100}>Last 100 lines</option>
          <option value={200}>Last 200 lines</option>
          <option value={500}>Last 500 lines</option>
          <option value={1000}>Last 1000 lines</option>
        </select>
        <button type="button" onClick={fetchLogs} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh Now"}
        </button>
        <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
          <input
            type="checkbox"
            checked={autoRefresh}
            onChange={(e) => setAutoRefresh(e.target.checked)}
          />
          Auto-refresh (3s)
        </label>
      </div>

      {error && (
        <div style={{ padding: "0.75rem", background: "#fee2e2", color: "#991b1b", marginBottom: "1rem" }}>
          {error}
        </div>
      )}

      <pre
        style={{
          background: "#0f172a",
          color: "#e2e8f0",
          padding: "1rem",
          borderRadius: "8px",
          maxHeight: "70vh",
          overflow: "auto",
          fontSize: "0.8rem",
          lineHeight: 1.45,
        }}
      >
        {data?.lines?.length ? data.lines.join("\n") : data?.note || "No matching log lines."}
      </pre>
    </div>
  );
}
EOF

echo "Done! Wire <AdminLogsPage /> into your frontend router (e.g. /admin/logs)."
EOF
chmod +x "$ROOT/scripts/setup_admin_logs.sh"