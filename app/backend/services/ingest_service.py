"""Ingest Orchestration Service for SOC Copilot (Component C).

Executes the primary pipeline:
Event Ingestion -> Validation -> ML Scoring -> Policy Priority -> Alert Persistence + Audit Logging
(một transaction) -> Brief Dispatch.

Invariants:
- Invalid Event bị từ chối trước khi ghi state/inference (Pydantic + kiểm cấu trúc luôn bật +
  profile JSON Schema của A, xem event_validation).
- ML lỗi/không tải được/output sai contract -> Unscored alert, không bao giờ Normal.
- Alert được lưu trước BriefJob; lỗi brief không xóa alert.
- (run_id, event_id) idempotent theo fingerprint toàn Event.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional, Tuple

from app.backend.core.config import settings
from app.backend.models.contracts import (
    AlertOutput,
    BriefStatus,
    CaseStatus,
    EventInput,
    PredictionResult,
    PriorityLevel,
)
from app.backend.repositories.db import ConflictError, SOCRepository  # noqa: F401 (re-export)
from app.backend.services.brief_dispatcher import BriefDispatcher
from app.backend.services.brief_queue import get_brief_queue
from app.backend.services.event_validation import (  # noqa: F401 (re-export)
    EventSchemaUnavailable,
    InvalidEventError,
    validate_event_payload,
)
from app.backend.services.ml_adapter import build_ml_adapter
from app.backend.services.policy_engine import NOT_FLAGGED, PolicyEngine

log = logging.getLogger("soc-ingest-service")

OUTCOME_ALERT = "Alert"
OUTCOME_UNSCORED = "Unscored"
ML_ADAPTER_ERROR = "ERR_ML_ADAPTER"


class IngestService:
    def __init__(self, repo: SOCRepository):
        self.repo = repo
        self.ml_adapter: Any = None
        self.ml_load_error: Optional[str] = None
        try:
            self.ml_adapter = build_ml_adapter()
        except Exception as exc:  # bundle thiếu/hỏng: không chặn ingestion, mọi Event thành Unscored
            self.ml_load_error = type(exc).__name__
            log.error("ML adapter unavailable (%s); events will be Unscored", self.ml_load_error)
        self.policy_engine = PolicyEngine()
        self.brief_dispatcher = BriefDispatcher()

    # ------------------------------------------------------------------
    def validate_event(self, event: EventInput) -> None:
        validate_event_payload(event.model_dump())

    def _score(self, event: EventInput) -> PredictionResult:
        """Gọi adapter B/mock; mọi lỗi đổi thành Prediction error (-> Unscored)."""
        try:
            if self.ml_adapter is None:
                raise RuntimeError(self.ml_load_error or "ML adapter unavailable")
            pred = self.ml_adapter.score_event(event)
            if pred.run_id != event.run_id or pred.event_id != event.event_id:
                raise ValueError("Prediction ID mismatch")
            if pred.status == "success" and (pred.score is None or pred.binary_prediction is None):
                raise ValueError("Successful prediction without score/binary output")
            return pred
        except Exception as exc:
            log.error("ML scoring failed for %s/%s: %s", event.run_id, event.event_id, type(exc).__name__)
            return PredictionResult(
                run_id=event.run_id,
                event_id=event.event_id,
                status="error",
                binary_prediction=None,
                score=None,
                score_type="risk_score",
                model_version=getattr(self.ml_adapter, "model_version", "unavailable"),
                preprocessing_version=getattr(self.ml_adapter, "preprocessing_version", "unavailable"),
                feature_schema_version=event.schema_version,
                error_code=ML_ADAPTER_ERROR,
            )

    # ------------------------------------------------------------------
    def process_event(self, event: EventInput) -> Tuple[Optional[AlertOutput], str, str]:
        """Process an incoming network-flow event.

        Returns: (alert_or_None, action, outcome)
        - action: "created" hoặc "duplicate".
        - outcome: "Alert", "Unscored" hoặc "Not flagged" (binary-review, không tạo alert).
        Raises: InvalidEventError (422) hoặc ConflictError (409).
        """
        self.validate_event(event)

        # 1. Idempotency Check & Event Storage
        is_new, _status = self.repo.save_event(event)
        prior: Optional[PredictionResult] = None
        if not is_new:
            existing_alert = self.repo.get_alert_by_event(event.run_id, event.event_id)
            if existing_alert:
                outcome = OUTCOME_UNSCORED if existing_alert.priority == PriorityLevel.UNSCORED else OUTCOME_ALERT
                return existing_alert, "duplicate", outcome
            prior = self.repo.get_prediction(event.run_id, event.event_id)
            if prior and self.policy_engine.evaluate(prior) is None:
                return None, "duplicate", NOT_FLAGGED
            # Lượt trước dừng giữa chừng (có Event, chưa có alert): xử lý tiếp để phục hồi,
            # dùng lại prediction đã lưu nếu có (không gọi ML lần hai cho cùng Event).

        # 2. ML Prediction (Component B Interface). Lần ghi prediction đầu tiên thắng: request
        # đồng thời cùng key dùng chung một kết quả, không ghi đè kết quả đã quyết định alert.
        if prior is not None:
            pred, inserted = prior, False
        else:
            pred, inserted = self.repo.insert_prediction_once(self._score(event))

        # 3. Policy Evaluation (FR-03)
        priority = self.policy_engine.evaluate(pred)
        if priority is None:
            if not inserted:
                return None, "duplicate", NOT_FLAGGED
            self.repo.record_audit(
                event_type="EVENT_NOT_FLAGGED",
                entity_id=event.event_id,
                user_id="system-ingest",
                details={
                    "run_id": event.run_id,
                    "event_id": event.event_id,
                    "outcome": NOT_FLAGGED,
                    "score": pred.score,
                    "model_version": pred.model_version,
                    "policy_version": self.policy_engine.policy_version,
                },
            )
            return None, "created" if inserted else "duplicate", NOT_FLAGGED

        # 4. Alert Persistence Before Brief (Core Invariant). Alert có kết luận ML được ghi
        # CÙNG transaction với BriefJob (outbox); Unscored không có kết luận để tóm tắt.
        outcome = OUTCOME_UNSCORED if priority == PriorityLevel.UNSCORED else OUTCOME_ALERT
        alert_id = f"alt-{uuid.uuid4().hex[:12]}"
        dispatch = settings.auto_dispatch_brief and settings.brief_worker != "disabled"
        job = None
        if dispatch and outcome == OUTCOME_ALERT:
            now_ms = int(time.time() * 1000)
            provisional = AlertOutput(
                alert_id=alert_id, run_id=event.run_id, event_id=event.event_id, priority=priority,
                score=pred.score, policy_version=self.policy_engine.policy_version,
                brief_status=BriefStatus.PENDING, created_at_ms=now_ms, updated_at_ms=now_ms,
            )
            job = self.brief_dispatcher.create_job(provisional, event, pred)
        job_id = job.job_id if job else None
        # 4b. Audit Logging (FR-08), đủ ID để truy vết. Ghi CÙNG transaction với alert (F5): dừng
        # giữa chừng không để lại alert thiếu EVENT_INGESTED (trước đây là transaction riêng sau
        # bước brief; request lặp lại chỉ trả "duplicate" nên audit thiếu vĩnh viễn). brief_status
        # trong details là trạng thái lúc commit alert; kết quả brief có BRIEF_RESULT_RECEIVED riêng.
        ingest_audit = (
            "EVENT_INGESTED",
            "system-ingest",
            {
                "run_id": event.run_id,
                "event_id": event.event_id,
                "alert_id": alert_id,
                "brief_job_id": job_id,
                "outcome": outcome,
                "priority": priority.value,
                "score": pred.score,
                "model_version": pred.model_version,
                "preprocessing_version": pred.preprocessing_version,
                "policy_version": self.policy_engine.policy_version,
                "ml_error_code": pred.error_code,
            },
        )
        alert, created = self.repo.create_alert_once(
            alert_id=alert_id,
            run_id=event.run_id,
            event_id=event.event_id,
            priority=priority,
            score=pred.score,
            policy_version=self.policy_engine.policy_version,
            case_status=CaseStatus.OPEN,
            brief_status=BriefStatus.NOT_REQUESTED,
            job=job,
            queue_max=settings.brief_queue_max,
            audit=ingest_audit,
        )
        if not created:
            # Request khác cùng (run_id, event_id) đã tạo alert trước (UNIQUE): trả alert đó.
            return alert, "duplicate", outcome

        # 5. Brief (Component D Interface): alert (và audit ingest) đã commit trước bước này.
        if job is not None and alert.brief_status == BriefStatus.FAILED:
            log.warning("Brief queue full: alert %s saved, brief failed (ERR_QUEUE_FULL)", alert_id)
        elif job is not None:
            try:
                if settings.brief_worker == "mock":
                    # Mock v0.1 chạy ngay trong request qua hook execute_mock_worker/save_brief_result
                    # (llm/demo.py của D thay hook này), vẫn đi qua lease/attempt của hàng đợi.
                    claimed = self.repo.claim_brief_job(job.job_id)
                    if claimed is not None:
                        _, attempt = claimed
                        result = self.brief_dispatcher.execute_mock_worker(job)
                        self.repo.complete_brief_job(job.job_id, attempt, result)
                elif settings.brief_async:
                    get_brief_queue().notify()  # worker nền nhận job; alert giữ pending
                else:
                    get_brief_queue().process_one(job.job_id)
            except Exception as e:
                log.error("Brief generation failed for alert %s: %s", alert_id, type(e).__name__)
                self.repo.fail_brief_job(job.job_id, "ERR_WORKER_EXCEPTION")
            alert = self.repo.get_alert(alert_id) or alert

        return alert, "created", outcome
