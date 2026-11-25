"""Health & Status API Router for SOC Copilot."""
from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter

from app.backend.core.config import settings
from app.backend.core.database import get_sqlite_path
from app.backend.services.policy_engine import POLICY_MODES

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "healthy",
        "service": "soc-copilot-backend",
        "version": "v0.1.0",
        "database": get_sqlite_path(),
        # Cấu hình đang dùng; model_version thật của bundle nằm trong từng Prediction/audit.
        "ml_adapter": settings.ml_adapter,
        "mock_model_version": settings.model_version if settings.ml_adapter == "mock" else None,
        "policy_mode": settings.policy_mode,
        "policy_version": settings.policy_version or POLICY_MODES.get(settings.policy_mode),
        "policy_validated": False,
        "event_schema_validation": bool(settings.event_schema_path),
        "brief_worker": "in-process mock" if settings.auto_dispatch_brief else "disabled",
        "timestamp_ms": int(time.time() * 1000),
    }
