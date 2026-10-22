"""Ingest Orchestration Service for SOC Copilot (Component C).

Executes the primary pipeline:
Event Ingestion -> Validation -> ML Scoring -> Policy Priority -> Alert Persistence -> Brief Dispatch -> Audit Logging.
"""
from __future__ import annotations

import logging
import uuid
from typing import Tuple

from app.backend.core.config import settings
from app.backend.models.contracts import (
    AlertOutput,
    BriefStatus,
    CaseStatus,
    EventInput,
    PriorityLevel,
)
from app.backend.repositories.db import ConflictError, SOCRepository
from app.backend.services.brief_dispatcher import BriefDispatcher
from app.backend.services.ml_adapter import MLPredictionAdapter
from app.backend.services.policy_engine import PolicyEngine

log = logging.getLogger("soc-ingest-service")


class IngestService:
    def __init__(self, repo: SOCRepository):
        self.repo = repo
        self.ml_adapter = MLPredictionAdapter()
        self.policy_engine = PolicyEngine()
        self.brief_dispatcher = BriefDispatcher()

    def process_event(self, event: EventInput) -> Tuple[AlertOutput, str]:
        """Process an incoming network-flow event.

        Returns: (alert, action_taken) where action_taken is "created" or "duplicate".
        Raises: ConflictError on duplicate ID with differing payload.
        """
        # 1. Idempotency Check & Event Storage
        is_new, status = self.repo.save_event(event)
        if not is_new and status == "duplicate":
            # Return existing alert without creating a duplicate
            existing_alert = self.repo.get_alert_by_event(event.run_id, event.event_id)
            if existing_alert:
                return existing_alert, "duplicate"

        # 2. ML Prediction (Component B Interface)
        pred = self.ml_adapter.predict(event.run_id, event.event_id, event.features)
        self.repo.save_prediction(pred)

        # 3. Policy Evaluation (FR-03)
        priority = self.policy_engine.evaluate(pred)

        # 4. Alert Persistence Before Brief (Core Invariant)
        alert_id = f"alt-{uuid.uuid4().hex[:12]}"
        alert = self.repo.save_alert(
            alert_id=alert_id,
            run_id=event.run_id,
            event_id=event.event_id,
            priority=priority,
            score=pred.score,
            policy_version=settings.policy_version,
            case_status=CaseStatus.OPEN,
            brief_status=BriefStatus.NOT_REQUESTED,
        )

        # 5. Brief Job Dispatch (Component D Interface)
        if settings.auto_dispatch_brief:
            try:
                job = self.brief_dispatcher.create_job(alert, event, pred)
                self.repo.save_brief_job(job)

                brief_res = self.brief_dispatcher.execute_mock_worker(job)
                self.repo.save_brief_result(brief_res)

                # Reload updated alert
                alert = self.repo.get_alert(alert_id) or alert
            except Exception as e:
                log.error(f"Brief generation failed for alert {alert_id}: {e}")
                self.repo.update_alert_brief_status(alert_id, BriefStatus.FAILED)

        # 6. Audit Logging (FR-08)
        self.repo.record_audit(
            event_type="EVENT_INGESTED",
            entity_id=alert_id,
            user_id="system-ingest",
            details={
                "run_id": event.run_id,
                "event_id": event.event_id,
                "priority": alert.priority.value,
                "score": alert.score,
                "brief_status": alert.brief_status.value,
            },
        )

        return alert, "created"
