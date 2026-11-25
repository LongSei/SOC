"""Ingest Orchestration Service for SOC Copilot (Component C).

Executes the primary pipeline:
Event Ingestion -> Validation -> ML Scoring -> Policy Priority -> Alert Persistence -> Brief Dispatch -> Audit Logging.

Invariants:
- Invalid Event bị từ chối trước inference (Pydantic + JSON Schema A tùy chọn).
- ML lỗi/không tải được/output sai contract -> Unscored alert, không bao giờ Normal.
- Alert được lưu trước BriefJob; lỗi brief không xóa alert.
- (run_id, event_id) idempotent theo fingerprint toàn Event.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, List, Optional, Tuple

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
from app.backend.services.brief_worker import get_brief_runner
from app.backend.services.ml_adapter import build_ml_adapter
from app.backend.services.policy_engine import NOT_FLAGGED, PolicyEngine

log = logging.getLogger("soc-ingest-service")

OUTCOME_ALERT = "Alert"
OUTCOME_UNSCORED = "Unscored"
ML_ADAPTER_ERROR = "ERR_ML_ADAPTER"


class InvalidEventError(Exception):
    """Event không đạt JSON Schema của producer A; bị từ chối trước inference."""

    def __init__(self, errors: List[dict]):
        super().__init__("INVALID_EVENT")
        self.errors = errors


@lru_cache(maxsize=4)
def _load_schema_validator(path: str):
    from jsonschema import Draft202012Validator, FormatChecker

    # FormatChecker mặc định có thể bỏ qua date-time khi thiếu dependency tùy chọn.
    # Đăng ký riêng để profile Event của A được kiểm như nhau trong mọi môi trường.
    formats = FormatChecker(formats=[])

    @formats.checks("date-time", raises=ValueError)
    def valid_datetime(value):
        if not isinstance(value, str):
            return True  # Kiểu dữ liệu do keyword "type" của JSON Schema kiểm tra.
        if not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            value,
        ):
            return False
        datetime.fromisoformat(value.upper().replace("Z", "+00:00"))
        return True

    return Draft202012Validator(
        json.loads(Path(path).read_text(encoding="utf-8")), format_checker=formats
    )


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
        if not settings.event_schema_path:
            return
        validator = _load_schema_validator(settings.event_schema_path)
        errors = sorted(validator.iter_errors(event.model_dump()), key=lambda e: str(list(e.absolute_path)))
        if errors:
            raise InvalidEventError(
                [{"path": [str(p) for p in e.absolute_path], "rule": e.validator} for e in errors[:8]]
            )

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
        if not is_new:
            existing_alert = self.repo.get_alert_by_event(event.run_id, event.event_id)
            if existing_alert:
                outcome = OUTCOME_UNSCORED if existing_alert.priority == PriorityLevel.UNSCORED else OUTCOME_ALERT
                return existing_alert, "duplicate", outcome
            prior = self.repo.get_prediction(event.run_id, event.event_id)
            if prior and prior.status == "success" and self.policy_engine.evaluate(prior) is None:
                return None, "duplicate", NOT_FLAGGED
            # Lượt trước dừng giữa chừng (không có prediction/alert): xử lý lại để phục hồi.

        # 2. ML Prediction (Component B Interface)
        pred = self._score(event)
        self.repo.save_prediction(pred)

        # 3. Policy Evaluation (FR-03)
        priority = self.policy_engine.evaluate(pred)
        if priority is None:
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
            return None, "created", NOT_FLAGGED

        # 4. Alert Persistence Before Brief (Core Invariant)
        alert_id = f"alt-{uuid.uuid4().hex[:12]}"
        alert = self.repo.save_alert(
            alert_id=alert_id,
            run_id=event.run_id,
            event_id=event.event_id,
            priority=priority,
            score=pred.score,
            policy_version=self.policy_engine.policy_version,
            case_status=CaseStatus.OPEN,
            brief_status=BriefStatus.NOT_REQUESTED,
        )
        outcome = OUTCOME_UNSCORED if priority == PriorityLevel.UNSCORED else OUTCOME_ALERT

        # 5. Brief Job Dispatch (Component D Interface). Unscored: không có kết luận ML để tóm tắt.
        job_id = None
        dispatch = settings.auto_dispatch_brief and settings.brief_worker != "disabled"
        if dispatch and outcome == OUTCOME_ALERT:
            try:
                job = self.brief_dispatcher.create_job(alert, event, pred)
                self.repo.save_brief_job(job)  # alert -> pending
                job_id = job.job_id

                if settings.brief_worker == "mock":
                    self.repo.save_brief_result(self.brief_dispatcher.execute_mock_worker(job))
                else:
                    runner = get_brief_runner()
                    if settings.brief_async:
                        runner.submit(job, self.repo.db_path)  # kết quả ghi sau; alert giữ pending
                    else:
                        runner.run_and_store(job, self.repo.db_path)
            except Exception as e:
                log.error("Brief generation failed for alert %s: %s", alert_id, type(e).__name__)
                self.repo.update_alert_brief_status(alert_id, BriefStatus.FAILED)
            alert = self.repo.get_alert(alert_id) or alert

        # 6. Audit Logging (FR-08) — đủ ID để truy vết.
        self.repo.record_audit(
            event_type="EVENT_INGESTED",
            entity_id=alert_id,
            user_id="system-ingest",
            details={
                "run_id": event.run_id,
                "event_id": event.event_id,
                "alert_id": alert_id,
                "brief_job_id": job_id,
                "outcome": outcome,
                "priority": alert.priority.value,
                "score": alert.score,
                "model_version": pred.model_version,
                "preprocessing_version": pred.preprocessing_version,
                "policy_version": self.policy_engine.policy_version,
                "ml_error_code": pred.error_code,
                "brief_status": alert.brief_status.value,
            },
        )

        return alert, "created", outcome
