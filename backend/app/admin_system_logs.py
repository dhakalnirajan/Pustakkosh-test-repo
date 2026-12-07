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
