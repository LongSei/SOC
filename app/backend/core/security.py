"""Security gates and API key verification for SOC Copilot (Component C).

Inherited directly from OtelTrace security.py:
- Timing-attack safe comparisons using hmac.compare_digest
- Open in local development/mock when SOC_API_KEY is unset
- Enforces strict 401 Unauthorized when keys are configured
"""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException, Request

from app.backend.core.config import settings


def key_matches(supplied: Optional[str], expected: str) -> bool:
    """Safe key comparison. An empty expected key never matches via this function."""
    return bool(expected) and supplied is not None and hmac.compare_digest(supplied, expected)


def mutation_allowed(supplied: Optional[str]) -> bool:
    """Check if write/mutation action is permitted."""
    if not settings.api_key:
        return True
    return key_matches(supplied, settings.api_key)


async def require_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    """Require valid X-API-Key for analyst mutations when SOC_API_KEY is set."""
    if not mutation_allowed(x_api_key):
        raise HTTPException(status_code=401, detail="Valid X-API-Key required")


async def require_ingest_key(x_api_key: str | None = Header(default=None)) -> None:
    """Require valid X-API-Key on event ingestion when SOC_INGEST_API_KEY (or SOC_API_KEY) is set."""
    expected = settings.ingest_api_key or settings.api_key
    if expected and (x_api_key is None or not hmac.compare_digest(x_api_key, expected)):
        raise HTTPException(status_code=401, detail="Valid X-API-Key required for event ingestion")


async def require_worker_key(x_worker_key: str | None = Header(default=None)) -> None:
    """Require X-Worker-Key on BriefResult callbacks when SOC_WORKER_API_KEY is set.

    Key worker tách khỏi key analyst/ingest: key analyst không được ghi BriefResult và
    key worker không được thực hiện analyst action.
    """
    expected = settings.worker_api_key
    if expected and not key_matches(x_worker_key, expected):
        raise HTTPException(status_code=401, detail="Valid X-Worker-Key required for brief callback")
