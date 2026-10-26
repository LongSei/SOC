"""Health & Status API Router for SOC Copilot."""
from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter

from app.backend.core.config import settings
from app.backend.core.database import get_sqlite_path

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "healthy",
        "service": "soc-copilot-backend",
        "version": "v0.1.0",
        "database": get_sqlite_path(),
        "model_version": settings.model_version,
        "policy_version": settings.policy_version,
        "timestamp_ms": int(time.time() * 1000),
    }
