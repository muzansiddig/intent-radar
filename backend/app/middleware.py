"""Production API Security Middleware:
1. Constant-time API Key / Bearer Token authentication (fail-closed in production mode).
2. Sliding-window per-IP rate limiting (Redis-backed when available, thread-safe in-memory fallback)
   emitting standard X-RateLimit-Limit, X-RateLimit-Remaining, and Retry-After headers.
"""

from __future__ import annotations

import hmac
import threading
import time
from collections import deque
from typing import Callable

from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.config import get_settings

PUBLIC_EXEMPT_PATHS = {"/health", "/docs", "/redoc", "/openapi.json"}


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter with optional Redis ZSET backend."""

    def __init__(self, redis_url: str = ""):
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._redis = None
        if redis_url:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(redis_url, socket_connect_timeout=0.5, socket_timeout=0.5)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    @property
    def backend_name(self) -> str:
        return "redis" if self._redis is not None else "in_memory"

    def check(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
        """Return `(allowed, remaining, retry_after_seconds)`."""
        now = time.time()
        window_start = now - window_seconds

        if self._redis is not None:
            try:
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(key, 0, window_start)
                pipe.zcard(key)
                pipe.zadd(key, {f"{now:.6f}": now})
                pipe.expire(key, window_seconds + 5)
                _, current_count, _, _ = pipe.execute()
                if int(current_count) >= limit:
                    # Remove the over-limit probe we just added
                    self._redis.zrem(key, f"{now:.6f}")
                    oldest = self._redis.zrange(key, 0, 0, withscores=True)
                    retry_after = (
                        max(1, int(window_seconds - (now - float(oldest[0][1]))))
                        if oldest
                        else window_seconds
                    )
                    return False, 0, retry_after
                return True, max(0, limit - int(current_count) - 1), 0
            except Exception:
                # Fall back cleanly to in-memory limiter if Redis hiccups
                pass

        with self._lock:
            q = self._buckets.setdefault(key, deque())
            while q and q[0] <= window_start:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                return False, 0, retry_after
            q.append(now)
            return True, max(0, limit - len(q)), 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


_rate_limiter_instance: SlidingWindowRateLimiter | None = None


def get_rate_limiter() -> SlidingWindowRateLimiter:
    global _rate_limiter_instance
    if _rate_limiter_instance is None:
        settings = get_settings()
        # Only connect to Redis if explicitly configured outside default localhost dev
        use_redis = settings.redis_url if settings.environment == "production" else ""
        _rate_limiter_instance = SlidingWindowRateLimiter(redis_url=use_redis)
    return _rate_limiter_instance


def extract_api_key(request: Request) -> str | None:
    """Support both `X-API-Key: <key>` and `Authorization: Bearer <key>`."""
    header_key = request.headers.get("x-api-key")
    if header_key:
        return header_key.strip()
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def verify_api_key_value(provided: str | None, expected: str) -> bool:
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def enforce_startup_security_policy() -> None:
    """Fail closed if ENVIRONMENT=production is missing API_AUTH_KEY or PostgreSQL DATABASE_URL.
    SQLite and /tmp fallback are strictly disallowed in production."""
    settings = get_settings()
    if settings.environment.lower() == "production":
        if not settings.api_auth_key.strip():
            raise RuntimeError(
                "SECURITY POLICY VIOLATION: ENVIRONMENT=production requires a non-empty API_AUTH_KEY."
            )
        db_url = (settings.database_url or "").strip().lower()
        if not db_url.startswith(("postgresql://", "postgresql+", "postgres://")):
            raise RuntimeError(
                "DATABASE POLICY VIOLATION: ENVIRONMENT=production requires a PostgreSQL (Neon) "
                "DATABASE_URL. SQLite and /tmp fallback are strictly disabled in production."
            )


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class APIAuthAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Enforces API key auth (when configured) and per-IP sliding-window rate limits."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if request.method == "OPTIONS" or path in PUBLIC_EXEMPT_PATHS or not path.startswith("/api/"):
            return await call_next(request)

        settings = get_settings()

        # 1. API Key Authentication (always enforced when API_AUTH_KEY is configured)
        expected_key = settings.api_auth_key.strip()
        if expected_key:
            provided = extract_api_key(request)
            if not verify_api_key_value(provided, expected_key):
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Unauthorized: valid X-API-Key or Authorization Bearer token required."
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )

        # 2. Per-IP Sliding-Window Rate Limiting
        if settings.rate_limit_enabled:
            ip = _client_ip(request)
            is_expensive = request.method == "POST" and (
                path.startswith("/api/discovery/run")
                or path.startswith("/api/ml/")
                or path.endswith("/enrich")
            )
            limit = (
                settings.rate_limit_expensive_per_min
                if is_expensive
                else settings.rate_limit_default_per_min
            )
            bucket = "expensive" if is_expensive else "default"
            limiter = get_rate_limiter()
            allowed, remaining, retry_after = limiter.check(
                key=f"rl:{bucket}:{ip}", limit=limit, window_seconds=60
            )
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Rate limit exceeded ({limit} requests/min for {bucket} endpoints). Retry in {retry_after}s."
                    },
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )

            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            return response

        return await call_next(request)
