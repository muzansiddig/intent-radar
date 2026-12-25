"""P1 Production Readiness Tests:
- Constant-time API key & Bearer token authentication
- Fail-closed startup guard when ENVIRONMENT=production without API_AUTH_KEY
- Sliding-window per-IP rate limiting (default + expensive endpoints, Retry-After header, IP isolation)
- Health endpoint metadata check
"""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.config import Settings
from app.middleware import (
    SlidingWindowRateLimiter,
    enforce_startup_security_policy,
    extract_api_key,
    verify_api_key_value,
)


def _make_request(headers: list[tuple[bytes, bytes]]) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/products",
        "headers": headers,
        "client": ("203.0.113.10", 12345),
    }
    return Request(scope)


def test_api_key_extraction_and_constant_time_verification():
    req_x = _make_request([(b"x-api-key", b"super-secret-123")])
    assert extract_api_key(req_x) == "super-secret-123"

    req_b = _make_request([(b"authorization", b"Bearer bearer-token-456")])
    assert extract_api_key(req_b) == "bearer-token-456"

    req_none = _make_request([])
    assert extract_api_key(req_none) is None

    assert verify_api_key_value("super-secret-123", "super-secret-123") is True
    assert verify_api_key_value("wrong-key", "super-secret-123") is False
    assert verify_api_key_value(None, "super-secret-123") is False
    # Empty expected key disables auth in local development mode
    assert verify_api_key_value(None, "") is True


def test_production_mode_fails_closed_without_api_auth_key(monkeypatch):
    monkeypatch.setattr(
        "app.middleware.get_settings",
        lambda: Settings(
            environment="production",
            api_auth_key="",
            database_url="postgresql://user:pass@ep-example.neon.tech/neondb?sslmode=require",
        ),
    )
    with pytest.raises(RuntimeError, match="SECURITY POLICY VIOLATION"):
        enforce_startup_security_policy()

    # Must also fail closed if SQLite is configured in production!
    monkeypatch.setattr(
        "app.middleware.get_settings",
        lambda: Settings(
            environment="production",
            api_auth_key="prod-secret-key",
            database_url="sqlite:////tmp/intent_intelligence.db",
        ),
    )
    with pytest.raises(RuntimeError, match="DATABASE POLICY VIOLATION"):
        enforce_startup_security_policy()

    # Passes cleanly when BOTH API_AUTH_KEY and PostgreSQL DATABASE_URL are provided
    monkeypatch.setattr(
        "app.middleware.get_settings",
        lambda: Settings(
            environment="production",
            api_auth_key="prod-secret-key",
            database_url="postgresql://user:pass@ep-example.neon.tech/neondb?sslmode=require",
        ),
    )
    enforce_startup_security_policy()


def test_sliding_window_rate_limiter_enforces_429_and_ip_isolation():
    limiter = SlidingWindowRateLimiter(redis_url="")
    assert limiter.backend_name == "in_memory"

    # Allow first 3 expensive calls for IP A
    for expected_rem in (2, 1, 0):
        allowed, remaining, retry_after = limiter.check("rl:expensive:203.0.113.1", limit=3, window_seconds=60)
        assert allowed is True
        assert remaining == expected_rem
        assert retry_after == 0

    # 4th call within window MUST be blocked with retry_after >= 1
    allowed, remaining, retry_after = limiter.check("rl:expensive:203.0.113.1", limit=3, window_seconds=60)
    assert allowed is False
    assert remaining == 0
    assert 1 <= retry_after <= 60

    # Different client IP B must remain unaffected
    allowed_b, remaining_b, _ = limiter.check("rl:expensive:203.0.113.2", limit=3, window_seconds=60)
    assert allowed_b is True
    assert remaining_b == 2
