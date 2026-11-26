"""Số liệu vận hành (issue #40/#44): GET /api/v1/metrics, cần quyền reader.

- ``durable``: đọc từ SQLite (bền qua restart): event/alert/prediction/brief/action/audit và
  hàng đợi (độ sâu, tuổi job lâu nhất, lỗi kết thúc).
- ``process``: bộ đếm trong process từ lúc khởi động (``since_ms``), reset khi restart: mã HTTP
  ingest (409/422/503/413/429), 413 body, 500.
Không có latency p95 ở đây: đo tải theo DEC05 (chưa chốt) bằng công cụ tải riêng.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from app.backend.core import counters
from app.backend.core.database import db_transaction
from app.backend.core.security import require_reader
from app.backend.repositories.db import SOCRepository

router = APIRouter(prefix="/api/v1", tags=["metrics"])


def _group(conn, sql: str) -> Dict[str, int]:
    return {str(row[0]): row[1] for row in conn.execute(sql).fetchall()}


def durable_metrics(db_path: str | None = None) -> Dict[str, Any]:
    repo = SOCRepository(db_path)
    with db_transaction(repo.db_path) as conn:
        scalar = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        data = {
            "events_total": scalar("SELECT COUNT(*) FROM events"),
            "predictions_by_status": _group(conn, "SELECT status, COUNT(*) FROM predictions GROUP BY status"),
            "ml_errors_by_code": _group(conn, "SELECT error_code, COUNT(*) FROM predictions "
                                              "WHERE status != 'success' GROUP BY error_code"),
            "alerts_total": scalar("SELECT COUNT(*) FROM alerts"),
            "alerts_by_priority": _group(conn, "SELECT priority, COUNT(*) FROM alerts GROUP BY priority"),
            "alerts_by_brief_status": _group(conn, "SELECT brief_status, COUNT(*) FROM alerts GROUP BY brief_status"),
            "alerts_by_case_status": _group(conn, "SELECT case_status, COUNT(*) FROM alerts GROUP BY case_status"),
            "analyst_actions_by_type": _group(conn, "SELECT action_type, COUNT(*) FROM analyst_actions "
                                                    "GROUP BY action_type"),
            "audit_by_event_type": _group(conn, "SELECT event_type, COUNT(*) FROM audit_logs GROUP BY event_type"),
        }
    data["brief_queue"] = repo.queue_metrics()
    return data


@router.get("/metrics", dependencies=[Depends(require_reader)])
def metrics() -> Dict[str, Any]:
    return {
        "durable": durable_metrics(),
        "process": {"since_ms": counters.STARTED_AT_MS, "counters": counters.snapshot()},
    }
