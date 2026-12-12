"""Truy vấn alert theo bộ lọc có schema (issue #195, Component C). Chỉ đọc.

Filter đến đây đã được kiểm theo ``llm/schemas/alert-filter.v1.schema.json``; module vẫn chỉ
dựng SQL từ tên cột cố định và đưa mọi giá trị qua tham số ``?`` (không nối chuỗi giá trị).
Thứ tự giống ``SOCRepository.list_alerts``: Priority, Score DESC (NULL cuối), Event ID, rồi
run_id/alert_id để phân trang ổn định.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from app.backend.core.database import db_transaction
from app.backend.models.contracts import AlertOutput, BriefStatus, CaseStatus, PriorityLevel

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_UNIT_MS = {"minutes": 60_000, "hours": 3_600_000, "days": 86_400_000}
# Cột cố định cho từng trường của filter; giá trị luôn là tham số.
_IN_COLUMNS = {
    "priority": "a.priority",
    "case_status": "a.case_status",
    "brief_status": "a.brief_status",
    "proto": "lower(json_extract(e.features_json, '$.proto'))",
    "service": "json_extract(e.features_json, '$.service')",
}
_ORDER = """
CASE a.priority WHEN 'Critical' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 WHEN 'Low' THEN 4
    WHEN 'Unscored' THEN 5 ELSE 6 END ASC,
(a.score IS NULL) ASC, a.score DESC, a.event_id ASC, a.run_id ASC, a.alert_id ASC
"""


def filter_where(flt: Dict[str, Any], now_ms: Optional[int] = None) -> Tuple[str, List[Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    for key, column in _IN_COLUMNS.items():
        values = flt.get(key)
        if values:
            clauses.append(f"{column} IN ({', '.join('?' for _ in values)})")
            params.extend(values)
    if flt.get("score_min") is not None:
        clauses.append("a.score >= ?")
        params.append(float(flt["score_min"]))
    if flt.get("score_max") is not None:
        clauses.append("a.score <= ?")
        params.append(float(flt["score_max"]))
    window = flt.get("created_within")
    if window:
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        clauses.append("a.created_at_ms >= ?")
        params.append(now_ms - int(window["amount"]) * _UNIT_MS[window["unit"]])
    return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), params


def search_alerts(flt: Dict[str, Any], *, offset: int = 0, db_path: Optional[str] = None,
                  now_ms: Optional[int] = None) -> Tuple[List[AlertOutput], int]:
    """(items, total) theo filter; total không phụ thuộc limit/offset."""
    limit = min(int(flt.get("limit") or DEFAULT_LIMIT), MAX_LIMIT)
    where, params = filter_where(flt, now_ms)
    base = "FROM alerts a LEFT JOIN events e ON a.run_id = e.run_id AND a.event_id = e.event_id"
    with db_transaction(db_path) as conn:
        total = int(conn.execute(f"SELECT COUNT(*) AS n {base} {where}", params).fetchone()["n"])
        rows = conn.execute(
            f"SELECT a.*, e.features_json {base} {where} ORDER BY {_ORDER} LIMIT ? OFFSET ?",
            [*params, limit, max(0, int(offset))],
        ).fetchall()
    items = [
        AlertOutput(
            alert_id=r["alert_id"], run_id=r["run_id"], event_id=r["event_id"],
            priority=PriorityLevel(r["priority"]), score=r["score"], policy_version=r["policy_version"],
            case_status=CaseStatus(r["case_status"]), brief_status=BriefStatus(r["brief_status"]),
            created_at_ms=r["created_at_ms"], updated_at_ms=r["updated_at_ms"],
            flow_features=json.loads(r["features_json"]) if r["features_json"] else None,
        )
        for r in rows
    ]
    return items, total
