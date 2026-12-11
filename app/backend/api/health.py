"""Health & Status API Router for SOC Copilot."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.backend import __version__
from app.backend.core.config import settings
from app.backend.core.database import get_sqlite_path
from app.backend.core.security import describe_auth, require_reader
from app.backend.services.event_validation import profile_status
from app.backend.services.policy_engine import POLICY_MODES


def _bundle_model_version() -> Any:
    """Read model_version from the configured bundle metadata."""
    try:
        bundle_dir = Path(settings.ml_bundle_dir or "ml/bundle").expanduser()
        if not bundle_dir.is_absolute():
            repo_root = Path(__file__).resolve().parents[3]
            bundle_dir = repo_root / bundle_dir

        metadata = json.loads(
            (bundle_dir / "metadata.json").read_text(encoding="utf-8")
        )
        if not isinstance(metadata, dict):
            return None
        return metadata.get("model_version")
    except (OSError, ValueError, TypeError, AttributeError):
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


def _detector_health() -> Dict[str, Any]:
    from app.backend.api.metrics import model_info
    from app.backend.services import monitor_status

    try:
        serving = monitor_status.serving_model(model_info())
    except Exception:  # noqa: BLE001 - không biết model đang chạy thì model_match = False, status không hỏng
        serving = None
    return monitor_status.detector_health(monitor_status.current(), settings.degraded_runbook_url, serving=serving)


router = APIRouter(tags=["health"])
status_router = APIRouter(prefix="/api/v1", tags=["health"])

SERVICE = "soc-copilot-backend"
VERSION = f"v{__version__}"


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
        # Cặp (bundle, ngưỡng) có được phép phục vụ không, kèm lý do khi /ready 503 (chỉ mode bundle).
        "ml_serving": _ml_serving_check() if settings.ml_adapter == "bundle" else None,
        "policy_mode": settings.policy_mode,
        "policy_version": settings.policy_version or POLICY_MODES.get(settings.policy_mode),
        "policy_validated": False,
        "event_validation": validation,
        "auth": describe_auth(),
        # Giữ cho UI cũ: true khi có profile JSON Schema (UI tắt nút gửi event giả).
        "event_schema_validation": validation["profile"] == "json-schema",
        "brief_worker": _brief_worker_status(),
        # F13: trạng thái detector từ file monitor-status.v1 (producer A). Trường ngoài contract catalog
        # (endpoint status không có schema trong contracts/); không đổi Event/Alert/BriefResult.
        "detector_health": _detector_health(),
        "limits": {"max_body_bytes": settings.max_body_bytes, "max_batch_events": settings.max_batch_events,
                   "ingest_rate_per_s": settings.ingest_rate_per_s, "brief_queue_max": settings.brief_queue_max},
        "timestamp_ms": int(time.time() * 1000),
    }


def _db_writable() -> bool:
    from app.backend.core.database import get_connection

    try:
        conn = get_connection()
        if conn.in_transaction:
            return True  # connection của thread này đang ghi: DB dùng được
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("SELECT COUNT(*) FROM alerts").fetchone()
        conn.rollback()
        return True
    except Exception:
        return False


def _ml_serving_check() -> Dict[str, Any]:
    """Adapter nạp được và cặp (bundle, ngưỡng) được phép phục vụ (services/ml_serving_guard.py)."""
    from app.backend.services.ml_serving_guard import ML_ADAPTER_LOAD_FAILED

    try:
        from app.backend.services.ml_adapter import build_ml_adapter

        adapter = build_ml_adapter()  # bundle được cache mỗi process
    except Exception as exc:
        return {"ok": False, "code": ML_ADAPTER_LOAD_FAILED, "error": type(exc).__name__}
    check = getattr(adapter, "serving_check", None)
    return check.as_dict() if check is not None else {"ok": True, "code": None}


def _ml_loadable() -> bool:
    return bool(_ml_serving_check()["ok"])


def _workers_ok() -> bool:
    if not settings.auto_dispatch_brief or settings.brief_worker in ("disabled", "mock") or not settings.brief_async:
        return True  # không cần thread nền
    from app.backend.services.brief_queue import get_brief_queue

    return get_brief_queue().running


def _brief_llm_configured() -> bool:
    """Mode LLM thật (SOC_BRIEF_WORKER=gemini, mọi LLM_PROVIDER): provider cần dùng đã đủ cấu hình.

    Thiếu key -> False (503) thay vì báo sẵn sàng rồi mọi brief failure ERR_LLM_CONFIG.
    Alert vẫn được ghi; chỉ trạng thái readiness phản ánh cấu hình sai.
    """
    if not settings.auto_dispatch_brief or settings.brief_worker != "gemini":
        return True
    try:
        from app.backend.services.brief_worker import get_brief_runner

        return get_brief_runner().config_error is None
    except Exception:
        return False


def _readiness() -> tuple:
    auth = describe_auth()
    ml = _ml_serving_check()
    checks = {
        "database_writable": _db_writable(),
        "event_schema_loaded": bool(profile_status()["available"]),
        "credentials_configured": auth["mode"] == "dev-open" or any(auth["credentials_per_role"].values()),
        "ml_adapter_loaded": bool(ml["ok"]),
        "brief_workers_running": _workers_ok(),
        "brief_llm_configured": _brief_llm_configured(),
    }
    reasons = {} if ml["ok"] else {"ml_adapter_loaded": ml.get("code")}
    return checks, reasons


def readiness_checks() -> Dict[str, bool]:
    return _readiness()[0]


@router.get("/ready")
def readiness() -> JSONResponse:
    """Readiness công khai cho probe/load balancer: boolean, 503 khi một kiểm tra fail.

    Khi fail có thể kèm ``reasons`` là mã lỗi cố định (ví dụ THRESHOLD_OVERRIDE_REGISTRY_MISMATCH),
    không có tên file, version hay số credential; chi tiết ở /api/v1/status (reader) và log.
    """
    checks, reasons = _readiness()
    ready = all(checks.values())
    body: Dict[str, Any] = {"ready": ready, "checks": checks}
    if reasons:
        body["reasons"] = reasons
    return JSONResponse(body, status_code=200 if ready else 503)
