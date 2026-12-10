"""Repository for SOC Copilot application state.

Enforces:
- Idempotency key (run_id, event_id): duplicate payload is ignored gracefully, differing payload raises conflict.
- Sorting invariant: Priority (Critical > High > Medium > Low > Unscored), then Score DESC, then Event ID ASC.
- Full audit and traceability records.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.backend.core.config import settings
from app.backend.core.database import db_transaction
from app.backend.models.contracts import (
    ActionType,
    AlertOutput,
    BriefJob,
    BriefResultInput,
    BriefStatus,
    CaseStatus,
    EventInput,
    PredictionResult,
    PriorityLevel,
)
from app.backend.services.event_validation import FORBIDDEN_KEYS


class ConflictError(Exception):
    """Raised when an event ID exists with a conflicting payload."""
    pass


class UnknownJobError(Exception):
    """Raised when a BriefResult references a job that C never created."""
    pass


class BriefResultRejected(Exception):
    """Raised when a BriefResult is structurally inconsistent (wrong version/status)."""
    pass


class InvalidTransition(Exception):
    """Action không hợp lệ với case_status hiện tại (409)."""

    def __init__(self, current, action):
        super().__init__(f"INVALID_TRANSITION:{current.value}->{action.value}")
        self.current = current
        self.action = action


QUEUE_FULL_ERROR = "ERR_QUEUE_FULL"
SUPPORTED_BRIEF_SCHEMA_VERSIONS = {"1.0.0"}
_BRIEF_COMPARE_FIELDS = (
    "alert_id", "run_id", "event_id", "status", "schema_version", "summary", "uncertainty",
    "error_code", "model_version", "prompt_version", "corpus_version", "index_version",
)
_TRACE_BRIEF_STATES = {"ready": "brief_ready", "failed": "brief_failed", "pending": "brief_pending",
                       "not_requested": "brief_not_requested"}
_TRACE_COLUMNS = (
    "p.status AS pred_status, p.score, p.binary_prediction, p.model_version, p.preprocessing_version, "
    "p.feature_schema_version, p.error_code, a.alert_id, a.priority, a.policy_version, a.brief_status "
    "FROM events e LEFT JOIN predictions p ON p.run_id=e.run_id AND p.event_id=e.event_id "
    "LEFT JOIN alerts a ON a.run_id=e.run_id AND a.event_id=e.event_id "
)


def _trace_state(pred_status: Optional[str], alert_id: Optional[str], brief_status: Optional[str],
                 not_flagged: bool) -> str:
    """Trạng thái event dùng chung cho event trace và danh sách event theo run."""
    if pred_status is None:
        return "processing"
    if pred_status == "error":
        return "unscored" if alert_id is not None else "processing"
    if alert_id is None:
        # A persisted prediction is not yet a policy verdict while ingest is in progress.
        return "not_flagged" if not_flagged else "processing"
    return _TRACE_BRIEF_STATES.get(brief_status, "internal_error")


def _prediction_view(row) -> Optional[Dict[str, Any]]:
    if row["pred_status"] is None:
        return None
    return {"status": row["pred_status"], "score": row["score"], "binary_prediction": row["binary_prediction"],
            "model_version": row["model_version"], "preprocessing_version": row["preprocessing_version"],
            "feature_schema_version": row["feature_schema_version"], "error_code": row["error_code"]}


IN_PROCESS_BRIEF_USER = "system-brief-worker"


def brief_result_audit_details(res: Any) -> Dict[str, Any]:
    """Chi tiết audit BRIEF_RESULT_RECEIVED, dùng chung cho callback D và worker in-process (F2)."""
    return {
        "job_id": res.job_id,
        "run_id": res.run_id,
        "event_id": res.event_id,
        "status": res.status,
        "error_code": res.error_code,
        "model_version": res.model_version,
        "prompt_version": res.prompt_version,
        "corpus_version": res.corpus_version,
        "index_version": res.index_version,
    }


class SOCRepository:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path

    # ====================================================
    # EVENTS & IDEMPOTENCY
    # ====================================================
    def save_event(self, event: EventInput) -> Tuple[bool, str]:
        """Save an incoming event.

        Returns (is_new, status):
        - (True, "created") if newly inserted.
        - (False, "duplicate") if identical payload already exists (idempotent).
        Raises ConflictError if (run_id, event_id) exists with a different payload
        (features, replay_timestamp hoặc schema_version): fingerprint toàn Event.
        """
        now_ms = int(time.time() * 1000)
        features_json = json.dumps(event.features, sort_keys=True)

        with db_transaction(self.db_path) as conn:
            # Giữ write lock từ lúc đọc tới lúc ghi: hai request cùng key không cùng thấy "chưa có".
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT features_json, replay_timestamp, schema_version FROM events WHERE run_id = ? AND event_id = ?",
                (event.run_id, event.event_id),
            ).fetchone()

            if row:
                same_payload = (
                    row["features_json"] == features_json
                    and row["replay_timestamp"] == event.replay_timestamp
                    and row["schema_version"] == event.schema_version
                )
                if same_payload:
                    return False, "duplicate"
                raise ConflictError(
                    f"Conflict: Event ({event.run_id}, {event.event_id}) already exists with different payload."
                )

            conn.execute(
                """
                INSERT INTO events (run_id, event_id, schema_version, replay_timestamp, features_json, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.run_id,
                    event.event_id,
                    event.schema_version,
                    event.replay_timestamp,
                    features_json,
                    now_ms,
                ),
            )
            return True, "created"

    def get_event_trace(self, run_id: str, event_id: str) -> Optional[Dict[str, Any]]:
        """Reader projection for A reconciliation, including non-alert events; no raw features."""
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT e.run_id, e.event_id, " + _TRACE_COLUMNS + "WHERE e.run_id=? AND e.event_id=?",
                (run_id, event_id)).fetchone()
            if row is None:
                return None
            job = conn.execute(
                "SELECT job_id, status, attempts FROM brief_jobs WHERE run_id=? AND event_id=? "
                "ORDER BY created_at_ms DESC, job_id LIMIT 1",
                (run_id, event_id),
            ).fetchone()
            not_flagged = False
            if row["alert_id"] is None and row["pred_status"] == "success":
                audits = conn.execute(
                    "SELECT details_json FROM audit_logs WHERE event_type='EVENT_NOT_FLAGGED' "
                    "AND entity_id=?",
                    (event_id,),
                ).fetchall()
                for audit in audits:
                    try:
                        details = json.loads(audit["details_json"])
                    except (ValueError, TypeError):
                        continue
                    if (
                        isinstance(details, dict)
                        and details.get("run_id") == run_id
                        and details.get("event_id") == event_id
                    ):
                        not_flagged = True
                        break
            state = _trace_state(row["pred_status"], row["alert_id"], row["brief_status"], not_flagged)
            prediction = _prediction_view(row)
            return {"run_id": row["run_id"], "event_id": row["event_id"], "state": state,
                    "alert_id": row["alert_id"], "job_id": job["job_id"] if job else None,
                    "priority": row["priority"], "policy_version": row["policy_version"],
                    "prediction": prediction, "job_status": job["status"] if job else None,
                    "job_attempts": job["attempts"] if job else 0}

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Liệt kê các run_id đã ingest kèm thống kê event/alert cho UI."""
        with db_transaction(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT e.run_id,
                       COUNT(*) AS total_events,
                       COUNT(a.alert_id) AS alert_count,
                       SUM(CASE WHEN a.priority = 'Unscored' THEN 1 ELSE 0 END) AS unscored_count,
                       MAX(e.created_at_ms) AS last_event_at_ms
                FROM events e
                LEFT JOIN alerts a ON a.run_id = e.run_id AND a.event_id = e.event_id
                GROUP BY e.run_id
                ORDER BY last_event_at_ms DESC, e.run_id ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [
                {
                    "run_id": r["run_id"],
                    "total_events": r["total_events"],
                    "alert_count": r["alert_count"],
                    "unscored_count": r["unscored_count"] or 0,
                    "last_event_at_ms": r["last_event_at_ms"],
                }
                for r in rows
            ]

    def list_run_events(self, run_id: str, limit: int = 100,
                        after: int = 0) -> Tuple[List[Dict[str, Any]], Optional[int]]:
        """Danh sách event của một run cho reader (issue #120), phân trang theo thứ tự nhận.

        Thứ tự là ``rowid`` của bảng events: SQLite cấp rowid trong write lock (BEGIN IMMEDIATE
        của ``save_event``), nên event commit sau luôn có rowid lớn hơn event đã trả; event không
        bao giờ bị xóa nên rowid không bị dùng lại. ``created_at_ms`` không dùng làm khóa vì được
        lấy trước khi giữ lock (hai request có thể commit ngược thứ tự thời gian).
        Trả (items, seq cuối nếu còn trang sau, ngược lại None). ``features`` là feature đã lưu,
        bỏ mọi khóa nhãn (label/attack_cat/ground_truth/target) dù ingest đã chặn từ trước.
        """
        with db_transaction(self.db_path) as conn:
            rows = conn.execute(
                "SELECT e.rowid AS seq, e.event_id, e.schema_version, e.features_json, e.created_at_ms, "
                + _TRACE_COLUMNS + "WHERE e.run_id=? AND e.rowid>? ORDER BY e.rowid LIMIT ?",
                (run_id, after, limit + 1)).fetchall()
            has_more = len(rows) > limit
            rows = rows[:limit]
            candidates = [r["event_id"] for r in rows if r["alert_id"] is None and r["pred_status"] == "success"]
            not_flagged = set()
            if candidates:
                audits = conn.execute(
                    "SELECT entity_id, details_json FROM audit_logs WHERE event_type='EVENT_NOT_FLAGGED' "
                    f"AND entity_id IN ({','.join('?' * len(candidates))})", candidates).fetchall()
                for audit in audits:
                    try:
                        details = json.loads(audit["details_json"])
                    except (ValueError, TypeError):
                        continue
                    if (isinstance(details, dict) and details.get("run_id") == run_id
                            and details.get("event_id") == audit["entity_id"]):
                        not_flagged.add(audit["entity_id"])
            items = []
            for r in rows:
                features = json.loads(r["features_json"])
                items.append({
                    "event_id": r["event_id"], "received_at_ms": r["created_at_ms"],
                    "schema_version": r["schema_version"],
                    "state": _trace_state(r["pred_status"], r["alert_id"], r["brief_status"],
                                          r["event_id"] in not_flagged),
                    "prediction": _prediction_view(r), "alert_id": r["alert_id"], "priority": r["priority"],
                    "policy_version": r["policy_version"], "brief_status": r["brief_status"],
                    "features": {k: v for k, v in features.items() if str(k).lower() not in FORBIDDEN_KEYS},
                })
        return items, (rows[-1]["seq"] if has_more and rows else None)

    def get_event(self, run_id: str, event_id: str) -> Optional[Dict[str, Any]]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE run_id = ? AND event_id = ?",
                (run_id, event_id),
            ).fetchone()
            if not row:
                return None
            return {
                "run_id": row["run_id"],
                "event_id": row["event_id"],
                "schema_version": row["schema_version"],
                "replay_timestamp": row["replay_timestamp"],
                "features": json.loads(row["features_json"]),
                "created_at_ms": row["created_at_ms"],
            }

    # ====================================================
    # PREDICTIONS
    # ====================================================
    def save_prediction(self, pred: PredictionResult) -> PredictionResult:
        return self.insert_prediction_once(pred)[0]

    def insert_prediction_once(self, pred: PredictionResult) -> Tuple[PredictionResult, bool]:
        """Lưu Prediction một lần cho (run_id, event_id). Returns (bản đã lưu, inserted).

        Lần ghi đầu thắng: retry/khôi phục đồng thời không ghi đè kết quả đã dùng để quyết định alert.
        """
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO predictions 
                (run_id, event_id, status, binary_prediction, score, score_type, model_version, preprocessing_version, feature_schema_version, error_code, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pred.run_id,
                    pred.event_id,
                    pred.status,
                    pred.binary_prediction,
                    pred.score,
                    pred.score_type,
                    pred.model_version,
                    pred.preprocessing_version,
                    pred.feature_schema_version,
                    pred.error_code,
                    now_ms,
                ),
            )
            inserted = cur.rowcount == 1
        return self.get_prediction(pred.run_id, pred.event_id) or pred, inserted

    def get_prediction(self, run_id: str, event_id: str) -> Optional[PredictionResult]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM predictions WHERE run_id = ? AND event_id = ?",
                (run_id, event_id),
            ).fetchone()
            if not row:
                return None
            return PredictionResult(
                run_id=row["run_id"],
                event_id=row["event_id"],
                status=row["status"],
                binary_prediction=row["binary_prediction"],
                score=row["score"],
                score_type=row["score_type"] or "risk_score",
                model_version=row["model_version"],
                preprocessing_version=row["preprocessing_version"] or "unavailable",
                feature_schema_version=row["feature_schema_version"] or "1.0.0",
                error_code=row["error_code"],
            )

    # ====================================================
    # ALERTS
    # ====================================================
    def save_alert(self, *args: Any, **kwargs: Any) -> AlertOutput:
        """Tương thích ngược (prototype/runtime.py): trả alert của Event, không ghi đè alert cũ."""
        return self.create_alert_once(*args, **kwargs)[0]

    def create_alert_once(
        self,
        alert_id: str,
        run_id: str,
        event_id: str,
        priority: PriorityLevel,
        score: Optional[float],
        policy_version: str,
        case_status: CaseStatus = CaseStatus.OPEN,
        brief_status: BriefStatus = BriefStatus.NOT_REQUESTED,
        job: Optional[BriefJob] = None,
        queue_max: int = 0,
        audit: Optional[Tuple[str, str, Dict[str, Any]]] = None,
    ) -> Tuple[AlertOutput, bool]:
        """Tạo alert duy nhất cho (run_id, event_id), kèm BriefJob trong CÙNG transaction.

        Returns (alert, created). Nếu request khác đã tạo alert cho cùng event (UNIQUE index),
        trả alert đã có với created=False; không bao giờ ghi đè alert/case/brief status cũ.
        Có ``job``: alert (brief_status=pending) và job (queued) cùng commit (outbox), nên crash
        không để lại alert chờ brief mà không có job, hay job không có alert.
        ``queue_max`` > 0: hàng đợi đã có >= queue_max job queued/leased -> alert VẪN được ghi,
        job được ghi rồi kết thúc ngay (failed, ERR_QUEUE_FULL), brief failed. Không từ chối ingest.
        ``audit`` = (event_type, user_id, details): chỉ khi alert được tạo, ghi audit trong CÙNG
        transaction (F5), nên dừng giữa chừng không để lại alert thiếu audit ingest. ``details``
        được thêm ``brief_status`` của alert tại lúc commit (pending/failed/not_requested); kết quả
        brief về sau có audit BRIEF_RESULT_RECEIVED riêng.
        """
        now_ms = int(time.time() * 1000)
        if job is not None:
            brief_status = BriefStatus.PENDING
        with db_transaction(self.db_path) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO alerts 
                (alert_id, run_id, event_id, priority, score, policy_version, case_status, brief_status, created_at_ms, updated_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert_id,
                    run_id,
                    event_id,
                    priority.value,
                    score,
                    policy_version,
                    case_status.value,
                    brief_status.value,
                    now_ms,
                    now_ms,
                ),
            )
            created = cur.rowcount == 1
            if created and job is not None:
                self._insert_job(conn, job, now_ms)
                if queue_max > 0:
                    active = conn.execute(
                        "SELECT COUNT(*) FROM brief_jobs WHERE status IN ('queued', 'leased') AND job_id != ?",
                        (job.job_id,),
                    ).fetchone()[0]
                    if active >= queue_max:
                        row = conn.execute("SELECT * FROM brief_jobs WHERE job_id = ?", (job.job_id,)).fetchone()
                        self._terminate_job(conn, row, "failed", QUEUE_FULL_ERROR, now_ms)
            if created and audit is not None:
                event_type, user_id, details = audit
                current = conn.execute("SELECT brief_status FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
                self._insert_audit(conn, event_type, alert_id, user_id,
                                   {**details, "brief_status": current["brief_status"]}, now_ms)
        if created:
            return self.get_alert(alert_id), True  # type: ignore[return-value]
        return self.get_alert_by_event(run_id, event_id), False  # type: ignore[return-value]

    def get_alert(self, alert_id: str) -> Optional[AlertOutput]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT a.*, e.features_json 
                FROM alerts a
                LEFT JOIN events e ON a.run_id = e.run_id AND a.event_id = e.event_id
                WHERE a.alert_id = ?
                """,
                (alert_id,),
            ).fetchone()
            if not row:
                return None
            features = json.loads(row["features_json"]) if row["features_json"] else None
            return AlertOutput(
                alert_id=row["alert_id"],
                run_id=row["run_id"],
                event_id=row["event_id"],
                priority=PriorityLevel(row["priority"]),
                score=row["score"],
                policy_version=row["policy_version"],
                case_status=CaseStatus(row["case_status"]),
                brief_status=BriefStatus(row["brief_status"]),
                created_at_ms=row["created_at_ms"],
                updated_at_ms=row["updated_at_ms"],
                flow_features=features,
            )

    def get_alert_by_event(self, run_id: str, event_id: str) -> Optional[AlertOutput]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT alert_id FROM alerts WHERE run_id = ? AND event_id = ?",
                (run_id, event_id),
            ).fetchone()
            if not row:
                return None
            return self.get_alert(row["alert_id"])

    @staticmethod
    def _alert_filter_clause(
        priority: Optional[str], case_status: Optional[str], brief_status: Optional[str]
    ) -> Tuple[str, List[Any]]:
        """WHERE dùng chung cho list_alerts và count_alerts để tổng luôn khớp danh sách."""
        clauses = []
        params: List[Any] = []
        if priority:
            clauses.append("a.priority = ?")
            params.append(priority)
        if case_status:
            clauses.append("a.case_status = ?")
            params.append(case_status)
        if brief_status:
            clauses.append("a.brief_status = ?")
            params.append(brief_status)
        return (f"WHERE {' AND '.join(clauses)}" if clauses else ""), params

    def count_alerts(
        self,
        priority: Optional[str] = None,
        case_status: Optional[str] = None,
        brief_status: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Đếm alert theo cùng bộ lọc với list_alerts, không phụ thuộc limit/offset.

        Trả tổng và phân rã theo priority, case_status, brief_status (chỉ đếm, không đổi dữ liệu).
        """
        where_clause, params = self._alert_filter_clause(priority, case_status, brief_status)
        by_priority = {p.value: 0 for p in PriorityLevel}
        by_case_status = {c.value: 0 for c in CaseStatus}
        by_brief_status = {b.value: 0 for b in BriefStatus}
        total = 0
        with db_transaction(self.db_path) as conn:
            rows = conn.execute(
                f"SELECT a.priority, a.case_status, a.brief_status, COUNT(*) AS n FROM alerts a "
                f"{where_clause} GROUP BY a.priority, a.case_status, a.brief_status",
                params,
            ).fetchall()
        for r in rows:
            n = int(r["n"])
            total += n
            by_priority[r["priority"]] = by_priority.get(r["priority"], 0) + n
            by_case_status[r["case_status"]] = by_case_status.get(r["case_status"], 0) + n
            by_brief_status[r["brief_status"]] = by_brief_status.get(r["brief_status"], 0) + n
        return {
            "total": total,
            "by_priority": by_priority,
            "by_case_status": by_case_status,
            "by_brief_status": by_brief_status,
        }

    def list_alerts(
        self,
        priority: Optional[str] = None,
        case_status: Optional[str] = None,
        brief_status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[AlertOutput]:
        """List alerts according to policy invariant:

        Order: Priority (Critical > High > Medium > Low > Unscored), then Score DESC with NULL score
        last inside a priority, then Event ID ASC; run_id/alert_id close ties so pagination is stable.
        """
        priority_order = """
        CASE a.priority
            WHEN 'Critical' THEN 1
            WHEN 'High' THEN 2
            WHEN 'Medium' THEN 3
            WHEN 'Low' THEN 4
            WHEN 'Unscored' THEN 5
            ELSE 6
        END ASC
        """
        where_clause, params = self._alert_filter_clause(priority, case_status, brief_status)
        query = f"""
        SELECT a.*, e.features_json 
        FROM alerts a
        LEFT JOIN events e ON a.run_id = e.run_id AND a.event_id = e.event_id
        {where_clause}
        ORDER BY {priority_order}, (a.score IS NULL) ASC, a.score DESC, a.event_id ASC,
                 a.run_id ASC, a.alert_id ASC
        LIMIT ? OFFSET ?
        """
        params.extend([min(limit, 500), offset])

        with db_transaction(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
            items = []
            for r in rows:
                features = json.loads(r["features_json"]) if r["features_json"] else None
                items.append(
                    AlertOutput(
                        alert_id=r["alert_id"],
                        run_id=r["run_id"],
                        event_id=r["event_id"],
                        priority=PriorityLevel(r["priority"]),
                        score=r["score"],
                        policy_version=r["policy_version"],
                        case_status=CaseStatus(r["case_status"]),
                        brief_status=BriefStatus(r["brief_status"]),
                        created_at_ms=r["created_at_ms"],
                        updated_at_ms=r["updated_at_ms"],
                        flow_features=features,
                    )
                )
            return items

    def update_alert_case_status(self, alert_id: str, new_status: CaseStatus) -> bool:
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            res = conn.execute(
                "UPDATE alerts SET case_status = ?, updated_at_ms = ? WHERE alert_id = ?",
                (new_status.value, now_ms, alert_id),
            )
            return res.rowcount > 0

    def update_alert_brief_status(self, alert_id: str, new_status: BriefStatus) -> bool:
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            res = conn.execute(
                "UPDATE alerts SET brief_status = ?, updated_at_ms = ? WHERE alert_id = ?",
                (new_status.value, now_ms, alert_id),
            )
            return res.rowcount > 0

    def fail_pending_briefs(self) -> int:
        """Sau restart, job nền đang dở không còn worker: đánh failed, giữ alert, không tự gọi lại LLM."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            res = conn.execute(
                "UPDATE alerts SET brief_status = ?, updated_at_ms = ? WHERE brief_status = ?",
                (BriefStatus.FAILED.value, now_ms, BriefStatus.PENDING.value),
            )
            return res.rowcount

    # ====================================================
    # BRIEF JOBS & RESULTS (Component D Integration)
    # ====================================================
    def _insert_job(self, conn, job: BriefJob, now_ms: int) -> None:
        deadline_ms = now_ms + int(settings.brief_deadline_s * 1000)
        conn.execute(
            """
            INSERT OR IGNORE INTO brief_jobs
            (job_id, alert_id, run_id, event_id, allowed_evidence_json, prediction_json, priority,
             created_at_ms, status, attempts, max_attempts, available_at_ms, deadline_ms, updated_at_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?, ?)
            """,
            (
                job.job_id, job.alert_id, job.run_id, job.event_id,
                json.dumps(job.allowed_evidence), json.dumps(job.prediction), job.priority,
                now_ms, max(1, settings.brief_max_attempts), now_ms, deadline_ms, now_ms,
            ),
        )
        conn.execute(
            "UPDATE alerts SET brief_status = ?, updated_at_ms = ? WHERE alert_id = ? AND brief_status = ?",
            (BriefStatus.PENDING.value, now_ms, job.alert_id, BriefStatus.NOT_REQUESTED.value),
        )

    def save_brief_job(self, job: BriefJob) -> None:
        """Đưa job vào hàng đợi (queued) và đặt alert pending. Không ghi đè job đã có."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            self._insert_job(conn, job, now_ms)

    @staticmethod
    def _job_from_row(row) -> BriefJob:
        return BriefJob(
            job_id=row["job_id"], run_id=row["run_id"], event_id=row["event_id"], alert_id=row["alert_id"],
            allowed_evidence=json.loads(row["allowed_evidence_json"]),
            prediction=json.loads(row["prediction_json"]), priority=row["priority"],
        )

    def _terminate_job(self, conn, row, status: str, error: str, now_ms: int) -> None:
        conn.execute(
            "UPDATE brief_jobs SET status = ?, last_error = ?, lease_until_ms = NULL, updated_at_ms = ? "
            "WHERE job_id = ?",
            (status, error, now_ms, row["job_id"]),
        )
        conn.execute(
            "UPDATE alerts SET brief_status = ?, updated_at_ms = ? WHERE alert_id = ? AND brief_status = ?",
            (BriefStatus.FAILED.value, now_ms, row["alert_id"], BriefStatus.PENDING.value),
        )

    def claim_brief_job(self, job_id: Optional[str] = None) -> Optional[Tuple[BriefJob, int]]:
        """Nhận lease một job (queued, hoặc leased đã hết hạn lease). Returns (job, attempt).

        Job quá deadline -> expired; hết attempts -> failed; cả hai đặt alert brief failed và
        KHÔNG đụng alert/priority/score/case. Mỗi lần nhận lease tăng attempts (giới hạn retry).
        """
        lease_ms = int(settings.brief_lease_s * 1000)
        while True:
            now_ms = int(time.time() * 1000)
            with db_transaction(self.db_path) as conn:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                query = (
                    "SELECT * FROM brief_jobs WHERE ((status = 'queued' AND available_at_ms <= ?) "
                    "OR (status = 'leased' AND lease_until_ms < ?))"
                )
                params: List[Any] = [now_ms, now_ms]
                if job_id is not None:
                    query += " AND job_id = ?"
                    params.append(job_id)
                row = conn.execute(query + " ORDER BY created_at_ms, job_id LIMIT 1", params).fetchone()
                if row is None:
                    return None
                if row["deadline_ms"] is not None and now_ms > row["deadline_ms"]:
                    self._terminate_job(conn, row, "expired", "ERR_BRIEF_DEADLINE", now_ms)
                    continue
                if row["attempts"] >= row["max_attempts"]:
                    self._terminate_job(conn, row, "failed", row["last_error"] or "ERR_BRIEF_ATTEMPTS", now_ms)
                    continue
                attempt = row["attempts"] + 1
                conn.execute(
                    "UPDATE brief_jobs SET status = 'leased', attempts = ?, lease_until_ms = ?, updated_at_ms = ? "
                    "WHERE job_id = ?",
                    (attempt, now_ms + lease_ms, now_ms, row["job_id"]),
                )
                return self._job_from_row(row), attempt

    def _lease_is_current(self, conn, job_id: str, attempt: int) -> bool:
        row = conn.execute("SELECT status, attempts FROM brief_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return bool(row) and row["status"] == "leased" and row["attempts"] == attempt

    def complete_brief_job(self, job_id: str, attempt: int, result: Any) -> str:
        """Ghi kết quả của lần xử lý ``attempt``. Returns "stored" hoặc "stale".

        Lease đã bị nhận lại (attempt mới hơn) hoặc job đã kết thúc -> "stale", không ghi:
        kết quả cũ không đè kết quả mới. Đi qua ``save_brief_result`` để hook của D vẫn chạy.
        Ghi audit BRIEF_RESULT_RECEIVED trong CÙNG transaction (F2), cùng loại với callback D.
        """
        with db_transaction(self.db_path) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            if not self._lease_is_current(conn, job_id, attempt):
                return "stale"
            self.save_brief_result(result)
            self._insert_audit(
                conn, "BRIEF_RESULT_RECEIVED", result.alert_id, IN_PROCESS_BRIEF_USER,
                {**brief_result_audit_details(result), "delivery": "in-process", "attempt": attempt},
                int(time.time() * 1000),
            )
            return "stored"

    def retry_or_fail_brief_job(self, job_id: str, attempt: int, error: str) -> str:
        """Lỗi tạm thời khi xử lý/ghi: trả job về queued có backoff, hoặc failed nếu hết attempts."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM brief_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None or row["status"] != "leased" or row["attempts"] != attempt:
                return "stale"
            if row["attempts"] >= row["max_attempts"]:
                self._terminate_job(conn, row, "failed", error, now_ms)
                return "failed"
            conn.execute(
                "UPDATE brief_jobs SET status = 'queued', lease_until_ms = NULL, available_at_ms = ?, "
                "last_error = ?, updated_at_ms = ? WHERE job_id = ?",
                (now_ms + int(settings.brief_retry_backoff_s * 1000), error, now_ms, job_id),
            )
            return "requeued"

    def fail_brief_job(self, job_id: str, error: str) -> None:
        """Kết thúc job (failed) và đặt alert brief failed; không đụng alert/case/score."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM brief_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is not None and row["status"] not in ("done", "failed", "expired"):
                self._terminate_job(conn, row, "failed", error, now_ms)

    def requeue_orphaned_leases(self) -> int:
        """Khởi động lại process: lease của process cũ không còn worker -> queued (attempts giữ nguyên)."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            res = conn.execute(
                "UPDATE brief_jobs SET status = 'queued', lease_until_ms = NULL, updated_at_ms = ? "
                "WHERE status = 'leased'",
                (now_ms,),
            )
            return res.rowcount

    def queue_stats(self) -> Dict[str, int]:
        with db_transaction(self.db_path) as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM brief_jobs GROUP BY status").fetchall()
            return {row["status"]: row["n"] for row in rows}

    def queue_metrics(self) -> Dict[str, Any]:
        """Số liệu vận hành hàng đợi (đọc từ DB, bền qua restart)."""
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            by_status = {r["status"]: r["n"] for r in conn.execute(
                "SELECT status, COUNT(*) AS n FROM brief_jobs GROUP BY status").fetchall()}
            oldest = conn.execute(
                "SELECT MIN(created_at_ms) FROM brief_jobs WHERE status IN ('queued', 'leased')").fetchone()[0]
            errors = {r["last_error"]: r["n"] for r in conn.execute(
                "SELECT last_error, COUNT(*) AS n FROM brief_jobs WHERE status IN ('failed', 'expired') "
                "GROUP BY last_error").fetchall()}
            retried = conn.execute("SELECT COUNT(*) FROM brief_jobs WHERE attempts > 1").fetchone()[0]
        return {
            "jobs_by_status": by_status,
            "depth": by_status.get("queued", 0) + by_status.get("leased", 0),
            "oldest_active_age_s": round((now_ms - oldest) / 1000, 1) if oldest else None,
            "terminal_errors": {str(k): v for k, v in errors.items()},
            "jobs_retried": retried,
        }

    def save_brief_result(self, res: BriefResultInput) -> None:
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO brief_results
                (job_id, alert_id, run_id, event_id, status, schema_version, summary, checklist_json, uncertainty, source_references_json, error_code, model_version, prompt_version, corpus_version, index_version, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    res.job_id,
                    res.alert_id,
                    res.run_id,
                    res.event_id,
                    res.status,
                    res.schema_version,
                    res.summary,
                    json.dumps(res.checklist),
                    res.uncertainty,
                    json.dumps(res.source_references),
                    res.error_code,
                    res.model_version,
                    res.prompt_version,
                    res.corpus_version,
                    res.index_version,
                    now_ms,
                ),
            )
            new_status = BriefStatus.READY if res.status == "success" else BriefStatus.FAILED
            conn.execute(
                "UPDATE alerts SET brief_status = ?, updated_at_ms = ? WHERE alert_id = ?",
                (new_status.value, now_ms, res.alert_id),
            )
            conn.execute(
                "UPDATE brief_jobs SET status = 'done', lease_until_ms = NULL, updated_at_ms = ? WHERE job_id = ?",
                (now_ms, res.job_id),
            )

    def get_brief_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute("SELECT * FROM brief_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row else None

    def accept_brief_result(self, res: BriefResultInput) -> str:
        """Nhận BriefResult từ worker D với binding và idempotency.

        - Job phải do C tạo; run/event/alert phải khớp job (D không tự gắn result vào alert khác).
        - Cùng result gửi lại -> "duplicate", không ghi lại; result khác cho job đã có -> ConflictError.
        - Chỉ cập nhật brief_status/brief_results; không đổi score/priority/case_status.

        Returns "stored" hoặc "duplicate".
        """
        if res.schema_version not in SUPPORTED_BRIEF_SCHEMA_VERSIONS:
            raise BriefResultRejected("BRIEF_VERSION_MISMATCH")
        if (res.status == "success" and res.error_code is not None) or (
            res.status == "failure" and not res.error_code
        ):
            raise BriefResultRejected("BRIEF_STATUS_MISMATCH")

        with db_transaction(self.db_path) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            job = conn.execute("SELECT * FROM brief_jobs WHERE job_id = ?", (res.job_id,)).fetchone()
            if not job:
                raise UnknownJobError("UNKNOWN_JOB")
            if any(job[name] != getattr(res, name) for name in ("run_id", "event_id", "alert_id")):
                raise ConflictError("JOB_BINDING_MISMATCH")
            if job["status"] in ("failed", "expired"):
                # Job đã kết thúc (hết hạn/hết attempts): kết quả muộn không đổi state.
                raise ConflictError("JOB_NOT_ACTIVE")

            prior = conn.execute("SELECT * FROM brief_results WHERE job_id = ?", (res.job_id,)).fetchone()
            if prior:
                same = all(prior[name] == getattr(res, name) for name in _BRIEF_COMPARE_FIELDS) and (
                    json.loads(prior["checklist_json"]) == res.checklist
                    and json.loads(prior["source_references_json"]) == res.source_references
                )
                if same:
                    return "duplicate"
                raise ConflictError("BRIEF_RESULT_CONFLICT")

            # Ghi qua save_brief_result (cùng connection/transaction đang giữ write lock)
            # để consumer/hook hiện có của D vẫn đi qua một đường ghi duy nhất.
            self.save_brief_result(res)
            return "stored"

    def get_brief_for_alert(self, alert_id: str) -> Optional[Dict[str, Any]]:
        with db_transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM brief_results WHERE alert_id = ? ORDER BY created_at_ms DESC LIMIT 1",
                (alert_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "job_id": row["job_id"],
                "alert_id": row["alert_id"],
                "run_id": row["run_id"],
                "event_id": row["event_id"],
                "status": row["status"],
                "schema_version": row["schema_version"],
                "summary": row["summary"],
                "checklist": json.loads(row["checklist_json"]),
                "uncertainty": row["uncertainty"],
                "source_references": json.loads(row["source_references_json"]),
                "error_code": row["error_code"],
                "model_version": row["model_version"],
                "prompt_version": row["prompt_version"],
                "corpus_version": row["corpus_version"],
                "index_version": row["index_version"],
                "created_at_ms": row["created_at_ms"],
            }

    # ====================================================
    # ANALYST ACTIONS & AUDIT LOGS (FR-06, FR-08, FR-10)
    # ====================================================
    def apply_action(
        self,
        alert_id: str,
        action_type: ActionType,
        new_status: CaseStatus,
        allowed_from: Tuple[CaseStatus, ...],
        user_id: str,
        reason: Optional[str] = None,
    ) -> AlertOutput:
        """Đổi case_status + ghi analyst_actions + audit trong MỘT transaction.

        Kiểm transition theo trạng thái hiện tại dưới write lock: hai action đồng thời hoặc
        double click không thể cùng đi từ một trạng thái; crash giữa chừng không để lại quyết
        định thiếu audit. Raises KeyError (không có alert) hoặc InvalidTransition.
        """
        now_ms = int(time.time() * 1000)
        action_id = f"act-{uuid.uuid4().hex[:12]}"
        with db_transaction(self.db_path) as conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT case_status FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
            if row is None:
                raise KeyError(alert_id)
            current = CaseStatus(row["case_status"])
            if current not in allowed_from:
                raise InvalidTransition(current, action_type)
            conn.execute(
                "UPDATE alerts SET case_status = ?, updated_at_ms = ? WHERE alert_id = ? AND case_status = ?",
                (new_status.value, now_ms, alert_id, current.value),
            )
            conn.execute(
                "INSERT INTO analyst_actions (action_id, alert_id, action_type, reason, user_id, created_at_ms) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (action_id, alert_id, action_type.value, reason or "", user_id, now_ms),
            )
            conn.execute(
                "INSERT INTO audit_logs (log_id, event_type, entity_id, user_id, details_json, created_at_ms) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    f"aud-{uuid.uuid4().hex[:12]}", "ANALYST_ACTION", alert_id, user_id,
                    json.dumps({"action_id": action_id, "action_type": action_type.value, "reason": reason,
                                "from_status": current.value, "to_status": new_status.value}),
                    now_ms,
                ),
            )
        return self.get_alert(alert_id)  # type: ignore[return-value]

    def record_action(
        self,
        alert_id: str,
        action_type: ActionType,
        user_id: str,
        reason: Optional[str] = None,
    ) -> str:
        now_ms = int(time.time() * 1000)
        action_id = f"act-{uuid.uuid4().hex[:12]}"
        with db_transaction(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO analyst_actions (action_id, alert_id, action_type, reason, user_id, created_at_ms)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (action_id, alert_id, action_type.value, reason or "", user_id, now_ms),
            )
        self.record_audit(
            event_type="ANALYST_ACTION",
            entity_id=alert_id,
            user_id=user_id,
            details={"action_id": action_id, "action_type": action_type.value, "reason": reason},
        )
        return action_id

    def record_audit(
        self,
        event_type: str,
        entity_id: str,
        user_id: str,
        details: Dict[str, Any],
    ) -> str:
        now_ms = int(time.time() * 1000)
        with db_transaction(self.db_path) as conn:
            return self._insert_audit(conn, event_type, entity_id, user_id, details, now_ms)

    @staticmethod
    def _insert_audit(conn, event_type: str, entity_id: str, user_id: str, details: Dict[str, Any],
                      now_ms: int) -> str:
        """Ghi một dòng audit trên connection/transaction đang mở (không tự commit)."""
        log_id = f"aud-{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO audit_logs (log_id, event_type, entity_id, user_id, details_json, created_at_ms)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (log_id, event_type, entity_id, user_id, json.dumps(details), now_ms),
        )
        return log_id

    def list_audit_logs(self, entity_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with db_transaction(self.db_path) as conn:
            if entity_id:
                rows = conn.execute(
                    "SELECT * FROM audit_logs WHERE entity_id = ? ORDER BY created_at_ms DESC LIMIT ?",
                    (entity_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_logs ORDER BY created_at_ms DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [
                {
                    "log_id": r["log_id"],
                    "event_type": r["event_type"],
                    "entity_id": r["entity_id"],
                    "user_id": r["user_id"],
                    "details": json.loads(r["details_json"]),
                    "created_at_ms": r["created_at_ms"],
                }
                for r in rows
            ]
