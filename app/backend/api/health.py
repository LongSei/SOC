"""Health & Status API Router for SOC Copilot."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.backend.core.config import settings
from app.backend.core.database import get_sqlite_path
from app.backend.core.security import describe_auth, require_reader
from app.backend.services.event_validation import profile_status
from app.backend.services.policy_engine import POLICY_MODES


def _bundle_model_version() -> Any:
    """model_version thật của bundle B (đọc metadata, không tải model)."""
    try:
        from app.backend.services.brief_worker import ROOT

        return json.loads((ROOT / "ml" / "bundle" / "metadata.json").read_text(encoding="utf-8")).get("model_version")
    except (OSError, ValueError):
        return None


def _brief_worker_status() -> Dict[str, Any]:
    if not settings.auto_dispatch_brief or settings.brief_worker == "disabled":
        return {"mode": "disabled", "llm_real": False}
    if settings.brief_worker == "mock":
        return {"mode": "mock", "generator": "mock-llm-v1", "llm_real": False, "queue": _queue_status()}
    try:
        from app.backend.services.brief_worker import get_brief_runner

        return {**get_brief_runner().describe(), "async": settings.brief_async, "queue": _queue_status()}
    except Exception as exc:
        return {"mode": settings.brief_worker, "llm_real": False, "config_error": type(exc).__name__}

def _queue_status() -> Dict[str, Any]:
    from app.backend.repositories.db import SOCRepository
    from app.backend.services.brief_queue import get_brief_queue

    try:
        jobs = SOCRepository().queue_stats()
    except Exception as exc:
        return {"error": type(exc).__name__}
    return {"jobs": jobs, "worker_threads_running": get_brief_queue().running,
            "max_attempts": settings.brief_max_attempts, "lease_s": settings.brief_lease_s,
            "deadline_s": settings.brief_deadline_s}


router = APIRouter(tags=["health"])
status_router = APIRouter(prefix="/api/v1", tags=["health"])

SERVICE = "soc-copilot-backend"
VERSION = "v0.1.0"


@router.get("/health")
def health_check() -> Dict[str, Any]:
    """Liveness công khai: chỉ trạng thái + version, không lộ cấu hình/đường dẫn/credential.

    Chi tiết vận hành nằm ở GET /api/v1/status (cần quyền reader).
    """
    return {"status": "healthy", "service": SERVICE, "version": VERSION,
            "timestamp_ms": int(time.time() * 1000)}


@status_router.get("/status", dependencies=[Depends(require_reader)])
def system_status() -> Dict[str, Any]:
    validation = profile_status()
    return {
        "status": "healthy",
        "service": SERVICE,
        "version": VERSION,
        # Chỉ tên file: đường dẫn tuyệt đối không cần cho analyst.
        "database": Path(get_sqlite_path()).name,
        # Cấu hình đang dùng; model_version thật của bundle nằm trong từng Prediction/audit.
        "ml_adapter": settings.ml_adapter,
        "mock_model_version": settings.model_version if settings.ml_adapter == "mock" else None,
        "model_version": settings.model_version if settings.ml_adapter == "mock" else _bundle_model_version(),
        "policy_mode": settings.policy_mode,
        "policy_version": settings.policy_version or POLICY_MODES.get(settings.policy_mode),
        "policy_validated": False,
        "event_validation": validation,
        "auth": describe_auth(),
        # Giữ cho UI cũ: true khi có profile JSON Schema (UI tắt nút gửi event giả).
        "event_schema_validation": validation["profile"] == "json-schema",
        "brief_worker": _brief_worker_status(),
        "limits": {"max_body_bytes": settings.max_body_bytes, "max_batch_events": settings.max_batch_events,
                   "ingest_rate_per_s": settings.ingest_rate_per_s, "brief_queue_max": settings.brief_queue_max},
        "timestamp_ms": int(time.time() * 1000),
    }
