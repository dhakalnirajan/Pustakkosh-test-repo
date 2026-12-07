"""Request envelope and per-process abuse guard. Edge gateway limits remain authoritative."""
from __future__ import annotations
import time, threading, uuid, logging
from datetime import datetime, timezone
import jwt
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from .config import settings

class SlidingWindowLimiter:
    """Redis-backed shared limiter; in-memory fallback is restricted to development."""
    _SCRIPT = """
    redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1] - ARGV[2])
    local count = redis.call('ZCARD', KEYS[1])
    if count >= tonumber(ARGV[3]) then return 0 end
    redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
    redis.call('PEXPIRE', KEYS[1], ARGV[2])
    return 1
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.events: dict[str, list[float]] = {}
        self.redis = None

    def _redis_client(self):
        if self.redis is None and settings.redis_url:
            from redis.asyncio import Redis
            self.redis = Redis.from_url(settings.redis_url, decode_responses=True,
                                        socket_connect_timeout=1.5, socket_timeout=1.5,
                                        health_check_interval=30)
        return self.redis

    async def allow(self, key: str, maximum: int, window: int = 60) -> bool:
        client = self._redis_client()
        if client is not None:
            import hashlib
            redis_key = "pustakosh:ratelimit:" + hashlib.sha256(key.encode()).hexdigest()
            now_ms = int(time.time() * 1000)
            try:
                result = await client.eval(self._SCRIPT, 1, redis_key, now_ms,
                                           window * 1000, maximum, uuid.uuid4().hex)
                return bool(result)
            except Exception:
                # Fail closed in production; local development remains usable without Redis.
                if settings.app_env.lower() == "production":
                    return False
        elif settings.app_env.lower() == "production":
            return False

        now = time.monotonic()
        with self.lock:
            values = [t for t in self.events.get(key, []) if now - t < window]
            if len(values) >= maximum:
                self.events[key] = values
                return False
            values.append(now)
            self.events[key] = values
            if len(self.events) > 20000:
                self.events = {k: v for k, v in self.events.items() if v and now - v[-1] < window}
            return True

limiter = SlidingWindowLimiter()
logger = logging.getLogger("pustakosh.http")

class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        started = time.perf_counter()
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        claims = {}
        if token:
            try:
                claims = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
                if claims.get("type") != "access": claims = {}
            except jwt.InvalidTokenError:
                claims = {}
        tenant_id = claims.get("tenant_id")
        user_id = claims.get("sub")
        request_id = request.headers.get("x-request-id", str(uuid.uuid4()))[:64]
        request_type = "recommendation" if "/recommendations" in request.url.path else ("catalog" if "/catalog" in request.url.path else "api")
        request.state.context = {
            "tenant_id": int(tenant_id) if tenant_id is not None else None,
            "user_id": str(user_id) if user_id is not None else None,
            "request_type": request_type,
            "catalog_scope": "tenant" if tenant_id is not None else "public",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": request_id,
        }
        if request.url.path.startswith("/api/v1/") and request.method not in {"OPTIONS"}:
            client_ip = request.client.host if request.client else "unknown"
            limited = False
            if request.url.path in {"/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/refresh"}:
                # Credential and account-creation endpoints are rate-limited by the edge peer IP.
                limited = not await limiter.allow(f"auth:{client_ip}", settings.auth_rate_per_minute)
            elif not request.url.path.startswith("/api/v1/auth/"):
                if request_type == "recommendation" and tenant_id is not None and user_id is not None:
                    # Independent tenant and user quotas protect GPU capacity from noisy neighbours.
                    limited = not await limiter.allow(f"tenant:{tenant_id}:recommendations", settings.tenant_recommendation_rate_per_minute)
                    if not limited:
                        limited = not await limiter.allow(f"tenant:{tenant_id}:user:{user_id}:recommendations", settings.recommendation_rate_per_minute)
                else:
                    key = f"ip:{client_ip}:{request.url.path.split('/')[3:5]}"
                    limited = not await limiter.allow(key, 180)
            if limited:
                return JSONResponse({"detail": "Rate limit exceeded", "request_id": request_id}, status_code=429, headers={"Retry-After": "60"})
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("request_failed", extra={
                "request_id": request_id, "method": request.method,
                "path": request.url.path, "event": "request_failed",
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            })
            raise
        response.headers["X-Request-ID"] = request_id
        if request.url.path not in {"/health", "/ready"}:
            logger.info("request_completed", extra={
                "request_id": request_id, "method": request.method,
                "path": request.url.path, "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "event": "request_completed",
            })
        cacheable_public_get = request.method == "GET" and request.url.path.startswith("/api/v1/catalog/") and tenant_id is None
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300" if cacheable_public_get else ("no-store" if request.url.path.startswith("/api/v1/") else response.headers.get("Cache-Control", "no-cache"))
        return response
