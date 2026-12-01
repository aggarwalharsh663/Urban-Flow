# Urban Flow - Adaptive Traffic Signal System
# Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
#
# Original Author & Sole Intellectual Property Owner: Urban Flow
# Any additions, modifications, or contributed files to this project automatically
# and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.

"""
Comprehensive Security Verification Suite:
- SQL Injection resilience across rate limiter SQLite queries
- Universal Rate Limiting enforcement across all public endpoints
- Path Traversal & SPA catch-all boundary security
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from security_config import (
    ProcessSharedRateLimiter,
    SlidingWindowRateLimiter,
    GLOBAL_RATE_LIMITER,
    get_or_create_api_token,
)
from main import app

client = TestClient(app)
TOKEN = get_or_create_api_token()
AUTH_HEADERS = {"X-API-Token": TOKEN}


def test_sql_injection_in_rate_limiter(tmp_path: Path):
    """
    Verify that SQL injection payloads injected as client_key cannot alter,
    drop, or corrupt the SQLite rate limits table due to strict parameterized queries.
    """
    db_file = tmp_path / "test_sqli.sqlite3"
    limiter = ProcessSharedRateLimiter(db_path=db_file)

    sqli_payloads = [
        "' OR '1'='1",
        "admin'; DROP TABLE rate_limits; --",
        "'; DELETE FROM rate_limits; --",
        "' UNION SELECT 'injected', 9999999999.0; --",
        "' OR 1=1; --",
        "\" OR \"\"=\"",
        "1' AND sleep(5) --",
        "test_user'/*comment*/",
    ]

    for payload in sqli_payloads:
        # First request should be allowed
        allowed, retry_after = limiter.is_allowed(payload, max_requests=2, window_seconds=60)
        assert allowed is True
        assert retry_after == 0

        # Second request should be allowed
        allowed, retry_after = limiter.is_allowed(payload, max_requests=2, window_seconds=60)
        assert allowed is True

        # Third request MUST be rate limited (not bypassed by SQL injection)
        allowed, retry_after = limiter.is_allowed(payload, max_requests=2, window_seconds=60)
        assert allowed is False
        assert retry_after > 0

    # Verify database table structure remains intact and not dropped
    with sqlite3.connect(str(limiter.db_path)) as conn:
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='rate_limits'")
        assert cursor.fetchone() is not None, "rate_limits table was dropped or corrupted!"

        # Verify rows were inserted safely as string literals
        cursor = conn.execute("SELECT count(*) FROM rate_limits")
        count = cursor.fetchone()[0]
        assert count > 0, "No rows found in rate_limits table."


def test_oversized_and_invalid_client_keys(tmp_path: Path):
    """Verify that oversized or non-string client keys are handled gracefully."""
    db_file = tmp_path / "test_keys.sqlite3"
    limiter = ProcessSharedRateLimiter(db_path=db_file)

    # 10,000 character string
    huge_key = "A" * 10000
    allowed, _ = limiter.is_allowed(huge_key, max_requests=5, window_seconds=60)
    assert allowed is True

    # Empty string fallback
    allowed, _ = limiter.is_allowed("", max_requests=5, window_seconds=60)
    assert allowed is True

    # Non-string fallback
    allowed, _ = limiter.is_allowed(None, max_requests=5, window_seconds=60)  # type: ignore
    assert allowed is True


def test_health_endpoint_rate_limiting():
    """Verify that /api/health enforces rate limiting upon rapid requests."""
    GLOBAL_RATE_LIMITER.reset()
    # General limit is 120 per minute; verify rapid requests decrement correctly
    for _ in range(120):
        res = client.get("/api/health")
        assert res.status_code == 200

    # 121st request should be rate limited
    res = client.get("/api/health")
    assert res.status_code == 429
    assert "Retry-After" in res.headers
    assert "Too many requests" in res.json()["detail"]
    GLOBAL_RATE_LIMITER.reset()


def test_copyright_endpoint_rate_limiting():
    """Verify that /api/copyright enforces rate limiting upon rapid requests."""
    GLOBAL_RATE_LIMITER.reset()
    for _ in range(120):
        res = client.get("/api/copyright")
        assert res.status_code == 200

    res = client.get("/api/copyright")
    assert res.status_code == 429
    assert res.headers.get("Retry-After") is not None
    GLOBAL_RATE_LIMITER.reset()


def test_spa_and_path_traversal_returns_404():
    """Verify that arbitrary paths and path traversal attempts return clean 404s."""
    traversal_paths = [
        "/api/reports/../../etc/passwd",
        "/etc/shadow",
        "/windows/system32/cmd.exe",
        "/nonexistent_page_12345",
        "/api/unknown_endpoint",
        "/uploads/invalid_file.exe",
    ]

    for p in traversal_paths:
        res = client.get(p, headers=AUTH_HEADERS)
        assert res.status_code in {400, 404}, f"Path {p} returned unexpected status: {res.status_code}"
