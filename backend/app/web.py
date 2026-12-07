"""Native (non-Docker) ASGI static frontend host for production deployments.

Terminate TLS and apply the edge WAF/rate limits in Nginx/HAProxy/Cloudflare.
The ASGI server binds to loopback by default; it is not intended to be exposed directly.
"""
from pathlib import Path
import os
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[2]
DIST = Path(os.getenv("FRONTEND_DIST", str(ROOT / "frontend" / "dist"))).resolve()

class FrontendSecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

async def health(_request: Request):
    return JSONResponse({"status": "ok", "service": "pustakosh-web"})

app = Starlette(routes=[], middleware=[Middleware(FrontendSecurityHeaders)])
app.add_route("/health", health, methods=["GET"])
app.mount("/", StaticFiles(directory=str(DIST), html=True, check_dir=False), name="frontend")
